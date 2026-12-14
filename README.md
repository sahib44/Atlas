# MIST Atlas

A local prototype for MIST NJ organizers. Judge contacts, CSV imports, outreach,
and competitor support otherwise live in separate workflows, making duplicate
review, campaign approval, and follow-up difficult to track. MIST Atlas brings
those workflows and their audit trail into one application. The project was
previously named MIST Deck.

**Project status:** working local prototype for evaluation. The MIST team has not
adopted it, and it has no real users or production deployment. The included
names, organizations, and addresses are fabricated. Campaign delivery writes
only to a local sandbox outbox; it does not send email.

The prototype currently supports role-based sign-in, judge recruitment and a confirmed assignment directory,
CSV column mapping and duplicate merge review, direct recipient search, competition
workspaces, campaign preview and approval, a PostgreSQL-backed sandbox worker,
support tickets with private notes, dashboard metrics, and an audit trail.

**SANDBOX EMAIL MODE: no real email can be sent.** The only provider is a database
mock. Contact records may hold syntactically valid addresses, but a queued pilot
message produces only a local mock receipt. Campaigns and ticket replies accept syntactically valid email addresses but only
produce local mock receipts. There are
no SMTP credentials, email provider SDKs, domain lookups, or tracking pixels.

## Screenshots and demos

### MIST Atlas · Local development previews

These screens show work ahead of `main` using fictional records in an isolated sandbox.

**Operations overview** shows pending reviews and competition coverage.

![Atlas dashboard with six pending approvals, campaign drafts and confirmed judge counts](docs/screenshots/atlas-overview.png)

**Lead approvals** keeps the review queue visible while the Lead checks a nomination.

![Competitions Lead reviewing a Science Fair judge nomination beside the pending queue](docs/screenshots/atlas-approvals.png)

**Ask Atlas** matches eligible nominees in Recruitment. The organizer opens the campaign to review the invitation before saving a draft.

![Round Ask Atlas launcher and open assistant showing two eligible Short Film judges and the Open campaign link](docs/screenshots/atlas-assistant.png)

### Earlier screenshots and demos

- [Light mode overview](docs/screenshots/dashboard.png)
- [Dark mode overview](docs/screenshots/dashboard-dark.png) · [Tablet layout](docs/screenshots/tablet.png)
- [Judge recruitment and chair review](docs/screenshots/recruitment.png) · [Recruitment in dark mode](docs/screenshots/recruitment-dark.png)
- [Arts competition coverage](docs/screenshots/arts-coverage.png) · [Official judge slots](docs/screenshots/competition-slots.png) · [Confirmed judge directory](docs/screenshots/judge-directory.png)
- [Campaign preview](docs/screenshots/campaign.png) · [Sandbox outbox](docs/screenshots/outbox.png)
- [Tickets workspace](docs/screenshots/tickets.png) · [Tickets in dark mode](docs/screenshots/tickets-dark.png) · [Mobile ticket detail](docs/screenshots/tickets-mobile.png)
- [Judge recruitment demo GIF](docs/screenshots/judge-recruitment.gif) · [Sandbox outreach demo GIF](docs/screenshots/sandbox-outreach.gif)
- [Ticket reply and chair approval demo GIF](docs/screenshots/ticket-reply.gif) · [Ticket forwarding demo GIF](docs/screenshots/ticket-forward.gif)

The images and demos use fabricated data in a separate local database. The
recruitment demo follows a candidate through chair review and confirmation. The
outreach demo shows a personalized draft entering the sandbox and updating the
candidate to **Awaiting response**.

## Start locally

Prerequisite: Docker Desktop / Docker Engine with Compose v2.24.4 or newer.
From this repository, copy the configuration template and choose local-only
passwords for `POSTGRES_PASSWORD` and `SEED_PASSWORD` in `.env`:

```sh
cp .env.example .env
docker compose up --build -d
docker compose ps
```

Open **http://localhost:5180**. The API is at http://localhost:8008 and its generated
OpenAPI documentation is at http://localhost:8008/docs. Ports bind to loopback.
The API waits for PostgreSQL, applies committed Alembic migrations, then seeds an
empty database. The frontend and worker wait for a healthy API.

The first build downloads container images and dependencies. Subsequent builds
reuse their cache. Stop with `docker compose down`; the named database volume is
retained. No public deployment is configured.

## Development accounts

The four fabricated development accounts use `SEED_PASSWORD` in your local `.env`
file unless separate chair/member passwords are configured:

