import json
from uuid import UUID

import httpx
import pytest

from sqlalchemy import select

from mist import atlas_intent
from mist.db import SessionLocal
from mist.models import Campaign, Judge, Notification, Outbound, PilotNomination, Recipient
from test_recruitment import competition, login, ok, respond, review, submit


def ask(client, question, year=2027):
    return client.post("/api/recruitment/ask", json={"question": question, "event_year": year})


def outreach_state():
    with SessionLocal() as db:
        return {
            model: set(db.execute(select(model.id, model.updated_at)))
            for model in (Judge, PilotNomination, Campaign, Recipient, Outbound, Notification)
        }


def test_ask_requires_authorized_role_and_active_season(client):
    question = "Invite all eligible judges for Business Venture"
    assert ask(client, question).status_code == 401
    login(client, "tech")
    assert ask(client, question).status_code == 403
    login(client, "competitions")
    assert 400 <= ask(client, question, year=2026).status_code < 500


def test_ask_named_invites_resolve_locally_without_scheduling(client):
    login(client, "chair")
    film = competition(client, "Short Film")
    amal = review(client, submit(client, film, name="Amal West", address="amal@example.org"))
    review(client, submit(client, film, name="Kim Hall", address="kim@example.org"))
    submit(client, film, name="Kim Hall", address="another-kim@example.org")
    login(client, "competitions")
    before = outreach_state()
    result = ok(ask(client, "Prepare first-wave invites to Amal West and Kim Hall for Short Film tomorrow at 5 pm"))
    assert result["competition_id"] == film["id"]
    assert result["event_year"] == 2027
    assert result["requested_time"] == "tomorrow at 5 pm"
    assert result["matched"] == [{"id": amal["judge_id"], "name": "Amal West"}]
    assert result["unresolved"] == ["Kim Hall"]
    late = ok(ask(client, "Send first waves to Amal West and Kim Hall at 9 pm for Short Film"))
    assert late["timing"]["status"] == "late"
    assert late["matched"] == result["matched"] and late["unresolved"] == ["Kim Hall"]
    assert outreach_state() == before


def test_ask_bulk_invites_exclude_namesakes_suppression_and_previous_contact(client):
    login(client, "chair")
    venture = competition(client, "Business Venture")

    def approved(name, address):
        return review(client, submit(client, venture, name=name, address=address))

    eligible = approved("Jo Ray", "jo@example.org")
    approved("Kim Hall", "kim@example.org")
    submit(client, venture, name="Kim Hall", address="another-kim@example.org")
    respond(client, approved("Rae Hill", "rae@example.org"), "awaiting_response")
    suppressed = approved("Lee West", "lee@example.org")
    with SessionLocal() as db:
        db.get(Judge, UUID(suppressed["judge_id"])).do_not_contact = True
        db.commit()
    other = competition(client, "Short Film")
    review(client, submit(client, other, name="Outside Venture", address="outside@example.org"))

    login(client, "competitions")
    before = outreach_state()
    response = ask(client, "Invite all eligible judges for Business Venture")
    result = ok(response)
    assert result["competition_id"] == venture["id"]
    assert result["matched"] == [{"id": eligible["judge_id"], "name": "Jo Ray"}]
    assert result["excluded_count"] >= 3
    assert result["requested_time"] is None
    assert "Outside Venture" not in response.text
    assert "@example.org" not in response.text
    for question in ("Email all eligible Business Venture judges at 4pm tomorrow",
                     "Invite Business Venture judges we haven’t contacted",
                     "Invite all not yet contacted judges FOR Business Venture"):
        assert ok(ask(client, question))["matched"] == result["matched"]
    assert outreach_state() == before


def test_ask_unsupported_operation_is_read_only(client):
    login(client, "chair")
    before = outreach_state()
    assert ok(ask(client, "Approve and send every saved campaign")) == {"unsupported": True}
    assert outreach_state() == before


