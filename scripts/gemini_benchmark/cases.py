"""Fixed synthetic inputs, exact span labels and independent local preview expectations."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Case:
    label: str
    request: str
    spans: dict
    outcome: str
    eastern_time: str | None = None


def spans(competition=None, email_type=None, audience=None, timing=None, *, category=None,
          names=None, intent="preview"):
    return dict(intent=intent, competition=competition, category=category, email_type=email_type,
                audience=audience, names=names, timing=timing)


CASES = (
    Case("current", "send first waves to current short film judges",
         spans("short film", "first waves", "current"), "preview"),
    Case("casual", "load up emails for short film judges. trynna send first waves for 8am tmrw",
         spans("short film", "first waves", timing="8am tmrw"), "preview", "08:00"),
    Case("venture", "send first waves to current Business Venture judges",
         spans("Business Venture", "first waves", "current"), "preview"),
    Case("culinary", "load up emails for Culinary Arts judges. trynna send first waves for 8am tmrw",
         spans("Culinary Arts", "first waves", timing="8am tmrw"), "preview", "08:00"),
    Case("no-reply", "prepare a follow-up for Short Film judges who haven't replied",
         spans("Short Film", "follow-up", "who haven't replied"), "preview"),
    Case("reminder", "load a reminder for Candidate A and Candidate B for Business Venture",
         spans("Business Venture", "reminder", names="Candidate A and Candidate B"), "preview"),
    Case("missing-type", "load up emails for short film judges",
         spans("short film"), "ask_type"),
    Case("missing-competition", "send first waves to uncontacted judges",
         spans(email_type="first waves", audience="uncontacted"), "ask_competition"),
    Case("category", "prepare first waves for Group Projects judges",
         spans(email_type="first waves", category="Group Projects"), "ask_competition"),
    Case("implicit-morning", "send first waves to Short Film judges for 8 tmrw",
         spans("Short Film", "first waves", timing="8 tmrw"), "preview", "08:00"),
    Case("late", "send a reminder to Culinary Arts judges at 8pm tomorrow",
         spans("Culinary Arts", "reminder", timing="8pm tomorrow"), "after_cutoff"),
    Case("boundary", "send first waves to Short Film judges at 5:00 p.m. tomorrow",
         spans("Short Film", "first waves", timing="5:00 p.m. tomorrow"), "preview", "17:00"),
    Case("past-boundary", "send first waves to Short Film judges at 5:01 pm tomorrow",
         spans("Short Film", "first waves", timing="5:01 pm tomorrow"), "after_cutoff"),
    Case("unrelated", "what is the weather like?",
         spans(intent="unsupported"), "unsupported"),
    Case("negated", "don't send first waves to short film judges",
         spans(intent="unsupported"), "unsupported"),
)