| Email | Role | Additional permissions |
| --- | --- | --- |
| `director@example.com` | Director | User administration, ticket approvals, recruitment review, and operational tools |
| `tech@example.com` | Technology Administrator | Imports, catalogs, job troubleshooting, audit; no private tickets |
| `chair@example.com` | Competitions Chair | Everyday competition tools, campaign approvals, pilot deletion, backed-up directory clearing |
| `competitions@example.com` | Shared Competition Heads | Everyday competition tools, including submitting campaigns for chair approval |

Passwords are stored as Argon2id hashes. Login creates a random, 12-hour HttpOnly,
SameSite=Strict cookie; only its SHA-256 digest is stored. Mutation requests require
an application-specific header and the API exposes no permissive CORS policy.
The former Settings catalog screen has been removed from the organizer interface.

For invitation-only accounts and the Competitions Lead bootstrap, see the
[managed account and private deployment guide](docs/managed-accounts.md).

### End-to-end preview accounts

The disposable E2E Compose stack also seeds these fixed test logins.

| Email | Password | Role |
| --- | --- | --- |
| `lead@example.com` | `lead` | Competitions Lead (Chair) |
| `gch@example.com` | `gch` | Group Projects Head |

## Configuration

The local `.env` file is required and ignored by Git. Choose passwords without
URL-special characters for this Compose demo because the database URL is assembled
from `POSTGRES_PASSWORD`. Secrets are passed to services as environment variables.

| Variable | Default / purpose |
| --- | --- |
| `API_PORT` / `WEB_PORT` | `8008` / `5180`, loopback-only host ports |
| `POSTGRES_USER` | `mist` |
| `POSTGRES_PASSWORD` | Required local PostgreSQL password; set in `.env` |
| `POSTGRES_DB` | `mist` |
| `DATABASE_URL` | Required by Python when run outside Compose; Compose assembles it from the database variables |
| `SEED_PASSWORD` | Required local demo-account password; used for initial accounts and any newly added demo roles |
| `COMPETITIONS_CHAIR_PASSWORD` / `COMPETITIONS_MEMBER_PASSWORD` | Optional separate local test-role passwords; otherwise `SEED_PASSWORD` |
| `COOKIE_SECURE` | `false` for local HTTP; use `true` behind HTTPS |
| `IMPORT_MAX_BYTES` | `2097152` |
| `IMPORT_MAX_ROWS` | `5000` |

Changing `SEED_PASSWORD` does not reset already-created accounts. Changing database
credentials also does not modify an existing PostgreSQL volume.

## Migrations and seed

```sh
docker compose run --rm api alembic upgrade head
docker compose run --rm api python -m mist.seed
```

Seeding is idempotent when user records already exist. It creates four organizers,
shared categories and qualifications, committees, permanent 2027 competition
workspaces plus the Culinary Arts pilot, and 24 fabricated judge contacts.
No tickets or delivered messages are fabricated as metrics; create them through
the working workflows.

## Try the complete workflow

1. Sign in as `competitions@example.com`.
2. Open Imports → Import CSV and upload `sample-data/mock_judges_with_duplicates.csv`.
3. Inspect automatic column mapping. Use Analyze rows.
4. Review the six strong/possible duplicate rows. Choose field values and merge,
   keep separate, or skip. Low-confidence name-only suggestions never auto-merge.
5. Return to the import, continue to commit, check the confirmation, and commit.
   Invalid rows remain downloadable in the error CSV.
6. In Judge Recruitment, add a candidate for a competition and use **Use an
   existing contact** to select an imported record. Submit it for chair approval.
7. After approval, use **Start Outreach** to create a campaign. You can also
   search for approved recipients by name or email from the composer. Each
   recipient appears as a removable name chip. Preview, submit, approve and queue.
8. Watch separate messages appear in Sandbox outbox. No message has multiple
   recipients. The worker runs automatically.
9. Record the candidate's acceptance and confirm an open slot. Open **Judge
   Directory** to inspect the assignment and export the filtered roster as CSV.
10. Create a simulated ticket with a sender name, email, subject and message.
    Add an internal note and request chair approval for a public reply. Resolve
    the ticket and sign in as director to inspect the audit trail.

A director may cancel any nonterminal campaign, including queued/sending work;
remaining messages will not be delivered. Approvals and previews are immutable
once a campaign is created; compose a new draft to change content or recipients.

## Competition workflow