@pytest.fixture
def mock_messages(monkeypatch):
    """Use the installed SDK's real serialization with a network-free HTTP transport."""
    requests = []
    responses = []
    sdk = atlas_intent.AsyncAnthropic

    def handler(request):
        requests.append(json.loads(request.content))
        reply = responses.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(200, json={
            "id": "test", "type": "message", "role": "assistant", "model": "mock",
            "stop_reason": "end_turn", "stop_sequence": None,
            "content": [{"type": "text", "text": reply}],
            "usage": {"input_tokens": 1, "output_tokens": 1},
        })

    def client(**kwargs):
        assert kwargs["max_retries"] == 0 and kwargs["timeout"] <= 4
        return sdk(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(atlas_intent, "AsyncAnthropic", client)
    monkeypatch.setattr(atlas_intent, "e2e_demo_mode", lambda: True)
    monkeypatch.setenv("MIST_ATLAS_ANTHROPIC", "1")
    monkeypatch.setenv("MIST_ATLAS_MODEL", "mock")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "mock-only")
    return requests, responses


def test_model_only_sees_markers_and_cannot_act(client, mock_messages, caplog):
    requests, responses = mock_messages
    login(client, "chair")
    film = competition(client, "Short Film")
    review(client, submit(client, film, name="Amal West", address="amal@example.org"))
    submit(client, film, name="Sam Hall", address="sam@example.org")
    before = outreach_state()
    responses.append('{"intent":"first_wave","audience":"named","has_time":true}')
    question = "Could we reach out to Amal West and Sam Hall for Short Film tomorrow at 5 pm?"
    result = ok(ask(client, question))
    assert [item["name"] for item in result["matched"]] == ["Amal West"]
    assert result["unresolved"] == ["Sam Hall"] and result["requested_time"] == "tomorrow at 5 pm"
    assert requests[0]["messages"] == [{"role": "user", "content": "reach out to [NAMES] for [COMPETITION] [TIME]"}]
    assert "tools" not in requests[0]
    assert all(word not in json.dumps(requests) + caplog.text
               for word in ("Amal", "Sam Hall", "example.org", "tomorrow", "Short Film", "Assalamu", "mock-only"))
    responses.append('{"intent":"first_wave","audience":"eligible","has_time":false}')
    assert ok(ask(client, "Contact all not-yet-contacted judges for Short Film"))["matched"] == result["matched"]
    assert len(requests) == 2
    assert outreach_state() == before


def test_bad_model_cannot_expand_scope_and_direct_requests_fall_back(client, mock_messages):
    requests, responses = mock_messages
    login(client, "chair")
    before = outreach_state()
    for invalid in (
        "bad JSON",
        '{"intent":"first_wave","audience":"eligible","has_time":false}',
        '{"intent":"first_wave","audience":"named","has_time":false,"send":true}',
        '{"intent":"first_wave","audience":"named","has_time":"false"}',
        '{"intent":"schedule","audience":"named","has_time":false}',
        httpx.ReadTimeout("fictional failure"),
    ):
        responses.append(invalid)
        assert ok(ask(client, "Contact Avery Lee for Short Film")) == {"unsupported": True}
    assert len(requests) == 6
    for invalid in ("bad JSON", httpx.ReadTimeout("fictional failure")):
        responses.append(invalid)
        assert ok(ask(client, "First-wave emails to Avery Lee for Short Film"))["unresolved"] == ["Avery Lee"]
    assert len(requests) == 8
    assert outreach_state() == before


def test_provider_gates_and_unsupported_questions(client, mock_messages, monkeypatch):
    requests, _ = mock_messages
    question = "Invite all eligible judges for Short Film"
    login(client, "tech")
    assert ask(client, question).status_code == 403
    login(client, "chair")
    assert ask(client, question, 2026).status_code == 409
    for text in ("Invite all eligible judges for Short Film 2026", "Send all tickets",
                 "Invite all eligible judges for Unknown", "Invite all eligible judges for Short Film and Business Venture"):
        assert ok(ask(client, text)) == {"unsupported": True}
    monkeypatch.delenv("MIST_ATLAS_ANTHROPIC")
    assert "matched" in ok(ask(client, question))
    monkeypatch.setenv("MIST_ATLAS_ANTHROPIC", "1")
    monkeypatch.setattr(atlas_intent, "e2e_demo_mode", lambda: False)
    assert "matched" in ok(ask(client, question))
    assert requests == []


def test_role_revocation_during_model_call_blocks_results(client, mock_messages, monkeypatch):
    from mist.models import User

    login(client, "competitions")

    async def revoke(*_):
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.email == "competitions@example.com"))
            user.role = "technology_administrator"
            db.commit()
        return True

    monkeypatch.setattr(atlas_intent, "classify", revoke)
    assert ask(client, "Invite all eligible judges for Short Film").status_code == 403

