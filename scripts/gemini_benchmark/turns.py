"""Synthetic dialogue fixtures. No application data, SDK or network imports."""
from dataclasses import dataclass
from pathlib import Path
import re
import sys

from cases import spans
from preview import resolve_time, TIME

# Import only the dependency-free production grammar.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "apps/api/mist"))
try:
    from atlas_parser import parse_request
finally:
    sys.path.pop(0)

FILM = "Short Film"
VENTURE = "Business Venture"
ROSTER = ("Mina Ali", "Rae Noor", "Tess Day")
# Duplicate display names are excluded from the uniquely eligible group.
DIRECTORY = (*ROSTER, "Sam Lee", "Sam Lee")
MORNING = "2027-03-14T08:00-04:00"


@dataclass(frozen=True)
class View:
    competition: str | None
    prompt: str = "review"
    choices: tuple = ()
    selected: tuple = ()
    timing: str | None = None
    proposal: str | None = None


@dataclass(frozen=True)
class Turn:
    request: str
    spans: dict
    expected: View


OPEN = Turn("let's send some Short Film first waves", spans(FILM, "first waves"),
            View(FILM, "recipients"))
GROUP = "the ones approved for Short Film"
APPROVED = Turn(GROUP, spans(FILM, audience="approved"), View(FILM, "review", ROSTER, ROSTER))
ONE = Turn("Actually, just Mina Ali", spans(names="Mina Ali"),
           View(FILM, "review", ROSTER[:1], ROSTER[:1]))

# label, confirmed seats, ordered turns
DIALOGUES = (
    ("casual", 0, (
        Turn("load up emails for short film judges. trynna send first waves for 8am tmrw",
             spans("short film", "first waves", timing="8am tmrw"),
             View(FILM, "recipients", timing=MORNING)),
        Turn("Rae Noor", spans(names="Rae Noor"), View(FILM, "review", ("Rae Noor",), ("Rae Noor",), MORNING)),
    )),
    ("approved", 0, (OPEN, APPROVED)),
    ("correction", 0, (OPEN, APPROVED, ONE)),
    ("switch_competition", 0, (
        Turn("prepare Short Film first waves for Mina Ali at 8am tmrw",
             spans(FILM, "first waves", names="Mina Ali", timing="8am tmrw"),
             View(FILM, "review", ROSTER[:1], ROSTER[:1], MORNING)),
        Turn("Switch to Business Venture", spans(VENTURE),
             View(VENTURE, "recipients", timing=MORNING)),
    )),
    ("switch_audience", 0, (
        Turn("send Short Film first waves to Rae Noor for 8am tmrw",
             spans(FILM, "first waves", names="Rae Noor", timing="8am tmrw"),
             View(FILM, "review", ("Rae Noor",), ("Rae Noor",), MORNING)),
        Turn("Actually, the ones approved for Short Film", spans(FILM, audience="approved"),
             View(FILM, "review", ROSTER, ROSTER, MORNING)),
    )),
    ("category", 0, (
        Turn("prepare Group Projects first waves", spans(email_type="first waves", category="Group Projects"),
             View(None, "competition")),
        Turn("prepare Business Venture first waves for Mina Ali", spans(VENTURE, "first waves", names="Mina Ali"),
             View(VENTURE, "review", ROSTER[:1], ROSTER[:1])),
    )),
    ("ambiguous", 0, (OPEN, Turn("Sam Lee", spans(names="Sam Lee"), View(FILM, "ambiguous")))),
    ("capacity", 2, (OPEN, Turn(GROUP, APPROVED.spans, View(FILM, "choose_one", ROSTER)))),
    ("late", 0, (
        Turn("send Short Film first waves to Mina Ali at 9 p.m.",
             spans(FILM, "first waves", names="Mina Ali", timing="9 p.m."),
             View(FILM, "confirm_time", ROSTER[:1], ROSTER[:1], proposal=MORNING)),
        Turn("Actually, just Rae Noor", spans(names="Rae Noor"),
             View(FILM, "confirm_time", ("Rae Noor",), ("Rae Noor",), proposal=MORNING)),
    )),
)


def local_input(text, prior):
    parsed = parse_request(text, prior.competition)
    if not parsed:
        return (None, [], None) if "Group Projects" in text else None
    return parsed.competition, parsed.names, parsed.requested_time


def model_input(text, fields, prior):
    """Reject missing or partial literal scope, even if schema-valid."""
    if fields["intent"] != "preview":
        return None
    for field, pattern in (
        ("competition", "Short Film|Business Venture"), ("category", "Group Projects"),
        ("email_type", "first waves?"), ("audience", "approved"),
        ("names", "|".join((*ROSTER, "Sam Lee"))),
    ):
        matches = re.findall(pattern, text, re.I)
        if matches != ([fields[field]] if fields[field] else []):
            return None
    clocks = [m.group().rstrip(".") for m in TIME.finditer(text)]
    clock = fields["timing"]
    if clocks != ([clock.rstrip(".")] if clock else []):
        return None
    if fields["category"]:
        return None, [], None
    competition = fields["competition"] or prior.competition
    if not competition:
        return None
    names = None if fields["audience"] else [fields["names"]] if fields["names"] else []
    return competition.title(), names, clock


def advance(data, prior, confirmed):
    """Only this fictional policy resolves identities, available seats and Eastern time."""
    if data is None:
        return View(None, "invalid")
    competition, names, clock = data
    if not competition:
        return View(None, "competition")
    timing, proposal = prior.timing, prior.proposal
    if clock:
        status, timing = resolve_time(re.sub(r"^at ", "", clock, flags=re.I))
        proposal = resolve_time("8am tomorrow")[1] if status == "after_cutoff" else None
        if status not in ("preview", "after_cutoff"):
            return View(competition, "ask_time")
    choices = ROSTER if names is None else tuple(names)
    if not choices:
        return View(competition, "recipients", timing=timing, proposal=proposal)
    for name in choices:
        matches = DIRECTORY.count(name)
        if matches != 1:
            return View(competition, "ambiguous" if matches else "missing", timing=timing, proposal=proposal)
    if len(choices) > 3 - confirmed:
        return View(competition, "choose_one", choices, (), timing, proposal)
    return View(competition, "confirm_time" if proposal else "review", choices, choices, timing, proposal)