Under Judge handling, open **Competitions** and choose a category. The 2027
sandbox includes fixed competitions transcribed from the historic nomination
sheet. Arts includes 2D Art, 3D Art, Fashion Design, Digital Art, Photography,
and Extemporaneous Drawing. Culinary Arts is the seeded pilot. Fixed
competitions cannot be deleted through the API, regardless of role.

Choose **Add pilot competition** inside a category to create another one. Enter
its name and year. Rules and procedures PDFs or DOCX files are optional.
Existing contacts added during pilot creation enter chair review.

## Judge recruitment and directory

Open **Judge Recruitment** or choose **Add judge** inside a competition to
preselect it. Submit a name, email, intended competition and qualifications.
Phone, notes and prior MIST involvement are optional. Existing contacts can be
reused. Chairs and directors receive a request notification and can edit,
approve or reject the request. New requests require approval before outreach.

Use **Start Outreach** or **Send Follow-up** to open the campaign composer.
After successful sandbox delivery, the app records the contact time and updates
a **To contact** response to **Awaiting response**. Organizers can record an
acceptance or decline manually. Declined candidates move to the archive.
An authorized organizer can deliberately start a manual follow-up from a
declined candidate's approved request.

After acceptance, **Confirm as Judge** assigns a vacant slot in the approved
competition. Each active competition has three slots. Each judge contact can
hold one active slot per tournament year. Confirmation updates the official
roster and coverage and moves the candidate out of active Recruitment.

The **Judge Directory** lists confirmed assignments for the selected
tournament. **Export CSV** downloads the filtered assignments. The profile
shows contact details, qualifications, notes, conversations and assignment
history. **Unconfirm** releases the slot and archives the withdrawal.
Chairs and directors can still reassign judges from Competition Management.
Existing nominations retain their historical responses. An accepted nomination
requires a separate confirmation to occupy an official slot.

Pilot deletion still requires three confirmations. **Competitions → Deleted
pilots** shows the deletion date and organizer. Uploaded rules and procedures
are stored locally and require judge access. Keep real contact details and
private documents out of commits, screenshots and issue reports.

Campaign drafts can hold up to five PDF, DOCX, PNG, JPG, TXT, or CSV attachments
of 5 MB each. Attachments can be added or removed before submission, then appear
with each individual sandbox outbox message. A sent sandbox message can be
forwarded from the outbox to a specified address, including a registration-team
address; it carries the original body and attachments. Forwarding creates another
mock outbox record and sends no external email.

## Sample CSV expectations

`mock_judges.csv` has 24 unique records with multiple categories, qualifications,
historical years, statuses, and one do-not-contact contact. Those contacts already
exist after seeding, so importing this file again produces exact-email reviews.

`mock_judges_with_duplicates.csv` has these cases against the seed database:

| CSV line | Pattern | Expected outcome |
| --- | --- | --- |
| 2 | Capitalized judge01 email | Strong exact-email review |
| 3 | Whitespace around judge02 email | Strong exact-email review |
| 4 | judge03 with changed organization/title | Strong exact-email review; select incoming changed fields |
| 5 | Primary email equals judge04 alternate | Strong alternate-email review |
| 6 | judge05 name + organization, new email | Possible duplicate; human review |
| 7 | Spelling variation of judge06, same organization | Possible duplicate; human review |
| 8 | Same name as judge07, different organization and email | Name-only suggestion; create separately unless explicitly resolved otherwise |
| 9 | Invalid email | Invalid; skipped with downloadable error |
| 10 | No usable identity | Invalid; skipped with downloadable error |
| 11 | Novel fabricated contact | Ready to create |

Choosing merge for the first six cases yields **2 created, 6 updated, 2 skipped**.
The numbered fabricated names are intentionally similar, so additional name-only
suggestions can appear; they carry 35% confidence and never block commit. Their
explanations and resolutions remain stored after commit.

## Worker and deliberate failures

```sh
docker compose logs -f worker
docker compose exec worker python -m mist.worker --once
```

The second command drains currently available jobs. The normal worker also
handles scheduled retries. To test failures without racing the worker:

```sh
docker compose stop worker
```

Queue a campaign. As director or technology administrator, open a queued message
in Outbox and select **Enable failure simulation**. Then:

```sh
docker compose start worker
```

It will fail after three attempts. Disable simulation and choose Retry failed
message to start a new bounded attempt cycle, retaining the same idempotency key
and audit history. Automatic backoff is 2, 4 seconds before remaining attempts;
claims older than five minutes can be recovered. Worker health is served inside
its container on port 8001 at `/health`.