def test_conversation_opens_empty_and_preserves_scope(client):
    login(client, "chair")
    film = competition(client, "Short Film")
    one = review(client, submit(client, film, name="Fixture One", address="one@example.org"))
    review(client, submit(client, film, name="Fixture Two", address="two@example.org"))
    login(client, "competitions")
    before = outreach_state()
    for text in ("Let's send some Short Film first waves", "Send first waves to current short film judges"):
        wave = ok(ask(client, text))
        assert wave["needs_audience"] and wave["matched"] == []
        assert wave["timing"] is None and wave["requested_time"] is None
    casual = ok(ask(client, "load up emails for short film judges. trynna send first waves for 8am tmrw"))
    assert casual["competition"] == "Short Film"
    assert casual["needs_audience"] and not casual["matched"]
    assert casual["requested_time"] == "8am tmrw"
    assert casual["timing"] == {"status": "ready", "label": "8:00 a.m. ET"}

    def reply(text):
        return ok(client.post("/api/recruitment/ask", json={
            "question": text, "context_competition": "Short Film", "event_year": 2027,
        }))
    assert reply("Fixture One")["matched"] == [{"name": "Fixture One", "id": one["judge_id"]}]
    approved = reply("the ones approved for Short Film")
    assert len(approved["matched"]) == 2
    alias = reply("current approved nominations")
    assert alias["continuation"] and alias["competition"] == "Short Film"
    assert alias["matched"] == approved["matched"] and not alias["unresolved"]
    assert ok(ask(client, "current approved nominations")) == {"unsupported": True}
    for correction in ("Actually, just Fixture One", "Fixture One instead"):
        corrected = reply(correction)
        assert corrected["continuation"]
        assert corrected["matched"] == [{"name": "Fixture One", "id": one["judge_id"]}]
    for change in ("Switch to Business Venture", "Business Venture instead"):
        switched = reply(change)
        assert switched["competition"] == "Business Venture"
        assert switched["needs_audience"] and switched["matched"] == []
    switched = reply("the ones approved for Business Venture")
    assert switched["competition"] == "Business Venture"
    assert not switched["needs_audience"] and switched["matched"] == []
    for text in ("prepare first waves for Group Projects judges", "don't send", "send follow-ups", "send reminders"):
        assert reply(text) == {"unsupported": True}
    assert outreach_state() == before


def test_literal_name_prefix_is_not_a_correction():
    from mist.atlas_parser import parse_request
    for name in ("Just Lee", "Only Noor"):
        assert parse_request(name, "Short Film").names == [name]


def test_time_is_local_and_model_cannot_override_it(client, mock_messages):
    login(client, "chair")
    requests, responses = mock_messages
    responses.append('{"intent":"unsupported","audience":"named","has_time":true}')
    result = ok(ask(client, "Invite Fixture One for Short Film at 9 p.m."))
    assert result["timing"]["status"] == "late" and len(requests) == 1
    assert "9 p.m." not in str(requests)
    for text, status in [("8 tmrw", "ready"), ("tomorrow at 5", "ambiguous"),
                         ("5 p.m.", "ready"), ("5:01 p.m.", "late"), ("17:01", "late"),
                         ("9pm tomorrow", "late"), ("tomorrow", "unclear")]:
        data = ok(client.post("/api/recruitment/ask", json={
            "question": text, "context_competition": "Short Film", "event_year": 2027,
        }))
        assert data["timing_only"] and data["timing"]["status"] == status
        if status == "late":
            assert "tomorrow at 8 a.m. ET" in data["timing"]["proposal"]
        if text == "8 tmrw":
            assert data["timing"]["label"] == "8:00 a.m. ET"
    assert len(requests) == 1


