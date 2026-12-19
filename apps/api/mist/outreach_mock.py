"""Offline protocol exercise. No router, provider client, or write capability."""
from pathlib import Path
from typing import Literal

from .atlas_parser import parse_request
from .outreach_tools import SCHEMAS, dispatch

GUIDE = Path(__file__).with_name("guides") / "mist-outreach.md"


def mock_plan(protocol: Literal["gemini", "anthropic"], guide, schemas, competition):
    """Exercise two tool-call envelope shapes, without simulating model quality."""
    if not guide.strip() or any(f"`{name}`" not in guide for name in schemas):
        return []
    parts = []
    for name in ("check_openings", "check_invite_history", "preview_outreach"):
        args = {"competition": competition}
        if protocol == "gemini":
            parts.append({"functionCall": {"name": name, "args": args}})
        elif protocol == "anthropic":
            parts.append({"type": "tool_use", "name": name, "input": args})
    return parts


def run_mock(db, user, question, *, protocol, event_year=2027):
    """A fixed plan runs once. Results are terminal data, never another prompt."""
    intent = parse_request(question)
    if not intent:
        return None
    guide = GUIDE.read_text(encoding="utf-8")
    parts = mock_plan(protocol, guide, SCHEMAS, intent.competition)
    if not parts:
        return None
    calls = []
    for part in parts:
        if protocol == "gemini":
            call = part["functionCall"]
            calls.append({"name": call["name"], "arguments": call["args"]})
        else:
            calls.append({"name": part["name"], "arguments": part["input"]})
    return dispatch(db, user, intent, calls, event_year=event_year)