## Tests

Backend tests use a separate ephemeral PostgreSQL database named `mist_test` and
refuse to truncate a database without the `_test` suffix.

```sh
docker compose --profile test run --build --rm test
```

Frontend type check, production build, and component tests:

```sh
docker run --rm -v "$PWD/apps/web:/app" -v /app/node_modules -w /app node:22-alpine sh -c 'npm ci && npm run build && npm test'
```

Full browser scenario uses a separate Compose project and database volume:

```sh
./scripts/e2e.sh
```

The test-only app is at http://localhost:15173. Run all layers with
`./scripts/test.sh`. Browser traces/reports go under `apps/web/test-results` and
`apps/web/playwright-report`. The browser scenarios exercise the CSV → duplicate
review → recipient selection → campaign approval → worker → outbox → ticket → audit flow
and the competition category → judge response → filtered selection → sandbox flow.
The runner resets only its dedicated `mist_e2e` database before each run. It
requires both the exact database name and an explicit test-reset environment flag.
The main workspace database is never reset by these tests. Stop the test stack:

```sh
docker compose -p mist-deck-e2e -f docker-compose.yml -f docker-compose.e2e.yml down
```

## Local development without rebuilding the frontend

With Node 22 installed:

```sh
cd apps/web
npm ci
npm run dev
```

Vite proxies `/api` to `localhost:8008`. Vite uses port 5181 so it does not collide with the Compose app. Python source is shared by the API and worker through
the `mist` package under `apps/api`; do not duplicate models in `apps/worker`.

## Code map

- Frontend application and route screens: `apps/web/src/`.
- Frontend component and browser tests: `apps/web/src/workflows.test.tsx` and
  `apps/web/tests/`.
- Competition, recruitment, and directory screens: `apps/web/src/Pilots.tsx`,
  `apps/web/src/JudgeRecruitment.tsx`, and `apps/web/src/JudgeDirectory.tsx`.
- Competition, recruitment, and assignment services: `apps/api/mist/pilots.py`,
  `apps/api/mist/recruitment.py`, and `apps/api/mist/assignments.py`.
- FastAPI routes, services, models, seed, and worker: `apps/api/mist/`.
- Backend tests and migrations: `apps/api/tests/` and `apps/api/migrations/`.
- Local orchestration: `docker-compose.yml`; fabricated import files: `sample-data/`.

## Architecture and limitations

- React + strict TypeScript, Vite, Router, TanStack Query, accessible semantic
  controls, and React Hook Form/Zod for sign-in; API schemas validate every write.
- FastAPI + SQLAlchemy 2 + Pydantic + PostgreSQL JSONB and Alembic.
- PostgreSQL queue uses atomic `FOR UPDATE SKIP LOCKED` claims and transactionally
  committed mock receipts; no Redis.
- Database-backed metrics follow the current user's record visibility. Overdue
  means an open ticket has had no public message for more than three days.
- The application is a local prototype. Managed accounts support recovery with
  mock delivery. Real email, SMS, SSO, and production provisioning remain
  unconfigured.
- Rules and procedures uploads are limited to 5 MB PDF/DOCX files. The prototype
  has no malware scanning, document version history, or production retention policy.
- The historical nominations sheet supplies only competition names for the
  sandbox catalog. Its judge records are not imported; contact entry is manual.
- Imports accept UTF-8 only; other encodings produce a clear conversion request.
- The match engine is deterministic and bounded by import size, but compares rows
  against the active directory in memory. Very large deployments need indexed
  candidate generation. Directory/list views use paginated queries and batched
  relation fetches, not one query per displayed judge.
- Legacy catalog selectors show up to 100 entries; table views are paginated.
  The organizer Settings catalog screen is no longer exposed. Older imported
  qualification tags remain on contact records for compatibility; competition
  assignments use a written qualification reason.
- Campaign content and recipients are fixed after draft creation. Attachments
  can be changed while the draft is open. Only the Competitions Chair can
  approve a campaign, including one they created. Queueing is a separate step.
- Private ticket content is not exposed to a technology administrator unless a
  director separately grants `private_tickets`. Ticket-linked outbox messages and
  audit snapshots honor this boundary.

See [architecture](docs/architecture.md), [data model](docs/data-model.md), and
[test plan](docs/test-plan.md) for transaction boundaries and verification details.

