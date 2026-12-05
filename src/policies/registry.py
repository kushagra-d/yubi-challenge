"""Policy versioning (Section 2F). A policy version is a content-addressed,
immutable snapshot. Mutating a policy produces a new version id; it never
rewrites history, which is what lets audit records stay traceable
(Section 7.9/7.10) and regression replay (Section 4.6) compare versions.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.core.db import session_scope
from src.core.models import PolicyVersionRecord
from src.policies.definitions import Policy, default_policies, hash_policy_set


def _policy_to_dict(p: Policy) -> dict:
    d = dataclasses.asdict(p)
    d["severity"] = p.severity.value
    return d


def _policy_from_dict(d: dict) -> Policy:
    from src.core.models import Severity
    return Policy(
        policy_id=d["policy_id"],
        category=d["category"],
        description=d["description"],
        severity=Severity(d["severity"]),
        patterns=tuple(d["patterns"]),
        mandatory=d["mandatory"],
        layer=d["layer"],
    )


class PolicyRegistry:
    """Loads/stores policy snapshots. One row per version, keyed by content
    hash -- never updated in place."""

    def ensure_seeded(self) -> str:
        """Create the v1 snapshot from code defaults if no version exists
        yet. Returns the current (latest) version id.

        Concurrent first requests can both observe no row and both attempt
        the insert (Section 6: concurrent ingestion); the UNIQUE constraint
        on `version` is the real guard, so a conflict here just means
        another request already seeded this exact content-addressed
        version -- that is success, not an error.
        """
        policies = default_policies()
        version = hash_policy_set(policies)
        try:
            with session_scope() as s:
                existing = s.get(PolicyVersionRecord, version)
                if existing is None:
                    s.add(PolicyVersionRecord(
                        version=version,
                        description="Default policy set v1 (seeded from code).",
                        policy_snapshot=[_policy_to_dict(p) for p in policies],
                    ))
        except IntegrityError:
            pass
        return version

    def latest_version(self) -> str:
        with session_scope() as s:
            row = (
                s.query(PolicyVersionRecord)
                .order_by(PolicyVersionRecord.created_at.desc())
                .first()
            )
        if row is None:
            return self.ensure_seeded()
        return row.version

    def get_policies(self, version: str | None = None) -> tuple[str, list[Policy]]:
        with session_scope() as s:
            if version is None:
                row = (
                    s.query(PolicyVersionRecord)
                    .order_by(PolicyVersionRecord.created_at.desc())
                    .first()
                )
            else:
                row = s.get(PolicyVersionRecord, version)
            if row is None:
                v = self.ensure_seeded()
                row = s.get(PolicyVersionRecord, v)
        policies = [_policy_from_dict(d) for d in row.policy_snapshot]
        return row.version, policies

    def list_versions(self) -> list[dict]:
        with session_scope() as s:
            rows = s.query(PolicyVersionRecord).order_by(PolicyVersionRecord.created_at.asc()).all()
            return [
                {
                    "version": r.version,
                    "created_at": r.created_at,
                    "description": r.description,
                    "policy_count": len(r.policy_snapshot),
                }
                for r in rows
            ]

    def publish_new_version(self, policies: list[Policy], description: str) -> str:
        """Store a modified policy set as a new version. Returns its id.
        If the content hash already exists, that existing version is reused
        (idempotent publish)."""
        version = hash_policy_set(policies)
        try:
            with session_scope() as s:
                if s.get(PolicyVersionRecord, version) is None:
                    s.add(PolicyVersionRecord(
                        version=version,
                        description=description,
                        policy_snapshot=[_policy_to_dict(p) for p in policies],
                    ))
        except IntegrityError:
            pass
        return version

    def diff_versions(self, version_a: str, version_b: str) -> dict:
        """Structural diff between two policy snapshots: added / removed /
        changed policy ids. Used by the drift/regression dashboard page."""
        _, policies_a = self.get_policies(version_a)
        _, policies_b = self.get_policies(version_b)
        by_id_a = {p.policy_id: p for p in policies_a}
        by_id_b = {p.policy_id: p for p in policies_b}
        added = sorted(set(by_id_b) - set(by_id_a))
        removed = sorted(set(by_id_a) - set(by_id_b))
        changed = sorted(
            pid for pid in (set(by_id_a) & set(by_id_b))
            if _policy_to_dict(by_id_a[pid]) != _policy_to_dict(by_id_b[pid])
        )
        return {"added": added, "removed": removed, "changed": changed}


registry = PolicyRegistry()
