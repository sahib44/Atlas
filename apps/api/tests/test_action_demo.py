"""Action-mode requests against the isolated budget ledger and fake HTTPS provider."""
import json

import pytest

from mist import gemini_budget
from test_atlas_intent import outreach_state
from test_demo_budget import FAKE_KEY, provider
from test_recruitment import ok


TIME = "actually make it 10 tomorrow"


@pytest.fixture
def actions(provider, monkeypatch):
    # The shared provider fixture sets live mode, a fake key and a temporary ledger.
    monkeypatch.setenv("MIST_GEMINI_ACTIONS", "1")
    return provider


def ask(client, question):
    return ok(client.post("/api/recruitment/ask", json={
        "event_year": 2027, "context_competition": "Short Film", "question": question,
    }))


def reply(actions, text):
    response = actions.return_value.getresponse.return_value
    response.read.return_value = json.dumps({"candidates": [{
        "finishReason": "STOP", "content": {"parts": [{"text": text}]},
    }]}).encode()
    return response


@pytest.mark.parametrize(("question", "action", "value"), [
    (TIME, "change_time", "10 tomorrow"),
    ("8 AM is fine", "confirm_proposed_time", ""),
    ("Switch to Business Venture", "change_competition", "Business Venture"),
    ("current approved nominations", "approved_group", ""),
])
def test_single_request_and_local_resolution(client, actions, question, action, value):
    before = outreach_state()
    reply(actions, json.dumps({"action": action, "value": value}))
    result = ask(client, question)
    assert result["outreach_planner"] == "live"
    assert result["gemini_usage"]["used"] == 1
    actions.assert_called_once()
    actions.return_value.request.assert_called_once()
    body = json.loads(actions.return_value.request.call_args.kwargs["body"])
    assert "tools" not in body
    for private in (question, "Short Film", FAKE_KEY, "Lila Sample", "lila@example.org"):
        assert private not in str(body["contents"])
    if action == "change_time":
        assert result["timing_only"] and result["requested_time"] == value
        assert result["timing"]["status"] == "ready"
    elif action == "confirm_proposed_time":
        assert result["accept_proposal"]
    elif action == "change_competition":
        assert result["competition"] == value
        assert result["needs_audience"] and not result["matched"]
    else:
        assert result["competition"] == "Short Film"
        assert [row["name"] for row in result["matched"]] == ["Lila Sample"]
    assert outreach_state() == before


@pytest.mark.parametrize("text", [
    "invalid JSON",
    '{"action":"send","value":""}',
    '{"action":"approved_group","value":""}',
    '{"action":"change_time","value":"11 tomorrow"}',
    '{"action":"change_time","value":"10 tomorrow","schedule":true}',
])
def test_invalid_or_mismatched_action_cannot_change_scope(client, actions, text):
    before = outreach_state()
    reply(actions, text)
    result = ask(client, TIME)
    assert result["outreach_planner"] == "fallback"
    assert result["gemini_usage"]["used"] == 1
    assert result.get("requested_time") in (None, "10 tomorrow")
    assert not result.get("matched") and not result.get("accept_proposal")
    actions.return_value.request.assert_called_once()
    assert outreach_state() == before


def test_action_quota_blocks_later_requests(client, actions):
    response = reply(actions, '{"action":"change_time","value":"10 tomorrow"}')
    response.status = 429
    for question in (TIME, "current approved nominations"):
        result = ask(client, question)
        assert result["outreach_planner"] == "fallback"
        assert result["gemini_usage"]["used"] == 1
        assert result["gemini_usage"]["reason"] == "provider"
        response.status = 200
    actions.return_value.request.assert_called_once()
    response.read.assert_not_called()


def test_non_fixture_questions_never_contact_provider(client, actions):
    before = outreach_state()
    for question in ("What is the weather outside?", "Lila Sample",
                     "Actually make it 10 tomorrow for Lila Sample", "8 AM is fine, send now"):
        ask(client, question)
    actions.assert_not_called()
    assert gemini_budget.status()["used"] == 0
    assert outreach_state() == before


def test_local_clock_needs_day_and_never_calls_provider(client, actions):
    assert ask(client, "3pm")["timing"]["status"] == "needs_date"
    assert ask(client, "7am tomorrow")["timing"]["status"] == "unclear"
    actions.assert_not_called()


@pytest.mark.parametrize(("question", "action"), [
    ("current approved nominations", "approved_group"),
    ("8 AM is fine", "confirm_proposed_time"),
])
def test_argument_free_actions(client, actions, question, action):
    reply(actions, json.dumps({"action": action}))
    assert ask(client, question)["outreach_planner"] == "live"
    body = json.loads(actions.return_value.request.call_args.kwargs["body"])
    schema = body["generationConfig"]["responseJsonSchema"]
    assert schema["required"] == ["action"]
    assert "" in schema["properties"]["value"]["enum"]
    assert f'{{"action":"{action}","value":""}}' in body["systemInstruction"]["parts"][0]["text"]
    reply(actions, json.dumps({"action": action, "value": "Business Venture"}))
    result = ask(client, question)
    assert result["outreach_planner"] == "fallback"
    assert result.get("competition") != "Business Venture"


def test_casual_timing_is_local_and_preserves_scope(client, actions):
    before = outreach_state()
    for question in ("nah make it 9pm tonight", "make it 9 PM tonight", "Nah, make it 7:15 p.m. tonight"):
        edit = ask(client, question)
        assert edit["timing_only"] and edit["timing"]["status"] == "late"
        assert "tomorrow at 8 a.m. ET" in edit["timing"]["proposal"]
        assert "matched" not in edit
    assert ask(client, "yeah 8 am works") == {"accept_proposal": True}
    for question in ("make it 9 tonight", "make it 8 AM tonight", "don't make it 9pm tonight",
                     "yeah 8 am works or 9pm"):
        assert ask(client, question) == {"clarify_only": True}
    actions.assert_not_called()
    assert outreach_state() == before
