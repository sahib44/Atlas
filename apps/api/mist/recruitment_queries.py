"""Local evidence for read-only questions. No access to an LLM, queue, or writer."""
from sqlalchemy import select
from .assignments import live_assignments, tournament_archive
from .atlas_parser import COMPETITIONS
from .models import Judge, OfficialJudgeAssignment, PilotCompetition, PilotNomination
from .outreach_tools import _display, check_openings
from .pilots import active_competitions
from .recruitment import first_wave_history, resolve_first_wave


def lookup(db, year, query):
    kind, comp, name = (query[k] for k in ("read_tool", "competition", "name"))
    rows = db.scalars(active_competitions().where(
        PilotCompetition.event_year == year, PilotCompetition.category_slug == "group-projects",
        PilotCompetition.name.in_([comp] if comp else COMPETITIONS),
    ).order_by(PilotCompetition.name)).all()
    if kind == "read_templates":
        names = sorted({r.name for r in rows if sum(x.name == r.name for x in rows) == 1})
        return {"read_answer": (f"{year} first-wave invitation templates: " + ", ".join(names) +
                ". These are for first contact, not follow-ups." if names else "No matching active first-wave template found."),
                "template_competitions": names}
    if not comp:
        return {"read_answer": "Which competition should I check: Short Film or Business Venture?"}
    if len(rows) != 1:
        return {"read_answer": f"I couldn’t identify a single active {comp} competition in {year}."}
    target = rows[0]
    if kind == "read_roster":
        return {"read_answer": f"For {comp}, do you mean approved nominees, judges eligible for a first wave, or confirmed judges?",
                "read_choices": [f"Who is {status} for {comp}?" for status in ("approved", "eligible", "confirmed")]}
    if kind == "read_openings":
        counts = check_openings(resolve_first_wave(db, comp, []))
        summary = ("{available_slots} open for a first wave; {confirmed_count} confirmed and "
                   "{reserved_count} awaiting dispatch.").format(**counts)
    elif kind == "read_history":
        history = first_wave_history(db, target)
        if name:
            count = db.scalars(select(Judge.id).join(PilotNomination).where(PilotNomination.pilot_id == target.id,
                Judge.merged_into_id.is_(None), Judge.display_name == name)).all()
            if len(set(count)) != 1:
                return {"read_answer": f"I couldn’t identify a unique nominee named {name} for {comp}."}
            history = [row for row in history if row["judge_id"] == str(count[0])]
        summary = ("Delivered first waves: " + ", ".join(_display(row["name"]) + " (" + row["status"] + ")" for row in history[:15])
                   + (f"; {len(history)-15} more" if len(history)>15 else "") + "." if history else
                   "No delivered first wave recorded" + (f" for {name}" if name else "") + ". This does not cover outreach outside Atlas.")
    else:
        if kind == "read_confirmed":
            names = list(db.scalars(live_assignments().with_only_columns(Judge.display_name)
                .select_from(OfficialJudgeAssignment).join(Judge, Judge.id == OfficialJudgeAssignment.judge_id)
                .where(OfficialJudgeAssignment.event_year == year, OfficialJudgeAssignment.competition_id == target.id)))
            label = "Confirmed judges"
        elif kind == "read_approved":
            names = list(db.scalars(select(Judge.display_name).join(PilotNomination).where(
                PilotNomination.pilot_id == target.id, PilotNomination.review_status == "approved",
                Judge.merged_into_id.is_(None), tournament_archive(Judge.id, year) == "")))
            label = "Approved nominees"
        elif kind == "read_eligible":
            names = [r["name"] for r in resolve_first_wave(db, comp, None)["matched"]]
            label = "Eligible first-wave nominees"
        else:
            return {"read_answer": "I don’t have a lookup for that."}
        summary = label + f" ({len(names)}): " + (", ".join(_display(n) for n in sorted(names)[:15]) or "none")
        summary += (f"; {len(names)-15} more" if len(names)>15 else "") + "."
    return {"read_answer": f"{comp} · {year} Atlas recruitment records: {summary}"}
