from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from mist.db import SessionLocal
from mist.main import app
from mist.models import Judge
from mist.worker import run_once
from test_directory_email import create_judge
from test_recruitment import competition, coverage, draft, login, ok, respond, review, submit


def finalize(client, record, status, request_id=None):
    return client.post(f"/api/recruitment/{record['id']}/finalize-response", json={
        "status": status, "version": record["updated_at"], "request_id": str(request_id or uuid4()),
    })


def outbox(client, term):
    return ok(client.get("/api/outbox", params={"q": term}))["items"]


@pytest.mark.parametrize(("status", "thanks"), [
    ("accepted", "Thank you for agreeing"),
    ("declined", "Thank you for replying and considering"),
])
def test_finalized_response_queues_one_acknowledgement(client, status, thanks):
    address = "fictional-response-judge@example.org"
    login(client, "chair")
    target = competition(client)
    nomination = submit(client, target, address=address)
    assert finalize(client, nomination, status).status_code == 409
    assert not outbox(client, address)
    approved = review(client, nomination)

    login(client, "competitions")
    request_id = uuid4()
    result = ok(finalize(client, approved, status, request_id))
    assert result["status"] == status and result["message_status"] == "queued"
    assert ok(finalize(client, approved, status, request_id))["message_id"] == result["message_id"]
    other = "declined" if status == "accepted" else "accepted"
    assert finalize(client, approved, other, request_id).status_code == 409
    assert finalize(client, approved, status).status_code == 409
    [queued] = outbox(client, address)
    assert queued["recipient_email"] == address and queued["provider"] == "mock"
    assert thanks in queued["body_text"] and target["name"] in queued["body_text"]
    saved = ok(client.get(f"/api/recruitment/{nomination['id']}"))
    assert saved["status"] == status
    if status == "accepted":
        assert result["assignment_id"] and coverage(client, target) == 1
        assert saved["stage"] == "confirmed" and "next steps" in queued["body_text"]
    else:
        assert result["assignment_id"] is None and coverage(client, target) == 0
        assert saved["archive_status"] == "declined"
        assert "declined outreach" in draft(client, target, address).text
    assert run_once("judge-response")
    [sent] = outbox(client, address)
    assert sent["status"] == "sent" and sent["provider_message_id"].startswith("mock-")
    assert ok(finalize(client, approved, status, request_id))["message_status"] == "sent"


def test_concurrent_confirmation_and_retry_create_one_slot_and_message(client):
    login(client, "chair")
    target = competition(client)
    address = "fictional-concurrent-judge@example.org"
    approved = review(client, submit(client, target, address=address))
    request_id = uuid4()

    def confirm():
        with TestClient(app, headers={"X-MIST-Request": "1"}) as organizer:
            login(organizer, "competitions")
            return ok(finalize(organizer, approved, "accepted", request_id))

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(confirm)
        second = pool.submit(confirm)
        assert first.result() == second.result()
    assert len(outbox(client, address)) == coverage(client, target) == 1


def test_full_assignment_rolls_back_acceptance_and_mail(client):
    login(client, "chair")
    target = competition(client)
    for index in range(3):
        record = review(client, submit(client, target, name=f"Fixture judge {index}", address=f"fixture-{index}@example.org"))
        respond(client, record, "accepted")
        ok(client.post(f"/api/recruitment/{record['id']}/confirm"))
    address = "fictional-extra-judge@example.org"
    record = review(client, submit(client, target, address=address))
    failed = finalize(client, record, "accepted")
    assert failed.status_code == 409 and failed.json()["detail"]["code"] == "competition_full"
    assert ok(client.get(f"/api/recruitment/{record['id']}"))["status"] == "to_contact"
    assert not outbox(client, address) and coverage(client, target) == 3


@pytest.mark.parametrize(("blocked", "outcome"), [("dnc", "cancelled"), ("no_address", "no_address")])
def test_ineligible_recipient_does_not_block_saving_a_response(client, blocked, outcome):
    login(client, "chair")
    record = review(client, submit(client, competition(client), name="Fictional Judge"))
    with SessionLocal.begin() as db:
        judge = db.get(Judge, UUID(record["judge_id"]))
        if blocked == "dnc":
            judge.do_not_contact = True
        else:
            judge.primary_email = ""
    result = ok(finalize(client, record, "declined"))
    assert result["message_status"] == outcome
    [message] = outbox(client, "Thank you for considering")
    assert message["status"] == "cancelled"
    assert message["last_error"] == ("Do not contact" if blocked == "dnc" else "No valid judge email address")
    assert ok(client.get(f"/api/recruitment/{record['id']}"))["archive_status"] == "declined"


@pytest.mark.parametrize(("change", "reason"), [
    ("dnc", "Do not contact"), ("address", "Judge email address changed"), ("reopen", "Judge response changed"),
])
def test_worker_rechecks_queued_acknowledgement(client, change, reason):
    login(client, "chair")
    address = "fictional-queued-judge@example.org"
    record = review(client, submit(client, competition(client), address=address))
    assert ok(finalize(client, record, "declined"))["message_status"] == "queued"
    if change == "reopen":
        ok(client.post(f"/api/recruitment/{record['id']}/reopen"))
    else:
        with SessionLocal.begin() as db:
            judge = db.get(Judge, UUID(record["judge_id"]))
            if change == "dnc":
                judge.do_not_contact = True
            else:
                judge.primary_email = "replacement-fixture@example.org"
    assert run_once("judge-response-safety")
    [message] = outbox(client, address)
    assert message["status"] == "cancelled" and message["last_error"] == reason
    assert message["provider_message_id"] is None


def test_acknowledgement_forwards_keep_outreach_suppression(client):
    login(client, "chair")
    address = "fictional-forward-source@example.org"
    record = review(client, submit(client, competition(client), address=address))
    original = ok(finalize(client, record, "declined"))
    assert run_once("judge-response-forward")
    destination = "fictional-forward-destination@example.org"
    target = create_judge(client, "Fictional Forward Destination", destination)
    forward_path = f"/api/outbox/{original['message_id']}/forward"
    ok(client.post(forward_path, json={"recipient_email": destination, "request_id": str(uuid4())}))
    with SessionLocal.begin() as db:
        db.get(Judge, UUID(target["id"])).do_not_contact = True
    assert run_once("judge-response-forward")
    [queued_forward] = outbox(client, destination)
    assert queued_forward["status"] == "cancelled" and queued_forward["last_error"] == "Do not contact"
    assert client.post(forward_path, json={
        "recipient_email": destination, "request_id": str(uuid4()),
    }).status_code == 409
    assert all(message["status"] == "cancelled" for message in outbox(client, destination))
