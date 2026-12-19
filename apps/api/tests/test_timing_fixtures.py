from unittest.mock import Mock

from mist import atlas_gemini_demo, gemini_conversation_mock, timing_fixtures
from test_atlas_intent import outreach_state
from test_recruitment import login, ok


def test_closed_timing_plan_runs_first_only_in_opted_in_mock(client, monkeypatch):
    login(client, "chair")
    before = outreach_state()
    provider = Mock(wraps=timing_fixtures.mock_provider)
    monkeypatch.setattr(timing_fixtures, "mock_provider", provider)
    monkeypatch.setattr(atlas_gemini_demo, "mode", lambda db: "mock")
    monkeypatch.setattr(atlas_gemini_demo, "plan", Mock(side_effect=AssertionError("unexpected planner")))

    def ask(question, context="Short Film"):
        return ok(client.post("/api/recruitment/ask", json={
            "event_year": 2027, "question": question, "context_competition": context,
        }))

    monkeypatch.delenv("MIST_TIMING_FIXTURES", raising=False)
    assert ask("schedule for 3pm")["timing_only"]
    monkeypatch.setenv("MIST_TIMING_FIXTURES", "1")
    assert ask("Yes, 8 AM works", None) == {"clarify_only": True}
    assert ask("Don't schedule Jo Sample for 9 pm") == {"clarify_only": True}
    provider.assert_not_called()

    with monkeypatch.context() as scoped:
        scoped.setattr(gemini_conversation_mock, "mock_interpret", Mock(side_effect=AssertionError("fallback")))
        for text in ("schedule for 3pm", "make it 3 pm instead"):
            result = ask(text)
            assert set(result) == {"timing_only", "requested_time", "timing"}
            assert result["timing"]["status"] == "needs_date"
        assert ask("Can we schedule that for 9 PM?")["timing"]["status"] == "late"
        assert ask("Yes, 8 AM works") == {"accept_proposal": True}
        assert ask("make it 3 instead")["timing"]["status"] == "ambiguous"
        for text in ("make it 3pm or 4pm", "Don't schedule for 9 pm"):
            assert ask(text) == {"clarify_only": True}
    assert [call.args for call in provider.call_args_list] == [
        ("schedule_three",), ("replace_three",), ("late_evening",), ("confirm_morning",),
        ("missing_meridiem",), ("alternatives",), ("negated",),
    ]
    assert all(not call.kwargs for call in provider.call_args_list)

    for bad in ({"action": "confirm_proposed_time"}, {"action": "change_time", "time": "4pm"},
                {"action": "change_time", "time": "3pm", "send": True}):
        provider.return_value = bad
        assert ask("schedule for 3pm")["requested_time"] == "3pm"
        assert ask("Don't schedule for 9 pm") == {"clarify_only": True}
    provider.side_effect = TimeoutError()
    assert ask("make it 3 pm instead")["timing"]["status"] == "needs_date"
    assert outreach_state() == before
