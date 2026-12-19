from uuid import UUID, uuid4
from urllib.parse import quote
import hashlib
import io
import json
import zipfile
from fastapi import APIRouter, Depends, Query, File, UploadFile, Response
from sqlalchemy import select, func
from .db import get_db, now
from .assignments import lock_assignments
from .recruitment import (
    RESPONSE_THANKS_PREFIX, candidate_address, contact_suppressed, email_contacts, outreach_block,
    resolve_first_wave,
)
from .models import *
from .schemas import CampaignIn, ObjectView, Page, Failure
from .auth import require, current_user, allowed, fail, COMPETITIONS_ROLES
from .services import *
from .ticket_flow import ForwardRequest, check_forward_recipient, forward_request, text_value
from .inbox import notify

router = APIRouter(prefix="/api")
MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
MAX_CAMPAIGN_ATTACHMENTS = 5


def attachment_type(name, content):
    ext = name.lower().rsplit(".", 1)[-1]
    if ext == "pdf" and content.startswith(b"%PDF-"):
        return "application/pdf"
    if ext == "png" and content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if ext in {"jpg", "jpeg"} and content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if ext == "docx" and content.startswith(b"PK"):
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as document:
                names = document.namelist()
                if "[Content_Types].xml" in names and not any("vbaProject" in x for x in names):
                    return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        except zipfile.BadZipFile:
            pass
    if ext in {"txt", "csv"}:
        try:
            content.decode("utf-8")
            return "text/plain" if ext == "txt" else "text/csv"
        except UnicodeDecodeError:
            pass
    fail("invalid_attachment", "Use a valid PDF, DOCX, PNG, JPG, TXT, or CSV file.")


def attachments_for(db, campaign_id):
    if not campaign_id:
        return []
    return [
        {"id": str(file.id), "filename": file.filename, "media_type": file.media_type, "size": len(file.content)}
        for file in db.scalars(select(CampaignAttachment).where(CampaignAttachment.campaign_id == campaign_id).order_by(CampaignAttachment.created_at))
    ]


def outbound_source(db, message):
    seen = set()
    while message and message.id not in seen:
        seen.add(message.id)
        if message.related_campaign_recipient_id or not message.forwarded_from_id:
            return message
        message = db.get(Outbound, message.forwarded_from_id)
    return None


def source_campaign_id(db, message):
    source = outbound_source(db, message)
    recipient = db.get(Recipient, source.related_campaign_recipient_id) if source and source.related_campaign_recipient_id else None
    return recipient.campaign_id if recipient else None


