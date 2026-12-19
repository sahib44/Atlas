"""Fixed, fictional, optional provider smoke. No external call under default pytest."""
import getpass
import http.client
import json
import os
import sys

import pytest
from sqlalchemy import select

from mist.db import SessionLocal
from mist.models import User
from mist.outreach_dialogue import turn
from test_recruitment import competition, login, review, submit


class ProviderStop(Exception):
    pass


def decode(raw):
    candidate, = json.loads(raw)["candidates"]
    if candidate.get("finishReason") != "STOP":
        raise ValueError("incomplete candidate")
    return candidate["content"]["parts"]


def live_plan(body, key):
    conn = http.client.HTTPSConnection("generativelanguage.googleapis.com", timeout=20)
    try:
        conn.request("POST", "/v1beta/models/gemini-3.1-flash-lite:generateContent",
                     body=json.dumps(body).encode(),
                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
        response = conn.getresponse()
        if response.status != 200:
            raise ProviderStop(f"HTTP {response.status}")
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError("over limit")
        return decode(raw)
    except (OSError, http.client.HTTPException):
        raise ProviderStop("connection failed") from None
    finally:
        conn.close()


@pytest.mark.skipif(os.getenv("ATLAS_FICTIONAL_LIVE") != "1", reason="explicit synthetic live opt-in required")
def test_one_live_dialogue(client):
    assert sys.stdin.isatty(), "interactive input required"
    key = getpass.getpass("Gemini key (hidden; not saved): ")
    assert key and not key.isspace(), "no key entered"
    login(client, "chair")
    film = competition(client, "Short Film")
    for i, n in enumerate(("Sam Sample", "Jo Sample")):
        review(client, submit(client, film, name=n, address=f"fixture{i}@example.org"))
    outcomes = []
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "chair@example.com"))
        state = None
        for question, expected in [("Let's prep a first wave for Sam Sample for Short Film.", "Sam Sample"),
                                   ("Actually, just Jo Sample", "Jo Sample")]:
            try:
                state, view, rows = turn(db, user, question, state, lambda b: live_plan(b,key))
            except ProviderStop as error:
                pytest.fail(f"{error}; stopped, no retry. Completed {len(outcomes)}/2; passed {sum(outcomes)}.", pytrace=False)
            matched = next((r["matched"] for r in rows if r["name"] == "preview_outreach"), [])
            outcomes.append(view == "preview" and matched == [expected])
            print(f"turn {len(outcomes)}: {view}; {'OK' if outcomes[-1] else 'incorrect'}")
            if not outcomes[-1]:
                break
    assert outcomes == [True, True], f"Completed {len(outcomes)}/2; passed {sum(outcomes)}"


def test_decodes_native_calls():
    assert decode('{"candidates":[{"finishReason":"STOP","content":{"parts":[{"functionCall":{"name":"check_openings","args":{"competition":"Short Film"}}}]}}]}')[0]["functionCall"]["name"] == "check_openings"
    with pytest.raises(ValueError):
        decode('{"candidates":[{"finishReason":"MAX_TOKENS"}]}')
