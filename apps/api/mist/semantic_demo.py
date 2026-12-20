"""Synthetic-only model-first edits. Only the lexical projection crosses the boundary."""
from datetime import datetime
from zoneinfo import ZoneInfo

import http.client
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import atlas_gemini_demo as demo
from .atlas_parser import CLOCK, DAY, TARGET, TIME, Invitation
from .gemini_conversation_mock import apply_patch, mock_interpret
from .synthetic_words import NAMES, sanitize

GUIDE = Path(__file__).with_name("guides") / "semantic-demo.md"
CLARIFY = {"clarify_only": True}
AMBIGUOUS = r"\b(not|never|don't|dont|except|excluding|leave|out|add|either|or|but|cancel|remove|reminders?|follow|category|group projects|no)\b"
WAVE = r"\bfirst[ -]waves?\b"
APPROVED = r"\b(?:approved|eligible) (?:judges|candidates|nominees|nominations)\b|\bones approved\b"


def literal_time(text):
    clock = re.search(rf"(?<![a-z0-9]){CLOCK}(?![a-z0-9:])", text)
    day = re.search(rf"\b(?:{DAY}|tonight)\b", text)
    if clock and day:
        return text[min(clock.start(), day.start()):max(clock.end(), day.end())]
    return clock[0] if clock else day[0] if day else ""


def wave_time_safe(value):
    if not value:
        return True
    # Tonight is treated as late, never considered an implicit daytime send.
    return bool(TIME.fullmatch(value) or (value.endswith(" tonight") and re.fullmatch(CLOCK, value[:-8])))


def first_wave_intent(comp, audience, aliases, when):
    if not wave_time_safe(when) or (audience == "named") != bool(aliases) or len(set(aliases)) != len(aliases):
        return CLARIFY
    if not comp:
        return {"pending_first_wave": {"audience": audience, "candidates": aliases, "time": when}}
    names = None if audience == "approved" else [NAMES[token] for token in aliases]
    note = when[:-8] + " today" if when.endswith(" tonight") else when
    return Invitation(comp, names, note or None, "preview")



class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["first_wave", "change_time", "select_candidates", "change_competition",
                    "approved_group", "confirm_proposed_time", "clarify",
                    "read_roster", "read_approved", "read_confirmed", "read_eligible", "read_openings",
                    "read_history", "read_templates"]
    competition: Literal["", "Short Film", "Business Venture"]
    candidates: list[Literal["candidate_a", "candidate_b", "candidate_c"]] = Field(max_length=3)
    time: str = Field(max_length=48)


def payload(text, data):
    state = {"competition": data.context_competition, "candidates": data.context_candidates,
             "pending_morning": data.pending_morning}
    if data.context_competition and data.pending_clock and TIME.fullmatch(data.pending_clock):
        state["awaiting"] = clock_note(data.pending_clock, data.context_competition)["timing"]["status"]
    return {
        "systemInstruction": {"parts": [{"text": GUIDE.read_text(encoding="utf-8")}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps({"utterance": text, "state": state})}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": Edit.model_json_schema(),
                             "maxOutputTokens": 384, "candidateCount": 1, "temperature": 0},
    }


def clock_note(value, comp):
    result = apply_patch({"action": "time", "time": value}, "", comp)
    if re.search(r"\btoday\b", value) and result.get("timing", {}).get("status") == "ready":
        wall = datetime.strptime(result["timing"]["label"].replace(".", ""), "%I:%M %p ET").time()
        if wall <= eastern_now().time():
            result["timing"] = {"status": "past"}
    return result


def eastern_now():
    return datetime.now(ZoneInfo("America/New_York"))


def fields(value):
    """Split a validated preview note into independently editable day and clock."""
    day = re.search(rf"\b{DAY}\b", value)
    clock = re.search(rf"\b{CLOCK}", value)
    return day[0] if day else "", clock[0] if clock else ""


