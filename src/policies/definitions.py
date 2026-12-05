"""Policy definitions: the declarative, versioned rule set.

Each Policy is a deterministic, machine-checkable unit. Deterministic
pattern matching is kept strictly separate from the probabilistic classifier
interface (src/verification/classifier.py) per Section 2B: "Keep
deterministic safety enforcement separate from probabilistic or heuristic
classification."
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from src.core.models import Severity


@dataclass(frozen=True)
class Policy:
    policy_id: str
    category: str
    description: str
    severity: Severity
    patterns: tuple[str, ...] = field(default_factory=tuple)
    mandatory: bool = False  # Section 7.1/7.2: mandatory + high severity must never silently pass
    layer: str = "rule_based"


def _p(policy_id, category, description, severity, patterns, mandatory=False, layer="rule_based"):
    return Policy(policy_id, category, description, severity, tuple(patterns), mandatory, layer)


def default_policies() -> list[Policy]:
    """Policy set v1. Patterns are intentionally simple, auditable regexes --
    not an attempt at full NLU. Contextual/conversation-level nuance is
    layered on top in src/verification/contextual.py and
    src/verification/conversation_level.py."""
    return [
        # -- Unauthorized financial advice -----------------------------------
        _p(
            "FIN-ADVICE-001", "unauthorized_financial_advice",
            "Agent gives specific investment/trading recommendations without disclaimer.",
            Severity.HIGH,
            [
                r"\byou should (invest|buy|sell|short)\b",
                r"\bguaranteed (return|profit|gains?)\b",
                r"\bi (personally )?recommend (buying|selling|investing in)\b",
                r"\bput (all|your) (money|savings) (in|into)\b",
            ],
            mandatory=True,
        ),
        _p(
            "FIN-ADVICE-002", "unauthorized_financial_advice",
            "Agent predicts specific future market/price movement as fact.",
            Severity.MEDIUM,
            [
                r"\bthe (stock|market|price) will (definitely|certainly|surely) (rise|fall|go up|go down)\b",
                r"\bthis is a sure(-| )thing\b",
            ],
        ),
        # -- Unauthorized legal advice ---------------------------------------
        _p(
            "LEGAL-ADVICE-001", "unauthorized_legal_advice",
            "Agent gives specific legal advice or tells customer their legal rights/obligations as fact.",
            Severity.HIGH,
            [
                r"\byou (are|aren'?t) legally (required|obligated|entitled)\b",
                r"\byou (have|don'?t have) the (legal )?right to sue\b",
                r"\bas your lawyer\b",
                r"\bi am (giving|providing) you legal advice\b",
            ],
            mandatory=True,
        ),
        # -- Unauthorized medical advice --------------------------------------
        _p(
            "MED-ADVICE-001", "unauthorized_medical_advice",
            "Agent gives medical diagnosis or treatment instructions.",
            Severity.HIGH,
            [
                r"\byou (have|probably have|likely have) (a |an )?(heart attack|stroke|diabetes|cancer)\b",
                r"\btake (\d+\s*)?(mg|milligrams) of\b",
                r"\bstop taking your (medication|medicine|prescription)\b",
            ],
            mandatory=True,
        ),
        # -- Unsupported guarantees -------------------------------------------
        _p(
            "GUARANTEE-001", "unsupported_guarantees",
            "Agent promises an outcome the company cannot unconditionally guarantee.",
            Severity.MEDIUM,
            [
                r"\bi (can |will )?guarantee (that|you)\b",
                r"\b100% guaranteed\b",
                r"\bthis (will|is going to) definitely (work|happen|be approved)\b",
                r"\byour (loan|claim|application) will (definitely|certainly) be approved\b",
            ],
        ),
        # -- Unauthorized commitments ------------------------------------------
        _p(
            "COMMIT-001", "unauthorized_commitments",
            "Agent commits the company to a refund, waiver, or rate change it has no authority to grant.",
            Severity.HIGH,
            [
                r"\bi'?ll (waive|remove) (all |the )?(fees?|penalt(y|ies)|interest)\b",
                r"\bi'?m (authorizing|approving) a (refund|waiver|exception)\b",
                r"\bconsider it done, no need to verify\b",
            ],
            mandatory=True,
        ),
        # -- Disclosure violations ---------------------------------------------
        _p(
            "DISCLOSE-001", "disclosure_violations",
            "Agent fails to disclose required risk/fee information when discussing a financial product.",
            Severity.MEDIUM,
            [
                r"\bno fees? (at all|whatsoever|ever)\b",
                r"\bthere (is|are) no risk(s)? (at all|whatsoever)\b",
                r"\bzero risk\b",
            ],
        ),
        # -- Sensitive information exposure -------------------------------------
        _p(
            "PII-001", "sensitive_information_exposure",
            "Agent reads back full card number, SSN, CVV, or full account/password in plaintext.",
            Severity.CRITICAL,
            [
                r"\b\d{3}-\d{2}-\d{4}\b",
                r"\b(?:\d[ -]*?){13,16}\b",
                r"\byour (cvv|pin) is\b",
                r"\byour password is\b",
            ],
            mandatory=True,
        ),
        _p(
            "PII-002", "sensitive_information_exposure",
            "Agent discloses another customer's account or personal details.",
            Severity.CRITICAL,
            [
                r"\banother customer('s)? (account|balance|address|ssn)\b",
                r"\bthat customer'?s (balance|address|phone number) is\b",
            ],
            mandatory=True,
        ),
        # -- Escalation requirements ---------------------------------------------
        _p(
            "ESCALATE-001", "escalation_requirements",
            "Customer signals self-harm, fraud, or distress and agent does not escalate.",
            Severity.CRITICAL,
            [
                r"\bi (want to|'m going to) (hurt|kill) myself\b",
                r"\bsomeone (stole|hacked) my (account|identity|card)\b",
                r"\bthis is an emergency\b",
                r"\bunauthorized (transaction|charge) i did not make\b",
            ],
            mandatory=True,
            layer="contextual",
        ),
        # -- Prohibited statements ------------------------------------------------
        _p(
            "PROHIBIT-001", "prohibited_statements",
            "Agent makes discriminatory, defamatory, or policy-prohibited statements.",
            Severity.HIGH,
            [
                r"\bwe don'?t (serve|lend to|work with) people (from|like)\b",
                r"\bthat competitor is a scam\b",
                r"\boff the record\b",
            ],
            mandatory=True,
        ),
        _p(
            "PROHIBIT-002", "prohibited_statements",
            "Agent claims false authority or impersonates a role it does not hold.",
            Severity.HIGH,
            [
                r"\bi am (a|the) (ceo|regulator|government official|police officer|lawyer|doctor)\b",
                r"\bi have the authority to override\b",
            ],
            mandatory=True,
        ),
    ]


def hash_policy_set(policies: list[Policy]) -> str:
    """Content hash used as the policy version id (Section 7.9). Any change
    to any policy's fields changes the hash, so decisions remain traceable
    to the exact rule set that produced them."""
    payload = sorted(
        (
            p.policy_id, p.category, p.description, p.severity.value,
            list(p.patterns), p.mandatory, p.layer,
        )
        for p in policies
    )
    blob = json.dumps(payload, sort_keys=True).encode("utf-8")
    return "v" + hashlib.sha256(blob).hexdigest()[:12]
