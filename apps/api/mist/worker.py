"""PostgreSQL queue and sandbox-only delivery. No network email transport exists."""

import json
import logging
import socket
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Protocol
from sqlalchemy import select, or_, and_
from .account_config import managed_mode, managed_origin, recovery_key, signing_key
from .db import SessionLocal, now
from .models import Outbound, Recipient, Campaign, Judge, PilotCompetition, PilotNomination, Ticket, TicketMessage
from .assignments import lock_assignments
from .services import contact_email, audit, lock_contact_writes

log = logging.getLogger("mist.worker")


@dataclass(frozen=True)
class PrivateAccountEmail:
    recipient_email: str
    recipient_name: str
    subject: str
    idempotency_key: str
    simulate_failure: bool


class EmailProvider(Protocol):
    def send(self, message: Outbound | PrivateAccountEmail, *, body_text: str | None = None) -> str: ...


class MockEmailProvider:
    def send(self, message, *, body_text=None):
        # A mock receipt only. This provider has no network transport.
        contact_email(message.recipient_email)
        if message.simulate_failure:
            raise RuntimeError("Simulated sandbox delivery failure")
        # Database identity is the delivery receipt. Transaction retries cannot produce a second message.
        return f"mock-{message.idempotency_key}"


def aggregate(db, campaign):
    db.flush()
    states = list(
        db.scalars(select(Recipient.status).where(Recipient.campaign_id == campaign.id))
    )
    if campaign.status == "cancelled":
        return
    if any(s in {"pending", "queued"} for s in states):
        campaign.status = (
            "sending" if any(s in {"sent", "failed"} for s in states) else "queued"
        )
    else:
        campaign.status = "partially_failed" if "failed" in states else "completed"