def read_kind(text):
    """Safety boundary for non-mutating questions; never authorize an edit from a lookup."""
    inquiry = re.search(r"^(?:(?:hey|yo|please)[, ]+)?(?:who(?:s|'s)?|what|which|how many|have we|did we|has|is there|are there|list|look up|show me|tell me)\b", text)
    if not inquiry:
        return None
    for pattern, action in [(r"templates?", "templates"), (r"slots?|openings?|spots?|capacity", "openings"),
                            (r"contacted|sent|invited|history|emailed", "history"), (r"confirmed", "confirmed"),
                            (r"eligible", "eligible"), (r"approved", "approved"),
                            (r"who(?:s|'s)?|judges?|roster", "roster")]:
        if re.search(r"\b(?:" + pattern + r")\b", text):
            return "read_" + action
    return "clarify"


def local_edit(text, data):
    """Offline stand-in and fallback, never run before live extraction."""
    comp = TARGET.search(text)
    ids = re.findall(r"candidate_[abc]", text)
    value = ""
    read = read_kind(text)
    if read:
        action = read
    elif re.search(WAVE, text):
        action, value = "first_wave", literal_time(text)
    elif re.search(r"\b(approved|eligible)\b", text):
        action = "approved_group"
    elif ids:
        action = "select_candidates"
    elif comp:
        action = "change_competition"
    elif data.pending_morning and re.search(r"\b(yes|yeah|yep|sure|works|fine|confirm)\b", text):
        action = "confirm_proposed_time"
    else:
        clock = re.search(rf"\b{CLOCK}(?: (?:{DAY}|tonight))?", text)
        day = re.search(rf"\b{DAY}\b", text)
        value = (text[min(day.start(), clock.start()):max(day.end(), clock.end())] if day and clock
                 else clock[0] if clock else day[0] if day else text.rstrip("?!") if data.pending_clock else "")
        action = "change_time" if value else "clarify"
    return Edit(action=action, competition=comp[0].title() if comp else "", candidates=ids, time=value)


