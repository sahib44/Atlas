import os

from fastapi.testclient import TestClient

from mist.main import app


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def sign_in(client, account):
    client.headers["X-MIST-Request"] = "1"
    return ok(client.post("/api/auth/login", json={
        "email": f"{account}@example.com",
        "password": os.environ["SEED_PASSWORD"],
    }))


def test_shared_bell_reads_are_individual_and_leave_ticket_indicators_intact(client):
    sign_in(client, "competitions")
    with TestClient(app) as chair:
        sign_in(chair, "chair")
        initial = ok(client.post("/api/tickets", json={
            "requester_name": "Sample Requester",
            "requester_email": "sample-requester@example.org",
            "subject": "Sample question",
            "body": "Is the sample competition open?",
        }))
        notification = ok(chair.get("/api/notifications"))["items"][0]
        path = f"/api/notifications/{notification['id']}/read"
        ok(chair.post(path))
        ok(chair.post(path))
        assert ok(chair.get("/api/notifications"))["unread_count"] == 0
        assert ok(client.get("/api/notifications"))["unread_count"] == 1
        ok(client.post("/api/notifications/read-all"))
        assert ok(client.get("/api/notifications"))["unread_count"] == 0
        ticket = ok(client.get("/api/tickets"))["items"][0]
        assert (ticket["id"], ticket["status"], ticket["unread"]) == (initial["id"], "new", True)


def test_campaign_notifications_use_existing_roles_and_leave_decisions_and_delivery_separate(client):
    sign_in(client, "competitions")
    with TestClient(app) as chair, TestClient(app) as director:
        sign_in(chair, "chair")
        sign_in(director, "director")
        campaign = ok(client.post("/api/campaigns", json={
            "name": "Sample Short Film invitations",
            "subject_template": "Sample invitation",
            "body_template": "Would you be available to judge?",
            "recipients": [{"email": "fictional-judge@example.org"}],
        }))
        campaign_path = f"/api/campaigns/{campaign['id']}"
        ok(client.post(f"{campaign_path}/submit"))
        assert client.post(f"{campaign_path}/submit").status_code == 400
        alerts = ok(chair.get("/api/notifications"))
        assert alerts["unread_count"] == 1
        alert, = alerts["items"]
        assert (alert["kind"], alert["body"], alert["href"]) == (
            "campaign_approval_requested", "Sample Short Film invitations", f"/campaigns/{campaign['id']}",
        )
        assert client.post(f"/api/notifications/{alert['id']}/read").status_code == 404
        assert director.post(f"/api/notifications/{alert['id']}/read").status_code == 404
        assert not ok(client.get("/api/notifications"))["items"]
        assert not ok(director.get("/api/notifications"))["items"]

        ok(chair.post("/api/notifications/read-all"))
        assert ok(chair.get("/api/notifications"))["unread_count"] == 0
        assert ok(chair.get(campaign_path))["status"] == "pending_approval"
        assert ok(chair.get("/api/outbox"))["total"] == 0
        assert client.post(f"{campaign_path}/approve").status_code == 403
        ok(chair.post(f"{campaign_path}/approve"))
        assert ok(chair.get("/api/outbox"))["total"] == 0
        result, = ok(client.get("/api/notifications"))["items"]
        assert result["kind"] == "campaign_approved"
        assert result["href"] == f"/campaigns/{campaign['id']}"
        assert chair.post(f"/api/notifications/{result['id']}/read").status_code == 404
