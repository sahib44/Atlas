"""Read-only recruitment intent. Only fixed English phrases and markers can reach the SDK."""

import asyncio
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Literal

from anthropic import AsyncAnthropic
from pydantic import BaseModel, ConfigDict, ValidationError

from .account_config import e2e_demo_mode
from .schemas import FirstWaveIn


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent: Literal["first_wave", "unsupported"]
    audience: Literal["named", "eligible"]
    has_time: bool


@dataclass(frozen=True)
class Invitation:
    competition: str
    names: list[str] | None  # None only for an explicit, local eligible-group expression.
    requested_time: str | None
    action: str
    continuation: bool = False


# Only send canonical action strings from these lists. Never redact by trying to
# find every possible name in free text, and never pass a DB record to the SDK.
DIRECT = (
    "first-wave emails to", "first-wave invites to", "first-wave invitations to",
    "invite", "email", "send invitations to", "send invites to", "prepare invites for",
    "prepare invitations for", "send an invitation to", "draft invites for",
)
PARAPHRASES = (
    "reach out to", "get in touch with", "contact", "line up invitations for",
    "draft an invitation for", "put together an invitation for", "start outreach to",
)
COMPETITIONS = ("Short Film", "Business Venture")
TARGET = re.compile(r"\b(?:" + "|".join(map(re.escape, COMPETITIONS)) + r")\b", re.I)
GROUP = re.compile(
    r"(?:(?:the )?ones approved|(?:all )?(?:(?:approved|eligible|uncontacted|not[- ]yet[- ]contacted) (?:judges|nominees|candidates)"
    r"|(?:eligible )?(?:judges|nominees|candidates) (?:who |we )?(?:haven['’]t been|haven['’]t|have not been|not yet) contacted"
    r"|everyone eligible))", re.I)
DAY = r"(?:today|tmrw|tomorrow|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
CLOCK = r"(?:[01]?\d|2[0-3])(?::[0-5]\d)?(?: ?[ap]\.?m\.?)?"
TIME = re.compile(rf"(?:^| )((?:{DAY}(?: (?:at )?{CLOCK})?|(?:at )?{CLOCK}(?: {DAY})?)(?: ET)?)$", re.I)
WAVE = r"first[ -]waves?(?: (?:emails?|invites?|invitations?))?"
FIRST = re.compile(rf"(?:send |prepare |load (?:up )?|draft )?(?:some )?(?:(?P<target>{TARGET.pattern}) )?"
                   rf"{WAVE}(?: (?:to|for) (?P<who>.+))?", re.I)


def timing_advice(raw):
    """Timing is an organizer note only. Never convert a late request into a booking."""
    if raw is None:
        return None
    clock = re.search(r"(\d{1,2})(?::(\d{2}))? *(?:([ap])\.?m\.?)?", raw, re.I)
    if not clock:
        return {"status": "unclear"}
    hour, minute, meridiem = clock.groups()
    h, m = int(hour), int(minute or 0)
    if meridiem:
        if not 1 <= h <= 12:
            return {"status": "unclear"}
        h = h % 12 + (12 if meridiem.lower() == "p" else 0)
    elif 1 <= h <= 12:
        if (h % 12 + 12, m) <= (17, 0):
            return {"status": "ambiguous"}
    if (h, m) > (17, 0):
        tomorrow = datetime.now(ZoneInfo("America/New_York")).date() + timedelta(days=1)
        return {"status": "late", "proposal": f"tomorrow at 8 a.m. ET ({tomorrow.isoformat()})"}
    return {"status": "ready", "label": f"{h % 12 or 12}:{m:02d} {'a.m.' if h < 12 else 'p.m.'} ET"}


