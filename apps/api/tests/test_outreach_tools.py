"""Exercise read-only outreach tools against the disposable tournament."""
from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from sqlalchemy import select

from mist.atlas_parser import parse_request
from mist.db import SessionLocal
from mist.models import Recipient, User
from mist.outreach_tools import dispatch
from test_atlas_intent import outreach_state
from test_recruitment import competition, login, ok, respond, submit
from test_wave_capacity import approved, confirm, save


@pytest.fixture
def film(client):
    login(client, "chair")
    return competition(client, "Short Film")


def call(name, competition="Short Film", **arguments):
    return {"name": name, "arguments": {"competition": competition, **arguments}}


def run_tools(question, *calls, role="competitions", year=2027):
    intent = parse_request(question)
    assert intent
    with SessionLocal() as db:
        actor = db.scalar(select(User).where(User.email == f"{role}@example.com"))
        assert actor
        result = dispatch(db, actor, intent, list(calls), event_year=year)
        assert not (db.dirty or db.new or db.deleted)
        return result


OPENINGS = call("check_openings")
HISTORY = call("check_invite_history")
PREVIEW = call("preview_outreach")
BULK = "Invite all eligible judges for Short Film"


def test_tools_enforce_account_and_season(client, film):
    before = outreach_state()
    assert run_tools(BULK, OPENINGS, role="tech") is None
    assert run_tools(BULK, PREVIEW, year=2026) is None
    assert outreach_state() == before


def test_invalid_tool_or_expanded_scope_rejects_whole_batch(client, film):
    row = approved(client, film, "A")
    before = outreach_state()
    for invalid in (
        call("send_email"), call("approve"), call("queue"), call("save_draft"),
        call("preview_outreach", competition="Business Venture"),
        call("check_invite_history", names=["Different Judge"]),
        call("preview_outreach", names=[row["name"], "Different Judge"]),
        call("preview_outreach", email_type="follow_up"),
        call("preview_outreach", requested_time="8am tmrw"),
        call("preview_outreach", event_year=2026),
        call("preview_outreach", judge_id=row["judge_id"]),
        {"name": "preview_outreach", "arguments": "Short Film"},
        OPENINGS,
    ):
        assert run_tools(f"Invite {row['name']} for Short Film", OPENINGS, invalid) is None
    assert run_tools(BULK, OPENINGS, HISTORY, PREVIEW, OPENINGS) is None
    assert outreach_state() == before


def test_tools_return_all_choices_with_capacity_and_no_unrelated_data(client, film):
    for index in range(2):
        confirm(client, approved(client, film, f"confirmed-{index}"))
    choices = [approved(client, film, index) for index in range(3)]
    other = approved(client, competition(client, "Business Venture"), "outside")
    submit(client, film, name="Unapproved Fixture", address="pending@example.org")
    ok(save(client, film, choices[:1]))
    before = outreach_state()
    openings, preview = run_tools(BULK, OPENINGS, PREVIEW)
    assert openings["confirmed_count"] == 2
    assert openings["reserved_count"] == 0 and openings["available_slots"] == 1
    assert preview["matched_count"] == 3
    assert sorted(preview["matched"]) == sorted(row["name"] for row in choices)
    assert not preview["needs_audience"]
    assert other["name"] not in str(preview) and "Unapproved Fixture" not in str(preview)
    assert "@example.org" not in str(preview)
    assert all(row["judge_id"] not in str(preview) for row in choices)
    assert outreach_state() == before


def test_empty_audience_and_late_time_stay_unresolved(client, film):
    approved(client, film, "A")
    before = outreach_state()
    preview, = run_tools("Send Short Film first waves at 9 p.m.", PREVIEW)
    assert preview["needs_audience"] and not preview["matched"]
    assert preview["timing"]["status"] == "late"
    assert "tomorrow at 8 a.m. ET" in preview["timing"]["proposal"]
    assert outreach_state() == before


def test_delivery_history_is_scoped_and_advisory(client, film, monkeypatch):
    sent = approved(client, film, "sent")
    spare = approved(client, film, "spare")
    draft = ok(save(client, film, [sent]))
    clock = datetime.now(timezone.utc)
    with SessionLocal.begin() as db:
        recipient = db.scalar(select(Recipient).where(Recipient.campaign_id == UUID(draft["id"])))
        recipient.status = "sent"
        recipient.sent_at = clock - timedelta(days=4, hours=3)
    monkeypatch.setattr("mist.recruitment.now", lambda: clock)
    before = outreach_state()
    question = f"Invite {sent['name']} for Short Film"
    openings, history, preview = run_tools(question, OPENINGS, HISTORY, PREVIEW)
    assert openings["available_slots"] == 3
    assert history["contacted_recipients"] == history["outstanding_invitations"] == [{
        "name": sent["name"], "status": "sent", "age_days": 4, "unanswered": True,
    }]
    assert not preview["matched"] and preview["unresolved_count"] == 1
    assert spare["name"] not in str(history)
    assert run_tools(BULK, PREVIEW)[0]["matched"] == [spare["name"]]
    other, = run_tools("Send Business Venture first waves", call("check_invite_history", "Business Venture"))
    assert not other["outstanding_invitations"] and not other["contacted_recipients"]
    assert outreach_state() == before
    respond(client, sent, "declined")
    updated, = run_tools(question, HISTORY)
    assert not updated["outstanding_invitations"]
    assert updated["contacted_recipients"][0]["status"] == "declined"
