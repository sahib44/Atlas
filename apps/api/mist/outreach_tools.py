"""Read-only, in-process tools for the disposable Ask Atlas prototype.

The caller supplies a current authenticated user and a server-parsed invitation.
Untrusted calls can request a projection of that scope, never define it.
"""

from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from .atlas_parser import Invitation, timing_advice
from .auth import allowed
from .models import User
from .pilots import tournament_options
from .recruitment import resolve_first_wave


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Openings(StrictInput):
    competition: Literal["Short Film", "Business Venture"]


class History(Openings):
    # Omission inherits the literal audience. An explicit null means the group,
    # which is only valid when the organizer explicitly requested that group.
    names: list[Annotated[str, Field(min_length=1, max_length=400)]] | None = Field(
        default=None, max_length=50,
    )


class Preview(History):
    email_type: Literal["first_wave"] = "first_wave"
    requested_time: str | None = Field(default=None, max_length=200)


class Call(StrictInput):
    name: Literal["check_openings", "check_invite_history", "preview_outreach"]
    arguments: dict[str, object]


_INPUTS = {"check_openings": Openings, "check_invite_history": History, "preview_outreach": Preview}
SCHEMAS = {name: model.model_json_schema() for name, model in _INPUTS.items()}


def check_openings(wave: dict) -> dict:
    return {key: wave[key] for key in ("confirmed_count", "reserved_count", "available_slots")}


def _display(name: str) -> str:
    # Imported display labels can themselves contain email addresses.
    return "Name unavailable" if "@" in name else name


def check_invite_history(wave: dict) -> dict:
    return {
        key: [
            {"name": _display(item["name"]), "status": item["status"],
             "age_days": item["age_days"], "unanswered": item["unanswered"]}
            for item in wave.get(key, ())
        ]
        for key in ("outstanding_invitations", "contacted_recipients")
    }


def preview_outreach(wave: dict, intent: Invitation) -> dict:
    return {
        "matched": [_display(item["name"]) for item in wave["matched"]],
        "matched_count": len(wave["matched"]),
        "unresolved_count": len(wave["unresolved"]),
        "excluded_count": wave.get("excluded_count", 0),
        "available_slots": wave["available_slots"],
        "needs_audience": intent.names == [],
        "timing": timing_advice(intent.requested_time),
    }


def dispatch(db: Session, user: User, intent: Invitation, calls: list[dict],
             *, event_year: int) -> list[dict] | None:
    """Validate the complete plan before lookup. None means no verified tool results."""
    if (not isinstance(calls, list) or not 1 <= len(calls) <= 3
            or not isinstance(intent, Invitation) or event_year != 2027
            or not user or not user.is_active or not allowed(user, "judges")
            or not allowed(user, "campaigns")):
        return None

    tools = []
    try:
        scope = Preview(competition=intent.competition, names=intent.names,
                        requested_time=intent.requested_time).model_dump()
        for raw in calls:
            call = Call.model_validate(raw)
            if call.name in tools:
                return None
            args = _INPUTS[call.name].model_validate(call.arguments)
            if any(scope[key] != value for key, value in args.model_dump(exclude_unset=True).items()):
                return None
            tools.append(call.name)
    except ValidationError:
        return None

    # Resolve once for a consistent plan. Never forward tool arguments to the resolver.
    with db.no_autoflush:
        if tournament_options(db)["default_year"] != event_year:
            return None
        try:
            wave = resolve_first_wave(db, intent.competition, intent.names)
        except HTTPException:
            return None
    if wave["event_year"] != event_year:
        return None
    results = []
    for name in tools:
        if name == "check_openings":
            result = check_openings(wave)
        elif name == "check_invite_history":
            result = check_invite_history(wave)
        else:
            result = preview_outreach(wave, intent)
        results.append({"name": name, **result})
    return results
