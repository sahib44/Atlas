"""Exercise semantic extraction through Ask Atlas using only fake HTTPS and synthetic data."""
import json

import pytest

from mist import gemini_budget
from test_action_demo import reply
from test_atlas_intent import outreach_state
from test_demo_budget import FAKE_KEY, provider
from test_recruitment import competition, login, ok, review, submit


LATE = "Yo how about 9pm tonight?"


@pytest.fixture
def semantic(provider, monkeypatch, client):
    monkeypatch.setenv("MIST_GEMINI_SEMANTIC", "1")
    login(client, "chair")
    film = competition(client, "Short Film")
    review(client, submit(client, film, name="Sam Sample", address="sam-demo@example.org"))
    review(client, submit(client, film, name="Jo Sample", address="jo-demo@example.org"))
    return provider


def ask(client, question, competition="Short Film", candidates=(), pending=False):
    return ok(client.post("/api/recruitment/ask", json={
        "event_year": 2027, "question": question, "context_competition": competition,
        "context_candidates": list(candidates), "pending_morning": pending,
    }))


def respond(semantic, action, *, competition="", candidates=(), time=""):
    return reply(semantic, json.dumps({
        "action": action, "competition": competition, "candidates": list(candidates), "time": time,
    }))


def sent(semantic):
    semantic.return_value.request.assert_called_once()
    body = json.loads(semantic.return_value.request.call_args.kwargs["body"])
    assert "tools" not in body
    for private in ("Sam Sample", "Jo Sample", "Lila Sample", "@example.org", FAKE_KEY):
        assert private.casefold() not in str(body).casefold()
    return json.loads(body["contents"][0]["parts"][0]["text"])


def test_novel_timing_turn_keeps_literal_words_and_waits_for_confirmation(client, semantic):
    before = outreach_state()
    respond(semantic, "change_time", time="9pm tonight")
    result = ask(client, LATE, candidates=["candidate_b"])
    assert result["outreach_planner"] == "live"
    assert result["gemini_usage"]["used"] == 1
    payload = sent(semantic)
    assert payload["utterance"] == LATE.lower()
    assert payload["state"] == {
        "competition": "Short Film", "candidates": ["candidate_b"], "pending_morning": False,
    }
    assert result["timing_only"] and result["timing"]["status"] == "late"
    assert "tomorrow at 8 a.m. ET" in result["timing"]["proposal"]
    assert not result.get("accept_proposal")
    assert outreach_state() == before


def test_candidate_alias_is_resolved_locally(client, semantic):
    respond(semantic, "select_candidates", candidates=["candidate_a"])
    result = ask(client, "Actually pick Sam Sample", candidates=["candidate_a", "candidate_b"])
    assert sent(semantic)["utterance"] == "actually pick candidate_a"
    assert result["outreach_planner"] == "live"
    assert [item["name"] for item in result["matched"]] == ["Sam Sample"]


def test_missing_audience_never_implies_bulk(client, semantic):
    respond(semantic, "first_wave", competition="Short Film")
    result = ask(client, "Hey can we prep Short Film first waves?", competition=None)
    assert result["outreach_planner"] == "live"
    assert result["competition"] == "Short Film"
    assert result["needs_audience"] and not result["matched"]
    assert sent(semantic)["utterance"] == "hey can we prep short film first waves?"


def test_only_pending_proposal_can_be_confirmed(client, semantic):
    respond(semantic, "confirm_proposed_time")
    assert not ask(client, "yep sounds good").get("accept_proposal")
    assert ask(client, "yep sounds good", pending=True)["accept_proposal"]


@pytest.mark.parametrize(("question", "action", "args"), [
    ("Don't change it to 9pm tonight", "change_time", {"time": "9pm tonight"}),
    ("Prepare Group Projects first waves", "first_wave", {"competition": "Short Film"}),
    ("Actually pick Sam Sample", "select_candidates", {"candidates": ["candidate_b"]}),
    ("Actually pick Sam Sample", "approved_group", {}),
    ("Switch to Business Venture", "change_competition", {"competition": "Short Film"}),
    (LATE, "change_time", {"time": "4pm tomorrow"}),
    (LATE, "send", {}),
])
def test_model_cannot_override_local_scope(client, semantic, question, action, args):
    before = outreach_state()
    respond(semantic, action, **args)
    result = ask(client, question)
    assert not result.get("accept_proposal")
    assert result.get("requested_time") != "4pm tomorrow"
    if question.startswith("Don't"):
        assert not result.get("requested_time") and not result.get("timing")
    assert all(row["name"] == "Sam Sample" for row in result.get("matched", ()))
    if "Group Projects" in question:
        assert not result.get("competition")
    if question.startswith("Switch"):
        assert result.get("competition") != "Short Film"
    assert semantic.return_value.request.call_count <= 1
    assert outreach_state() == before


