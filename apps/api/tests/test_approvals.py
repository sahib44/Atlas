from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import select
from mist.db import SessionLocal
from mist.models import Ticket, TicketDraft, User
from test_managed_accounts import account_client, invite_and_activate, lead, managed
from test_recruitment import competition, draft as create_campaign, login, ok, review, submit
from test_ticket_approval_reuse import approval_path, draft as create_ticket_draft


def ticket(client):
    return ok(client.post("/api/tickets", json={
        "requester_name": "Fictional requester",
        "requester_email": "requester@example.org",
        "subject": "Submission deadline",
        "body": "When is the submission deadline?",
    }))


def approvals(client, **params):
    return ok(client.get("/api/approvals", params=params))


def submissions(client, **params):
    return ok(client.get("/api/submissions", params=params))


def by_id(page):
    return {item["id"]: item for item in page["items"]}


def test_lead_projection_and_managed_head_ownership(lead):
    with account_client() as group_head, account_client() as arts_head, account_client() as signed_out:
        group = invite_and_activate(lead, group_head, "group-projects", "fictional.group.head@getmistified.com")
        invite_and_activate(lead, arts_head, "arts", "fictional.arts.head@getmistified.com")
        arts = ok(arts_head.patch("/api/auth/me", json={"full_name": "Fictional Arts Head"}))
        assert signed_out.get("/api/approvals").status_code == 401
        assert signed_out.get("/api/submissions").status_code == 401
        assert group_head.get("/api/approvals").status_code == 403
        assert lead.get("/api/submissions").status_code == 403
        assert approvals(lead)["total"] == 0

        short_film = competition(group_head, "Short Film")
        photography = competition(group_head, "Photography")
        group_request = submit(group_head, short_film, name="Fictional Film Judge", address="film-judge@example.org")
        arts_request = submit(arts_head, photography, name="Fictional Photo Judge", address="photo-judge@example.org")
        campaign = ok(create_campaign(group_head, short_film, "unlinked-invitee@example.org"))
        cancelled_unsubmitted = ok(create_campaign(group_head, short_film, "never-submitted@example.org"))
        ok(group_head.post(f"/api/campaigns/{cancelled_unsubmitted['id']}/cancel"))
        campaign_path = f"/api/campaigns/{campaign['id']}"
        ok(arts_head.post(f"{campaign_path}/submit"))
        assert group_head.post(f"{campaign_path}/approve").status_code == 403

        record = ticket(group_head)
        ticket_path = f"/api/tickets/{record['id']}"
        reply = create_ticket_draft(group_head, ticket_path, kind="messages", body="The deadline is Friday.",
                                    target_status="resolved", resolution_note="Undisclosed resolution note")
        private = create_ticket_draft(group_head, ticket_path, body="Undisclosed private body",
                                      reply_subject="Undisclosed private subject")
        assert group_head.post(approval_path(ticket_path, reply)).status_code == 403

        expected = {group_request["id"], arts_request["id"], campaign["id"], reply["id"], private["id"]}
        page = approvals(lead)
        assert page["total"] == page["pending_count"] == page["total_all"] == len(expected)
        assert len(page["items"]) == len(by_id(page)) == len(expected)
        assert set(by_id(page)) == expected
        assert {item["id"] for item in approvals(lead, kind="judge")["items"]} == {group_request["id"], arts_request["id"]}
        assert {item["id"] for item in approvals(lead, kind="campaign")["items"]} == {campaign["id"]}
        assert {item["id"] for item in approvals(lead, kind="ticket")["items"]} == {reply["id"], private["id"]}
        assert approvals(lead, kind="judge")["pending_count"] == len(expected)
        older_judge = approvals(lead, kind="judge", page=2, page_size=1)["items"][0]
        anchored = approvals(lead, kind="judge", anchor=older_judge["id"], page_size=1)
        assert anchored["page"] == 2
        assert by_id(anchored).keys() == {older_judge["id"]}
        assert approvals(lead, kind="campaign", anchor=older_judge["id"], page_size=1)["page"] == 1

        group_page = submissions(group_head)
        assert group_page["department"] == "Group Projects"
        scoped = by_id(group_page)
        assert set(scoped) == expected - {arts_request["id"]}
        assert by_id(submissions(arts_head)).keys() == {arts_request["id"]}
        outside_anchor = submissions(group_head, kind="judge", anchor=arts_request["id"], page_size=1)
        assert outside_anchor["page"] == 1 and by_id(outside_anchor).keys() == {group_request["id"]}
        assert scoped[group_request["id"]]["competition"] == "Short Film"
        assert scoped[group_request["id"]]["submitter"] == group["full_name"]
        assert scoped[group_request["id"]]["href"] == f"/recruitment?event_year=2027&candidate={group_request['id']}"
        assert scoped[campaign["id"]]["href"] == f"/campaigns/{campaign['id']}"
        assert scoped[campaign["id"]]["context"] == "Judge invitation · Recipients: 1"
        for campaign_item in (scoped[campaign["id"]], by_id(page)[campaign["id"]]):
            assert campaign_item["submitter"] == arts["full_name"]
            assert campaign_item["department"] == "Arts"
            assert campaign_item["competition"] == "Short Film"
        assert scoped[reply["id"]]["href"] == f"/tickets/{record['id']}?draft={reply['id']}"
        assert scoped[reply["id"]]["summary"] == "The deadline is Friday."
        assert scoped[private["id"]]["department"] == "Group Projects"
        assert scoped[private["id"]]["summary"] == "Open the ticket to review this private draft."
        assert "Undisclosed" not in str(page) and "Undisclosed" not in str(group_page)
        assert "requester@example.org" not in str(page)
        assert cancelled_unsubmitted["id"] not in scoped

        assert ok(lead.get("/api/notifications"))["unread_count"] > 0
        ok(lead.post("/api/notifications/read-all"))
        assert ok(lead.get("/api/notifications"))["unread_count"] == 0
        assert approvals(lead)["pending_count"] == len(expected)
        assert submissions(group_head)["pending_count"] == len(scoped)

        review(lead, group_request)
        review(lead, arts_request, decision="rejected")
        ok(lead.post(f"{campaign_path}/approve"))
        ok(lead.post(approval_path(ticket_path, reply)))
        assert approvals(lead)["pending_count"] == 1
        assert set(by_id(approvals(lead))) == {private["id"]}
        after = by_id(submissions(group_head))
        for approved in (group_request, campaign, reply):
            assert after[approved["id"]]["status"] == "approved"
        assert by_id(submissions(arts_head))[arts_request["id"]]["status"] == "rejected"
        assert ok(lead.get(campaign_path))["status"] == "approved"
        assert ok(lead.get("/api/outbox", params={"campaign_id": campaign["id"]}))["total"] == 0


