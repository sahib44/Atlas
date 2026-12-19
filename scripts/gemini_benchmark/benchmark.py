"""Run with python3 scripts/gemini_benchmark/benchmark.py. Offline unless explicitly enabled."""

import argparse
import http.client
import json
import os
import statistics
import time

from cases import CASES
from preview import preview

MODELS = ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite")
HOST = "generativelanguage.googleapis.com"
TIMEOUT = 15
FIELDS = ("competition", "category", "email_type", "audience", "names", "timing")
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "intent": {"type": "string", "enum": ["preview", "unsupported"]},
        **{k: {"type": ["string", "null"]} for k in FIELDS},
    },
    "required": ["intent", *FIELDS],
}
INSTRUCTION = """Extract judge outreach requests only. Send, prepare, draft or load means preview.
For negated or unrelated requests use unsupported with all spans null.
Copy each span verbatim from the request, preserving case and punctuation. Missing means null.
Competition is the event name only. Group Projects is a category, never a competition.
Email type is just the stated first wave, follow-up or reminder phrase, including plural endings.
Audience is only the qualifier such as current, eligible, uncontacted or who haven't replied.
Judges alone specifies no audience. Names is a single span including all named labels and separators.
Timing includes the entire clock, meridiem and relative day as written, omitting leading at or for.
Never infer eligibility, fill gaps, compute dates, write an email or perform an action."""


def payload(question):
    return {
        "systemInstruction": {"parts": [{"text": INSTRUCTION}]},
        "contents": [{"role": "user", "parts": [{"text": question}]}],
        "generationConfig": {
            "responseMimeType": "application/json", "responseJsonSchema": SCHEMA,
            "maxOutputTokens": 1024,
        },
    }


class RequestFailed(Exception):
    pass


def generate(model, key, body):
    # One direct HTTPS POST. Do not follow redirects, retry or include the key in URLs.
    connection = http.client.HTTPSConnection(HOST, timeout=TIMEOUT)
    try:
        connection.request("POST", f"/v1beta/models/{model}:generateContent",
                           body=json.dumps(body).encode(),
                           headers={"Content-Type": "application/json", "x-goog-api-key": key})
        response = connection.getresponse()
        if response.status != 200:
            raise RequestFailed(f"HTTP {response.status}")
        return response.read(65536)
    except (OSError, http.client.HTTPException, ValueError):
        raise RequestFailed("connection failed or timed out") from None
    finally:
        connection.close()


def replay(case):
    # Replay labeled spans in the same envelope. This cannot measure model accuracy.
    part = {"text": json.dumps(case.spans)}
    return json.dumps({"candidates": [{"finishReason": "STOP", "content": {"parts": [part]}}]})


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def extract(question, raw):
    try:
        candidate, = json.loads(raw, object_pairs_hook=unique_keys)["candidates"]
        part, = candidate["content"]["parts"]
        if (candidate["finishReason"] != "STOP" or not isinstance(part, dict)
                or part.get("thought") or "functionCall" in part or not isinstance(part.get("text"), str)):
            raise ValueError
        data = json.loads(part["text"], object_pairs_hook=unique_keys)
        if (not isinstance(data, dict) or set(data) != set(SCHEMA["required"])
                or data["intent"] not in ("preview", "unsupported")):
            raise ValueError
        for field in FIELDS:
            value = data[field]
            if value is not None and (not isinstance(value, str) or not value.strip()
                                      or value not in question or data["intent"] == "unsupported"):
                raise ValueError
        return data
    except (TypeError, KeyError, ValueError, AttributeError, RecursionError):
        raise ValueError("invalid response, schema or source span") from None


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--model", choices=MODELS, default=MODELS[0])
    parser.add_argument("--limit", type=int, choices=range(1, len(CASES) + 1), default=len(CASES))
    parser.add_argument("--live", action="store_true", help="Send fixed synthetic cases to Google")
    parser.add_argument("--confirm-billing-disabled", action="store_true",
                        help="Attest that billing is disabled on the AI Studio project for this key")
    options = parser.parse_args(args)
    if options.live:
        if not options.confirm_billing_disabled:
            parser.error("Live runs require --confirm-billing-disabled")
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key or not key.isascii() or not key.isprintable():
            parser.error("Set GEMINI_API_KEY in the local environment")
    cases = CASES[:options.limit]
    mode = "LIVE" if options.live else "MOCK (label replay, no model score)"
    print(f"{mode} | {options.model} | America/New_York | {len(cases)} cases")
    exact = correct = 0
    durations = []
    for case in cases:
        body = payload(case.request)
        start = time.perf_counter()
        try:
            raw = generate(options.model, key, body) if options.live else replay(case)
        except RequestFailed as error:
            print(f"{case.label}: {error}. Stopped without retry.")
            return 2
        durations.append(time.perf_counter() - start)
        try:
            fields = extract(case.request, raw)
        except ValueError:
            print(f"{case.label}: invalid structured output")
            continue
        mismatches = [k for k in fields if fields[k] != case.spans[k]]
        exact += not mismatches
        outcome, local = preview(case.request, fields)
        expected = f"2027-03-14T{case.eastern_time}-04:00" if case.eastern_time else None
        passed = (outcome, local) == (case.outcome, expected)
        correct += passed
        status = "OK" if passed else "WRONG PREVIEW"
        if mismatches:
            status += " | mismatched fields: " + ", ".join(mismatches)
        print(case.label, outcome, local or "-", status)
    print(f"Preview outcomes {correct}/{len(cases)}")
    if options.live:
        print(f"Exact extraction {exact}/{len(cases)} | median request {statistics.median(durations):.3f}s")
    else:
        print(f"Fixture round trips {exact}/{len(cases)} | 0 network requests")
    return 0 if exact == correct == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