@router.get("/campaigns", response_model=Page)
def campaigns(
    status: str = "",
    q: str = "",
    page_no: int = Query(1, alias="page", ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user=Depends(require("campaigns")),
    db=Depends(get_db),
):
    stmt = select(Campaign).order_by(Campaign.created_at.desc())
    if status:
        stmt = stmt.where(Campaign.status == status)
    if q.strip():
        term = f"%{q.strip()}%"
        stmt = stmt.where(or_(Campaign.name.ilike(term), Campaign.subject_template.ilike(term), Campaign.id.in_(select(Recipient.campaign_id).where(or_(Recipient.recipient_email.ilike(term), Recipient.recipient_name.ilike(term))))))
    return page(db, stmt, page_no, page_size)


def validate_first_wave(db, competition, names, judge_ids, *, exclude_campaign_id=None):
    wave = resolve_first_wave(db, competition.name, names, exclude_campaign_id=exclude_campaign_id)
    if (wave["competition_id"] != str(competition.id) or wave["unresolved"]
            or {m["id"] for m in wave["matched"]} != set(map(str, judge_ids))):
        fail("stale_first_wave", "The eligible judges changed. Check the names again in Recruitment.", 409)
    if len(wave["matched"]) > wave["available_slots"]:
        fail("first_wave_capacity",
             f"Open judge slots: {wave['available_slots']}. Selected recipients: {len(judge_ids)}. "
             "Review capacity in Recruitment and prepare a smaller first wave.", 409)


def validate_saved_first_wave(db, campaign, recipients, *, retry=False):
    lock_contact_writes(db)
    competition = get(db, PilotCompetition, campaign.pilot_competition_id)
    # Approval and queue replace this campaign’s own reservations, if still active.
    # A failed recipient reserves nothing, so retries must count their siblings.
    validate_first_wave(db, competition, [r.recipient_name for r in recipients],
                        [r.judge_id for r in recipients], exclude_campaign_id=None if retry else campaign.id)
    for rec in recipients:
        if candidate_address(get(db, Judge, rec.judge_id)) != rec.recipient_email or db.scalar(
            select(PilotNomination.id).where(
                PilotNomination.pilot_id == competition.id, PilotNomination.judge_id == rec.judge_id,
                PilotNomination.reopened_at > campaign.created_at,
            )
        ):
            fail("stale_first_wave", "A judge request changed. Review the first wave in Recruitment.", 409)


@router.post("/campaigns", response_model=ObjectView)
def create(data: CampaignIn, user=Depends(require("campaigns")), db=Depends(get_db)):
    if (data.first_wave_owner is not None or data.first_wave_addresses is not None) and (
            data.first_wave_owner != user.id or data.first_wave_names is None or data.first_wave_addresses is None):
        fail("stale_first_wave", "Reopen this first wave with the account that prepared it.", 409)
    lock_assignments(db)
    if data.request_id:
        payload = data.model_dump(mode="json", exclude={"request_id"})
        if data.first_wave_owner is None:
            payload.pop("first_wave_owner", None)
            payload.pop("first_wave_addresses", None)
        if data.first_wave_names is None:
            payload.pop("first_wave_names", None)  # Preserve earlier request signatures.
        signature = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        previous = db.get(CampaignCreation, (user.id, data.request_id))
        if previous:
            if previous.signature != signature:
                fail("request_reused", "This request ID was already used for a different campaign.", 409)
            campaign = get(db, Campaign, previous.campaign_id)
            count = db.scalar(select(func.count()).select_from(Recipient).where(Recipient.campaign_id == campaign.id))
            return {**serialize(campaign), "recipient_count": count, "excluded": previous.excluded}
    if data.first_wave_names is not None or any(recipient.add_to_directory for recipient in data.recipients):
        lock_contact_writes(db)
    render_template(data.subject_template, {})
    render_template(data.body_template, {})
    if set(data.variables) - TEMPLATE_VARS:
        fail("unknown_template_variable", "Unsupported event variable.")
    if len(data.judge_ids) + len(data.recipients) > 5000:
        fail("recipient_limit", "Limit each campaign to 5000 contacts.")
    pilot = get(db, PilotCompetition, data.pilot_competition_id) if data.pilot_competition_id else None
    if data.first_wave_names is not None:
        if not pilot or not allowed(user, "judges") or data.recipients or data.allow_declined_outreach:
            fail("invalid_first_wave", "Select approved nominees in Recruitment.")
        validate_first_wave(db, pilot, data.first_wave_names, data.judge_ids)
    if pilot and pilot.deleted_at:
        fail("not_found", "Competition not found.", 404)
    judges = db.scalars(select(Judge).where(Judge.id.in_(data.judge_ids), Judge.merged_into_id.is_(None))).all()
    if len(judges) != len(set(data.judge_ids)):
        fail("invalid_recipients", "A selected judge no longer exists. Refresh the recipients.")
    if data.first_wave_addresses is not None and data.first_wave_addresses != {
            judge.id: candidate_address(judge) for judge in judges}:
        fail("stale_first_wave", "A recipient address changed. Reopen Ask Atlas to review the recipients.", 409)
    if data.allow_declined_outreach and not pilot:
        fail("competition_required", "Manual follow-up to a declined candidate requires their competition.")
    if data.event_year and pilot and data.event_year != pilot.event_year:
        fail("wrong_tournament", "Select the competition's tournament.")
    excluded = []
    contacts = [(judge, judge.primary_email or judge.alternate_email, judge.display_name) for judge in judges]
    for incoming in data.recipients:
        address = contact_email(incoming.email)
        # An address already in the directory keeps its suppression and conversation history.
        matches = list(db.scalars(email_contacts(address).limit(2)))
        if len(matches) > 1:
            fail("contact_conflict", "A recipient email matches multiple contacts. Resolve the duplicate before sending.", 409)
        judge = matches[0] if matches else None
        name = clean(incoming.name).strip() or (judge.display_name if judge else address)
        if not judge and incoming.add_to_directory:
            if contact_suppressed(db, address):
                excluded.append({"judge_name": name, "reason": "Do not contact"})
                continue
            first, _, last = name.partition(" ")
            judge = write_judge(db, {"display_name": name, "first_name": first, "last_name": last, "primary_email": address}, user, source="campaign recipient")
        contacts.append((judge, address, name))
    campaign = Campaign(
        name=clean(data.name), subject_template=clean(data.subject_template), body_template=clean(data.body_template),
        variables=data.variables, created_by=user.id, pilot_competition_id=pilot.id if pilot else None,
        allow_declined_outreach=data.allow_declined_outreach, event_year=pilot.event_year if pilot else data.event_year,
        first_wave=data.first_wave_names is not None,
    )
    db.add(campaign)
    db.flush()
    seen = set()
    for judge, raw_address, name in contacts:
        try:
            address = contact_email(raw_address)
        except Exception:
            address, reason = "", "Missing or invalid email"
        else:
            judge_id = judge.id if judge else None
            reason = "Do not contact" if contact_suppressed(db, address, judge_id) else ""
        if address and not reason:
            reason = outreach_block(db, pilot, address, judge.id if judge else None, data.allow_declined_outreach, campaign.event_year)
        if address in seen:
            reason = "Duplicate normalized email"
        if reason:
            if campaign.first_wave:
                fail("stale_first_wave", "Review the selected judges in Recruitment.", 409)
            excluded.append({"judge_name": name, "reason": reason})
            continue
        seen.add(address)
        values = {**data.variables, "judge_name": name, "first_name": judge.first_name if judge else name.split(" ")[0], "organization": judge.organization if judge else "", "category_name": pilot.name if pilot else ""}
        db.add(Recipient(campaign_id=campaign.id, judge_id=judge.id if judge else None, recipient_name=name, recipient_email=address, rendered_subject=render_template(data.subject_template, values), rendered_body=render_template(data.body_template, values)))
    if not seen:
        fail("no_recipients", "; ".join(dict.fromkeys(item["reason"] for item in excluded)) if excluded else "Choose a contact or enter a valid email address.")
    if data.request_id:
        db.add(CampaignCreation(actor_id=user.id, request_id=data.request_id, campaign_id=campaign.id,
                                signature=signature, excluded=excluded))
    audit(db, user, "campaign.created", campaign, f"Created campaign with {len(seen)} recipients")
    db.commit()
    return {**serialize(campaign), "recipient_count": len(seen), "excluded": excluded}


@router.get("/campaigns/{id}", response_model=ObjectView)
def campaign(id: UUID, user=Depends(require("campaigns")), db=Depends(get_db)):
    result = serialize(get(db, Campaign, id))
    result["recipient_count"] = db.scalar(
        select(func.count()).select_from(Recipient).where(Recipient.campaign_id == id)
    )
    result["counts"] = dict(
        db.execute(
            select(Recipient.status, func.count())
            .where(Recipient.campaign_id == id)
            .group_by(Recipient.status)
        ).all()
    )
    result["attachments"] = attachments_for(db, id)
    result["failed_recipients"] = [serialize(rec) for rec in db.scalars(select(Recipient).where(Recipient.campaign_id == id, Recipient.status == "failed"))]
    return result


@router.post("/campaigns/{id}/attachments", response_model=ObjectView)
async def upload_campaign_attachment(
    id: UUID,
    file: UploadFile = File(...),
    user=Depends(require("campaigns")),
    db=Depends(get_db),
):
    campaign = get(db, Campaign, id, True)
    if campaign.status != "draft":
        fail("invalid_state", "Attachments can only be changed while the campaign is a draft.")
    count = db.scalar(select(func.count()).select_from(CampaignAttachment).where(CampaignAttachment.campaign_id == id))
    if count >= MAX_CAMPAIGN_ATTACHMENTS:
        fail("attachment_limit", "A campaign can have at most five attachments.")
    name = file.filename.replace("\\", "/").split("/")[-1].replace("\r", "").replace("\n", "")[:255] if file.filename else ""
    content = await file.read(MAX_ATTACHMENT_BYTES + 1)
    if not name or not content or len(content) > MAX_ATTACHMENT_BYTES:
        fail("invalid_attachment", "Choose a nonempty file under 5 MB.")
    media_type = attachment_type(name, content)
    item = CampaignAttachment(campaign_id=id, filename=name, media_type=media_type, content=content, uploaded_by=user.id)
    db.add(item)
    audit(db, user, "campaign.attachment_added", campaign, f"Attached {name} to campaign")
    db.commit()
    return {"id": str(item.id), "filename": name, "media_type": media_type, "size": len(content)}


@router.delete("/campaigns/{id}/attachments/{attachment_id}", response_model=ObjectView)
def delete_campaign_attachment(id: UUID, attachment_id: UUID, user=Depends(require("delete")), db=Depends(get_db)):
    campaign = get(db, Campaign, id, True)
    if campaign.status != "draft":
        fail("invalid_state", "Attachments can only be changed while the campaign is a draft.")
    item = get(db, CampaignAttachment, attachment_id)
    if item.campaign_id != id:
        fail("not_found", "Attachment not found.", 404)
    db.delete(item)
    audit(db, user, "campaign.attachment_removed", campaign, f"Removed {item.filename} from campaign")
    db.commit()
    return {"id": str(attachment_id)}


@router.get("/campaigns/{id}/attachments/{attachment_id}")
def download_campaign_attachment(id: UUID, attachment_id: UUID, user=Depends(require("campaigns")), db=Depends(get_db)):
    get(db, Campaign, id)
    item = db.get(CampaignAttachment, attachment_id)
    if not item or item.campaign_id != id:
        fail("not_found", "Attachment not found.", 404)
    return Response(
        item.content, media_type=item.media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(item.filename)}"},
    )


