import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Archive, CalendarCheck, Check, CircleCheck, ClipboardCheck, ClipboardList, Ellipsis, FileText, GraduationCap, History, Mail, Pencil, Plus, Send, Trophy, UserRound, Users, UserRoundPlus } from "lucide-react";
import { api, useAction, useData, label, can, requestKey, type Page, type Row } from "./api";
import { useUser } from "./App";
import { TournamentSelector, tournamentPath } from "./CompetitionCoverage";
import { Empty, ErrorBox, Field, Loading, Modal } from "./ui";
import { CompetitionSelect, JudgeConversations, JudgeDetailsEditor, JudgeIdentity, JudgeMetric, JudgeSidePanel, SortColumn, WorkspaceFilters, WorkspacePagination, WorkspaceTabs, judgeDate, useJudgeList, useJudgeWorkspace } from "./JudgeWorkspace";

const stages = [
  { id: "prospect", title: "Prospect", icon: UserRound },
  { id: "approved", title: "Approved", icon: ClipboardCheck },
  { id: "contacted", title: "Contacted", icon: Mail },
  { id: "confirmed", title: "Confirmed", icon: CircleCheck },
];
type Summary = { total: number; requests: number; contacted: number; confirmed: number; stages: Record<string, number> };
type Editor = { mode: "add" | "edit"; row?: Row };
type FinalResponse = "accepted" | "declined";
const responseCooldown = 3000;

function StagePill({ row }: { row: Row }) {
  const stage = stages.find(s => s.id === row.stage) || stages[0];
  const Icon = stage.icon;
  const archived = row.archive_status;
  return <span className={`judge-pill ${archived || stage.id}`}><Icon size={14} />{label(archived || stage.id)}</span>;
}