@pytest.mark.parametrize("question", [
    "Pick Lila Sample", "Invite lila@example.org", "choose candidate_a", "Call 555-0123",
])
def test_private_or_unrecognized_text_stays_local(client, semantic, question):
    ask(client, question)
    semantic.assert_not_called()
    assert gemini_budget.status()["used"] == 0


def test_provider_quota_stops_semantic_requests(client, semantic):
    response = respond(semantic, "change_time", time="9pm tonight")
    response.status = 429
    for question in (LATE, "just the approved judges"):
        result = ask(client, question)
        assert result["outreach_planner"] == "fallback"
        assert result["gemini_usage"]["used"] == 1
        assert result["gemini_usage"]["reason"] == "provider"
        response.status = 200
    semantic.return_value.request.assert_called_once()
    response.read.assert_not_called()


@pytest.mark.parametrize("question", [
    "lemme send some short film first waves",
    "lets send some short film first waves",
    "yo, could we put together short film first waves pls?!",
])
def test_free_order_transport(client, semantic, question):
    respond(semantic, "first_wave", competition="Short Film")
    assert ask(client, question, competition=None)["needs_audience"]
    assert sent(semantic)["utterance"] == question


@pytest.mark.parametrize(("question", "action", "args"), [
    ("make it 9 pm", "change_time", {"time": "9"}),
    ("leave Sam Sample out", "select_candidates", {"candidates": ["candidate_a"]}),
    ("Sam Sample or Jo Sample", "select_candidates", {"candidates": ["candidate_a"]}),
    ("what day is it?", "first_wave", {"competition": "Short Film"}),
    ("don't send the first waves", "first_wave", {}),
])
def test_unsafe_or_unrelated_edit(client, semantic, question, action, args):
    respond(semantic, action, **args)
    assert ask(client, question)["clarify_only"]
    sent(semantic)


@pytest.mark.parametrize(("prior", "question", "expected"), [
    ("3", "pm", "needs_date"), ("3pm", "tomorrow", "ready"),
])
def test_complete_clock_locally(client, semantic, prior, question, expected):
    respond(semantic, "change_time", time=question)
    result = ok(client.post("/api/recruitment/ask", json={
        "event_year": 2027, "question": question, "context_competition": "Short Film",
        "pending_clock": prior,
    }))
    assert result["timing"]["status"] == expected
    assert "pending_clock" not in sent(semantic)["state"]


def test_group_edit_resolves_only_locally(client, semantic):
    respond(semantic, "approved_group")
    result = ask(client, "current approved nominations")
    # The shared provider fixture also seeds Lila, who has no provider alias.
    assert sorted(row["name"] for row in result["matched"]) == ["Jo Sample", "Lila Sample", "Sam Sample"]
    sent(semantic)


@pytest.mark.parametrize("now_hour, expected", [(12, "ready"), (16, "past")])
def test_conversational_day_completes_pending_clock(client, semantic, monkeypatch, now_hour, expected):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from mist import semantic_demo

    monkeypatch.setattr(semantic_demo, "eastern_now", lambda: datetime(
        2027, 7, 20, now_hour, tzinfo=ZoneInfo("America/New_York")))
    before = outreach_state()
    body = dict(event_year=2027, context_competition="Short Film",
                context_candidates=["candidate_b", "candidate_a"])
    respond(semantic, "change_time", time="4pm")
    first = ok(client.post("/api/recruitment/ask", json={**body, "question": "alright how about like 4pm?"}))
    assert first["timing_only"] and first["timing"]["status"] == "needs_date"
    respond(semantic, "change_time", time="today")
    second = ok(client.post("/api/recruitment/ask", json={
        **body, "question": "lets do that for today please", "pending_clock": first["requested_time"]}))
    assert second["requested_time"] == "4pm today" and second["timing"]["status"] == expected
    if expected == "ready":
        assert second["timing"]["label"] == "4:00 p.m. ET"
    assert second["timing_only"] and "matched" not in second and "competition" not in second
    assert outreach_state() == before