@router.get("/campaigns/{id}/preview", response_model=Page)
def preview(
    id: UUID,
    page_no: int = Query(1, alias="page", ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user=Depends(require("campaigns")),
    db=Depends(get_db),
):
    get(db, Campaign, id)
    return page(
        db,
        select(Recipient)
        .where(Recipient.campaign_id == id)
        .order_by(Recipient.recipient_email),
        page_no,
        page_size,
    )


@router.post("/campaigns/{id}/{action}", response_model=ObjectView)
def transition(
    id: UUID, action: str, user=Depends(require("campaigns")), db=Depends(get_db)
):
    if action == "approve" and not allowed(user, "approve"):
        fail("forbidden", "Only the Competitions Chair can approve campaigns.", 403)
    if action in {"approve", "queue"}:
        lock_assignments(db)
    campaign = get(db, Campaign, id, True)
    before = serialize(campaign)
    required = {"submit": "draft", "approve": "pending_approval", "queue": "approved"}
    if action == "cancel":
        if not allowed(user, "campaign_cancel"):
            fail(
                "forbidden", "Campaign cancellation permission is required.", 403
            )
        if campaign.status in {"completed", "cancelled", "partially_failed"}:
            fail("invalid_state", "Campaign is already terminal.")
        campaign.status = "cancelled"
        recipients = db.scalars(
            select(Recipient).where(Recipient.campaign_id == id)
        ).all()
        ids = [r.id for r in recipients]
        for msg in db.scalars(
            select(Outbound)
            .where(Outbound.related_campaign_recipient_id.in_(ids))
            .with_for_update()
        ):
            if msg.status != "sent":
                msg.status = "cancelled"
        for rec in recipients:
            if rec.status != "sent":
                rec.status = "cancelled"
    elif action in required:
        if campaign.status != required[action]:
            if action == "queue" and campaign.status in {
                "queued",
                "sending",
                "completed",
                "partially_failed",
            }:
                return serialize(campaign)
            fail("invalid_state", f"{action} requires {required[action]} status.")
        if action == "submit":
            campaign.status = "pending_approval"
            notify(db, "campaign_approval_requested", "Campaign submitted", campaign.name, f"/campaigns/{id}")
        elif action == "approve":
            if campaign.first_wave:
                recipients = db.scalars(select(Recipient).where(Recipient.campaign_id == id)).all()
                validate_saved_first_wave(db, campaign, recipients)
            campaign.status, campaign.approved_by, campaign.approved_at = (
                "approved",
                user.id,
                now(),
            )
            if campaign.created_by != user.id:
                notify(db, "campaign_approved", "Campaign approved", campaign.name,
                       f"/campaigns/{id}", recipient_user_id=campaign.created_by)
        elif action == "queue":
            competition = db.get(PilotCompetition, campaign.pilot_competition_id) if campaign.pilot_competition_id else None
            recipients = db.scalars(select(Recipient).where(Recipient.campaign_id == id)).all()
            if campaign.first_wave:
                validate_saved_first_wave(db, campaign, recipients)
            for rec in recipients:
                judge = db.get(Judge, rec.judge_id) if rec.judge_id else None
                if judge and judge.merged_into_id:
                    rec.status, rec.failure_reason = "cancelled", "Contact was merged"
                    continue
                contact_email(rec.recipient_email)
                suppressed = contact_suppressed(db, rec.recipient_email, rec.judge_id)
                if not suppressed:
                    blocked = outreach_block(db, competition, rec.recipient_email, rec.judge_id,
                                             campaign.allow_declined_outreach, campaign.event_year)
                    if blocked:
                        fail("outreach_blocked", f"{rec.recipient_name}: {blocked}. Review the recipients before sending.", 409)
                message = Outbound(
                    recipient_email=rec.recipient_email,
                    recipient_name=rec.recipient_name or (judge.display_name if judge else rec.recipient_email),
                    subject=rec.rendered_subject,
                    body_text=rec.rendered_body,
                    related_campaign_recipient_id=rec.id,
                    idempotency_key=f"campaign:{rec.id}",
                    status="cancelled" if suppressed else "queued",
                    last_error="Do not contact" if suppressed else "",
                )
                db.add(message)
                rec.status, rec.failure_reason = message.status, message.last_error
                if suppressed:
                    audit(db, user, "message.delivery_cancelled", message, "Sandbox delivery cancelled: Do not contact",
                          after={"status": message.status, "reason": message.last_error})
            campaign.status = "queued"
            db.flush()
            from .worker import aggregate

            aggregate(db, campaign)
    else:
        fail("not_found", "Unknown campaign action.", 404)
    audit(
        db,
        user,
        f"campaign.{action}",
        campaign,
        f"Campaign {action}",
        before,
        serialize(campaign),
    )
    db.commit()
    return serialize(campaign)


def outbox_scope(user):
    stmt = select(Outbound).where(Outbound.account_token_id.is_(None))
    if (
        user.role == "technology_administrator"
        and "private_tickets" not in user.permissions
    ):
        stmt = stmt.where(Outbound.related_ticket_id.is_(None))
    elif user.role in COMPETITIONS_ROLES:
        from .tickets import ticket_scope

        stmt = stmt.where(
            or_(
                Outbound.related_ticket_id.is_(None),
                Outbound.related_ticket_id.in_(
                    ticket_scope(user).with_only_columns(Ticket.id)
                ),
            )
        )
    return stmt


@router.get("/outbox", response_model=Page)
def outbox(
    status: str = "",
    q: str = "",
    campaign_id: UUID | None = None,
    ticket_id: UUID | None = None,
    page_no: int = Query(1, alias="page", ge=1),
    page_size: int = Query(25, ge=1, le=100),
    user=Depends(require("outbox")),
    db=Depends(get_db),
):
    stmt = outbox_scope(user).order_by(Outbound.created_at.desc())
    if status:
        stmt = stmt.where(Outbound.status == status)
    if q:
        stmt = stmt.where(
            or_(
                Outbound.recipient_email.ilike(f"%{q}%"),
                Outbound.subject.ilike(f"%{q}%"),
            )
        )
    if campaign_id:
        stmt = stmt.where(
            Outbound.related_campaign_recipient_id.in_(
                select(Recipient.id).where(Recipient.campaign_id == campaign_id)
            )
        )
    if ticket_id:
        stmt = stmt.where(Outbound.related_ticket_id == ticket_id)
    result = page(db, stmt, page_no, page_size)
    for item in result["items"]:
        item["attachments"] = attachments_for(db, source_campaign_id(db, db.get(Outbound, UUID(item["id"]))))
    return result


@router.get("/outbox/{id}/attachments/{attachment_id}")
def download_outbox_attachment(id: UUID, attachment_id: UUID, user=Depends(require("outbox")), db=Depends(get_db)):
    message = db.scalar(outbox_scope(user).where(Outbound.id == id))
    if not message:
        fail("not_found", "Message not found.", 404)
    campaign_id = source_campaign_id(db, message)
    item = db.get(CampaignAttachment, attachment_id)
    if not item or item.campaign_id != campaign_id:
        fail("not_found", "Attachment not found.", 404)
    return Response(
        item.content,
        media_type=item.media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(item.filename)}"},
    )