export function JudgeRecruitment() {
  const user = useUser();
  const navigate = useNavigate();
  const workspace = useJudgeWorkspace();
  const { params, change, year, tournament, competition, category, options } = workspace;
  const directoryPath = tournamentPath("/judges", year);
  const view = params.get("view") || "pipeline";
  const stage = params.get("stage");
  const candidateId = params.get("candidate");
  const [editor, setEditor] = useState<Editor | null>(null);
  const [responseNotice, setResponseNotice] = useState("");
  const summary = useData<Summary>(`/recruitment/summary?event_year=${year}`, year !== null);
  const filters = workspace.scope(["view", "q", "competition_id", "category_slug", "stage", "sort", "direction"]);
  const { results, list } = useJudgeList("/recruitment", workspace, filters);
  const detail = useData<Row>(`/recruitment/${candidateId}`, !!candidateId && year !== null);
  const current = detail.data?.event_year === year ? detail.data : undefined;
  const editing = editor || (params.get("add") === "1" ? { mode: "add" as const } : null);
  const rows = list.data?.items || [];
  // Keep checked nominations independent of the profile URL and paging.
  const selectionScope = JSON.stringify([user?.id, year, view, competition, category, params.get("q"), stage]);
  const [checked, setChecked] = useState<Map<string, Row>>(new Map());
  const [selecting, setSelecting] = useState(false);
  const [selectionError, setSelectionError] = useState<unknown>();
  const selectionRequest = useRef<AbortController | null>(null);
  const total = list.data?.total ?? 0;
  const allChecked = total > 0 && checked.size === total && rows.every(row => checked.has(row.id));
  useEffect(() => {
    setChecked(new Map());
    setSelectionError(undefined);
    setSelecting(false);
    return () => selectionRequest.current?.abort();
  }, [selectionScope]);

  async function toggleAll() {
    setSelectionError(undefined);
    if (allChecked) return setChecked(new Map());
    if (rows.length === total) return setChecked(new Map(rows.map(row => [row.id, row])));

    // Fetch across pages only on demand. Never apply a partial or superseded selection.
    const request = new AbortController();
    selectionRequest.current = request;
    setSelecting(true);
    try {
      const next = new Map<string, Row>();
      const query = new URLSearchParams(filters);
      query.set("page_size", "100");
      for (let page = 1; next.size < total; page++) {
        query.set("page", String(page));
        const result = await api<Page>(`/recruitment?${query}`, "GET", undefined, request.signal);
        if (request.signal.aborted) return;
        const previousSize = next.size;
        for (const row of result.items) next.set(row.id, row);
        if (result.total !== total || !result.items.length || next.size !== previousSize + result.items.length) {
          throw new Error("The candidate list changed. Select all again.");
        }
      }
      setChecked(next);
    } catch (error) {
      if (!request.signal.aborted) setSelectionError(error);
    } finally {
      if (!request.signal.aborted) setSelecting(false);
    }
  }
  const selected = Array.from(checked.values(), item => rows.find(row => row.id === item.id) ?? item);
  const eligible = selected.filter(row => row.review_status === "approved" && !row.archive_status
    && row.stage !== "confirmed" && row.email && !row.do_not_contact);
  const recipients = [...new Set(eligible.map(row => row.judge_id))];
  function composeSelection() {
    const query = new URLSearchParams({ event_year: String(year) });
    if (eligible.length && eligible.every(row => row.pilot_id === eligible[0].pilot_id)) {
      query.set("competition_id", eligible[0].pilot_id);
    }
    navigate(`/campaigns/new?${query}`, {state: {judge_ids: recipients}});
  }
  const displayCompetitions = options.data?.competitions.filter(row => !category || row.category_slug === category) || [];
  const switchView = (next: string) => change({ view: next === "pipeline" ? "" : next, stage: "", candidate: "" });
  const toggleStage = (next: string) => change({ view: "", stage: stage === next ? "" : next, candidate: "" });
  const select = (id: string) => { setResponseNotice(""); change({ candidate: id }, false); };
  const closeEditor = () => { setEditor(null); if (params.has("add")) change({ add: "" }, false); };

  return <div className={`judge-workspace recruitment-workspace ${candidateId ? "with-detail" : ""}`}>
    <section className="judge-results" aria-label="Judge recruitment" ref={results}>
      <div className="judge-heading">
        <h1>Judge Recruitment</h1>
        <div className="judge-heading-actions">
          <TournamentSelector tournament={tournament} />
          <button type="button" aria-pressed={view === "archive"} onClick={() => switchView(view === "archive" ? "pipeline" : "archive")}>
            <Archive size={16} /> Archive
          </button>
          <button className="primary" type="button" onClick={() => setEditor({ mode: "add" })} disabled={year === null}><Plus size={17} /> Add Candidate</button>
        </div>
      </div>
      <div className="judge-metrics recruitment-metrics">
        <JudgeMetric icon={<Users />} value={summary.data?.total ?? "—"} label="Total Candidates" active={view === "pipeline" && !stage} onClick={() => switchView("pipeline")} />
        <JudgeMetric icon={<UserRoundPlus />} value={summary.data?.requests ?? "—"} label="New Requests" active={view === "requests"} onClick={() => switchView("requests")} />
        <JudgeMetric icon={<ClipboardCheck />} value={summary.data ? summary.data.stages.approved ?? 0 : "—"} label="Approved" active={stage === "approved"} onClick={() => toggleStage("approved")} />
        <JudgeMetric icon={<Mail />} value={summary.data?.contacted ?? "—"} label="Contacted" color="blue" active={stage === "contacted"} onClick={() => toggleStage("contacted")} />
        <JudgeMetric icon={<CalendarCheck />} value={summary.data?.confirmed ?? "—"} label="Confirmed" color="green" onClick={() => navigate(directoryPath)} />
      </div>
      <WorkspaceFilters workspace={workspace} recruitment />
      <ErrorBox error={tournament.error || list.error || summary.error || options.error} />
      <ErrorBox error={selectionError} />
      {selecting && <span role="status">Selecting all matching candidates…</span>}
      {responseNotice && <div className="notice" role="status">{responseNotice}</div>}
      {year === null ? tournament.isPending ? <Loading /> : <Empty>No tournament is available.</Empty> :
        <div className="judge-table-wrap">
          <table className="judge-table">
            <thead><tr><th className="judge-check" scope="col">
              <input type="checkbox" aria-label="Select all matching candidates"
                title={allChecked ? "Clear selection" : `Select all ${total} matching candidates across pages`}
                checked={allChecked} disabled={!total || selecting}
                ref={input => { if (input) input.indeterminate = checked.size > 0 && !allChecked; }}
                onChange={toggleAll} />
            </th>
              <SortColumn label="Name" active={params.get("sort") === "name"} direction={params.get("direction") || "asc"} onClick={() => workspace.sort("name", "updated", "desc")} />
              <th scope="col">Competitions</th><th scope="col">{view === "archive" ? "Outcome" : "Stage"}</th><th scope="col">Submitted By</th>
              <SortColumn label="Updated" active={(params.get("sort") || "updated") === "updated"} direction={params.get("direction") || "desc"} onClick={() => workspace.sort("updated", "updated", "desc")} />
              <th className="judge-more"><span className="visually-hidden">Actions</span></th></tr></thead>
            <tbody>{rows.map(row => <tr className={checked.has(row.id) ? "judge-selected" : ""} key={row.id}>
              <td><input type="checkbox" disabled={selecting} checked={checked.has(row.id)} aria-label={`Select ${row.name}`} onChange={event => {
                const included = event.currentTarget.checked;
                setChecked(previous => {
                  const next = new Map(previous);
                  if (included) next.set(row.id, row);
                  else next.delete(row.id);
                  return next;
                });
              }} /></td>
              <td><button className="judge-row-name" onClick={() => select(row.id)}>{row.name}</button></td>
              <td><span className="judge-competition-chip">{row.competition}</span></td><td><StagePill row={row} /></td>
              <td>{row.submitted_by}</td><td className="judge-date">{judgeDate(row.updated_at)}</td>
              <td><button type="button" className="judge-plain" aria-label={`Details for ${row.name}`} onClick={() => select(row.id)}><Ellipsis size={18} /></button></td>
            </tr>)}</tbody>
          </table>
          {list.isPending ? <Loading /> : !rows.length && <Empty>{view === "archive" ? "No archived candidates match these filters." : "No candidates match these filters."}</Empty>}
        </div>}
      {!!selected.length && <div className="judge-bulk" aria-label="Selected candidates" role="group">
        <span role="status">{selected.length} selected</span>
        {can(user, "campaigns") && <>
          <button type="button" disabled={selecting || !recipients.length} onClick={composeSelection}>
            <Mail size={15} /> Email selected ({recipients.length})
          </button>
          {eligible.length < selected.length && <span>{selected.length - eligible.length} ineligible for outreach</span>}
        </>}
        <button type="button" disabled={selecting} onClick={() => setChecked(new Map())}>Clear selection</button>
      </div>}
      <WorkspacePagination data={list.data} noun="candidates" onPage={page => change({ page: String(page) }, false)} />
    </section>
    {candidateId && (current ? <CandidatePanel key={current.id} row={current} close={() => select("")}
      onApprove={() => change({ view: "", stage: "approved", candidate: current.id })}
      onArchive={() => change({ view: "archive", stage: "", candidate: current.id })}
      onReopen={() => change({ view: "", stage: "prospect", candidate: current.id })}
      onResponseSaved={(status, messageStatus) => {
        if (status === "accepted") select("");
        else change({ view: "archive", stage: "", candidate: current.id });
        const outcome = status === "accepted" ? "Judge confirmed." : "Decline saved.";
        const email = messageStatus === "no_address" ? "This judge has no email address."
          : messageStatus === "cancelled" ? "The sandbox thank-you was suppressed. See the Outbox."
          : messageStatus === "sent" ? "Sandbox thank-you sent."
          : messageStatus === "failed" ? "The sandbox thank-you failed. See the Outbox."
          : "Sandbox thank-you queued.";
        setResponseNotice(`${outcome} ${email}`);
      }}
      edit={mode => setEditor({ mode, row: current })} /> :
      <JudgeSidePanel title="Candidate details" badge={null} close={() => select("")}><div className="judge-panel-body">
        {detail.isPending ? <Loading /> : <ErrorBox error={detail.error || "This request is in another tournament."} />}
      </div></JudgeSidePanel>)}
    {editing && <CandidateEditor key={`${editing.mode}-${editing.row?.id || year}`} editor={editing} close={closeEditor}
      defaultCompetition={competition} competitions={editing.mode === "edit" ? options.data?.competitions || [] : displayCompetitions}
      onSaved={id => { setEditor(null); change({ add: "", candidate: id, view: "", stage: "" }, false); }} />}
  </div>;
}

