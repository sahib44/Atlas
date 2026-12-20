"""Literal first-wave grammar shared with the offline synthetic benchmark."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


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
    r"(?:current approved nominations|(?:the )?ones approved|(?:all )?(?:(?:approved|eligible|uncontacted|not[- ]yet[- ]contacted) (?:judges|nominees|candidates)"
    r"|(?:eligible )?(?:judges|nominees|candidates) (?:who |we )?(?:haven['’]t been|haven['’]t|have not been|not yet) contacted"
    r"|everyone eligible))", re.I)
DAY = r"(?:today|tmrw|tomorrow|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)"
CLOCK = r"(?:[01]?\d|2[0-3])(?::[0-5]\d)?(?: ?[ap]\.?m\.?)?"
TIME = re.compile(rf"(?:^| )((?:{DAY}(?: (?:at )?{CLOCK})?|(?:at )?{CLOCK}(?: {DAY})?)(?: ET)?)$", re.I)
WAVE = r"first[ -]waves?(?: (?:emails?|invites?|invitations?))?"
FIRST = re.compile(rf"(?:send |prep(?:are)? |load (?:up )?|draft )?(?:(?:some|a) )?(?:(?P<target>{TARGET.pattern}) )?"
                   rf"{WAVE}(?: (?:to|for) (?P<who>.+))?", re.I)


def timing_advice(raw):
    """Timing is an organizer note only. Never convert a late request into a booking."""
    if raw is None:
        return None
    if not TIME.fullmatch(raw):
        return {"status": "unclear"}
    clock = re.search(r"(\d{1,2})(?::(\d{2}))? *(?:([ap])\.?m\.?)?", raw, re.I)
    if not clock:
        return {"status": "unclear"}
    hour, minute, meridiem = clock.groups()
    h, m = int(hour), int(minute or 0)
    if meridiem:
        if not 1 <= h <= 12:
            return {"status": "unclear"}
        h = h % 12 + (12 if meridiem.lower() == "p" else 0)
    elif 1 <= h <= 7 or h == 12:
        return {"status": "ambiguous"}
    if h < 8:
        return {"status": "unclear"}
    if (h, m) > (17, 0):
        tomorrow = datetime.now(ZoneInfo("America/New_York")).date() + timedelta(days=1)
        return {"status": "late", "proposal": f"tomorrow at 8 a.m. ET ({tomorrow.isoformat()})"}
    return {"status": "ready", "label": f"{h % 12 or 12}:{m:02d} {'a.m.' if h < 12 else 'p.m.'} ET"}


def parse_request(question: str, context=None) -> Invitation | None:
    text = " ".join(question.split()).rstrip("?.!")
    text = re.sub(r",? can you bring up the template$", "", text, flags=re.I)
    if context:
        # Only a complete replacement is safe. Never infer set subtraction from names.
        text = re.sub(r"^(?:actually,? |no, )(?:just |only )?", "", text, flags=re.I)
        text = re.sub(r" instead$", "", text, flags=re.I)
    if re.search(r"\b(?:don['’]t|do not|never|except|excluding|instead|but|or|20\d\d)\b", text, re.I):
        return None
    if context and text.lower().startswith("make it "):
        edit = TIME.fullmatch(text[8:])
        if edit:
            return Invitation(context, [], edit[1], "timing", True)
    # A scheduling question can only revise the timing note on an existing preview.
    # Match the entire request so recipients and additional actions cannot be dropped.
    if re.search(r"\bschedule\b", text, re.I):
        followup = re.fullmatch(
            r"(?:(?:can|could) (?:we|you) |please |let['’]s )?schedule (?:it|that|this) (?:for )?(.+)",
            text, re.I,
        )
        timing = TIME.fullmatch(followup[1]) if context and followup else None
        return Invitation(context, [], timing[1], "timing", True) if timing else None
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
    # A category cannot inherit the last competition or name a recipient.
    if re.search(r"\b(?:group projects|category)\b", text, re.I):
        return None
    casual = re.fullmatch(
        rf"load (?:up )?emails? for ({TARGET.pattern}) judges[.,]? (?:trynna |trying to |wanna )?send (?:some )?{WAVE}",
        text, re.I,
    )
    if casual:
        return Invitation(casual[1].title(), [], when, "preview")
    targets = list(TARGET.finditer(text))
    if len(targets) > 1:
        return None
    target = targets[0] if targets else None
    competition = target.group().title() if target else context
    if context and target and re.fullmatch(
        rf"(?:(?:switch|change)(?: (?:the )?competition)? to |make it |for )?{TARGET.pattern}", text, re.I
    ):
        return Invitation(competition, [], when, "preview", True)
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
        if not context:
            return None
        audience = re.sub(r"^(?:to |send (?:it |them )?to |change (?:the )?recipients to )", "", text, flags=re.I)
        if target:
            if not text.lower().endswith(" for " + competition.lower()):
                return None
            audience = audience[:-(len(competition) + 5)]
        if re.search(r"\b(?:first|send|email|wave|for|approve|cancel|load|category|replace|remove|add|not|swap)\b", audience, re.I):
            return None
        return recipients(competition, audience, when, "reply", True)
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
    names = [name.strip() for name in names]
    if len(names) > 50 or any(not name or len(name) > 400 for name in names):
        return None
    return Invitation(competition, names, when, action, continuation)