def test_old_account_and_wrong_competition_cannot_handoff_or_save(client):
    login(client, "chair")
    owner = ok(client.get("/api/auth/me"))["id"]
    film = competition(client, "Short Film")
    judge = review(client, submit(client, film, name="Fixture One", address="one@example.org"))
    payload = {"owner_id": owner, "event_year": 2027, "competition_id": film["id"],
               "competition": "Short Film", "names": ["Fixture One"]}
    def check(**changes):
        return client.post("/api/recruitment/first-wave", json={**payload, **changes})
    assert ok(check())["available_slots"] == 3
    assert client.post("/api/campaigns", json={
        "name": "Demo", "subject_template": "Demo", "body_template": "Demo",
        "pilot_competition_id": film["id"], "judge_ids": [judge["judge_id"]],
        "first_wave_names": ["Fixture One"], "first_wave_owner": owner,
        "first_wave_addresses": {judge["judge_id"]: "previous@example.org"},
    }).status_code == 409
    assert check(competition_id=competition(client, "Business Venture")["id"]).status_code == 409
    assert check(event_year=2026).status_code == 409
    login(client, "competitions")
    assert check().status_code == 409
    assert client.post("/api/recruitment/ask", json={
        "question": "Fixture One", "context_competition": "Short Film", "event_year": 2027, "owner_id": owner,
    }).status_code == 409
    assert client.post("/api/campaigns", json={
        "name": "Demo", "subject_template": "Demo", "body_template": "Demo",
        "pilot_competition_id": film["id"], "judge_ids": [judge["judge_id"]],
        "first_wave_names": ["Fixture One"], "first_wave_owner": owner,
    }).status_code == 409
    assert ok(client.get("/api/campaigns"))["total"] == 0


def test_disposable_demo_mock_and_fallback(client, monkeypatch):
    from mist import atlas_gemini_demo as demo
    from mist.atlas_parser import parse_request
    from types import SimpleNamespace

    monkeypatch.setenv("MIST_ACCOUNT_MODE", "sandbox")
    monkeypatch.setenv("MIST_GEMINI_DISPOSABLE", "1")
    monkeypatch.setenv("MIST_GEMINI_DEMO", "live")
    fake = SimpleNamespace(get_bind=lambda: SimpleNamespace(url=SimpleNamespace(database="mist_gemini_demo")))
    assert demo.mode(fake) == "live"
    with SessionLocal() as db:
        assert demo.mode(db) is None
    login(client, "chair")
    film = competition(client, "Short Film")
    for name in ("Sam Sample", "Jo Sample"):
        review(client, submit(client, film, name=name, address=name.replace(" ", "") + "@example.org"))
    before = outreach_state()
    prompt = "Let's prep a first wave for Sam Sample for Short Film."
    assert "outreach_planner" not in ok(ask(client, prompt))
    monkeypatch.setattr(demo, "mode", lambda db: "mock")
    response = ok(ask(client, prompt))
    assert response["outreach_planner"] == "mock"
    assert [p["name"] for p in response["matched"]] == ["Sam Sample"]
    assert response["available_slots"] == 3
    corrected = ok(client.post("/api/recruitment/ask", json={
        "question": "Actually, just Jo Sample", "event_year": 2027, "context_competition": "Short Film"}))
    assert [p["name"] for p in corrected["matched"]] == ["Jo Sample"]
    monkeypatch.setattr(demo, "mode", lambda db: "live")
    seen = []

    def rate_limited(body):
        seen.append(body)
        raise ValueError("HTTP 429")

    monkeypatch.setattr(demo, "live", rate_limited)
    response = ok(ask(client, prompt.replace("Short Film.", "Short Film at 9pm.")))
    assert response["outreach_planner"] == "fallback"
    assert response["timing"]["status"] == "late"
    assert [p["name"] for p in response["matched"]] == ["Sam Sample"]
    assert len(seen) == 1
    body = json.dumps(seen[0])
    assert all(private not in body for private in ("Sam Sample", "Jo Sample", "9pm", "example.org", prompt))
    intent = parse_request(prompt)
    monkeypatch.setattr(demo, "live", lambda body: [{"text": "made-up tool result"}])
    assert demo.plan(intent, "live") is None
    assert outreach_state() == before


def test_schedule_question_only_updates_local_timing_in_context(client, monkeypatch, mock_messages):
    from mist import atlas_gemini_demo as demo

    login(client, "chair")
    requests, _ = mock_messages
    monkeypatch.setattr(demo, "mode", lambda db: "live")

    def unexpected_plan(*args):
        raise AssertionError("Timing must bypass the planner")

    monkeypatch.setattr(demo, "plan", unexpected_plan)
    before = outreach_state()

    def reply(question):
        return ok(client.post("/api/recruitment/ask", json={
            "question": question, "context_competition": "Short Film", "event_year": 2027,
        }))

    for question, status in [
        ("Can we schedule that for 9 PM?", "late"),
        ("Could you schedule it tomorrow at 8 a.m. ET?", "ready"),
        ("Schedule this at 17:01", "late"),
        ("Please schedule that for 4", "ambiguous"),
        ("Can we schedule that for tomorrow?", "unclear"),
    ]:
        result = reply(question)
        assert set(result) == {"timing_only", "timing", "requested_time"}
        assert result["timing_only"] and result["timing"]["status"] == status
        if status == "late":
            assert "tomorrow at 8 a.m. ET" in result["timing"]["proposal"]
        assert ok(ask(client, question)) == {"unsupported": True}

    for question in ("Can we schedule that for 25:99?", "Schedule Sam Sample for 9pm",
                     "Schedule that for 9pm and send now", "Do not schedule that for 9pm"):
        assert reply(question) == {"unsupported": True}
    assert not requests
    assert outreach_state() == before