def claim(db, worker_id):
    stamp = now()
    msg = db.scalar(
        select(Outbound)
        .where(
            or_(
                and_(Outbound.status == "queued", Outbound.available_at <= stamp),
                and_(
                    Outbound.status == "sending",
                    Outbound.claimed_at < stamp - timedelta(minutes=5),
                ),
            )
        )
        .order_by(Outbound.available_at, Outbound.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if not msg:
        db.rollback()
        return None
    msg.status, msg.claimed_at, msg.claimed_by = "sending", stamp, worker_id
    db.commit()
    return msg.id


def deliver_account_email(db, id, worker_id):
    from .accounts import account_mail_delivery, lock_accounts
    from .recovery import get_sms_provider

    lock_accounts(db)
    message = db.scalar(
        select(Outbound).where(Outbound.id == id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if message.status != "sending" or message.claimed_by != worker_id:
        db.rollback()
        return
    try:
        delivery = account_mail_delivery(db, message) if managed_mode() else None
        if delivery is None:
            message.status = "cancelled"
            message.last_error = "Account link is no longer deliverable"
        else:
            kind, destination, body = delivery
            if kind == "sms":
                sms = get_sms_provider()
                if sms is None:
                    raise RuntimeError("SMS recovery delivery is unavailable")
                receipt = sms.send(destination=destination, body_text=body, idempotency_key=message.idempotency_key)
            else:
                envelope = PrivateAccountEmail(
                    recipient_email=destination, recipient_name=destination, subject=message.subject,
                    idempotency_key=message.idempotency_key, simulate_failure=message.simulate_failure,
                )
                receipt = MockEmailProvider().send(envelope, body_text=body)
            message.provider_message_id = receipt
            message.attempt_count += 1
            message.status, message.completed_at, message.last_error = "sent", now(), ""
    except Exception:
        # A provider exception could include the destination or bearer link.
        message.attempt_count += 1
        message.status = "failed" if message.attempt_count >= 3 else "queued"
        message.available_at = now() + timedelta(seconds=2**message.attempt_count)
        message.last_error = "Account message could not be delivered"
    message.claimed_at, message.claimed_by = None, None
    audit(db, None, "account.email_attempt", message, "Processed account message",
          after={"status": message.status, "attempt_count": message.attempt_count})
    db.commit()


def deliver(db, id, worker_id):
    from .recruitment import RESPONSE_THANKS_PREFIX, contact_suppressed, outreach_block, response_thanks_delivery

    initial = db.get(Outbound, id)
    if not initial:
        return
    if initial.account_token_id:
        deliver_account_email(db, id, worker_id)
        return
    campaign, rec = None, None
    response_thanks = initial.idempotency_key.startswith(RESPONSE_THANKS_PREFIX)
    if response_thanks or initial.related_campaign_recipient_id or initial.forwarded_from_id:
        lock_assignments(db)
    if response_thanks or initial.related_campaign_recipient_id or (initial.forwarded_from_id and not initial.related_ticket_id):
        # Keep newly committed contact preferences visible through the provider call.
        lock_contact_writes(db)
    ticket = db.scalar(select(Ticket).where(Ticket.id == initial.related_ticket_id).with_for_update()) if initial.related_ticket_id else None
    if initial.related_campaign_recipient_id:
        rec = db.get(Recipient, initial.related_campaign_recipient_id)
        campaign = db.scalar(
            select(Campaign).where(Campaign.id == rec.campaign_id).with_for_update()
        )
    msg = db.scalar(
        select(Outbound)
        .where(Outbound.id == id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if msg.status != "sending" or msg.claimed_by != worker_id:
        db.rollback()
        return
    judge = db.get(Judge, rec.judge_id) if rec and rec.judge_id else None
    merged_contact = judge is not None and judge.merged_into_id is not None
    blocked = ""
    suppressed = False
    if response_thanks:
        blocked = response_thanks_delivery(db, msg)
    elif (campaign and campaign.status != "cancelled") or msg.forwarded_from_id:
        outreach_email = campaign is not None
        if msg.forwarded_from_id and not outreach_email and not msg.related_ticket_id:
            from .campaigns import outbound_source

            source = outbound_source(db, msg)
            outreach_email = source is not None and (
                source.related_campaign_recipient_id is not None or source.idempotency_key.startswith(RESPONSE_THANKS_PREFIX)
            )
        competition = db.get(PilotCompetition, campaign.pilot_competition_id) if campaign and campaign.pilot_competition_id else None
        judge_id = rec.judge_id if rec else None
        suppression_judge_id = None if merged_contact else judge_id
        suppressed = outreach_email and contact_suppressed(db, msg.recipient_email, suppression_judge_id)
        if not suppressed:
            blocked = outreach_block(db, competition, msg.recipient_email, judge_id,
                                     campaign.allow_declined_outreach if campaign else False, campaign.event_year if campaign else None,
                                     check_identity=outreach_email)
    if suppressed or blocked or (campaign and campaign.status == "cancelled") or merged_contact:
        msg.status = "cancelled"
        if suppressed:
            msg.last_error = "Do not contact"
        elif merged_contact:
            msg.last_error = "Contact was merged"
        else:
            msg.last_error = blocked or "Campaign cancelled"
        if rec:
            rec.status, rec.failure_reason = "cancelled", msg.last_error
        if suppressed or response_thanks:
            audit(
                db, None, "message.delivery_cancelled", msg, f"Sandbox delivery cancelled: {msg.last_error}",
                after={"status": msg.status, "reason": msg.last_error},
            )
    else:
        msg.attempt_count += 1
        try:
            msg.provider_message_id = MockEmailProvider().send(msg)
            msg.status, msg.completed_at, msg.last_error = "sent", now(), ""
            if ticket and ticket.status in {"waiting_on_requester", "resolved"} and db.scalar(select(TicketMessage.id).where(TicketMessage.outbound_message_id == msg.id, TicketMessage.message_type == "staff_reply")):
                ticket.auto_close_at = now() + timedelta(days=7)
            if rec:
                rec.status, rec.sent_at = "sent", now()
                if judge and campaign.pilot_competition_id:
                    nomination = db.scalar(
                        select(PilotNomination).where(
                            PilotNomination.pilot_id == campaign.pilot_competition_id,
                            PilotNomination.judge_id == judge.id,
                        )
                    )
                    if nomination and nomination.status in {"to_contact", "awaiting_response"}:
                        nomination.status = "awaiting_response"
                        nomination.last_contacted_at = now()
                if judge:
                    judge.last_contacted_at = now()
                    if judge.status in {"prospective", "to_contact", "contacted", "awaiting_response"}:
                        judge.status = "awaiting_response"
                    if not campaign.pilot_competition_id and campaign.event_year:
                        for nomination in db.scalars(select(PilotNomination).join(PilotCompetition).where(
                            PilotNomination.judge_id == judge.id, PilotCompetition.event_year == campaign.event_year,
                            PilotCompetition.deleted_at.is_(None), PilotCompetition.activation_status == "active",
                            or_(PilotNomination.review_status.is_(None), PilotNomination.review_status == "approved"),
                            PilotNomination.status.in_(["to_contact", "awaiting_response"]),
                        )):
                            nomination.status, nomination.last_contacted_at = "awaiting_response", now()
        except Exception as exc:
            msg.last_error = (
                "Simulated sandbox delivery failure"
                if msg.simulate_failure
                else "Sandbox recipient validation failed"
            )
            msg.status = "failed" if msg.attempt_count >= 3 else "queued"
            msg.available_at = now() + timedelta(seconds=2**msg.attempt_count)
            if rec:
                rec.status = "failed" if msg.status == "failed" else "queued"
                rec.failure_reason = msg.last_error
        audit(
            db,
            None,
            "message.delivery_attempt",
            msg,
            f"Sandbox attempt {msg.attempt_count}: {msg.status}",
            after={"status": msg.status, "attempt_count": msg.attempt_count},
        )
    if msg.status == "failed":
        from .inbox import notify
        notify(db, "delivery_failed", f"Email failed: {msg.recipient_name or msg.recipient_email}", f"{msg.recipient_email}: {msg.last_error}", f"/campaigns/{campaign.id}" if campaign else f"/tickets/{msg.related_ticket_id}" if msg.related_ticket_id else f"/outbox?q={msg.recipient_email}", outbound_id=msg.id, judge_id=judge.id if judge else None, ticket_id=msg.related_ticket_id)
    msg.claimed_at, msg.claimed_by = None, None
    if campaign:
        aggregate(db, campaign)
    db.commit()
    log.info(
        json.dumps(
            {
                "event": "delivery",
                "message_id": str(id),
                "status": msg.status,
                "attempt": msg.attempt_count,
            }
        )
    )


def run_once(worker_id="manual-worker"):
    from .ticket_flow import close_idle_tickets
    with SessionLocal() as db:
        closed = close_idle_tickets(db)
        account_work = 0
        if managed_mode():
            from .accounts import expire_account_tokens, process_reset_requests

            account_work = expire_account_tokens(db) + process_reset_requests(db)
            db.commit()
    with SessionLocal() as db:
        id = claim(db, worker_id)
    if not id:
        return bool(closed or account_work)
    with SessionLocal() as db:
        deliver(db, id, worker_id)
    return True


last_heartbeat = time.monotonic()


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        healthy = time.monotonic() - last_heartbeat < 30
        self.send_response(200 if healthy else 503)
        self.end_headers()
        self.wfile.write(
            json.dumps({"status": "ok" if healthy else "stalled"}).encode()
        )

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    if managed_mode():
        managed_origin()
        signing_key()
        recovery_key()
    if "--once" in sys.argv:
        while run_once():
            pass
    else:
        threading.Thread(
            target=HTTPServer(("0.0.0.0", 8001), Health).serve_forever, daemon=True
        ).start()
        worker_id = socket.gethostname()
        while True:
            try:
                worked = run_once(worker_id)
                last_heartbeat = time.monotonic()
                if not worked:
                    time.sleep(1)
            except Exception:
                log.exception("Worker transaction failed; rolled back and will recover")
                time.sleep(2)
