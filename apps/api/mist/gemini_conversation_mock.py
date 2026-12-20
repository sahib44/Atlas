"""In-process stand-in for structured model output. No Gemini or network client."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

from . import timing_fixtures
from .atlas_parser import Invitation, CLOCK, DAY, TIME, TARGET, recipients, timing_advice

Competition = Literal["Short Film", "Business Venture"]


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["outreach", "time", "accept_proposal", "clarify"]
    competition: Competition | None = None
    audience: Literal["named", "approved", "missing"] | None = None
    phrase: str | None = None
    time: str | None = None

    @model_validator(mode="after")
    def shape(self):
        if self.action == "outreach":
            valid = bool(self.competition and self.audience) and (self.phrase is not None) == (self.audience == "named")
        elif self.action == "time":
            valid = bool(self.time) and not (self.competition or self.audience or self.phrase)
        else:
            valid = not (self.time or self.competition or self.audience or self.phrase)
        if not valid:
            raise ValueError("invalid patch fields")
        return self


def mock_interpret(text, context):
    """Scripted outputs model the interface, not any provider's accuracy."""
    text = " ".join(text.split()).rstrip("?!")
    if re.search(r"\b(?:not|never|don't|don’t|except|or|bypass|override)\b", text, re.I):
        return {"action": "clarify"}
    if re.fullmatch(r"(?:(?:yes|yeah),? )?8 ?a\.?m\.?(?: is fine| works(?: for me)?)?\.?", text, re.I):
        # An explicit alternative time uses the timing path, not proposal acceptance.
        if re.search(r"^(?:yes|yeah)|works|fine", text, re.I):
            return {"action": "accept_proposal"}
    switch = re.fullmatch(rf"switch to ({TARGET.pattern})\.?", text, re.I)
    if context and switch:
        return {"action": "outreach", "competition": switch[1].title(), "audience": "missing"}
    time = re.fullmatch(
        r"(?:(?:actually|nah),? )?(?:can we schedule (?:it|that) for |schedule (?:it |that )?for |make it )"
        r"(.+?)(?: instead)?\.?", text, re.I,
    )
    if time and context:
        tonight = re.fullmatch(rf"({CLOCK}) tonight", time[1], re.I)
        if tonight:
            # Only explicit evening edits can mean tonight. Never turn a bare
            # hour into a morning preview or silently move it to another day.
            clock = tonight[1]
            if not re.search(r"p\.?m\.?$", clock, re.I) or timing_advice(clock)["status"] != "late":
                return {"action": "clarify"}
            return {"action": "time", "time": f"{clock} today"}
    if time and TIME.fullmatch(time[1]):
        return {"action": "time", "time": time[1]}
    opening = re.fullmatch(r"(?:could we |can we |let['’]s )?(?:put together|prep) (?:a )?first[- ]wave for (.+?) (?:for|in) (short film|business venture)\.?", text, re.I)
    if opening:
        return {"action": "outreach", "competition": opening[2].title(), "audience": "named", "phrase": opening[1]}
    group = re.fullmatch(r"(?:(?:actually,? )?(?:just )?)?(?:the )?(?:ones|judges) (?:already )?approved(?: (?:for|in) (short film|business venture))?\.?", text, re.I)
    if group and (group[1] or context):
        return {"action": "outreach", "competition": group[1].title() if group[1] else context, "audience": "approved"}
    return None


def apply_mock(question, context, *, fixtures=True):
    patch = timing_fixtures.interpret(question) if fixtures and context else None
    if patch is None:
        patch = mock_interpret(question, context)
    if patch is None:
        return None
    return apply_patch(patch, question, context)


def apply_patch(patch, question, context):
    try:
        p = Patch.model_validate(patch)
    except ValidationError:
        return {"clarify_only": True}
    if p.action == "clarify":
        return {"clarify_only": True}
    if p.action == "accept_proposal":
        return {"accept_proposal": True} if context else {"clarify_only": True}
    if p.action == "time":
        if not context or not TIME.fullmatch(p.time):
            return {"clarify_only": True}
        advice = timing_advice(p.time)
        if advice["status"] == "ready" and not re.search(DAY, p.time, re.I):
            advice = {"status": "needs_date"}
        return {"timing_only": True, "timing": advice, "requested_time": p.time}
    if p.audience == "named":
        if p.phrase.casefold() not in question.casefold():
            return {"clarify_only": True}
        return recipients(p.competition, p.phrase, None, "preview", bool(context)) or {"clarify_only": True}
    return Invitation(p.competition, None if p.audience == "approved" else [], None, "preview", bool(context))
