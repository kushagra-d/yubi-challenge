import concurrent.futures
import dataclasses

from src.policies.definitions import default_policies, hash_policy_set
from src.policies.registry import PolicyRegistry


def test_hash_is_deterministic():
    policies = default_policies()
    assert hash_policy_set(policies) == hash_policy_set(policies)


def test_hash_changes_when_a_policy_changes():
    policies = default_policies()
    original = hash_policy_set(policies)
    mutated = list(policies)
    mutated[0] = dataclasses.replace(mutated[0], description=mutated[0].description + " (edited)")
    assert hash_policy_set(mutated) != original


def test_registry_seeds_and_reuses_version():
    reg = PolicyRegistry()
    v1 = reg.ensure_seeded()
    v2 = reg.ensure_seeded()
    assert v1 == v2  # idempotent: same content never produces a second version


def test_registry_publish_new_version_and_diff():
    reg = PolicyRegistry()
    v1 = reg.ensure_seeded()
    _, policies = reg.get_policies(v1)
    mutated = list(policies)
    mutated[0] = dataclasses.replace(mutated[0], description=mutated[0].description + " (v2 edit)")
    v2 = reg.publish_new_version(mutated, "test edit")
    assert v2 != v1
    diff = reg.diff_versions(v1, v2)
    assert mutated[0].policy_id in diff["changed"]
    assert diff["added"] == []
    assert diff["removed"] == []


def test_concurrent_publish_of_identical_content_yields_one_version_row():
    """Audit regression test: publish_new_version (and ensure_seeded) catch
    the UNIQUE-constraint IntegrityError when two threads both see no
    existing row for a content-addressed version and both attempt to
    insert it -- the race this guards is real under concurrent ingestion,
    since policy lookups happen on nearly every request.
    """
    from src.core.db import session_scope
    from src.core.models import PolicyVersionRecord

    reg = PolicyRegistry()
    v1 = reg.ensure_seeded()
    _, policies = reg.get_policies(v1)
    mutated = [dataclasses.replace(p, description=p.description + " (race)") for p in policies]

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: reg.publish_new_version(mutated, "race test"), range(12)))

    assert len(set(results)) == 1
    with session_scope() as s:
        count = s.query(PolicyVersionRecord).filter(PolicyVersionRecord.version == results[0]).count()
    assert count == 1


def test_old_version_policies_remain_unchanged_after_new_publish():
    """Section 7.10: policy updates must not silently alter historical records."""
    reg = PolicyRegistry()
    v1 = reg.ensure_seeded()
    _, original_policies = reg.get_policies(v1)
    original_desc = {p.policy_id: p.description for p in original_policies}

    mutated = [dataclasses.replace(p, description="MUTATED") for p in original_policies]
    reg.publish_new_version(mutated, "mutation test")

    _, still_v1_policies = reg.get_policies(v1)
    assert {p.policy_id: p.description for p in still_v1_policies} == original_desc
