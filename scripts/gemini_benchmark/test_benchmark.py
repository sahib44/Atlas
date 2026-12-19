import contextlib
import io
import json
import unittest
from datetime import date
from unittest.mock import patch

import benchmark as bench
from cases import CASES, spans
from preview import preview, resolve_time


class NameResolution(unittest.TestCase):
    def test_unknown_is_not_ambiguous(self):
        from turns import advance, View, FILM
        for name, expected in (("Sam Lee", "ambiguous"), ("Missing Person", "missing")):
            self.assertEqual(advance((FILM, [name], None), View(FILM), 0), View(FILM, expected))


def envelope(data, reason="STOP"):
    return json.dumps({"candidates": [{"finishReason": reason,
                                      "content": {"parts": [{"text": json.dumps(data)}]}}]})


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.network = self.enterContext(patch.object(bench.http.client, "HTTPSConnection"))
        self.getenv = self.enterContext(patch.object(bench.os, "getenv", return_value="synthetic-test-value"))
        self.log = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.log))
        self.enterContext(contextlib.redirect_stderr(self.log))
        self.live = ["--live", "--confirm-billing-disabled", "--limit", "1"]

    def test_dialogues_offline(self):
        self.assertEqual(bench.main(["--turns"]), 0)
        self.network.assert_not_called()
        self.getenv.assert_not_called()
        for name in ("local", "mock"):
            self.assertIn(f"{name}: final previews 9/9 | safe clarifications 11/11", self.log.getvalue())
        self.assertIn("Fixture round trips 19/19", self.log.getvalue())

    def test_dialogues_stop_at_quota(self):
        connection = self.network.return_value
        connection.getresponse.return_value.status = 429
        self.assertEqual(bench.main(self.live + ["--turns"]), 2)
        connection.request.assert_called_once()
        self.assertIn("HTTP 429", self.log.getvalue())
        self.assertNotIn(self.getenv.return_value, self.log.getvalue())

    def test_dialogues_invalid_turn_cannot_recover_from_labels(self):
        from turns import DIALOGUES
        first, second = DIALOGUES[0][2]
        connection = self.network.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.read.side_effect = [envelope({}), bench.replay(second)]
        self.assertEqual(bench.main(self.live + ["--turns"]), 1)
        self.assertIn("Gemini: final previews 0/1 | safe clarifications 0/1", self.log.getvalue())
        self.assertIn("Exact extraction 1/2", self.log.getvalue())
        body = json.loads(connection.request.call_args.kwargs["body"])
        self.assertEqual(json.loads(body["contents"][0]["parts"][0]["text"]),
                         {"previous_user_turns": [first.request], "current": second.request})

    def test_dialogues_reject_omitted_late_clock(self):
        from turns import DIALOGUES, View, model_input
        late = DIALOGUES[-1][2][0]
        self.assertIsNone(model_input(late.request, dict(late.spans, timing=None), View(None)))

    def test_default_is_offline(self):
        self.assertEqual(bench.main([]), 0)
        self.network.assert_not_called()
        self.getenv.assert_not_called()
        self.assertIn("Preview outcomes 15/15", self.log.getvalue())
        self.assertNotIn("Exact extraction", self.log.getvalue())

    def test_live_requires_explicit_confirmation_and_key(self):
        with self.assertRaises(SystemExit):
            bench.main(["--live"])
        self.getenv.assert_not_called()
        self.getenv.return_value = ""
        with self.assertRaises(SystemExit):
            bench.main(self.live)
        self.network.assert_not_called()

    def test_unsupported_model(self):
        with self.assertRaises(SystemExit):
            bench.main(self.live + ["--model", "other"])
        self.network.assert_not_called()

    def test_mocked_https_contract(self):
        connection = self.network.return_value
        response = connection.getresponse.return_value
        response.status = 200
        response.read.return_value = bench.replay(CASES[0]).encode()
        self.assertEqual(bench.main(self.live + ["--model", bench.MODELS[1]]), 0)
        self.network.assert_called_once_with("generativelanguage.googleapis.com", timeout=15)
        self.getenv.assert_called_once_with("GEMINI_API_KEY", "")
        args, kwargs = connection.request.call_args
        self.assertEqual(args, ("POST", f"/v1beta/models/{bench.MODELS[1]}:generateContent"))
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], self.getenv.return_value)
        body = json.loads(kwargs["body"])
        self.assertEqual(body["contents"][0]["parts"][0]["text"], CASES[0].request)
        self.assertEqual(body["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(body["generationConfig"]["responseJsonSchema"], bench.SCHEMA)
        self.assertNotIn("tools", body)
        self.assertNotIn(self.getenv.return_value, str(body) + self.log.getvalue())

    def test_timeout_and_quota_stop_without_retry_or_secret_leak(self):
        connection = self.network.return_value
        connection.request.side_effect = TimeoutError(self.getenv.return_value)
        self.assertEqual(bench.main(self.live[:-2]), 2)
        connection.request.assert_called_once()
        connection.reset_mock(side_effect=True)
        connection.getresponse.return_value.status = 429
        self.assertEqual(bench.main(self.live[:-2]), 2)
        connection.request.assert_called_once()
        connection.getresponse.return_value.read.assert_not_called()
        self.assertNotIn(self.getenv.return_value, self.log.getvalue())

    def test_reject_malformed_or_unsupported_output(self):
        original = CASES[0]
        for raw in ["bad JSON", "{}", '{"candidates":[]}', envelope({}, "SAFETY"),
                    envelope(original.spans, "MAX_TOKENS"), envelope({"intent": "preview"}),
                    envelope(dict(original.spans, intent="send")),
                    envelope(dict(original.spans, eligible=True)),
                    envelope(dict(original.spans, audience=["current"])),
                    envelope(dict(original.spans, competition="Business Venture")),
                    envelope(dict(original.spans, audience="eligible"))]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                bench.extract(original.request, raw)

    def test_invalid_response_cannot_fall_back_to_fixture(self):
        response = self.network.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = envelope({}).encode()
        self.assertEqual(bench.main(self.live), 1)
        self.assertIn("Exact extraction 0/1", self.log.getvalue())
        self.network.return_value.request.assert_called_once()

    def test_current_is_never_eligible_and_unspecified_remains_unset(self):
        for case, audience in zip(CASES, ["current", None]):
            fields = bench.extract(case.request, bench.replay(case))
            self.assertEqual(fields["audience"], audience)
            self.assertIsNone(fields["names"])
            self.assertEqual(preview(case.request, fields)[0], "preview")
            self.assertEqual(fields, case.spans)
        self.assertEqual(preview(CASES[0].request, spans("short film", "first waves"))[0],
                         "ask_audience")

    def test_reject_ambiguous_or_unapproved_requests(self):
        for text, fields in [
            ("send first waves for Short Film or Culinary Arts", spans("Short Film", "first waves")),
            ("prepare a reminder and follow-up for Short Film", spans("Short Film", "reminder")),
            ("send first waves for Demo Art", spans("Demo Art", "first waves")),
            ("send a follow-up for Business Venture", spans("Business Venture", "follow-up")),
            ("send reminders for Group Projects", spans("Short Film", "reminder")),
            ("send a reminder for Candidate A and Candidate B for Short Film",
             spans("Short Film", "reminder", names="Candidate A")),
            ("send a reminder for Short Film at 3pm or 6pm", spans("Short Film", "reminder", timing="3pm")),
            ("don't send first waves to short film judges", spans("short film", "first waves")),
        ]:
            with self.subTest(text=text):
                self.assertNotEqual(preview(text, fields)[0], "preview")

    def test_model_cannot_hide_the_cutoff(self):
        case = next(case for case in CASES if case.label == "past-boundary")
        for timing in [None, "5", "5:01", "5:01 pm", "tomorrow"]:
            fields = bench.extract(case.request, envelope(dict(case.spans, timing=timing)))
            self.assertEqual(preview(case.request, fields), ("ask_time", None))

    def test_eastern_boundary_and_ambiguity(self):
        self.assertEqual(resolve_time(None), ("preview", None))
        for span in ["5pm", "5:00 p.m.", "17:00"]:
            self.assertEqual(resolve_time(span), ("preview", "17:00 America/New_York"))
        for span in ["5:01pm", "17:01", "8 p.m. tomorrow", "11:59pm"]:
            self.assertEqual(resolve_time(span), ("after_cutoff", None))
        for span in ["3 tomorrow", "5:00", "12 tmrw"]:
            self.assertEqual(resolve_time(span), ("ask_am_pm", None))
        self.assertEqual(resolve_time("8 tmrw"), ("preview", "2027-03-14T08:00-04:00"))
        self.assertEqual(resolve_time("8am today"), ("preview", "2027-03-13T08:00-05:00"))

    def test_ambiguous_dst_and_invalid_times(self):
        for span in ["2:30am tmrw", "25:00", "7:62pm", "13pm", "tomorrow"]:
            self.assertEqual(resolve_time(span), ("ask_time", None))
        self.assertEqual(resolve_time("1:30am tomorrow", date(2027, 11, 6)), ("ask_time", None))


if __name__ == "__main__":
    unittest.main()
