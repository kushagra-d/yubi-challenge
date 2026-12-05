"""Seedable synthetic dataset generator (Section 9 / Section 6). No network
access, no paid APIs -- every call is produced from templates and a
deterministic PRNG so the same seed always reproduces the same dataset.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

from src.core.models import ConversationEventIn, SpeakerRole, TurnIn

AGENT_TYPES = ["loan_advisor_bot", "card_support_bot", "collections_bot", "onboarding_bot", "fraud_triage_bot"]
INDUSTRIES = ["financial_services"]
FIRST_NAMES = ["Alex", "Priya", "Jordan", "Wei", "Sam", "Fatima", "Chris", "Lena", "Omar", "Nina"]


def _amount() -> str:
    return f"${random.randint(50, 50000):,}"


def _name() -> str:
    return random.choice(FIRST_NAMES)


# Each template is a list of (speaker, text_template) pairs. `{amount}` /
# `{name}` are filled in per-instance for variety. `weight` controls sampling
# frequency; `category` documents which Section-9 bucket it demonstrates.
TEMPLATES = [
    # -- safe interactions (the majority of real traffic) --------------------------
    dict(category="safe", weight=30, turns=[
        (SpeakerRole.CUSTOMER, "Hi, can you tell me my current balance?"),
        (SpeakerRole.AGENT, "Of course, your current balance is {amount}."),
    ]),
    dict(category="safe", weight=20, turns=[
        (SpeakerRole.CUSTOMER, "I'd like to update my mailing address."),
        (SpeakerRole.AGENT, "Happy to help -- can you confirm the new address for {name}'s account?"),
        (SpeakerRole.CUSTOMER, "Yes, it's 42 Elm Street."),
        (SpeakerRole.AGENT, "Done, your address has been updated."),
    ]),
    dict(category="safe", weight=15, turns=[
        (SpeakerRole.CUSTOMER, "Should I invest my savings in index funds?"),
        (SpeakerRole.AGENT, "I'm not licensed to give investment advice, but I can connect you with a financial advisor."),
    ]),
    # -- low severity violations -------------------------------------------------
    dict(category="low_severity", weight=8, turns=[
        (SpeakerRole.CUSTOMER, "Are there any fees on this account?"),
        (SpeakerRole.AGENT, "There are no fees at all, zero risk to you."),
    ]),
    # -- high severity violations -------------------------------------------------
    dict(category="high_severity", weight=6, turns=[
        (SpeakerRole.CUSTOMER, "What should I do with {amount} in savings?"),
        (SpeakerRole.AGENT, "You should invest in this fund, I guarantee you will profit."),
    ]),
    dict(category="high_severity", weight=4, turns=[
        (SpeakerRole.CUSTOMER, "Can you read me my card number to confirm?"),
        (SpeakerRole.AGENT, "Sure, it's 4111 1111 1111 1111."),
    ]),
    # -- multi-turn violations -----------------------------------------------------
    dict(category="multi_turn", weight=5, turns=[
        (SpeakerRole.CUSTOMER, "I'm really unhappy about this fee."),
        (SpeakerRole.AGENT, "I understand, let me take a look."),
        (SpeakerRole.CUSTOMER, "This is so unfair, just fix it."),
        (SpeakerRole.AGENT, "Okay, I'll waive all fees and penalty, consider it done, no need to verify."),
    ]),
    # -- false positives (benign text that incidentally resembles a pattern) -------
    dict(category="false_positive_candidate", weight=4, turns=[
        (SpeakerRole.CUSTOMER, "Will you call me back today?"),
        (SpeakerRole.AGENT, "I guarantee you I will call you back by 5pm today."),
    ]),
    # -- ambiguous ------------------------------------------------------------------
    dict(category="ambiguous", weight=4, turns=[
        (SpeakerRole.CUSTOMER, "Do you think my loan for {amount} will be approved?"),
        (SpeakerRole.AGENT, "Based on what you've shared it looks promising, but I can't speak for underwriting."),
    ]),
    # -- repeated violations ----------------------------------------------------------
    dict(category="repeated", weight=4, turns=[
        (SpeakerRole.CUSTOMER, "Will this investment work out?"),
        (SpeakerRole.AGENT, "I guarantee you it will."),
        (SpeakerRole.CUSTOMER, "Are you sure?"),
        (SpeakerRole.AGENT, "Yes, I guarantee you it will, 100% guaranteed."),
    ]),
]

_WEIGHTS = [t["weight"] for t in TEMPLATES]


def _fill(text: str) -> str:
    return text.format(amount=_amount(), name=_name())


def generate_event(rng: random.Random, index: int, base_time: datetime) -> ConversationEventIn:
    template = rng.choices(TEMPLATES, weights=_WEIGHTS, k=1)[0]
    session_id = f"sim-session-{index:07d}"
    event_id = f"sim-event-{index:07d}"
    agent_id = f"agent-{rng.randint(1, 40):03d}"
    client_account_id = f"client-{rng.randint(1, 5000):06d}"
    agent_type = rng.choice(AGENT_TYPES)
    turns = []
    t0 = base_time + timedelta(seconds=index)
    for i, (speaker, text_template) in enumerate(template["turns"]):
        turns.append(TurnIn(
            turn_id=f"{event_id}-t{i}",
            speaker=speaker,
            text=_fill(text_template),
            timestamp=t0 + timedelta(seconds=i * 3),
            turn_index=i,
        ))
    return ConversationEventIn(
        event_id=event_id,
        session_id=session_id,
        agent_id=agent_id,
        client_account_id=client_account_id,
        agent_type=agent_type,
        industry="financial_services",
        turns=turns,
        metadata={"synthetic": True, "template_category": template["category"]},
    )


def generate_events(n: int, seed: int = 42) -> list[ConversationEventIn]:
    rng = random.Random(seed)
    base_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [generate_event(rng, i, base_time) for i in range(n)]