@router.post("/outbox/{id}/forward", response_model=ObjectView)
def forward_message(id: UUID, data: ForwardRequest, user=Depends(require("outbox")), db=Depends(get_db)):
    lock_assignments(db)
    original = db.scalar(outbox_scope(user).where(Outbound.id == id))
    if not original or original.status != "sent":
        fail("invalid_forward", "Only sent sandbox messages can be forwarded.", 400)
    address = contact_email(data.recipient_email)
    ticket = get(db, Ticket, original.related_ticket_id) if original.related_ticket_id else None
    if ticket:
        check_forward_recipient(db, ticket, user, address)
    source = outbound_source(db, original)
    campaign_id = source_campaign_id(db, source)
    outreach_email = campaign_id is not None or (source is not None and source.idempotency_key.startswith(RESPONSE_THANKS_PREFIX))
    note = text_value(data.note)
    key, existing = forward_request(db, "forward", user.id, data.request_id, original.id, address, note)
    if existing:
        if outreach_email and existing.status == "cancelled" and existing.last_error == "Do not contact":
            fail("outreach_blocked", "This recipient is marked Do not contact.", 409)
        return {**serialize(existing), "attachments": attachments_for(db, campaign_id)}
    suppressed = outreach_email and contact_suppressed(db, address)
    if not suppressed:
        blocked = outreach_block(db, None, address, check_identity=outreach_email)
        if blocked:
            fail("outreach_blocked", blocked, 409)
    subject = original.subject if original.subject.lower().startswith("fwd:") else f"Fwd: {original.subject}"
    body = f"{note}\n\n" if note else ""
    body += f"---------- Forwarded message ----------\nTo: {original.recipient_email}\nSubject: {original.subject}\n\n{original.body_text}"
    forwarded = Outbound(
        recipient_email=address, recipient_name=address, subject=subject, body_text=body,
        related_ticket_id=original.related_ticket_id,
        forwarded_from_id=original.id, idempotency_key=key,
        status="cancelled" if suppressed else "queued",
        last_error="Do not contact" if suppressed else "",
    )
    db.add(forwarded)
    if suppressed:
        audit(db, user, "message.delivery_cancelled", forwarded, "Sandbox forward cancelled: Do not contact",
              after={"status": forwarded.status, "reason": forwarded.last_error, "forwarded_from_id": str(id)})
        db.commit()
        fail("outreach_blocked", "This recipient is marked Do not contact.", 409)
    audit(db, user, "message.forwarded", ticket if ticket else forwarded,
          "Queued a sandbox forward", after={"forwarded_from_id": str(id), "recipient_email": address})
    db.commit()
    return {**serialize(forwarded), "attachments": attachments_for(db, campaign_id)}


