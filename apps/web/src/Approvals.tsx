import { ArrowRight, FolderKanban, ShieldCheck } from "lucide-react";
import { useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useData, type User } from "./api";
import { Empty, ErrorBox, Heading, Loading, Pagination } from "./ui";
import { RelativeTime } from "./RelativeTime";
import "./approvals.css";

const filters = [
  ["", "All"], ["judge", "Judges"], ["campaign", "Campaigns"], ["ticket", "Tickets"],
] as const;
const recordTypes = {
  judge: { name: "Judge request", action: "Open nomination" },
  campaign: { name: "Campaign", action: "Open campaign" },
  ticket: { name: "Ticket draft", action: "Open ticket" },
};
const statusLabels: Record<string, string> = {
  approved: "Approved", rejected: "Rejected", cancelled: "Cancelled",
  superseded: "Superseded", used: "Used", archived: "Archived",
};

type RecordKind = keyof typeof recordTypes;
type ApprovalRecord = {
  id: string;
  kind: RecordKind;
  title: string;
  reference: string;
  context: string | null;
  submitter: string | null;
  department: string | null;
  competition: string | null;
  summary: string | null;
  href: string;
  status: string;
  submitted_at: string | null;
};
type ApprovalPage = {
  items: ApprovalRecord[];
  total: number;
  total_all: number;
  pending_count: number;
  page: number;
  page_size: number;
  department: string | null;
};

export function approvalWorkspace(user?: User | null) {
  if (user?.role === "competitions_chair") return { to: "/approvals", label: "Approvals" };
  if (user?.role === "competitions_member" || user?.role === "competitions_administrator") {
    return { to: "/my-submissions", label: "My submissions" };
  }
}

function ApprovalStatus({ status, reviewer }: { status: string; reviewer: boolean }) {
  return <span className={`approval-status ${status}`}>
    {status === "pending" ? (reviewer ? "Pending review" : "Awaiting Lead") : statusLabels[status] || status}
  </span>;
}

function ApprovalPreview({ record, reviewer }: { record: ApprovalRecord; reviewer: boolean }) {
  const type = recordTypes[record.kind];
  return <>
    <div className="approval-reference">{type.name} / {record.reference}</div>
    <h2>{record.title}</h2>
    <ApprovalStatus status={record.status} reviewer={reviewer} />
    <dl>
      {record.context && <div><dt>{record.kind === "judge" ? "Competition" : "Context"}</dt><dd>{record.context}</dd></div>}
      {record.kind === "campaign" && record.competition && <div><dt>Competition</dt><dd>{record.competition}</dd></div>}
      {record.submitter && <div><dt>Submitted by</dt><dd>{record.submitter}</dd></div>}
      {record.department && <div><dt>Competition category</dt><dd>{record.department}</dd></div>}
    </dl>
    {record.summary && <p className="approval-summary">{record.summary}</p>}
    <Link className="button primary" to={record.href}>{type.action} <ArrowRight size={16} aria-hidden="true" /></Link>
  </>;
}

export function Approvals({ reviewer }: { reviewer: boolean }) {
  const [params, setParams] = useSearchParams();
  const kind = filters.find(([value]) => value === params.get("kind"))?.[0] || "";
  const requestedPage = Number(params.get("page"));
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;
  const recordId = params.get("record");
  const anchor = !params.has("page") && recordId && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(recordId) ? recordId : null;
  const endpoint = reviewer ? "/approvals" : "/submissions";
  const query = useData<ApprovalPage>(`${endpoint}?${new URLSearchParams({
    page: String(page), ...(kind && { kind }), ...(anchor && { anchor }),
  })}`);
  const visiblePage = query.data?.page ?? page;
  const lastPage = query.data ? Math.max(1, Math.ceil(query.data.total / query.data.page_size)) : page;
  const items = query.data?.items ?? [];
  const selected = items.find(row => row.id === recordId) || items[0];
  const title = reviewer ? "Approvals" : "My submissions";

  useEffect(() => {
    if (page <= lastPage) return;
    setParams(current => {
      const next = new URLSearchParams(current);
      if (lastPage === 1) next.delete("page");
      else next.set("page", String(lastPage));
      next.delete("record");
      return next;
    }, { replace: true, preventScrollReset: true });
  }, [page, lastPage, setParams]);

  function change(filter: string, nextPage?: number, record?: string) {
    const next = new URLSearchParams();
    if (filter) next.set("kind", filter);
    if (nextPage !== undefined && (nextPage > 1 || record)) next.set("page", String(nextPage));
    if (record) next.set("record", record);
    setParams(next, { replace: true, preventScrollReset: true });
  }

  return <div className="approvals-page">
    <Heading title={title}>
      {reviewer ? <span className="approval-access"><ShieldCheck size={16} aria-hidden="true" /> Review access</span>
        : query.data?.department && <span className="approval-access"><FolderKanban size={16} aria-hidden="true" /> {query.data.department}</span>}
    </Heading>
    <div className="approvals-workspace">
      <section className="approval-records" aria-label={reviewer ? "Approval records" : "Submission records"}>
        <div className="approval-filters" role="group" aria-label="Approval filters">
          {filters.map(([value, name]) => <button type="button" key={value} aria-pressed={kind === value}
            onClick={() => {
              if (kind === value) return;
              const keepSelection = selected && (!value || selected.kind === value);
              change(value, undefined, keepSelection ? selected.id : undefined);
            }}>
            {name}{!value && query.data ? ` · ${reviewer ? query.data.pending_count : query.data.total_all}` : ""}
          </button>)}
        </div>
        <div className="approval-record-head" aria-hidden="true"><span>Record</span><span>Status</span></div>
        <ErrorBox error={query.error} />
        {query.isPending || page > lastPage ? <Loading /> : query.data && (items.length ? <ul className="approval-list">
          {items.map(record => <li key={`${record.kind}-${record.id}`}>
            <button className="approval-row" type="button" aria-pressed={record === selected} onClick={() => change(kind, visiblePage, record.id)}>
              <span className="approval-row-copy">
                <strong>{record.title}</strong>
                <small>{recordTypes[record.kind].name}{record.context && ` · ${record.context}`}</small>
              </span>
              <span className="approval-row-status">
                <ApprovalStatus status={record.status} reviewer={reviewer} />
                <RelativeTime value={record.submitted_at} />
              </span>
            </button>
          </li>)}
        </ul> : <Empty>{reviewer ? "No pending approvals in this view." : "No submissions in this view."}</Empty>)}
        {query.data && page <= lastPage && (visiblePage > 1 || query.data.total > query.data.page_size) &&
          <Pagination data={query.data} onPage={next => change(kind, next)} />}
      </section>
      <section className="approval-preview" aria-label={reviewer ? "Selected approval record" : "Selected submission"}>
        {selected ? <ApprovalPreview record={selected} reviewer={reviewer} />
          : query.data && <Empty>{reviewer ? "No approval selected." : "No submission selected."}</Empty>}
      </section>
    </div>
  </div>;
}
