"""Offline-by-default tool protocol experiment. Not a production router.

Only the fixture harness should supply a provider. Never pass DB results to it.
State is caller-local to a single authenticated fixture session.
"""
import json
from dataclasses import replace

from pydantic import ValidationError

from .atlas_parser import parse_request
from .outreach_mock import GUIDE
from .outreach_tools import Call, SCHEMAS, _INPUTS, dispatch


def request_body(question, previous):
    guide = GUIDE.read_text(encoding="utf8")
    if not all(f"`{name}`" in guide for name in SCHEMAS):
        raise ValueError("guide mismatch")
    context = ({"competition": previous.competition, "names": previous.names,
                "requested_time": previous.requested_time} if previous else None)
    return {
        "systemInstruction": {"parts": [{"text": guide + "\nReturn the three read-only checks for a first-wave preview. Omit optional arguments to inherit the literal scope."}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(
            {"previous_verified_request": context, "organizer_request": question})}]}],
        "tools": [{"functionDeclarations": [
            {"name": k, "parametersJsonSchema": v} for k, v in SCHEMAS.items()]}],
        "toolConfig": {"functionCallingConfig": {"mode": "ANY", "allowedFunctionNames": list(SCHEMAS)}},
    }


def turn(db, user, question, previous, provider, *, season=2027):
    """Return (last verified intent, view, verified projections). No writes or retries."""
    def stop(reason):
        return previous, reason, []
    intent = parse_request(question, previous.competition if previous else None)
    if not intent:
        return stop("clarify_request")
    if previous and intent.continuation:
        intent = replace(intent, names=previous.names if intent.action == "timing" else intent.names,
                         requested_time=intent.requested_time or previous.requested_time)
    try:
        parts = provider(request_body(question, previous))
    except (ValueError, KeyError, TypeError):
        return stop("bad_tool_json")
    except OSError:
        return stop("source_unavailable")
    if not isinstance(parts, list) or not 1 <= len(parts) <= 3:
        return stop("bad_tool_json")
    calls = []
    for part in parts:
        if not isinstance(part, dict) or not isinstance(part.get("functionCall"), dict):
            return stop("bad_tool_json")
        fc = part["functionCall"]
        try:
            call = Call.model_validate({"name": fc.get("name"), "arguments": fc.get("args")})
            _INPUTS[call.name].model_validate(call.arguments)
        except ValidationError:
            return stop("invalid_arguments")
        calls.append(call.model_dump())
    if {c["name"] for c in calls} != set(SCHEMAS):
        return stop("incomplete_plan")
    results = dispatch(db, user, intent, calls, event_year=season)
    if not results:
        return stop("unverified_scope")
    by_name = {r["name"]: r for r in results}
    preview = by_name["preview_outreach"]
    history = by_name["check_invite_history"]
    if (preview.get("timing") or {}).get("status") == "late":
        view = "confirm_morning"
    elif preview["needs_audience"]:
        view = "ask_audience"
    elif history["contacted_recipients"]:
        view = "review_prior_invite"
    elif preview["unresolved_count"]:
        view = "clarify_recipient"
    elif preview["matched_count"] > preview["available_slots"] or not preview["available_slots"]:
        view = "review_capacity"
    elif (preview.get("timing") or {}).get("status") in ("ambiguous", "unclear"):
        view = "ask_time"
    elif preview["excluded_count"] or not preview["matched_count"]:
        view = "review_eligibility"
    elif history["outstanding_invitations"] and preview["available_slots"] == 1:
        view = "review_outstanding"
    else:
        view = "preview"
    return intent, view, results


def clarification(reason):
    """Safe fallback copy. Clients may keep the previous preview, never advance it."""
    return {
        "bad_tool_json": "I couldn't read that change. Which competition and recipients should I use?",
        "invalid_arguments": "I couldn't verify those details. Which competition and recipients did you mean?",
        "incomplete_plan": "I couldn't check both availability and invitation history. Which competition should I review?",
        "clarify_request": "Which competition and recipients should I prepare a first wave for?",
        "unverified_scope": "I couldn't verify this request in your current workspace. Can you check it in Recruitment?",
        "source_unavailable": "The outreach check is unavailable. Your previous preview hasn't changed.",
        "ask_audience": "Who do you want to send it to?",
        "clarify_recipient": "Which judge did you mean? Choose a specific candidate in Recruitment.",
    }.get(reason)
