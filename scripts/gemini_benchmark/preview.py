"""Local policy for a small fictional catalog. No roster, message copy or delivery actions."""

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
REFERENCE_DAY = date(2027, 3, 13)
CUTOFF = time(17)
# Fictional approvals for this experiment only.
CATALOG = {
    "Short Film": {"first wave", "follow-up", "reminder"},
    "Business Venture": {"first wave", "reminder"},
    "Culinary Arts": {"first wave", "reminder"},
}
TYPES = {"first wave": "first wave", "first waves": "first wave", "first-wave": "first wave",
         "follow-up": "follow-up", "follow up": "follow-up", "reminder": "reminder"}
AUDIENCES = ("current", "uncontacted", "eligible", "who haven't replied", "no-reply")
TIME = re.compile(r"(?<![\w:])(\d{1,2})(?::(\d{2}))?(?: *(a\.?m\.?|p\.?m\.?))?"
                  r"(?: +(tmrw|tomorrow|today))?(?![\w:])", re.I)


def resolve_time(span, day=REFERENCE_DAY):
    """Keep time-only requests undated. Never roll forward to find a valid delivery."""
    if span is None:
        return "preview", None
    match = TIME.fullmatch(span)
    if not match:
        return "ask_time", None
    hour, minute, meridiem, when = match.groups()
    hour, minute = int(hour), int(minute or 0)
    if minute > 59 or hour > 23 or (meridiem and not 1 <= hour <= 12):
        return "ask_time", None
    if meridiem:
        hours = [hour % 12 + (12 if meridiem.lower().startswith("p") else 0)]
    elif 1 <= hour <= 12:
        hours = [hour % 12, hour % 12 + 12]
    else:
        hours = [hour]
    choices = [time(h, minute) for h in hours if time(h, minute) <= CUTOFF]
    if not choices:
        return "after_cutoff", None
    if len(choices) > 1:
        return "ask_am_pm", None
    clock = choices[0]
    if not when:
        return "preview", clock.strftime("%H:%M") + " America/New_York"
    target = day + timedelta(days=int(when.lower() != "today"))
    local = datetime.combine(target, clock, tzinfo=EASTERN)
    # Different fold offsets indicate a skipped or repeated local time.
    if local.utcoffset() != local.replace(fold=1).utcoffset():
        return "ask_time", None
    return "preview", local.isoformat(timespec="minutes")


def mentions(text, options):
    return re.findall(r"\b(?:" + "|".join(map(re.escape, options)) + r")\b", text, re.I)


def preview(text, fields):
    if fields["intent"] != "preview" or re.search(
        r"\b(?:don['’]t|do not|never|cancel|stop|not)\b", text, re.I
    ) or not re.search(r"\b(?:send|load|prepare|draft)\b", text, re.I):
        return "unsupported", None
    # An omitted qualifier must not turn a scoped request into a broader suggestion.
    if re.search(r"\b(?:or|except|unless|excluding)\b", text, re.I):
        return "ambiguous", None
    if fields["category"] or mentions(text, ["Group Projects"]):
        return "ask_competition", None
    competitions = mentions(text, CATALOG)
    if len(competitions) != 1 or fields["competition"] != competitions[0]:
        return "ask_competition", None
    kinds = mentions(text, TYPES)
    if len(kinds) != 1 or fields["email_type"] != kinds[0]:
        return "ask_type", None
    if TYPES[kinds[0].lower()] not in CATALOG[competitions[0].title()]:
        return "template_unavailable", None
    audiences = mentions(text, AUDIENCES)
    names = re.findall(r"\bCandidate [A-Z]\b", text)
    if (audiences != ([fields["audience"]] if fields["audience"] else [])
            or (" and ".join(names) or None) != fields["names"] or (names and audiences)):
        return "ask_audience", None
    times = [m.group() for m in TIME.finditer(text)]
    if (times != ([fields["timing"]] if fields["timing"] else [])
            or re.search(r"\b(?:[A-Z]{2,3}[ST]|UTC|GMT)\b", text)
            or (not times and re.search(r"\b(?:tmrw|tomorrow|today)\b", text, re.I))):
        return "ask_time", None
    return resolve_time(fields["timing"])
