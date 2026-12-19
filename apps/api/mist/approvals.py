"""Read-only projections of the existing judge, campaign, and ticket reviews."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Integer, String, Uuid, case, cast, func, literal, or_, select, true, union_all
from sqlalchemy.orm import aliased

from .account_config import E2E_GROUP_PROJECTS_HEAD_EMAIL, e2e_demo_mode
from .accounts import department_for
from .auth import COMPETITIONS_ROLES, allowed, current_user, fail
from .competition_catalog import category_name
from .db import get_db
from .models import (
    Audit, Campaign, Department, DepartmentAssignment, Judge, PilotCompetition, PilotNomination, Recipient,
    Ticket, TicketDraft, User,
)
from .recruitment import pending_review, recruitment_rows
from .ticket_flow import current_approval
from .tickets import ticket_scope

router = APIRouter(prefix="/api")
ApprovalKind = Literal["judge", "campaign", "ticket"]
ApprovalStatus = Literal["pending", "approved", "rejected", "cancelled", "superseded", "used", "archived"]


class ApprovalQuery(BaseModel):
    kind: ApprovalKind | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    anchor: UUID | None = None


class ApprovalRecord(BaseModel):
    id: UUID
    kind: ApprovalKind
    title: str
    context: str
    submitter: str | None
    department: str | None
    competition: str | None
    summary: str
    href: str
    status: ApprovalStatus
    submitted_at: datetime
    reference: str


class ApprovalPage(BaseModel):
    items: list[ApprovalRecord]
    total: int
    total_all: int
    pending_count: int
    page: int
    page_size: int
    department: str | None


def audit_time(model, action):
    return (
        select(func.max(Audit.created_at))
        .where(
            Audit.entity_type == model.__tablename__,
            Audit.entity_id == cast(model.id, String),
            Audit.action == action,
        )
        .correlate(model)
        .scalar_subquery()
    )


def submission_department(author_id, submitted_at):
    return (
        select(Department.name)
        .join(DepartmentAssignment, DepartmentAssignment.department_slug == Department.slug)
        .where(
            DepartmentAssignment.user_id == author_id,
            DepartmentAssignment.created_at <= submitted_at,
            or_(DepartmentAssignment.ended_at.is_(None), DepartmentAssignment.ended_at > submitted_at),
        )
        .order_by(DepartmentAssignment.created_at.desc())
        .limit(1)
        .correlate_except(Department, DepartmentAssignment)
        .scalar_subquery()
    )


def approval_columns(
    *, id, kind, title, context, submitter, author_id, summary, status, submitted_at, related_id,
    competition=literal(None, String), category_slug=literal(None, String),
    event_year=literal(None, PilotCompetition.event_year.type), reference=literal(None, String),
    approved_by=literal(None, Uuid), approved_at=literal(None, DateTime(timezone=True)),
):
    return (
        id.label("id"), literal(kind).label("kind"), title.label("title"), context.label("context"),
        submitter.label("submitter"), author_id.label("author_id"),
        submission_department(author_id, submitted_at).label("department"),
        func.left(summary, 361).label("summary"), status.label("status"),
        submitted_at.label("submitted_at"), related_id.label("related_id"), competition.label("competition"),
        category_slug.label("category_slug"), event_year.label("event_year"), reference.label("reference"),
        approved_by.label("approved_by"), approved_at.label("approved_at"),
    )


def judge_rows(user, review):
    rows, stage, archive, author = recruitment_rows()
    pending = pending_review(stage, archive)
    status = case(
        (pending, "pending"),
        (PilotNomination.review_status == "pending", "archived"),
        else_=PilotNomination.review_status,
    )
    columns = approval_columns(
        id=PilotNomination.id, kind="judge", title=func.concat(PilotCompetition.name, " judge nomination"),
        context=func.concat(Judge.display_name, " · ", PilotCompetition.name),
        submitter=author.full_name, author_id=PilotNomination.requested_by,
        summary=PilotNomination.qualification_text, status=status,
        submitted_at=func.greatest(
            PilotNomination.created_at, PilotNomination.reopened_at, audit_time(PilotNomination, "recruitment.requested"),
        ),
        related_id=PilotCompetition.id, competition=PilotCompetition.name,
        category_slug=PilotCompetition.category_slug, event_year=PilotCompetition.event_year,
    )
    rows = rows.with_only_columns(*columns)
    return rows.where(pending if review else (
        (PilotNomination.requested_by == user.id) & PilotNomination.review_status.is_not(None)
    ))


def campaign_rows(user, review):
    submission = (
        select(Audit.actor_user_id, Audit.created_at)
        .where(
            Audit.entity_type == Campaign.__tablename__,
            Audit.entity_id == cast(Campaign.id, String),
            Audit.action == "campaign.submit",
        )
        .order_by(Audit.created_at.desc(), Audit.id.desc())
        .limit(1)
        .correlate(Campaign)
        .lateral()
    )
    submitting_user = aliased(User)
    recipients = (
        select(func.count(Recipient.id)).where(Recipient.campaign_id == Campaign.id)
        .correlate(Campaign).scalar_subquery()
    )
    status = case(
        (Campaign.status == "pending_approval", "pending"),
        (Campaign.status == "cancelled", "cancelled"),
        else_="approved",
    )
    columns = approval_columns(
        id=Campaign.id, kind="campaign", title=Campaign.name,
        context=func.concat(Campaign.subject_template, " · Recipients: ", recipients),
        submitter=func.coalesce(submitting_user.full_name, User.full_name),
        author_id=func.coalesce(submitting_user.id, Campaign.created_by), summary=Campaign.body_template, status=status,
        submitted_at=func.coalesce(submission.c.created_at, Campaign.created_at),
        related_id=Campaign.id, competition=PilotCompetition.name, category_slug=PilotCompetition.category_slug,
    )
    rows = (
        select(*columns)
        .select_from(Campaign)
        .join(User, User.id == Campaign.created_by)
        .outerjoin(submission, true())
        .outerjoin(submitting_user, submitting_user.id == submission.c.actor_user_id)
        .outerjoin(PilotCompetition, PilotCompetition.id == Campaign.pilot_competition_id)
    )
    if review:
        return rows.where(Campaign.status == "pending_approval")
    submitted_statuses = ("pending_approval", "approved", "queued", "sending", "completed", "partially_failed")
    return rows.where(
        Campaign.created_by == user.id,
        or_(
            Campaign.status.in_(submitted_statuses),
            (Campaign.status == "cancelled") & submission.c.created_at.is_not(None),
        ),
    )


def ticket_rows(user, review):
    status = case(
        ((TicketDraft.base_version != Ticket.version) & TicketDraft.status.in_(("pending_approval", "approved")), "superseded"),
        (TicketDraft.status == "pending_approval", "pending"),
        else_=TicketDraft.status,
    )
    public = TicketDraft.kind == "messages"
    columns = approval_columns(
        id=TicketDraft.id, kind="ticket", title=Ticket.subject,
        context=func.concat(case((public, "Public reply draft"), else_="Private draft"), " · #", Ticket.public_number),
        submitter=User.full_name, author_id=TicketDraft.created_by, summary=case(
            (public, TicketDraft.body), else_="Open the ticket to review this private draft.",
        ),
        status=status, submitted_at=TicketDraft.created_at, related_id=Ticket.id, reference=Ticket.public_number,
        approved_by=TicketDraft.approved_by, approved_at=TicketDraft.approved_at,
    )
    rows = (
        select(*columns)
        .select_from(TicketDraft)
        .join(Ticket, Ticket.id == TicketDraft.ticket_id)
        .join(User, User.id == TicketDraft.created_by)
        .where(Ticket.id.in_(ticket_scope(user).with_only_columns(Ticket.id)))
    )
    return rows.where(
        (TicketDraft.status == "pending_approval") & (TicketDraft.base_version == Ticket.version)
        if review else TicketDraft.created_by == user.id
    )


def record_view(db, row, preview_head_id=None, preview_department=None):
    if row.kind == "judge":
        href = f"/recruitment?event_year={row.event_year}&candidate={row.id}"
    elif row.kind == "campaign":
        href = f"/campaigns/{row.id}"
    else:
        href = f"/tickets/{row.related_id}?draft={row.id}"
    status = row.status
    if row.kind == "ticket" and status == "approved" and not current_approval(db, row):
        status = "superseded"
    department = row.department
    if not department and preview_department and preview_head_id == row.author_id:
        department = preview_department["name"]
    return ApprovalRecord(
        id=row.id, kind=row.kind, title=row.title, context=row.context, submitter=row.submitter,
        department=department or category_name(row.category_slug), competition=row.competition,
        summary=row.summary[:360].rstrip() + "…" if len(row.summary) > 360 else row.summary,
        href=href, status=status, submitted_at=row.submitted_at, reference=row.reference or str(row.id)[:8],
    )


def approval_page(db, user, query, *, review):
    statements = []
    if allowed(user, "judges") and (not review or allowed(user, "recruitment_review")):
        statements.append(judge_rows(user, review))
    if allowed(user, "campaigns") and (not review or allowed(user, "approve")):
        statements.append(campaign_rows(user, review))
    if (allowed(user, "tickets") or "private_tickets" in user.permissions) and (not review or allowed(user, "ticket_approve")):
        statements.append(ticket_rows(user, review))
    if not statements:
        fail("forbidden", "Your role does not allow access to these records.", 403)

    all_records = union_all(*statements).cte("approval_records")
    matches_kind = all_records.c.kind == query.kind if query.kind else true()
    order = (all_records.c.submitted_at.desc(), all_records.c.id, all_records.c.kind)
    page = literal(query.page)
    if query.anchor:
        ranked = select(all_records.c.id, func.row_number().over(order_by=order).label("position")).where(matches_kind).subquery()
        position = select(ranked.c.position).where(ranked.c.id == query.anchor).limit(1).scalar_subquery()
        page = func.coalesce(cast(func.floor((position - 1) / query.page_size), Integer) + 1, 1)
    counts = select(
        func.count().filter(matches_kind).label("total"),
        func.count().label("total_all"),
        func.count().filter(all_records.c.status == "pending").label("pending_count"),
        page.label("result_page"),
    ).select_from(all_records).subquery()
    page_rows = (
        select(all_records)
        .where(matches_kind)
        .order_by(*order)
        .offset((page - 1) * query.page_size)
        .limit(query.page_size)
        .subquery()
    )
    # Counts and selected rows use the same database snapshot even during a review.
    results = db.execute(
        select(counts, page_rows)
        .outerjoin(page_rows, true())
        .order_by(page_rows.c.submitted_at.desc(), page_rows.c.id, page_rows.c.kind)
    ).all()
    total, total_all, pending, result_page = results[0][:4]
    preview_head = db.scalar(select(User).where(User.email == E2E_GROUP_PROJECTS_HEAD_EMAIL)) if e2e_demo_mode() else None
    preview_department = department_for(db, preview_head) if preview_head else None
    department = department_for(db, user) if not review else None
    return ApprovalPage(
        items=[
            record_view(db, row, preview_head.id if preview_head else None, preview_department)
            for row in results if row.id is not None
        ],
        total=total, total_all=total_all, pending_count=pending, page=result_page,
        page_size=query.page_size, department=department["name"] if department else None,
    )


@router.get("/approvals", response_model=ApprovalPage)
def approvals(query: Annotated[ApprovalQuery, Query()], user=Depends(current_user), db=Depends(get_db)):
    if user.role != "competitions_chair":
        fail("forbidden", "Only the Competitions Lead can open the approval queue.", 403)
    return approval_page(db, user, query, review=True)


@router.get("/submissions", response_model=ApprovalPage)
def submissions(query: Annotated[ApprovalQuery, Query()], user=Depends(current_user), db=Depends(get_db)):
    if user.role not in COMPETITIONS_ROLES or user.role == "competitions_chair":
        fail("forbidden", "Your role does not allow access to My submissions.", 403)
    return approval_page(db, user, query, review=False)
