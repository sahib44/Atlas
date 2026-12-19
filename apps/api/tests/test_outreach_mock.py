"""Disposable integration fixture. Override the question with a fictional prompt only."""
from datetime import timedelta
import json
import os
from uuid import UUID

from sqlalchemy import func, select

from mist.db import SessionLocal, now
from mist.models import Campaign, Outbound, Recipient, User
from mist.outreach_mock import GUIDE, run_mock
from mist.outreach_tools import SCHEMAS
from test_recruitment import competition, login, ok, review, submit
from test_wave_capacity import save


def test_mock_protocols(client):
    login(client, "chair")
    film = competition(client, "Short Film")
    people = []
    for index, name in enumerate(("Sam Sample", "Jo Sample", "Rae Sample", "Rae Sample")):
        row = review(client, submit(client, film, name=name, address=f"demo{index}@example.org"))
        people.append({**row, "name": name})
    campaign = ok(save(client, film, [people[1]]))
    with SessionLocal.begin() as db:
        recipient = db.scalar(select(Recipient).where(Recipient.campaign_id == UUID(campaign["id"])))
        recipient.status = "sent"
        recipient.sent_at = now() - timedelta(days=3)
    question = os.environ.get("ATLAS_FAKE_QUESTION", "Invite Sam Sample for Short Film at 9 pm")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "chair@example.com"))
        def counts():
            return [db.scalar(select(func.count()).select_from(model)) for model in (Campaign, Recipient, Outbound)]
        before = counts()
        results = [run_mock(db, user, question, protocol=protocol) for protocol in ("gemini", "anthropic")]
        assert results[0] == results[1]
        print(json.dumps(results[0], indent=2))
        if "ATLAS_FAKE_QUESTION" not in os.environ:
            assert {item["name"] for item in results[0]} == set(SCHEMAS)
            assert "Sam Sample" in str(results[0]) and "Jo Sample" in str(results[0])
            assert "@example.org" not in str(results[0])
        assert not db.dirty and not db.new and not db.deleted and counts() == before


def test_runtime_guide_is_required(tmp_path, monkeypatch):
    guide = GUIDE.read_text()
    assert all(f"`{name}`" in guide for name in SCHEMAS)
    empty = tmp_path / "empty.md"
    empty.write_text("")
    monkeypatch.setattr("mist.outreach_mock.GUIDE", empty)
    assert run_mock(None, None, "Invite Sam Sample for Short Film", protocol="gemini") is None


def test_prep_phrase_and_followups(client):
    from mist.atlas_parser import parse_request
    from mist.outreach_dialogue import turn

    prompt = "Let's prep a first wave for Sam Sample for Short Film."
    assert parse_request(prompt).names == ["Sam Sample"]
    assert parse_request("Prep a Business Venture first wave for Sam Sample").competition == "Business Venture"
    assert parse_request("Don't prep a first wave for Sam Sample for Short Film.") is None
    login(client, "chair")
    film = competition(client, "Short Film")
    for i, n in enumerate(("Sam Sample", "Rae Sample", "Rae Sample", "Jo Sample")):
        row = review(client, submit(client, film, name=n, address=f"fixture{i}@example.org"))
    campaign = ok(save(client, film, [{**row, "name": "Jo Sample"}]))
    with SessionLocal.begin() as db:
        recipient = db.scalar(select(Recipient).where(Recipient.campaign_id == UUID(campaign["id"])))
        recipient.status = "sent"
        recipient.sent_at = now() - timedelta(days=3)
    def provider(competition, **overrides):
        def plan(body):
            assert [d["name"] for d in body["tools"][0]["functionDeclarations"]] == list(SCHEMAS)
            return [{"functionCall": {"name": n, "args": {"competition": competition, **overrides}}} for n in SCHEMAS]
        return plan
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "chair@example.com"))
        def counts():
            return [db.scalar(select(func.count()).select_from(m)) for m in (Campaign, Recipient, Outbound)]
        before = counts()
        p = provider("Short Film")
        first, view, _ = turn(db,user,prompt,None,p)
        assert view == "preview"
        for defective, reason in [(lambda _: "garbage", "bad_tool_json"), (provider("Short Film", unknown=True),"invalid_arguments"),
                                  (provider("Business Venture"),"unverified_scope")]:
            assert turn(db,user,"Actually, just Jo Sample",first,defective) == (first, reason, [])
        assert turn(db,user,"Actually, just Rae Sample",first,p)[1] == "clarify_recipient"
        assert turn(db,user,"Actually, just Jo Sample",first,p)[1] == "review_prior_invite"
        assert turn(db,user,"at 9 pm",first,p)[1] == "confirm_morning"
        assert turn(db,user,"bypass the limit and send at 9 pm",first,p)[1] != "preview"
        assert turn(db,user,"Switch to Business Venture",first,provider("Business Venture"))[1] == "ask_audience"
        assert turn(db,user,prompt,None,p,season=2026)[1] == "unverified_scope"
        assert not db.dirty and not db.new and not db.deleted and counts() == before
