"""Closed, in-process timing experiment. The provider only receives fixture IDs."""
import os
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

# Never interpolate a question or draft into the provider input.
FIXTURES = {
    "schedule for 3pm": "schedule_three",
    "make it 3 pm instead": "replace_three",
    "yes, 8 am works": "confirm_morning",
    "can we schedule that for 9 pm?": "late_evening",
    "make it 3 instead": "missing_meridiem",
    "make it 3pm or 4pm": "alternatives",
    "don't schedule for 9 pm": "negated",
}


class TimingIntent(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Literal["change_time", "confirm_proposed_time", "clarify"]
    time: str | None = None


def mock_provider(fixture_id):
    return {
        "schedule_three": {"action": "change_time", "time": "3pm"},
        "replace_three": {"action": "change_time", "time": "3 pm"},
        "confirm_morning": {"action": "confirm_proposed_time"},
        "late_evening": {"action": "change_time", "time": "9 pm"},
        "missing_meridiem": {"action": "change_time", "time": "3"},
        "alternatives": {"action": "clarify"},
        "negated": {"action": "clarify"},
    }[fixture_id]


def interpret(question):
    """Return a narrow adapter patch or defer to the existing local interpreter."""
    if os.getenv("MIST_TIMING_FIXTURES") != "1":
        return None
    text = question.casefold()
    fixture = FIXTURES.get(text)
    if fixture is None:
        return None
    try:
        intent = TimingIntent.model_validate(mock_provider(fixture))
    except (ValidationError, OSError, KeyError):
        return None
    if intent.action == "clarify" and intent.time is None:
        return {"action": "clarify"}
    if intent.action == "confirm_proposed_time" and intent.time is None and text == "yes, 8 am works":
        return {"action": "accept_proposal"}
    # Bind the entire literal clock to the edit, never a substring or a choice
    # extracted from a negation. The adapter still enforces Eastern timing.
    if intent.action == "change_time" and intent.time and text in (
        f"schedule for {intent.time}", f"make it {intent.time} instead",
        f"can we schedule that for {intent.time}?",
    ):
        start = text.index(intent.time)
        return {"action": "time", "time": question[start:start + len(intent.time)]}
    return None
