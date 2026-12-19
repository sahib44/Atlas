from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from sqlalchemy import select

from mist.db import SessionLocal
from mist.main import app
from mist.models import Outbound, Recipient
from test_atlas_intent import ask
from test_directory_email import set_do_not_contact
from test_recruitment import competition, login, ok, respond, review, submit


@pytest.fixture
def film(client):
    login(client, "chair")
    return competition(client, "Short Film")


def approved(client, target, label):
    name = f"Sample Judge {label}"
    record = submit(client, target, name=name, address=f"wave-{label}@example.org")
    return {**review(client, record), "name": name}


def confirm(client, record):
    respond(client, record, "accepted")
    ok(client.post(f"/api/recruitment/{record['id']}/confirm"))


def check_preview(client, target, choices, *, confirmed=0, reserved=0):
    result = ok(ask(client, f"Invite all eligible judges for {target['name']}"))
    assert result["competition_id"] == target["id"]
    assert result["confirmed_count"] == confirmed
    assert result["reserved_count"] == reserved
    assert result["available_slots"] == 3 - confirmed - reserved
    assert sorted(item["id"] for item in result["matched"]) == sorted(row["judge_id"] for row in choices)


def save(client, target, choices, *, first_wave=True, request_id=None):
    payload = {
        "name": "Sample campaign", "subject_template": "Invitation", "body_template": "Hello",
        "pilot_competition_id": target["id"], "judge_ids": [row["judge_id"] for row in choices],
        "request_id": request_id or str(uuid4()),
    }
    if first_wave:
        payload["first_wave_names"] = [row["name"] for row in choices]
    return client.post("/api/campaigns", json=payload)


@pytest.mark.parametrize(("confirmed", "eligible"), [(0, 4), (2, 3), (3, 1)])
def test_all_choices_visible_but_excess_draft_rejected_atomically(client, film, confirmed, eligible):
    for index in range(confirmed):
        confirm(client, approved(client, film, f"confirmed-{index}"))
    choices = [approved(client, film, index) for index in range(eligible)]
    check_preview(client, film, choices, confirmed=confirmed)
    assert save(client, film, choices).status_code == 409
    assert ok(client.get("/api/campaigns"))["total"] == 0

    # The same competition and nominees are still valid for ordinary campaigns.
    assert ok(save(client, film, choices, first_wave=False))["recipient_count"] == eligible
    check_preview(client, film, choices, confirmed=confirmed)
    slots = 3 - confirmed
    if slots:
        selected = choices[-slots:]
        draft = ok(save(client, film, selected))
        assert draft["status"] == "draft" and draft["recipient_count"] == slots
        recipients = ok(client.get(f"/api/campaigns/{draft['id']}/preview"))["items"]
        assert {item["judge_id"] for item in recipients} == {row["judge_id"] for row in selected}
        check_preview(client, film, choices[:-slots], confirmed=confirmed, reserved=slots)
    assert ok(client.get("/api/outbox"))["total"] == 0


def test_reserved_judges_block_overlapping_draft_until_cancelled(client, film):
    choices = [approved(client, film, index) for index in range(2)]
    first, second = choices
    venture = competition(client, "Business Venture")
    other = approved(client, venture, "venture")
    check_preview(client, film, choices)
    request_id = str(uuid4())
    draft = ok(save(client, film, [first], request_id=request_id))
    assert ok(save(client, film, [first], request_id=request_id))["id"] == draft["id"]
    login(client, "competitions")
    assert save(client, film, choices).status_code == 409
    check_preview(client, film, [second], reserved=1)
    check_preview(client, venture, [other])
    ok(client.post(f"/api/campaigns/{draft['id']}/cancel"))
    check_preview(client, film, choices)
    assert ok(save(client, film, choices))["recipient_count"] == 2


def test_confirmation_replaces_reservation_and_ineligible_recipients_release_theirs(client, film):
    confirmed, declined, suppressed, spare = [approved(client, film, index) for index in range(4)]
    draft = ok(save(client, film, [confirmed, declined, suppressed]))
    ok(client.post(f"/api/campaigns/{draft['id']}/submit"))
    ok(client.post(f"/api/campaigns/{draft['id']}/approve"))
    check_preview(client, film, [spare], reserved=3)
    confirm(client, confirmed)
    check_preview(client, film, [spare], confirmed=1, reserved=2)
    respond(client, declined, "declined")
    check_preview(client, film, [spare], confirmed=1, reserved=1)
    judge = ok(client.get(f"/api/judges/{suppressed['judge_id']}"))
    set_do_not_contact(client, judge, True)
    check_preview(client, film, [spare], confirmed=1)
    ok(save(client, film, [spare]))
    assert ok(client.get("/api/outbox"))["total"] == 0


def test_concurrent_different_drafts_cannot_both_claim_final_seat(client, film):
    for index in range(2):
        confirm(client, approved(client, film, index))
    choices = [approved(client, film, index) for index in (2, 3)]
    check_preview(client, film, choices, confirmed=2)
    ready = Barrier(2, timeout=10)

    def create(record):
        with TestClient(app, headers={"X-MIST-Request": "1"}) as organizer:
            login(organizer, "competitions")
            ready.wait()
            return save(organizer, film, [record]).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(create, choices))
    assert sorted(statuses) == [200, 409]
    assert ok(client.get("/api/campaigns"))["total"] == 1
    check_preview(client, film, [choices[statuses.index(409)]], confirmed=2, reserved=1)


def test_cancelling_unsent_remainder_does_not_retract_an_invitation(client, film):
    first, second = [approved(client, film, index) for index in range(2)]
    draft = ok(save(client, film, [first, second]))
    # Model a partially delivered campaign without queuing or sending email.
    with SessionLocal.begin() as db:
        recipient = db.scalar(select(Recipient).where(
            Recipient.campaign_id == UUID(draft["id"]), Recipient.judge_id == UUID(first["judge_id"])))
        recipient.status = "sent"
    ok(client.post(f"/api/campaigns/{draft['id']}/cancel"))
    check_preview(client, film, [second], reserved=1)


def test_queue_rechecks_the_remaining_seats_even_after_approval(client, film):
    choices = [approved(client, film, index) for index in range(4)]
    draft = ok(save(client, film, choices[:3]))
    path = f"/api/campaigns/{draft['id']}"
    ok(client.post(path + "/submit"))
    ok(client.post(path + "/approve"))
    confirm(client, choices[3])
    assert client.post(path + "/queue").status_code == 409
    assert ok(client.get("/api/outbox"))["total"] == 0


def test_retry_must_count_siblings_and_new_reservations(client, film):
    choices = [approved(client, film, index) for index in range(4)]
    draft = ok(save(client, film, choices[:3]))
    path = f"/api/campaigns/{draft['id']}"
    for action in ("submit", "approve", "queue"):
        ok(client.post(f"{path}/{action}"))
    # Simulate a failure in the test database. No worker or external provider.
    with SessionLocal.begin() as db:
        job = db.scalar(select(Outbound))
        job.status = "failed"
        db.get(Recipient, job.related_campaign_recipient_id).status = "failed"
        retry = f"/api/outbox/{job.id}/retry"
    replacement = ok(save(client, film, choices[3:]))
    login(client, "director")
    assert client.post(retry).status_code == 409
    ok(client.post(f"/api/campaigns/{replacement['id']}/cancel"))
    assert ok(client.post(retry))["status"] == "queued"
    check_preview(client, film, choices[3:], reserved=3)