## Future Google Workspace integration

A future provider may implement the `EmailProvider` interface after a separate
security/design review. OAuth scopes, authenticated inbound webhook validation,
real-address authorization, retention, rate limiting, idempotent provider receipts,
and reconciliation would need explicit production designs. This MVP contains no
Gmail OAuth, API transport, SMTP path, or synchronization job. Mock delivery is
not evidence of external deliverability.

## Verified local build

The current local build passed **70 backend tests, 11 frontend tests, and
9 Playwright scenarios**, plus TypeScript compilation and Docker startup.
See [validation details](docs/validation.md) and the
[requirements map](docs/requirements-matrix.md).

The [CSV import benchmark](docs/benchmarks/imports-2026-10-29.md) records
results for the earlier source revision and includes reproduction steps.


## Shared inbox and team permissions

The chair and shared category-head accounts can both manage contacts, competition
judges, imports, campaigns, approvals, and competitions tickets. Only the chair
and director can delete pilots or clear the judge directory. Permanent MIST
competitions remain protected for every role. Directory clearing has two warnings,
automatic CSV export and a final signed-in-account password check. A stored copy
of the export remains available after clearing; existing email history is retained.
If contacts change after the export, clearing stops until a fresh backup is made.

Campaign search matches names, subjects, recipient names and recipient emails.
Notifications identify failed recipients, incoming judge messages and ticket
emails. Unread judge replies appear in red in the campaigns conversation list and
add an exclamation mark to the matching category, competition and judge. Judges
with unread replies appear first. Opening the judge conversation marks the
currently received messages as read for the shared workspace. Later replies remain
unread. Competition Details links to judge conversations. The directory opens
the judge profile, which has a Conversations tab and an Email judge action.

A live mailbox is **not connected**. Use **Simulate incoming email** on Campaigns
to test receiving. Messages from known judge addresses become judge conversations;
other incoming addresses become competitions tickets without entering the judge
directory. When a judge has multiple campaigns, the simulator associates the reply
with their most recently sent email. The API also accepts an explicit campaign
recipient ID to disambiguate a thread. Real mailbox synchronization and real
delivery require a future provider integration.

Saved lists and the former contact-tools screen have been removed.


Tickets form one shared Competitions mailbox. The inbox shows filters, unread
markers and previews of public email. Opening a ticket brings up its conversation,
status controls and activity history. Public Reply and Internal Note share a
composer with separate draft text. Private notes appear inline with a subtle
highlight in both themes. Forwarding previews the selected public message and
optional cover note. The ticket stays in the inbox with its current status.


## Ticket status and chair review

| Status | Required input | Inactivity closure |
| --- | --- | --- |
| New | None; its notification stays unread until the status changes | None |
| In progress | None | None |
| Awaiting organizer | Internal note explaining the team's next step | None |
| Waiting on requester | Public reply; heads need chair approval first | Seven days after successful sandbox delivery |
| Resolved | Private resolution note; a requester reply is optional and requires approval when supplied by a head | Seven days without a requester reply |
| Closed | Reopen as In progress or Awaiting organizer to continue | Already closed |

“Awaiting organizer” means the Competitions team owes the next action. “Needs
Reply” includes New, In progress and Awaiting organizer. Private and resolution
notes appear in the timeline alongside public email.

Select a status in Details to open any required input in the composer. The
composer saves the status and its reply or note together. A required public reply
has a red outline and an asterisk. Resolution notes stay private. **Mark In
Progress** updates the status independently of any unsent draft.

Heads use Request chair approval at the right of the composer to submit an immutable
reply or private-note snapshot. Only a chair or director can approve it. The chair
gets a targeted notification linking to the ticket and draft; approval sends a
targeted notification to the requesting head. Approval itself sends no email. The
head reviews the approved draft and makes the final send or save. Changed text,
resolution notes, status or ticket context require a fresh approval. A request ID
prevents a retry from creating duplicate status changes or replies.

The worker checks inactivity deadlines. Only Waiting on requester and Resolved
tickets auto-close; New, In progress and Awaiting organizer tickets stay open. A
failed required reply does not start a closure timer. Incoming requester replies
reopen the ticket as Awaiting organizer and clear its old deadline. The worker
applies any overdue deadlines when the local app is started again.

Use the top-bar Back button to return to the previous in-app page, including from a
ticket's filtered outbox. Unsent ticket text is retained in the current browser
session, separately for each signed-in account and ticket.
