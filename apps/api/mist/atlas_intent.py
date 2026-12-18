"""Read-only recruitment intent. Only fixed English phrases and markers can reach the SDK."""

import asyncio
import os
import re
from dataclasses import dataclass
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
    r"(?:all )?(?:(?:eligible|uncontacted|not[- ]yet[- ]contacted) (?:judges|nominees|candidates)"
    r"|(?:eligible )?(?:judges|nominees|candidates) (?:who |we )?(?:haven['’]t been|haven['’]t|have not been|not yet) contacted"
    r"|everyone eligible)", re.I)
DAY = r"(?:today|tomorrow|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
CLOCK = r"(?:(?:0?[1-9]|1[0-2])(?::[0-5]\d)? ?[ap]m|(?:[01]?\d|2[0-3])(?::[0-5]\d)?)"
TIME = re.compile(rf" (?:{DAY}(?: at {CLOCK})?|at {CLOCK}(?: {DAY})?)$", re.I)


def parse_request(question: str) -> Invitation | None:
    text = " ".join(question.split()).rstrip("?.!")
    text = re.sub(r",? can you bring up the template$", "", text, flags=re.I)
    timing = TIME.search(text)
    when = timing.group().strip() if timing else None
    if timing:
        text = text[:timing.start()].rstrip(",")
    text = re.sub(r"^(?:please |can you |could you |could we |i['’]m looking to )", "", text, flags=re.I)
    text = re.sub(r"^(?:send |prepare |draft )?first[ -]wave ", "first-wave ", text, flags=re.I)
    action = next((phrase for phrase in DIRECT + PARAPHRASES if text.lower().startswith(phrase + " ")), None)
    if not action:
        return None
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
    if not audience or re.search(r"\b(?:for|except|excluding|instead|but|20\d\d)\b", audience, re.I):
        return None
    if GROUP.fullmatch(audience):
        return Invitation(competition, None, when, action)
    names = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s*&\s*", audience, flags=re.I)
    if any(not re.fullmatch(r"[\w .’'-]+", name) for name in names):
        return None
    try:
        named = FirstWaveIn(competition=competition, names=names)
    except ValidationError:
        return None
    return Invitation(competition, named.names, when, action)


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