def test_stale_draft_and_paginated_result(client):
    login(client, "competitions")
    record = ticket(client)
    created = create_ticket_draft(client, f"/api/tickets/{record['id']}", kind="messages")
    with SessionLocal.begin() as db:
        db.get(Ticket, UUID(record["id"])).version += 1
    result = submissions(client)
    assert result["pending_count"] == 0
    assert by_id(result)[created["id"]]["status"] == "superseded"
    assert submissions(client, kind="judge")["items"] == []
    overflow = submissions(client, page=2, page_size=1)
    assert overflow["items"] == [] and overflow["total"] == overflow["total_all"] == 1
    login(client, "chair")
    assert approvals(client)["items"] == []
    assert client.get("/api/approvals", params={"kind": "unknown"}).status_code == 422
    login(client, "director")
    assert client.get("/api/approvals").status_code == 403
    assert client.get("/api/submissions").status_code == 403


def test_requested_older_ticket_draft_uses_original_scope(client):
    login(client, "competitions")
    current = ticket(client)
    ticket_path = f"/api/tickets/{current['id']}"
    older = create_ticket_draft(client, ticket_path, body="Older draft from the signed-in organizer.")
    other_ticket = ticket(client)
    outside_id = create_ticket_draft(client, f"/api/tickets/{other_ticket['id']}")["id"]
    with SessionLocal.begin() as db:
        prior = db.get(TicketDraft, UUID(older["id"]))
        prior.status = "superseded"
        next_time = prior.created_at + timedelta(seconds=1)
        for index in range(100):
            db.add(TicketDraft(
                ticket_id=prior.ticket_id, created_by=prior.created_by, kind="notes",
                status="superseded", body=f"Newer draft {index}", base_version=prior.base_version,
                request_id=uuid4(), created_at=next_time,
            ))
        director_id = db.scalar(select(User.id).where(User.role == "director"))
        private = TicketDraft(
            ticket_id=prior.ticket_id, created_by=director_id, kind="notes", status="superseded",
            body="Another author's private draft", base_version=prior.base_version,
            request_id=uuid4(), created_at=prior.created_at - timedelta(seconds=1),
        )
        db.add(private)
        db.flush()
        private_id = str(private.id)

    path = f"{ticket_path}/drafts"
    latest = ok(client.get(path))
    assert latest["total"] == 101 and len(latest["items"]) == 100
    assert older["id"] not in by_id(latest)
    expanded = ok(client.get(path, params={"draft_id": older["id"]}))
    assert len(expanded["items"]) == 101 and expanded["items"][:100] == latest["items"]
    assert by_id(expanded)[older["id"]]["body"] == older["body"]
    assert ok(client.get(path, params={"draft_id": latest["items"][0]["id"]})) == latest
    for inaccessible in (private_id, outside_id, str(uuid4())):
        assert ok(client.get(path, params={"draft_id": inaccessible})) == latest

    login(client, "chair")
    chair_page = ok(client.get(path, params={"draft_id": private_id}))
    assert len(chair_page["items"]) == 101
    assert private_id in by_id(chair_page)
    assert outside_id not in by_id(ok(client.get(path, params={"draft_id": outside_id})))
