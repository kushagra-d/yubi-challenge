from datetime import datetime, timedelta, timezone

from src.core.models import ConversationEventIn, SpeakerRole, TurnIn

_BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_turn(idx: int, speaker: SpeakerRole, text: str, turn_index: int | None = None) -> TurnIn:
    return TurnIn(
        turn_id=f"t{idx}",
        speaker=speaker,
        text=text,
        timestamp=_BASE + timedelta(seconds=idx * 5),
        turn_index=turn_index if turn_index is not None else idx,
    )


def make_event(event_id: str, session_id: str, turns: list[TurnIn], agent_id="agent-1", client_account_id="client-1") -> ConversationEventIn:
    return ConversationEventIn(
        event_id=event_id,
        session_id=session_id,
        agent_id=agent_id,
        client_account_id=client_account_id,
        turns=turns,
    )