function CandidateEditor({ editor, competitions, defaultCompetition, close, onSaved }: {
  editor: Editor; competitions: Row[]; defaultCompetition: string; close: () => void; onSaved: (id: string) => void;
}) {
  const initial = editor.row;
  const [competition, setCompetition] = useState(initial?.pilot_id || defaultCompetition);
  const [contactSearch, setContactSearch] = useState("");
  const [existing, setExisting] = useState<Row | null>(null);
  const [name, setName] = useState(initial?.name || "");
  const [email, setEmail] = useState(initial?.email || "");
  const [phone, setPhone] = useState(initial?.phone || "");
  const contactQuery = useData<Page>(`/judges?q=${encodeURIComponent(contactSearch)}&page_size=6`, contactSearch.trim().length >= 2 && !existing && editor.mode === "add");
  const action = useAction();
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    try {
      const result = await action.mutateAsync({
        path: editor.mode === "edit" ? `/recruitment/${initial?.id}` : "/recruitment",
        method: editor.mode === "edit" ? "PATCH" : "POST",
        body: { competition_id: competition, name, email, phone, qualifications: fields.get("qualifications"),
          notes: fields.get("notes"), prior_involvement: fields.get("prior_involvement"), existing_judge_id: existing?.id || null },
      });
      onSaved(result.id);
    } catch {}
  }
  return <Modal title={editor.mode === "edit" ? "Edit judge request" : "Add candidate"} onClose={close}>
    <form onSubmit={submit} className="judge-edit-form">
      {editor.mode === "add" && <details className="pilot-existing"><summary>Use an existing contact</summary>
        <Field label="Find existing contact"><input type="search" value={contactSearch} onChange={e => { setContactSearch(e.target.value); setExisting(null); }} /></Field>
        {existing && <small>Using {existing.display_name}</small>}
        {!existing && contactQuery.data?.items.map(row => <button type="button" key={row.id} className="judge-contact-choice"
          onClick={() => { setExisting(row); setName(row.display_name); setEmail(row.primary_email || row.alternate_email || ""); setPhone(row.phone || ""); }}>
          {row.display_name} <small>{row.primary_email || row.alternate_email || row.phone}</small>
        </button>)}
      </details>}
      <Field label="Full name"><input required maxLength={400} value={name} onChange={e => setName(e.target.value)} /></Field>
      <div className="judge-form-grid"><Field label="Email"><input type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)} /></Field>
        <Field label="Phone (optional)"><input type="tel" maxLength={50} value={phone} onChange={e => setPhone(e.target.value)} /></Field></div>
      <Field label="Intended competition"><CompetitionSelect value={competition} items={competitions} onChange={setCompetition} required /></Field>
      <Field label="Qualifications"><textarea name="qualifications" required maxLength={2000} defaultValue={initial?.qualification_text || ""} /></Field>
      <Field label="Notes (optional)"><textarea name="notes" maxLength={5000} defaultValue={initial?.request_notes || ""} /></Field>
      <Field label="Prior MIST involvement (optional)"><input name="prior_involvement" maxLength={300} defaultValue={initial?.prior_involvement || ""} /></Field>
      <ErrorBox error={action.error} /><div className="form-footer"><button type="button" onClick={close}>Cancel</button>
        <button className="primary" disabled={action.isPending}>{editor.mode === "edit" ? "Save request" : "Submit for chair approval"}</button></div>
    </form>
  </Modal>;
}

