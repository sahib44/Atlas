from uuid import UUID

from sqlalchemy import func, select

from mist.db import SessionLocal
from mist.models import Campaign, Judge, Outbound, PilotCompetition
from test_recruitment import competition, login, ok, respond, review, submit


def lookup(client, *names, target="Short Film"):
    return client.post("/api/recruitment/first-wave", json={"competition": target, "names": list(names)})


def test_first_wave_only_unique_approved_uncontacted_names(client):
    login(client, "chair")
    film = competition(client, "Short Film")
    venture = competition(client, "Business Venture")

    def approved(name, address, target=film):
        return review(client, submit(client, target, name=name, address=f"{address}@example.org"))

    judge = approved("Amal West", "west")
    approved("Kim Hall", "hall")
    submit(client, film, name="Kim Hall", address="hall2@example.org")
    approved("Dee Malik", "malik", venture)
    respond(client, approved("Rae Hill", "hill"), "awaiting_response")
    suppressed = approved("Jo Lee", "lee")
    with SessionLocal() as db:
        db.get(Judge, UUID(suppressed["judge_id"])).do_not_contact = True
        db.commit()
        counts = [db.scalar(select(func.count()).select_from(model)) for model in (Campaign, Outbound)]

    login(client, "competitions")
    unresolved = ["Kim Hall", "Amal", "Not Listed", "Dee Malik", "Rae Hill", "Jo Lee"]
    result = ok(lookup(client, "AMAL   West", "Amal West", *unresolved, target="short film"))
    assert result == {"competition": "Short Film", "competition_id": film["id"], "event_year": 2027,
                      "matched": [{"id": judge["judge_id"], "name": "Amal West"}], "unresolved": unresolved}
    assert ok(lookup(client, "Dee Malik", target="Business Venture"))["matched"][0]["name"] == "Dee Malik"
    with SessionLocal() as db:
        assert counts == [db.scalar(select(func.count()).select_from(model)) for model in (Campaign, Outbound)]


def test_first_wave_permissions_and_season(client):
    login(client, "tech")
    assert lookup(client, "Alex Ray").status_code == 403
    login(client, "chair")
    assert lookup(client, "Alex Ray", target="2D Art").status_code == 404
    assert lookup(client, "Alex Ray", target="Short Film").status_code == 200
    with SessionLocal() as db:
        film = db.scalar(select(PilotCompetition).where(PilotCompetition.name == "Short Film"))
        db.add(PilotCompetition(name="Short Film", event_year=2028, created_by=film.created_by))
        db.commit()
    assert lookup(client, "Alex Ray").status_code == 404


def test_first_wave_rechecks_before_draft(client):
    login(client, "chair")
    film = competition(client, "Short Film")
    judge = review(client, submit(client, film, name="Lee Ray", address="lee@example.org"))
    assert ok(lookup(client, "Lee Ray"))["matched"]
    respond(client, judge, "awaiting_response")
    result = client.post("/api/campaigns", json={
        "name": "First wave", "subject_template": "Invitation", "body_template": "Hello",
        "pilot_competition_id": film["id"], "judge_ids": [judge["judge_id"]], "first_wave_names": ["Lee Ray"],
    })
    assert result.status_code == 409