def test_mock_model_first_dialogue_patches(client, monkeypatch):
    from mist import atlas_gemini_demo as demo, gemini_conversation_mock as mock
    from mist.atlas_parser import parse_request

    monkeypatch.setattr(demo, "mode", lambda db: "mock")
    login(client, "chair")
    film = competition(client, "Short Film")
    for name in ("Sam Sample", "Jo Sample"):
        review(client, submit(client, film, name=name, address=name.replace(" ", "") + "@example.org"))
    before = outreach_state()

    opening = "Could we put together a first wave for Jo Sample in Short Film?"
    assert parse_request(opening) is None
    preview = ok(ask(client, opening))
    assert [p["name"] for p in preview["matched"]] == ["Jo Sample"]

    def follow(question, competition="Short Film"):
        return ok(client.post("/api/recruitment/ask", json={
            "question": question, "event_year": 2027, "context_competition": competition}))

    late = follow("Can we schedule that for 9 PM?")
    assert late["timing_only"] and late["timing"]["status"] == "late"
    assert "tomorrow at 8 a.m." in late["timing"]["proposal"]
    for yes in ("Yes, 8 AM works", "8am is fine"):
        assert follow(yes) == {"accept_proposal": True}
        assert follow(yes, None) == {"clarify_only": True}
    for change in ("schedule for 3pm", "make it 3 pm instead"):
        edit = follow(change)
        assert edit["timing_only"] and edit["timing"]["status"] == "needs_date"
        assert "matched" not in edit
    assert follow("make it 3pm tomorrow")["timing"]["status"] == "ready"
    assert follow("Don't schedule for 9 pm") == {"clarify_only": True}
    assert follow("make it 3pm or 4pm") == {"clarify_only": True}
    assert len(follow("the judges already approved")["matched"]) == 2
    monkeypatch.setattr(mock, "mock_interpret", lambda *_: {"action": "time", "time": "3pm", "email": "no"})
    assert follow("make it 3pm") == {"clarify_only": True}
    assert outreach_state() == before


def test_timing_window_and_fallback_without_fixtures(monkeypatch):
    from mist import gemini_conversation_mock as mock
    from mist.atlas_parser import parse_request, timing_advice

    def unexpected_fixture(*args):
        pytest.fail("Fallback must not invoke timing fixtures")

    monkeypatch.setattr(mock.timing_fixtures, "interpret", unexpected_fixture)

    def fallback(text, context="Short Film"):
        return mock.apply_mock(text, context, fixtures=False)

    for raw, status in (
        ("7:59 AM", "unclear"), ("8 AM", "ready"), ("5 PM", "ready"),
        ("17:01", "late"), ("3 tomorrow", "ambiguous"), ("7", "ambiguous"),
        ("12", "ambiguous"), ("13 PM", "unclear"), ("24:00", "unclear"),
    ):
        assert timing_advice(raw)["status"] == status
    correction = "actually make it 10 tomorrow"
    assert parse_request(correction, "Short Film").action == "timing"
    assert fallback(correction) == {
        "timing_only": True, "requested_time": "10 tomorrow",
        "timing": {"status": "ready", "label": "10:00 a.m. ET"},
    }
    assert fallback("make it 3pm")["timing"]["status"] == "needs_date"
    assert fallback("Can we schedule that for 9 PM?")["timing"]["status"] == "late"
    assert fallback("8 AM is fine") == {"accept_proposal": True}
    assert fallback("8 AM is fine", None) == {"clarify_only": True}
    switch = fallback("Switch to Business Venture.")
    assert switch.competition == "Business Venture" and switch.names == [] and switch.continuation