function CandidatePanel({ row, close, edit, onApprove, onArchive, onReopen, onResponseSaved }: {
  row: Row; close: () => void; edit: (mode: Editor["mode"]) => void;
  onApprove: () => void; onArchive: () => void; onReopen: () => void;
  onResponseSaved: (status: FinalResponse, messageStatus: string) => void;
}) {
  const user = useUser();
  const [tab, setTab] = useState("overview");
  const [reject, setReject] = useState(false);
  const [reopen, setReopen] = useState(false);
  const [responseDraft, setResponseDraft] = useState<{ status: FinalResponse; version: string } | null>(null);
  const [unlockedResponse, setUnlockedResponse] = useState<FinalResponse | null>(null);
  const responseRequest = useRef<{ signature: string; id: string } | null>(null);
  const savingResponse = useRef(false);
  const mounted = useRef(false);
  const [editingDetails, setEditingDetails] = useState(false);
  const action = useAction();
  const review = can(user, "recruitment_review") && row.review_status === "pending" && !row.archive_status;
  const active = !row.archive_status && row.stage !== "confirmed";
  const approved = row.review_status === "approved";
  const response = responseDraft?.status ?? row.status;
  const decision = approved && active && (response === "accepted" || response === "declined") ? response as FinalResponse : null;
  const locked = !!decision && unlockedResponse !== decision;
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  useEffect(() => {
    setUnlockedResponse(null);
    if (!decision) return;
    const timer = window.setTimeout(() => setUnlockedResponse(decision), responseCooldown);
    return () => window.clearTimeout(timer);
  }, [decision]);

  function changeResponse(status: string) {
    responseRequest.current = null;
    setUnlockedResponse(null);
    action.reset();
    if (status === "accepted" || status === "declined") {
      setResponseDraft({ status, version: row.updated_at });
      return;
    }
    setResponseDraft(null);
    if (status !== row.status) action.mutate({ path: `/recruitment/${row.id}/response`, body: { status } });
  }

  async function finalizeResponse() {
    if (!decision || locked || action.isPending || savingResponse.current) return;
    savingResponse.current = true;
    const payload = { status: decision, version: responseDraft?.version ?? row.updated_at };
    try {
      const result = await action.mutateAsync({
        path: `/recruitment/${row.id}/finalize-response`,
        body: { ...payload, request_id: requestKey(responseRequest, payload) },
      });
      if (mounted.current) onResponseSaved(decision, result.message_status);
    } catch { /* Keep the staged response and request ID available for retry. */ }
    finally { savingResponse.current = false; }
  }
  const archived = ["declined", "rejected", "withdrawn"].includes(row.archive_status);
  const canReopen = (archived && row.can_reopen_archive && row.stage !== "confirmed") || (approved && active && can(user, "recruitment_review"));
  const reopenLabel = !archived ? "Return to Prospect" : row.reopen_returns_to_prospect ? "Move back to Recruitment" : "Lift tournament archive";
  const canFollowUp = approved && !row.do_not_contact && (active || (row.archive_status === "declined" && row.status === "declined"));
  const outreachPath = `/campaigns/new?competition_id=${row.pilot_id}&event_year=${row.event_year}${row.archive_status === "declined" ? "&allow_declined=1" : ""}`;
  const steps = [true, approved, row.stage === "contacted" || (row.stage === "confirmed" && !!row.last_contacted_at), row.stage === "confirmed"];
  const reviewDecision = async (decision: "approved" | "rejected") => {
    try {
      await action.mutateAsync({ path: `/recruitment/${row.id}/review`, body: { decision, version: row.updated_at } });
      setReject(false);
      if (decision === "approved") onApprove();
      else onArchive();
    } catch {}
  };
  return <JudgeSidePanel title={row.name} badge={<StagePill row={row} />} close={close}>
    <WorkspaceTabs name="Candidate details" value={tab} onChange={setTab} labels={[["overview", "Overview"], ["outreach", "Outreach"], ["notes", "Notes"], ["history", "History"]]} />
    {tab === "overview" && <div className="judge-panel-body">
      <JudgeIdentity row={row}><div className="judge-identity-meta">
        <span><Trophy size={16} />{row.competition}</span>
        {row.organization && <span><GraduationCap size={16} />{row.organization}</span>}
        {row.returning && <span><History size={16} />{row.prior_involvement || "Previous MIST involvement"}</span>}
      </div></JudgeIdentity>
      <section className="judge-detail-card candidate-progress"><h3>Recruitment Progress</h3><ol>
        {stages.map((stage, index) => <li className={steps[index] ? "complete" : ""} aria-current={row.stage === stage.id ? "step" : undefined} key={stage.id}>
          <span>{steps[index] && <Check size={15} />}</span>{stage.title}
        </li>)}
      </ol></section>
      <div className="candidate-panels">
        <section className="judge-detail-card"><h3>Judge Request Summary</h3>
          <ul className="candidate-summary">
            <li><FileText size={16} /><span className="candidate-summary-value"><strong>Requested by</strong> {row.submitted_by}</span></li>
            <li><CalendarCheck size={16} /><span className="candidate-summary-value"><strong>Requested on</strong> {judgeDate(row.created_at)}</span></li>
            <li><GraduationCap size={16} /><span className="candidate-summary-value"><strong>Qualifications</strong> {row.qualification_text || "—"}</span></li>
            <li><ClipboardList size={16} /><span className="candidate-summary-value"><strong>Notes</strong> {row.request_notes || row.contact_notes || "—"}</span></li>
          </ul>
        </section>
        <section className="judge-detail-card candidate-next"><h3>Next Steps</h3>
          {review ? <>
            <button className="primary" disabled={action.isPending} onClick={() => reviewDecision("approved")}><CircleCheck size={16} /> Approve request</button>
            <button onClick={() => edit("edit")}><Pencil size={15} /> Edit request</button>
            <button onClick={() => { action.reset(); setReject(true); }}>Reject request</button>
          </> : row.review_status === "pending" ? <p>Pending chair approval</p> : null}
          {canFollowUp && <Link className="button primary" to={outreachPath} state={{ judge_ids: [row.judge_id] }}><Send size={16} />
            {row.archive_status === "declined" ? "Manual follow-up" : row.last_contacted_at ? "Send Follow-up" : "Start Outreach"}</Link>}
          {approved && active && <>
            <Field label="Response"><select value={response} disabled={action.isPending} onChange={event => changeResponse(event.target.value)}>
              <option value="to_contact">To contact</option><option value="awaiting_response">Awaiting response</option>
              <option value="accepted">Accepted</option><option value="declined">Declined</option>
            </select></Field>
            {decision && <button type="button" className="judge-response-action" disabled={locked || action.isPending}
              aria-describedby={locked ? "judge-response-lock" : undefined} onClick={() => void finalizeResponse()}>
              {locked && <span key={decision} className="judge-response-countdown" aria-hidden="true"
                style={{ animationDuration: `${responseCooldown}ms` }} />}
              <span className="judge-response-label">
                {decision === "accepted" ? <><CircleCheck size={16} /> Confirm as Judge</> : "Save decline"}
              </span>
            </button>}
            {locked && <p id="judge-response-lock" className="caption">Wait 3 seconds before saving.</p>}
          </>}
          {row.review_status === null && active && <button onClick={() => edit("add")}>Submit for review</button>}
          {row.stage === "confirmed" && <Link className="button" to={`/judges?event_year=${row.event_year}&q=${encodeURIComponent(row.name)}`}>View in Directory</Link>}
          {!active && row.archive_status && <p>{label(row.archive_status)}</p>}
          {canReopen && <button type="button" onClick={() => { action.reset(); setReopen(true); }}>
            {reopenLabel}
          </button>}
          {row.do_not_contact && <p>Do not contact</p>}
          <ErrorBox error={action.error} />
        </section>
      </div>
    </div>}
    {tab === "outreach" && <JudgeConversations id={row.judge_id} />}
    {tab === "notes" && <div className="judge-panel-body"><section className="judge-detail-card"><h3>Request notes</h3>
      <p>{row.request_notes || row.contact_notes || "No notes recorded."}</p>{row.prior_involvement && <p>{row.prior_involvement}</p>}
      <button type="button" onClick={() => setEditingDetails(true)}><Pencil size={15} /> Edit qualifications and notes</button>
    </section></div>}
    {tab === "history" && <div className="judge-panel-body">{row.history?.length ? row.history.map((entry: Row) =>
      <article className="judge-detail-card" key={entry.id}><strong>{entry.summary}</strong><small>{entry.actor || "System"} · {judgeDate(entry.created_at)}</small></article>
    ) : <Empty>No request history recorded.</Empty>}</div>}
    {reject && <Modal title="Reject judge request" onClose={() => setReject(false)}>
      <p>Archive the request for {row.name} as Rejected?</p><ErrorBox error={action.error} />
      <div className="form-footer"><button onClick={() => setReject(false)}>Cancel</button>
        <button className="pilot-delete" disabled={action.isPending} onClick={() => reviewDecision("rejected")}>Confirm rejection</button></div>
    </Modal>}
    {reopen && <Modal title={reopenLabel} onClose={() => setReopen(false)}>
      <p>{row.reopen_returns_to_prospect
        ? `${row.name} will return to Prospect and need chair approval before outreach. Their history will be preserved.`
        : `Lift the tournament archive for ${row.name}. This request stays in their history.`}</p>
      <ErrorBox error={action.error} />
      <div className="form-footer"><button type="button" onClick={() => setReopen(false)}>Cancel</button>
        <button type="button" className="primary" disabled={action.isPending} onClick={async () => {
          try {
            await action.mutateAsync({ path: `/recruitment/${row.id}/reopen` });
            setReopen(false);
            setResponseDraft(null);
            if (row.reopen_returns_to_prospect) onReopen(); else close();
          } catch {}
        }}>Reopen request</button></div>
    </Modal>}
    {editingDetails && <JudgeDetailsEditor path={`/recruitment/${row.id}/details`}
      qualifications={row.qualification_text || ""} notes={row.request_notes || ""} close={() => setEditingDetails(false)} />}
  </JudgeSidePanel>;
}
