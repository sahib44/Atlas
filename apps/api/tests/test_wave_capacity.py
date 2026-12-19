from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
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
        check_preview(client, film, choices, confirmed=confirmed)
    assert ok(client.get("/api/outbox"))["total"] == 0


def test_overlapping_drafts_do_not_reserve_until_approved(client, film):
    choices = [approved(client, film, index) for index in range(2)]
    first, second = choices
    venture = competition(client, "Business Venture")
    other = approved(client, venture, "venture")
    check_preview(client, film, choices)
    request_id = str(uuid4())
    draft = ok(save(client, film, [first], request_id=request_id))
    assert ok(save(client, film, [first], request_id=request_id))["id"] == draft["id"]
    login(client, "competitions")
    other_draft = ok(save(client, film, choices))
    login(client, "chair")
    for item in (draft, other_draft):
        ok(client.post(f"/api/campaigns/{item['id']}/submit"))
    check_preview(client, film, choices)
    check_preview(client, venture, [other])
    ok(client.post(f"/api/campaigns/{draft['id']}/approve"))
    check_preview(client, film, [second], reserved=1)
    assert client.post(f"/api/campaigns/{other_draft['id']}/approve").status_code == 409
    ok(client.post(f"/api/campaigns/{draft['id']}/cancel"))
    check_preview(client, film, choices)
    ok(client.post(f"/api/campaigns/{other_draft['id']}/approve"))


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


def test_sent_is_advisory_but_blocks_duplicate_even_after_partial_cancel(client, film, monkeypatch):
    first, second = [approved(client, film, index) for index in range(2)]
    draft = ok(save(client, film, [first, second]))
    # Model a partially delivered campaign without queuing or sending email.
    with SessionLocal.begin() as db:
        recipient = db.scalar(select(Recipient).where(
            Recipient.campaign_id == UUID(draft["id"]), Recipient.judge_id == UUID(first["judge_id"])))
        recipient.status = "sent"
        sent = datetime.now(timezone.utc)
        recipient.sent_at = sent
    monkeypatch.setattr("mist.recruitment.now", lambda: sent + timedelta(days=5, hours=2))
    ok(client.post(f"/api/campaigns/{draft['id']}/cancel"))
    check_preview(client, film, [second])
    assert save(client, film, [first]).status_code == 409
    for index in range(2):
        confirm(client, approved(client, film, f"confirmed-{index}"))
    check_preview(client, film, [second], confirmed=2)
    ok(save(client, film, [second]))

    def history():
        return ok(client.post("/api/recruitment/first-wave", json={
            "competition": "Short Film", "names": [first["name"]],
        }))

    result = history()
    assert result["matched"] == [] and result["unresolved"] == [first["name"]]
    assert result["contacted_recipients"] == result["outstanding_invitations"] == [{
        "name": first["name"], "judge_id": first["judge_id"], "status": "sent",
        "age_days": 5, "unanswered": True,
    }]
    other = ok(ask(client, "Invite all eligible judges for Business Venture"))
    assert "outstanding_invitations" not in other
    respond(client, first, "declined")
    assert "outstanding_invitations" not in history()
    assert history()["contacted_recipients"][0]["status"] == "declined"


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
    ok(client.post(f"/api/campaigns/{replacement['id']}/submit"))
    ok(client.post(f"/api/campaigns/{replacement['id']}/approve"))
    login(client, "director")
    assert client.post(retry).status_code == 409
    ok(client.post(f"/api/campaigns/{replacement['id']}/cancel"))
    assert ok(client.post(retry))["status"] == "queued"
    check_preview(client, film, choices[3:], reserved=3)


def test_parallel_approvals_recheck_final_seat(client, film):
    choices = [approved(client, film, index) for index in range(4)]
    paths = []
    for choice in choices[:2]:
        draft = ok(save(client, film, [choice]))
        paths.append(f"/api/campaigns/{draft['id']}")
        ok(client.post(paths[-1] + "/submit"))
    for choice in choices[2:]:
        confirm(client, choice)
    ready = Barrier(2, timeout=10)

    def approve(path):
        with TestClient(app, headers={"X-MIST-Request": "1"}) as chair:
            login(chair, "chair")
            ready.wait()
            return chair.post(path + "/approve")

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(approve, paths))
    statuses = [response.status_code for response in responses]
    assert sorted(statuses) == [200, 409]
    loser = statuses.index(409)
    assert "first_wave_capacity" in responses[loser].text
    assert ok(client.get(paths[loser]))["status"] == "pending_approval"
    check_preview(client, film, [choices[loser]], confirmed=2, reserved=1)
    assert ok(client.get("/api/outbox"))["total"] == 0


def test_approval_rechecks_roster_without_truncating(client, film):
    choices = [approved(client, film, index) for index in range(2)]
    draft = ok(save(client, film, choices))
    path = f"/api/campaigns/{draft['id']}"
    ok(client.post(path + "/submit"))
    respond(client, choices[0], "declined")
    assert client.post(path + "/approve").status_code == 409
    saved = ok(client.get(path))
    assert saved["status"] == "pending_approval" and saved["recipient_count"] == 2