@pytest.mark.parametrize(("prior", "question", "fragment", "expected"), [
    ("4pm today", "lets do tomorrow instead", "tomorrow", "4pm tomorrow"),
    ("4pm tomorrow", "actually how about 2pm?", "2pm", "2pm tomorrow"),
    ("4pm tomorrow", "actually 3pm friday", "3pm friday", "3pm friday"),
    ("4pm", "lets do that for tomorrow please", "today", None),
])
def test_time_corrections_are_scoped(client, semantic, prior, question, fragment, expected):
    respond(semantic, "change_time", time=fragment)
    result = ok(client.post("/api/recruitment/ask", json={
        "event_year": 2027, "question": question, "context_competition": "Short Film",
        "context_candidates": ["candidate_b", "candidate_a"], "pending_clock": prior}))
    assert result.get("requested_time") == expected
    assert result.get("timing_only") if expected else result.get("clarify_only")


@pytest.mark.parametrize("question,action,comp,aliases,expected", [
    ("whos for short film again?", "read_roster", "Short Film", [], "do you mean approved"),
    ("who is approved for short film", "read_approved", "Short Film", [], "Jo Sample"),
    ("who is confirmed for short film", "read_confirmed", "Short Film", [], "(0): none"),
    ("which judges are eligible for short film", "read_eligible", "Short Film", [], "Sam Sample"),
    ("how many slots are open for short film", "read_openings", "Short Film", [], "3 open"),
    ("have we contacted Jo Sample already", "read_history", "", ["candidate_b"], "No delivered first wave recorded for Jo Sample"),
    ("what templates do we send to new judges again?", "read_templates", "", [], "first-wave invitation templates"),
    ("who is approved for short film", "first_wave", "Short Film", [], "Which would you like"),
])
def test_readonly_questions(client, semantic, question, action, comp, aliases, expected):
    before = outreach_state()
    respond(semantic, action, competition=comp, candidates=aliases)
    answer = ask(client, question, candidates=["candidate_a"])
    assert expected in answer["read_answer"] and "matched" not in answer
    sent(semantic)
    assert outreach_state() == before


def ask_wave(client, question, context=None, pending=None):
    return ok(client.post("/api/recruitment/ask", json={"event_year": 2027, "question": question,
        "context_competition": context, "pending_first_wave": pending}))


def test_full_first_wave_with_missing_competition_retains_fields(client, semantic):
    before = outreach_state()
    respond(semantic, "first_wave", time="3pm tomorrow")
    first = ask_wave(client, "send first waves to current approved judges for 3pm tomorrow")
    assert first["pending_first_wave"] == {"audience": "approved", "candidates": [], "time": "3pm tomorrow"}
    picked = ask_wave(client, "Short Film", pending=first["pending_first_wave"])
    assert picked["competition"] == "Short Film"
    assert {"Jo Sample", "Sam Sample"} <= {x["name"] for x in picked["matched"]}
    assert picked["requested_time"] == "3pm tomorrow"
    assert picked["timing"] == {"status": "ready", "label": "3:00 p.m. ET"}
    assert outreach_state() == before
    sent(semantic)  # second turn is a local slot fill, not a second request


@pytest.mark.parametrize("when,status", [("9pm tomorrow", "late"), ("3 tomorrow", "ambiguous"), ("3pm", "needs_date")])
def test_combined_named_recipient_with_timing_rules(client, semantic, when, status):
    before = outreach_state()
    respond(semantic, "first_wave", competition="Short Film", candidates=["candidate_b"], time=when)
    out = ask_wave(client, f"prep a first wave for Jo Sample for Short Film at {when}")
    assert out["fresh_intent"]
    assert [x["name"] for x in out["matched"]] == ["Jo Sample"]
    assert out["timing"]["status"] == status
    assert outreach_state() == before


def test_negated_timing_never_creates_draft(client, semantic):
    respond(semantic, "first_wave", competition="Short Film", time="3pm tomorrow")
    assert ask_wave(client, "send Short Film first waves but not at 3pm tomorrow")["clarify_only"]


def test_new_request_does_not_inherit_pending_time(client, semantic):
    respond(semantic, "first_wave", competition="Short Film")
    pending = {"audience": "approved", "candidates": [], "time": "3pm tomorrow"}
    result = ask_wave(client, "prep a Short Film first wave", pending=pending)
    assert result["needs_audience"] and result["timing"] is None and result["fresh_intent"]
