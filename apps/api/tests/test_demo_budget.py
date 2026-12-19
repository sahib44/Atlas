"""Exercise Ask Atlas budget enforcement without opening a provider connection."""
import json
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from mist import atlas_gemini_demo as demo, gemini_budget
from test_atlas_intent import ask, outreach_state
from test_recruitment import competition, login, ok, review, submit


FAKE_KEY = "synthetic-test-token"
QUESTION = "Send Short Film first waves to Lila Sample at 8:13am tomorrow"


@pytest.fixture
def provider(client, monkeypatch, tmp_path):
    monkeypatch.setattr(gemini_budget, "PATH", str(tmp_path / "budget.sqlite3"))
    monkeypatch.setattr(gemini_budget, "_now", lambda: datetime(2027, 1, 2, 7, 58, tzinfo=timezone.utc))
    monkeypatch.setenv("MIST_GEMINI_DAILY", "2")
    monkeypatch.setenv("MIST_GEMINI_RPM", "10")
    monkeypatch.setenv("MIST_GEMINI_TPM", "200000")
    monkeypatch.setenv("GEMINI_API_KEY", FAKE_KEY)
    monkeypatch.setattr(demo, "mode", lambda db: "live")
    connection = Mock()
    monkeypatch.setattr(demo.http.client, "HTTPSConnection", connection)
    response = connection.return_value.getresponse.return_value
    response.status = 200
    parts = [{"functionCall": {"name": name, "args": {"competition": "Short Film"}}}
             for name in demo.SCHEMAS]
    response.read.return_value = json.dumps({"candidates": [
        {"finishReason": "STOP", "content": {"parts": parts}}
    ]}).encode()
    login(client, "chair")
    film = competition(client, "Short Film")
    review(client, submit(client, film, name="Lila Sample", address="lila@example.org"))
    return connection


def preview(client, planner, used, reason=None):
    data = ok(ask(client, QUESTION))
    assert data["outreach_planner"] == planner
    assert [item["name"] for item in data["matched"]] == ["Lila Sample"]
    usage = data["gemini_usage"]
    assert usage["used"] == used and usage["limit"] == 2
    assert usage.get("reason") == reason
    assert FAKE_KEY not in str(data)
    return data


def test_daily_limit_preserves_local_preview_and_privacy(client, provider, tmp_path):
    before = outreach_state()
    data = preview(client, "live", 1)
    preview(client, "live", 2, "daily")
    preview(client, "fallback", 2, "daily")
    assert provider.call_count == provider.return_value.request.call_count == 2
    for call in provider.return_value.request.call_args_list:
        body = json.loads(call.kwargs["body"])
        assert body["generationConfig"] == {"maxOutputTokens": 512, "candidateCount": 1}
        assert json.loads(body["contents"][0]["parts"][0]["text"]) == {
            "audience_kind": "named", "competition": "Short Film", "timing_requested": True,
        }
        for private in (FAKE_KEY, "Lila", "lila@example.org", "8:13", data["matched"][0]["id"]):
            assert private not in str(body)
            assert all(private.encode() not in path.read_bytes()
                       for path in tmp_path.rglob("*") if path.is_file())
    assert outreach_state() == before


def test_429_stops_subsequent_plans(client, provider, monkeypatch):
    response = provider.return_value.getresponse.return_value
    response.status = 429
    preview(client, "fallback", 1, "provider")
    response.status = 200
    preview(client, "fallback", 1, "provider")
    provider.return_value.request.assert_called_once()
    response.read.assert_not_called()
    monkeypatch.setattr(gemini_budget, "_now", lambda: datetime(2027, 1, 2, 8, tzinfo=timezone.utc))
    preview(client, "live", 1)


def test_timeout_is_charged_once(client, provider):
    provider.return_value.request.side_effect = TimeoutError(FAKE_KEY)
    preview(client, "fallback", 1)
    provider.return_value.request.assert_called_once()
    provider.return_value.request.side_effect = None
    preview(client, "live", 2, "daily")


def test_mock_never_spends_live_allowance(client, provider, monkeypatch):
    monkeypatch.setattr(demo, "mode", lambda db: "mock")
    data = ok(ask(client, QUESTION))
    assert data["outreach_planner"] == "mock"
    assert data["gemini_usage"]["used"] == 0
    provider.assert_not_called()
    monkeypatch.setattr(demo, "mode", lambda db: "live")
    preview(client, "live", 1)


def test_unavailable_ledger_fails_closed(client, provider, monkeypatch, tmp_path):
    monkeypatch.setattr(gemini_budget, "PATH", str(tmp_path / "missing" / "budget.sqlite3"))
    data = ok(ask(client, QUESTION))
    assert data["outreach_planner"] == "fallback"
    assert data["gemini_usage"]["reason"] == "unavailable"
    assert [item["name"] for item in data["matched"]] == ["Lila Sample"]
    provider.assert_not_called()


@pytest.mark.parametrize(("variable", "reason"), [("RPM", "minute"), ("TPM", "input")])
def test_rolling_limits_recover_without_retry(client, provider, monkeypatch, variable, reason):
    from mist.atlas_parser import parse_request
    encoded = demo.encode(demo.payload(parse_request(QUESTION)))
    monkeypatch.setenv("MIST_GEMINI_" + variable, str(1 if variable == "RPM" else demo.input_cost(encoded)))
    preview(client, "live", 1, reason)
    preview(client, "fallback", 1, reason)
    provider.return_value.request.assert_called_once()
    monkeypatch.setattr(gemini_budget, "_now", lambda: datetime(2027, 1, 2, 7, 59, tzinfo=timezone.utc))
    preview(client, "live", 2, "daily")


def test_oversize_input_never_dispatches_or_reserves(provider):
    with pytest.raises(ValueError, match="too large"):
        demo.live({"fixture": "x" * 12288})
    assert gemini_budget.status()["used"] == 0
    provider.assert_not_called()