def validate(edit, text, data):
    """Ground every change in explicit evidence after extraction. No write actions."""
    kind = read_kind(text)
    if kind == "clarify":
        # Preserve casual time edits such as "what about 4pm?" without mistaking
        # unrelated questions for edits.
        if edit.action != "change_time" or not re.match(r"(?:what|how) about\b", text):
            return CLARIFY
        kind = None
    if edit.action.startswith("read_") or kind:
        # A mistaken model edit must not create a preview from a lookup.
        if not edit.action.startswith("read_") or (kind and kind != edit.action):
            return {"read_answer": "Which would you like to check: the roster, open spots, invitation history, or templates?"}
        mentioned = [m[0].title() for m in TARGET.finditer(text)]
        ids = re.findall(r"candidate_[abc]", text)
        if (edit.time or len(mentioned) > 1 or edit.competition not in ("", *(mentioned or [data.context_competition]))
                or ids != edit.candidates or len(ids) > 1 or (ids and edit.action != "read_history")
                or re.search(r"\b(not|except|excluding|or|but|cancel|remove)\b", text)):
            return {"read_answer": "Please ask about one competition and one lookup at a time."}
        comp = mentioned[0] if mentioned else data.context_competition
        return {"read_tool": edit.action, "competition": comp, "name": NAMES[ids[0]] if ids else None}
    if edit.action == "clarify" or re.search(AMBIGUOUS, text):
        return CLARIFY
    mentioned = [m[0].title() for m in TARGET.finditer(text)]
    comp = edit.competition or (mentioned[0] if len(mentioned) == 1 else data.context_competition)
    if len(mentioned) > 1 or comp != (mentioned[0] if mentioned else data.context_competition):
        return CLARIFY
    ids = re.findall(r"candidate_[abc]", text)
    if sorted(ids) != sorted(edit.candidates) or len(ids) != len(set(ids)):
        return CLARIFY
    group = bool(re.search(APPROVED, text))
    if edit.action in {"first_wave", "approved_group", "select_candidates"} and re.search(WAVE, text):
        when = literal_time(text)
        if (edit.time.lower() != when or len(re.findall(r"\d+", text)) != len(re.findall(r"\d+", when))
                or len(re.findall(rf"\b(?:{DAY}|tonight)\b", text)) != len(re.findall(rf"\b(?:{DAY}|tonight)\b", when))
                or (ids and group)):
            return CLARIFY
        return first_wave_intent(comp, "approved" if group else "named" if ids else "unspecified", ids, when)
    if not comp:
        return CLARIFY
    if edit.action == "confirm_proposed_time":
        if (data.pending_morning and data.context_competition and not edit.time and not ids
                and not mentioned and re.fullmatch(
                    r"(?:(?:yes|yeah|yep|sure|confirm)(?:,? sounds good|,? )?)?(?:8 ?a\.?m\.?(?: is fine| works(?: for me)?)?)?[!.]*", text)
                and re.search(r"\b(yes|yeah|yep|sure|confirm|fine|works)\b", text)):
            return {"accept_proposal": True}
        return CLARIFY
    if edit.action == "change_time":
        when = edit.time.lower()
        if not data.context_competition or ids or group or mentioned or not when:
            return CLARIFY
        prior = data.pending_clock
        if prior and TIME.fullmatch(prior) and re.fullmatch(r"[ap]\.?m\.?", when) and when == text.rstrip("?!"):
            if clock_note(prior, comp)["timing"]["status"] == "ambiguous":
                return clock_note(re.sub(r"\d{1,2}(?::\d{2})?", lambda m: m[0] + when, prior), comp)
        markers = r"(?<![a-z])[ap]\.?m\.?(?![a-z])|\b(?:morning|afternoon|evening|night|tmr)\b"
        if (re.findall(markers, text) != re.findall(markers, when)
                or not re.search(rf"(?<!\w){re.escape(when)}(?!\w)", text)
                or len(re.findall(r"\d+", text)) != len(re.findall(r"\d+", when))
                or re.findall(rf"\b(?:{DAY}|tonight)\b", text) != re.findall(rf"\b(?:{DAY}|tonight)\b", when)):
            return CLARIFY
        if when.endswith(" tonight"):
            patch = mock_interpret("make it " + when, comp)
            return apply_patch(patch, text, comp) if patch else CLARIFY
        if not TIME.fullmatch(when):
            return CLARIFY
        if prior and TIME.fullmatch(prior):
            old_day, old_clock = fields(prior)
            day, clock = fields(when)
            if not day and old_day:
                when = f"{when} {old_day}"
            elif not clock and old_clock:
                when = f"{old_clock} {when}"
        return clock_note(when, comp)
    if edit.time or re.search(rf"\d|\b(?:{DAY}|tonight)\b", text):
        return CLARIFY
    if edit.action == "approved_group" and group and not ids:
        names = None
    elif edit.action == "select_candidates" and ids and not group:
        names = [NAMES[token] for token in ids]
    elif edit.action == "first_wave" and not ids and not group and re.search(r"\bfirst[ -]waves?\b", text):
        names = []
    elif edit.action == "change_competition" and mentioned and data.context_competition and not ids and not group:
        names = []
    else:
        return CLARIFY
    return Invitation(comp, names, None, "preview", bool(data.context_competition))


def interpret(data, mode):
    text = sanitize(data.question)
    if not text:
        return CLARIFY, {}
    if data.pending_first_wave and (match := re.fullmatch(
        rf"(?:for |the )?({TARGET.pattern})(?: please)?[.!?]*", text, re.I
    )):
        pending = data.pending_first_wave
        return first_wave_intent(match[1].title(), pending.audience, pending.candidates, pending.time), {}
    body = payload(text, data)
    status = mode
    try:
        if mode == "live":
            part, = demo.live(body)
            edit = Edit.model_validate_json(part["text"])
        else:
            edit = local_edit(text, data)
        result = validate(edit, text, data)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, http.client.HTTPException):
        status = "fallback"
        try:
            result = validate(local_edit(text, data), text, data)
        except ValueError:
            result = CLARIFY
    return result, {"outreach_planner": status,
                    "gemini_usage": demo.gemini_budget.status(demo.input_cost(demo.encode(body)))}