@router.post("/outbox/{id}/failure", response_model=ObjectView)
def failure(id: UUID, data: Failure, user=Depends(require("jobs")), db=Depends(get_db)):
    item = db.scalar(outbox_scope(user).where(Outbound.id == id).with_for_update())
    if not item:
        fail("not_found", "Message not found.", 404)
    if item.status not in {"queued", "failed"}:
        fail(
            "invalid_state",
            "Failure simulation can only change queued or failed messages.",
        )
    item.simulate_failure = data.enabled
    audit(
        db,
        user,
        "message.failure_simulation",
        item,
        f"Failure simulation: {data.enabled}",
    )
    db.commit()
    return serialize(item)


@router.post("/outbox/{id}/retry", response_model=ObjectView)
def retry(id: UUID, user=Depends(require("jobs")), db=Depends(get_db)):
    initial = db.scalar(outbox_scope(user).where(Outbound.id == id))
    if not initial:
        fail("not_found", "Message not found.", 404)
    if initial.related_campaign_recipient_id:
        lock_assignments(db)
        initial_rec = get(db, Recipient, initial.related_campaign_recipient_id)
        get(db, Campaign, initial_rec.campaign_id, True)
    item = db.scalar(
        outbox_scope(user)
        .where(Outbound.id == id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if item.status != "failed":
        fail("invalid_state", "Only failed messages can be retried.")
    if item.related_campaign_recipient_id:
        rec = get(db, Recipient, item.related_campaign_recipient_id)
        campaign = get(db, Campaign, rec.campaign_id)
        if campaign.status == "cancelled":
            fail("cancelled", "Cancelled campaigns cannot be retried.")
        if campaign.first_wave:
            validate_saved_first_wave(db, campaign, [rec], retry=True)
        rec.status, campaign.status = "queued", "queued"
    item.status, item.attempt_count, item.available_at, item.last_error = (
        "queued",
        0,
        now(),
        "",
    )
    audit(
        db,
        user,
        "message.retry",
        item,
        "Administrator started a new bounded retry cycle",
    )
    db.commit()
    return serialize(item)