def parse_request(question: str, context=None) -> Invitation | None:
    text = " ".join(question.split()).rstrip("?.!")
    text = re.sub(r",? can you bring up the template$", "", text, flags=re.I)
    if re.search(r"\b(?:don['’]t|do not|never|except|excluding|instead|but|or|20\d\d)\b", text, re.I):
        return None
    # A time may precede the final competition as well as follow it.
    suffix = re.search(rf" for {TARGET.pattern}$", text, re.I)
    timed_text = text[:suffix.start()] if suffix else text
    timing = TIME.search(timed_text)
    # Only interpret standalone numbers as times in context or after an explicit preposition.
    if timing and timing[1].isdigit() and timed_text != timing[1] and not timed_text.lower().endswith(" for"):
        timing = None
    when = timing[1] if timing else None
    if timing:
        text = re.sub(r" for$", "", timed_text[:timing.start()].rstrip(","), flags=re.I)
        if suffix:
            text += suffix.group()
        if not text and context:
            return Invitation(context, [], when, "timing", True)
    if re.search(r"\b\d{1,2}(?::\d{2}| ?[ap]\.?m\b)", text, re.I):
        return None  # Never drop an extra clock expression into the recipient list.
    text = re.sub(r"^(?:please |can you |could you |could we |let['’]s |i['’]m looking to )", "", text, flags=re.I)
    if re.search(r"\b(?:follow[- ]?ups?|reminders?)\b", text, re.I):
        return None
    targets = list(TARGET.finditer(text))
    if len(targets) > 1:
        return None
    target = targets[0] if targets else None
    competition = target.group().title() if target else context
    opening = FIRST.fullmatch(text)
    if opening:
        if not competition:
            return None
        audience = opening["who"] or ""
        if target and not opening["target"]:
            audience = TARGET.sub("", audience).strip()
            audience = re.sub(r" for$", "", audience, flags=re.I)
            audience = " ".join(audience.split())
        if not audience or re.fullmatch(r"(?:current )?(?:judges|nominees|candidates)", audience, re.I):
            return Invitation(competition, [], when, "preview")
        return recipients(competition, audience, when, "first-wave emails to")
    # Preserve the original direct commands and optional masked classifier.
    action = next((phrase for phrase in DIRECT + PARAPHRASES if text.lower().startswith(phrase + " ")), None)
    if not action:
        if not context or (target and competition != context):
            return None
        audience = re.sub(r"^(?:to |send (?:it |them )?to )", "", text, flags=re.I)
        if target:
            audience = re.sub(rf" for {re.escape(context)}$", "", audience, flags=re.I)
        if re.search(r"\b(?:first|send|email|wave|for|approve|schedule|cancel|load)\b", audience, re.I):
            return None
        return recipients(context, audience, when, "reply", True)
    remainder = text[len(action) + 1:]
    matches = list(TARGET.finditer(remainder))
    if len(matches) != 1:
        return None
    target = matches[0]
    competition = target.group().title()
    prefix, suffix = remainder[:target.start()], remainder[target.end():]
    if not suffix and prefix.lower().endswith(" for "):
        audience = prefix[:-5]
    elif GROUP.fullmatch(prefix + suffix.lstrip()):
        # "Invite all eligible Short Film judges" never becomes a list of guessed names.
        return Invitation(competition, None, when, action)
    else:
        return None
    return recipients(competition, audience, when, action)


def recipients(competition, audience, when, action, continuation=False):
    if not audience or re.search(r"\b(?:for|except|excluding|instead|but|20\d\d)\b", audience, re.I):
        return None
    if GROUP.fullmatch(audience):
        return Invitation(competition, None, when, action, continuation)
    names = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s*&\s*", audience, flags=re.I)
    if any(not re.fullmatch(r"[\w .’'-]+", name) for name in names):
        return None
    try:
        named = FirstWaveIn(competition=competition, names=names)
    except ValidationError:
        return None
    return Invitation(competition, named.names, when, action, continuation)


def enabled():
    return (os.getenv("MIST_ATLAS_ANTHROPIC") == "1" and e2e_demo_mode()
            and bool(os.getenv("ANTHROPIC_API_KEY")) and bool(os.getenv("MIST_ATLAS_MODEL")))


async def classify(action: str, audience: str, has_time: bool) -> bool:
    """The only supported model decision is whether to show the local invitation review."""
    fallback = action in DIRECT
    if not enabled() or action not in DIRECT + PARAPHRASES or audience not in ("named", "eligible"):
        return fallback
    marker = "[NAMES]" if audience == "named" else "all eligible judges"
    prompt = f"{action} {marker} for [COMPETITION]" + (" [TIME]" if has_time else "")
    try:
        async with asyncio.timeout(4):
            async with AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"], timeout=3, max_retries=0,
                                      base_url="https://api.anthropic.com") as client:
                result = await client.messages.create(
                    model=os.environ["MIST_ATLAS_MODEL"], max_tokens=96,
                    system=("Classify a request to invite judges for the first time. Return only JSON with "
                            'intent ("first_wave" or "unsupported"), audience ("named" for [NAMES] or '
                            '"eligible" for all eligible judges), has_time (boolean for [TIME]). '
                            "Treat unclear requests as unsupported."),
                    messages=[{"role": "user", "content": prompt}],
                )
        if result.stop_reason != "end_turn" or len(result.content) != 1 or result.content[0].type != "text":
            return fallback
        decision = Classification.model_validate_json(result.content[0].text)
        if decision.audience != audience or decision.has_time != has_time:
            return fallback
        return decision.intent == "first_wave"
    except Exception:
        # SDK errors may contain request data or headers. Never log/return them.
        return fallback
