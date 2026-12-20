import { createContext, useContext, useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Minus } from "lucide-react";
import { useTournament } from "./CompetitionCoverage";
import { askWorkspace } from "./atlasQuestions";
import "./atlas-helper.css";
import { api, can, requestId, type User } from "./api";
import { Field, ErrorBox } from "./ui";

const footer = "MIST NJ Competitions\nmistnj.competitions@getmistified.com | www.mistnewjersey.com";

export function invitation(competition: string, year: number) {
  if (year !== 2027 || !["Short Film", "Business Venture"].includes(competition)) return;
  const film = competition === "Short Film";
  const description = film ? "producing an original short film that encompasses this year’s theme" : "designing and pitching their own original business concepts";
  const schedule = film
    ? "This year, the competition will be judged asynchronously. Online interviews are to be conducted the week of {{verify_interview_dates}}, based on judge availability. Expect to have at most {{verify_interview_limit}} interviews. If you are available during this week, we would greatly appreciate it if you could take some time out of your day and join us as a judge."
    : "If you are available during the weekend of {{verify_dates}}, we would greatly appreciate it if you could take some time out of your day and join us as a judge. Please note that you will not be required to judge both days, and we will get back to you on which specific date and time once we finalize our program, along with further instructions.";
  return {
    subject: `You have been nominated to judge ${competition} for MIST NJ ${year}!`,
    body: `Assalamu Alaikum (May Peace and Blessings Be Upon You),

My name is {{verify_sender}} and I am a {{verify_role}} for the Muslim Inter-Scholastic Tournament of New Jersey (MIST NJ). MIST is a weekend-long tournament that brings high school students across the nation together to develop professional and creative skills and establish a sense of Islamic community!

The Muslim Inter-Scholastic Tournament was first created in 2001 by a young woman who felt that the Muslim youth needed a place where they could learn more about themselves and their faith through a variety of competitions and workshops. MIST is now proudly hosted in 17 regions around the globe. The New Jersey region was established in 2016. If you would like to know more about MIST itself, feel free to visit the MIST New Jersey website at www.mistnewjersey.com.

This year, New Jersey will be holding its {{verify_edition}} annual tournament. The MIST NJ ${year} Tournament will be in person this year on the weekend of {{verify_dates}}, inshaAllah (God-willing). The Tournament will be happening inshaAllah at {{verify_venue}}.

I am reaching out to you because you have been nominated to judge for the ${competition} competition. This competition entails competitors ${description}. Please see this year’s theme and rulebook for more information. Your competition can be found on page {{verify_page}} of the rulebook.

${schedule} Please get back to us with your availability as soon as possible.
If you have any questions or concerns, about your specific competition or the tournament itself, or would like to view previous years’ rulebooks, please do not hesitate to contact me by replying to this email.

Thank you for your time!
Wassalamu Alaikum,
{{verify_sender}}
{{verify_role}}
MIST NJ ${year}

${footer}`,
  };
}

export function MessagePreview({ body }: { body: string }) {
  if (!body.endsWith(footer)) return <p className="message-body">{body}</p>;
  return <><p className="message-body">{body.slice(0, -footer.length)}</p>
    <img src="/mist-nj.png" alt="MIST New Jersey" width={114} style={{display:"block", background:"white", padding:6, borderRadius:6}} />
    <strong>MIST NJ Competitions</strong><div style={{overflowWrap: "anywhere"}}>
      <a href="mailto:mistnj.competitions@getmistified.com">mistnj.competitions@getmistified.com</a>
      {" | "}<a href="https://www.mistnewjersey.com">www.mistnewjersey.com</a>
    </div></>;
}

// Route invitation questions only. The server decides scope and resolves every recipient.
export function isInvitationQuestion(input: string) {
  return /\b(?:first[- ]waves?|follow[- ]?ups?|reminders?|invite[s]?|invitations?|emails?|contact|outreach|reach out|in touch)\b/i.test(input)
    && !/\brule\s*book\b/i.test(input);
}

type Timing = { status: "ready"; label: string } | { status: "late"; proposal: string } |
  { status: "ambiguous" | "unclear" | "needs_date" | "past" };
type TimeNote = { raw_clock?: string | null; requested_time: string | null; timing: Timing | null };
type Contact = {judge_id: string; name: string; status: string; unanswered: boolean; age_days: number | null};

function sentAge(days: number | null) {
  if (days === null) return "sent date unknown";
  return days === 0 ? "sent less than a day ago" : `sent ${days} day${days === 1 ? "" : "s"} ago`;
}

const fallbackReasons = {
  daily: "Atlas reached its daily Gemini limit.",
  minute: "Atlas reached its per-minute Gemini limit.",
  input: "This request exceeds the Gemini input limit.",
  provider: "Gemini returned a rate limit (429). Atlas paused requests until midnight Pacific.",
  unavailable: "Gemini usage is unavailable.",
};

type GeminiUsage = {
  used: number; limit: number; minute_used: number; minute_limit: number;
  reset_at: string | null; reason: keyof typeof fallbackReasons | null;
};

type PendingFirstWave = {audience: "approved" | "named" | "unspecified"; candidates: string[]; time: string};

type PlannerInfo = Pick<Wave, "outreach_planner" | "gemini_usage">;

function PlannerStatus({wave}: {wave: PlannerInfo}) {
  const {outreach_planner: mode, gemini_usage: usage} = wave;
  if (!mode) return null;
  const reason = usage?.reason;
  return <div role="status">
    {mode === "fallback"
      ? <p>{reason ? fallbackReasons[reason] : "Demo planner unavailable."} Atlas checked this preview locally.</p>
      : <p>{mode === "live" ? "Gemini" : "Mock"} demo · Atlas verified this preview locally.</p>}
    {mode !== "fallback" && reason === "unavailable" && <small>{fallbackReasons.unavailable}</small>}
    {usage?.reset_at && reason !== "unavailable" && <small>
      Atlas Gemini request attempts · {usage.used}/{usage.limit} today · {usage.minute_used}/{usage.minute_limit} in the last 60 seconds.
      {" "}Daily limit resets at midnight Pacific on <time dateTime={usage.reset_at}>
        {new Date(usage.reset_at).toLocaleDateString("en-US", {timeZone: "America/Los_Angeles", month: "short", day: "numeric"})}
      </time>. Excludes requests outside Atlas.
    </small>}
  </div>;
}

export type Wave = TimeNote & {
  gemini_usage?: GeminiUsage;
  event_year: number; competition_id: string; competition: string;
  matched: {id: string; name: string}[]; unresolved: string[];
  excluded_count: number; confirmed_count: number; reserved_count: number; available_slots: number;
  outstanding_invitations?: Contact[];
  contacted_recipients?: Contact[];
  needs_audience: boolean; continuation: boolean; fresh_intent?: true;
  outreach_planner?: "mock" | "live" | "fallback";
};

// A history entry carries only an opaque key. Scope changes and page reloads drop the names.
type Transfer = { key: string; owner: string; wave: Wave };
const TransferContext = createContext<{current: Transfer | null} | null>(null);
export function WaveTransfer({children}: {children: ReactNode}) {
  const transfer = useRef<Transfer | null>(null);
  return <TransferContext.Provider value={transfer}>{children}</TransferContext.Provider>;
}

export function useTransferredWave(owner: string | undefined, competition: string | null, year: number) {
  const entry = useContext(TransferContext)?.current;
  const {state} = useLocation();
  if (entry && entry.key === state?.waveKey && entry.owner === owner &&
      entry.wave.competition_id === competition && entry.wave.event_year === year) return entry.wave;
}

export function initialSelection(wave: Pick<Wave, "matched" | "available_slots">) {
  return wave.matched.length <= wave.available_slots ? wave.matched.map(item => item.id) : [];
}

function timeNote(note: TimeNote): TimeNote {
  const {timing, requested_time} = note;
  const raw_clock = note.raw_clock ?? requested_time;
  const label = timing?.status === "ready" && raw_clock && !/\bET\b/i.test(raw_clock)
    ? `${raw_clock} (${timing.label})` : requested_time;
  return {timing, requested_time: label, raw_clock};
}

type AtlasStarOrigin = { x: number; y: number; size: number };
type AtlasGlassFrame = {
  top: string; left: string; width: string; height: string; borderRadius: string;
  boxShadow: string; borderColor: string; borderTopColor: string; backdropFilter: string;
};
type AtlasLaunchOrigin = {
  direction: "open" | "close"; stars: AtlasStarOrigin[]; frame: AtlasGlassFrame; paint: string; ink: string; labelOpacity: number;
};
function glassFrame(element: Element, style: CSSStyleDeclaration): AtlasGlassFrame {
  const {left, top, width, height} = element.getBoundingClientRect();
  return {
    left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px`,
    borderRadius: `${Math.min(parseFloat(style.borderTopLeftRadius), width / 2, height / 2)}px`,
    boxShadow: style.boxShadow, borderColor: style.borderColor, borderTopColor: style.borderTopColor,
    backdropFilter: style.backdropFilter === "none" ? "blur(0px) saturate(100%)" : style.backdropFilter,
  };
}
const atlasStars = [
  {x: 7, y: 16, r: 4}, {x: 15, y: 8, r: 5}, {x: 21, y: 19, r: 3},
];
function starCenter(element: Element): AtlasStarOrigin {
  const {x, y, width, height} = element.getBoundingClientRect();
  return {x: x + width / 2, y: y + height / 2, size: width / Math.SQRT2};
}

const atlasMotion = "(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)";
function readLauncher(button: HTMLButtonElement, direction: AtlasLaunchOrigin["direction"]): AtlasLaunchOrigin {
  const style = getComputedStyle(button);
  const label = button.querySelector(".atlas-launcher-label");
  return {
    direction, stars: Array.from(button.querySelectorAll(".atlas-star"), starCenter),
    frame: glassFrame(button, style), paint: style.background, ink: style.color,
    labelOpacity: label ? Number(getComputedStyle(label).opacity) : 0,
  };
}

export function AtlasLauncher({user}: {user: User}) {
  const launcher = useRef<HTMLButtonElement>(null);
  const [asking, setAsking] = useState(false);
  const [chat, setChat] = useState(0);
  const [origins, setOrigins] = useState<AtlasLaunchOrigin | null>(null);
  const [returnedFocus, setReturnedFocus] = useState(false);
  const finishClose = useCallback(() => {
    setOrigins(null);
    setReturnedFocus(true);
    setAsking(false);
  }, []);
  useLayoutEffect(() => {
    if (!asking && returnedFocus) launcher.current?.focus({preventScroll: true});
  }, [asking, returnedFocus]);
  const requestClose = (dialog: HTMLDialogElement) => {
    if (origins?.direction === "close") return;
    const target = launcher.current;
    // An interruption or unsupported input mode closes directly without flashing the open box.
    if (!target || !matchMedia(atlasMotion).matches || dialog.dataset.glassFlight) {
      finishClose();
      return;
    }
    target.dataset.measureCompact = "true";
    target.hidden = false;
    try {
      setOrigins(readLauncher(target, "close"));
    } finally {
      target.hidden = true;
      delete target.dataset.measureCompact;
    }
  };
  // Resolve the initial scope before opening. A real tournament change still resets the panel.
  const {year, isPending} = useTournament();
  return <>
    <button ref={launcher} type="button" className="atlas-launcher" aria-label="Ask Atlas"
      disabled={isPending} aria-busy={isPending} title={isPending ? "Loading tournament…" : "Ask Atlas"}
      aria-haspopup="dialog" aria-expanded={asking} hidden={asking}
      data-returned-focus={returnedFocus || undefined}
      onBlur={() => setReturnedFocus(false)} onPointerEnter={() => setReturnedFocus(false)}
      onClick={event => {
        setOrigins(matchMedia(atlasMotion).matches ? readLauncher(event.currentTarget, "open") : null);
        setReturnedFocus(false);
        setAsking(true);
      }}>
      <svg className="atlas-constellation" viewBox="0 0 162 46" fill="none" aria-hidden="true">
        <path className="atlas-constellation-origin" d="m128 26 8-8 6 11" stroke="currentColor" />
        <path className="atlas-constellation-network" pathLength="1"
          d="m3 32 20-4 15-16 28 22 20-18 26-4 14 22 22-10 12-14M23 28l43 6 46-22 36 12"
          stroke="currentColor" strokeWidth=".9" />
        <path className="atlas-constellation-points"
          d="m3 30 2 2-2 2-2-2 2-2Zm35-20 2 2-2 2-2-2 2-2Zm28 22 2 2-2 2-2-2 2-2Zm20-18 2 2-2 2-2-2 2-2Zm40 18 2 2-2 2-2-2 2-2Zm34-24 2 2-2 2-2-2 2-2Z"
          fill="currentColor" />
        <path className="atlas-star atlas-star-one" d="m128 22 4 4-4 4-4-4 4-4Z" fill="currentColor" />
        <path className="atlas-star atlas-star-two" d="m136 13 5 5-5 5-5-5 5-5Z" fill="currentColor" />
        <path className="atlas-star atlas-star-three" d="m142 26 3 3-3 3-3-3 3-3Z" fill="currentColor" />
      </svg>
      <span className="atlas-launcher-label" aria-hidden="true">Ask Atlas?</span>
    </button>
    {/* The authenticated SessionScope remounts on identity or permission changes. */}
    <AtlasPanel key={`${year}:${chat}`} user={user} year={year} open={asking} origins={origins}
      newChat={() => { setOrigins(null); setChat(n => n + 1); }}
      close={finishClose} requestClose={requestClose} />
  </>;
}

const demoCandidates = new Map([
  ["Sam Sample", "candidate_a"], ["Jo Sample", "candidate_b"], ["Rae Sample", "candidate_c"],
]);

function AtlasPanel({year, user, open, origins, close, requestClose, newChat}: {
  year: number | null; user: User; open: boolean; origins: AtlasLaunchOrigin | null; close: () => void; requestClose: (dialog: HTMLDialogElement) => void; newChat: () => void;
}) {
  const {pathname, key: routeKey} = useLocation();
  const navigate = useNavigate();
  const [lookupChoices, setLookupChoices] = useState<string[]>([]);
  const [answer, setAnswer] = useState<Awaited<ReturnType<typeof askWorkspace>>>();
  const [input, setInput] = useState("");
  const [result, setResult] = useState<Wave>();
  const semantic = user.semantic_mode === true;
  const [planner, setPlanner] = useState<PlannerInfo>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const template = result && invitation(result.competition, result.event_year);
  const textbox = useRef<HTMLTextAreaElement>(null);
  const headerConstellation = useRef<SVGSVGElement>(null);
  const travel = useRef<HTMLSpanElement>(null);
  const flight = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const header = headerConstellation.current;
    const dialog = header?.closest("dialog");
    const layers = travel.current;
    const glass = flight.current;
    if (!open || !origins || !header || !dialog || !layers || !glass) return;

    const style = getComputedStyle(dialog);
    const closing = origins.direction === "close";
    const workspace = glassFrame(dialog, style);
    const sourceSurface = glass.querySelector<HTMLElement>(".atlas-flight-source")!;
    const targetSurface = glass.querySelector<HTMLElement>(".atlas-flight-target")!;
    const label = glass.querySelector<HTMLElement>(".atlas-flight-label")!;
    const landing = Array.from(header.querySelectorAll(".atlas-header-star"), starCenter);
    const [time, ...curve] = style.getPropertyValue("--atlas-extend-motion").trim().split(" ");
    const duration = (parseFloat(time) * (time.endsWith("ms") ? 1 : 1000)) || 560;
    const easing = curve.join(" ") || "cubic-bezier(.2,.8,.16,1)";
    const frames = <T,>(from: T, to: T) => closing ? [to, from] : [from, to];

    // One shell, measured from the actual source and destination on both legs.
    sourceSurface.style.background = origins.paint;
    targetSurface.style.background = style.background;
    label.style.color = origins.ink;
    dialog.dataset.glassFlight = "true";
    const shell = glass.animate(frames(origins.frame, workspace), {duration, easing, fill: "both"});
    const content = closing
      ? [{opacity: 1}, {opacity: 0, offset: .24}, {opacity: 0}]
      : [{opacity: 0}, {opacity: 0, offset: .55}, {opacity: 1}];
    const animations = [
      shell,
      sourceSurface.animate(frames({opacity: 1}, {opacity: 0}), {duration, easing, fill: "both"}),
      targetSurface.animate(frames({opacity: 0}, {opacity: 1}), {duration, easing, fill: "both"}),
      label.animate([{opacity: closing ? 0 : origins.labelOpacity}, {opacity: 0, offset: .19}, {opacity: 0}], {duration, fill: "both"}),
      ...Array.from(dialog.querySelectorAll(":scope > header, :scope > .atlas-columns"), part =>
        part.animate(content, {duration, fill: "both"})),
      header.animate(closing ? [{opacity: 0}] : [{opacity: 0}, {opacity: 0, offset: .93}, {opacity: 1}], {duration, fill: "both"}),
      ...Array.from(layers.children, (layer, index) => {
        const source = origins.stars[index];
        const target = landing[index];
        return layer.animate(frames(
          {transform: `translate(${source.x}px,${source.y}px) rotate(45deg) scale(${source.size})`, opacity: 1},
          {transform: `translate(${target.x}px,${target.y}px) rotate(45deg) scale(${target.size})`, opacity: 1},
        ), {duration, easing, fill: closing ? "both" : "none"});
      }),
    ];
    const start = document.timeline.currentTime;
    if (typeof start === "number") for (const animation of animations) animation.startTime = start;
    const motion = matchMedia(atlasMotion);
    const cleanup = () => {
      animations.forEach(animation => animation.cancel());
      glass.hidden = true;
      delete dialog.dataset.glassFlight;
      window.removeEventListener("resize", finish);
      motion.removeEventListener("change", finish);
    };
    const finish = () => {
      if (closing) close(); // Keep the final frame painted until the dialog disappears.
      else cleanup();
    };
    glass.hidden = false;
    void shell.finished.then(finish, () => {});
    window.addEventListener("resize", finish, {once: true});
    motion.addEventListener("change", finish, {once: true});
    return cleanup;
  }, [open, origins, close]);
  const [question, setQuestion] = useState("");
  const [history, setHistory] = useState<{question: string; reply: string}[]>([]);
  const previous = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (open) textbox.current?.focus({preventScroll: true});
  }, [open]);
  useEffect(() => {
    if (previous.current) previous.current.scrollTop = previous.current.scrollHeight;
  }, [history, open]);
  const invitations = can(user, "judges") && can(user, "campaigns") && year === 2027;

  function suggest(value: string) {
    setInput(value);
    textbox.current?.focus();
    const start = value.indexOf("[names]");
    if (start !== -1) textbox.current?.setSelectionRange(start, start + 7);
  }

  const transfer = useContext(TransferContext);
  const [selected, setSelected] = useState<string[]>([]);
  const [pendingFirstWave, setPendingFirstWave] = useState<PendingFirstWave>();
  const [missing, setMissing] = useState<{field: "competition" | "type"; original: string}>();
  const pending = useRef<AbortController | null>(null);
  const handoff = useRef<AbortController | null>(null);
  useEffect(() => () => pending.current?.abort(), []);
  // Chat can finish in the background. A composer handoff belongs only to the
  // page where the organizer requested it and checked for unsaved changes.
  useLayoutEffect(() => () => handoff.current?.abort(), [open, routeKey]);
  const timing = result?.timing;
  const contacted = result?.contacted_recipients ?? [];
  const waiting = (result?.outstanding_invitations ?? []).filter(
    person => !contacted.some(other => other.judge_id === person.judge_id)
  );
  const unresolved = result?.unresolved.filter(name => !contacted.some(
    person => person.name.toLowerCase() === name.toLowerCase()
  )) ?? [];
  const chosen = result?.matched.filter(person => selected.includes(person.id)) ?? [];
  const canOpen = result && chosen.length > 0 && chosen.length <= result.available_slots &&
    (!timing || timing.status === "ready") && !busy && !error;

  function acceptProposal() {
    if (!result || timing?.status !== "late") return;
    setResult({...result, timing: null, raw_clock: null, requested_time: timing.proposal});
    setError(undefined);
  }

  async function openCampaign() {
    if (!result || !canOpen || !transfer || pending.current) return;
    if (/^\/campaigns\/new\/?$/.test(pathname) &&
        !window.confirm("Replace the current campaign? Unsaved changes will be lost.")) return;
    const request = new AbortController();
    handoff.current = request;
    pending.current = request;
    setBusy(true);
    try {
      const fresh = await api<Wave>("/recruitment/first-wave", "POST", {
        competition: result.competition, competition_id: result.competition_id,
        owner_id: user.id, event_year: year, names: chosen.map(person => person.name),
      }, request.signal);
      if (request.signal.aborted) return;
      if (fresh.competition_id !== result.competition_id || fresh.event_year !== year ||
          fresh.unresolved.length || fresh.matched.length !== chosen.length ||
          fresh.matched.some(m => !selected.includes(m.id)) || fresh.available_slots < chosen.length) {
        setSelected([]);
        setResult({...result, available_slots: fresh.available_slots, reserved_count: fresh.reserved_count,
          confirmed_count: fresh.confirmed_count});
        throw new Error("Eligibility or open slots changed. Ask again to refresh the list.");
      }
      const key = requestId();
      transfer.current = {key, owner: user.id, wave: {...result, matched: chosen}};
      close();
      navigate(`/campaigns/new?competition_id=${result.competition_id}&event_year=${year}`,
        {state: {waveKey: key}});
    } catch (reason) {
      if (!request.signal.aborted) setError(reason);
    } finally {
      handoff.current = null;
      pending.current = null;
      setBusy(false);
    }
  }

  async function ask() {
    const message = input.trim();
    if (busy || pending.current || !message) return;
    if (question) {
      const audience = result?.needs_audience ? "Awaiting recipients" :
        chosen.length ? chosen.map(person => person.name).join(", ") : "No recipients selected";
      const time = timing?.status === "late" ? `Proposed ${timing.proposal}` : result?.requested_time;
      const summary = result && [result.competition, audience, time].filter(Boolean).join(" · ");
      const reply = error ? "Couldn’t complete this request." : answer?.text || summary || "Needs clarification";
      setHistory(turns => [...turns.slice(-29), {question, reply}]);
    }
    setLookupChoices([]);
    setQuestion(message);
    setAnswer(undefined);
    setError(undefined);
    setInput("");
    const localConfirmation = !semantic || (waiting.length > 0 && chosen.length > 0 && (!timing || timing.status === "ready"));
    if (result && localConfirmation && /^(yes|confirm|use it|yes please)[.!]?$/i.test(message)) {
      if (timing?.status === "late") acceptProposal();
      else if (chosen.length) setAnswer({text: "Review the recipients before opening the campaign."});
      else setAnswer({text: "Choose eligible recipients to continue."});
      return;
    }
    const request = new AbortController();
    pending.current = request;
    setBusy(true);
    try {
      let turn = message;
      if (!semantic) {
        if (message.includes("[names]")) throw new Error("Replace [names] with the judges’ full names.");
        const workspace = /\b(coverage|slots|approvals?|submissions?|review|rule\s*book)\b/i.test(message);
        if (!isInvitationQuestion(message) && (workspace || (!result && !missing))) {
          setResult(undefined);
          setPlanner(undefined);
          setMissing(undefined);
          return setAnswer(await askWorkspace(message, user, year));
        }
        if (missing?.field === "competition" && /^(short film|business venture)$/i.test(message)) {
          turn = /\bgroup projects\b/i.test(missing.original)
            ? missing.original.replace(/\bgroup projects\b/i, message)
            : missing.original.replace(/\bfirst[- ]waves?\b/i, match => message + " " + match);
        } else if (missing?.field === "type" && /^first[- ]waves?$/i.test(message)) {
          turn = missing.original.replace(/\bemails?\b/i, "first waves");
        }
        if (timing?.status === "ambiguous" && /^[ap]\.?m\.?$/i.test(message) && result?.requested_time) {
          turn = result.requested_time.replace(/\d{1,2}(:\d{2})?/, value => value + message);
        }
        if (timing?.status === "needs_date" && result?.requested_time &&
            /^(today|tomorrow|tmrw|(?:next )?(?:mon|tues|wednes|thurs|fri|satur|sun)day)[.!]?$/i.test(message)) {
          const day = message.replace(/[.!]$/, "");
          turn = `make it ${result.requested_time} ${day}`;
        }
      }
      if (!invitations) throw new Error("Invitations require campaign access and the active 2027 tournament.");
      type Reply = Wave | {pending_first_wave: PendingFirstWave} | {read_answer: string; template_competitions?: string[]; read_choices?: string[]} | {unsupported: true} | {clarify_only: true} | {accept_proposal: true} | (TimeNote & {timing_only: true});
      const wave = await api<Reply & PlannerInfo>("/recruitment/ask", "POST", {
        question: turn, event_year: year, owner_id: user.id, context_competition: result?.competition,
        ...(semantic && {
          context_candidates: chosen.flatMap(person => demoCandidates.get(person.name) ?? []),
          pending_first_wave: pendingFirstWave,
          pending_clock: timing ? (result?.raw_clock ?? result?.requested_time) : undefined,
          pending_morning: timing?.status === "late",
        }),
      }, request.signal);
      if ("pending_first_wave" in wave) {
        setPendingFirstWave(wave.pending_first_wave);
        setPlanner({outreach_planner: wave.outreach_planner, gemini_usage: wave.gemini_usage});
        setLookupChoices(["Short Film", "Business Venture"]);
        setAnswer({text: "Which competition? I’ll keep the audience and timing you asked for."});
        return;
      }
      setPendingFirstWave(undefined);
      if ("read_answer" in wave) {
        setLookupChoices(wave.read_choices ?? []);
        const subjects = (wave.template_competitions ?? []).map(c => invitation(c, year)?.subject).filter(Boolean);
        setPlanner({outreach_planner: wave.outreach_planner, gemini_usage: wave.gemini_usage});
        setAnswer({text: [wave.read_answer, ...subjects].join(" ")});
        return;
      }
      setMissing(undefined);
      setPlanner({outreach_planner: wave.outreach_planner, gemini_usage: wave.gemini_usage});
      if ("accept_proposal" in wave) {
        if (timing?.status === "late") acceptProposal();
        else setAnswer({text: "There’s no proposed time to confirm. What day and time should I use?"});
        return;
      }
      if ("clarify_only" in wave) {
        setAnswer({text: "What would you like to change in the preview?"});
        return;
      }
      if ("unsupported" in wave) {
        if (semantic) return setAnswer({text: "Please specify the competition or the fictional nominees for this first wave."});
        const known = message.match(/\b(short film|business venture)\b/ig) ?? [];
        if (/\b(follow[- ]?ups?|reminders?)\b/i.test(message)) {
          return setAnswer({text: "No approved template is available for that email type."});
        }
        if (!known.length && /\bfirst[- ]waves?\b/i.test(message)) {
          setMissing({field: "competition", original: message});
          return setAnswer({text: "Which competition? First-wave templates are available for Short Film and Business Venture."});
        }
        if (known.length === 1 && /\bemails?\b/i.test(message) && !/first[- ]wave/i.test(message)) {
          setMissing({field: "type", original: message});
          return setAnswer({text: "Which email type? I can preview first waves."});
        }
        return setAnswer({text: "I couldn’t match that request. Try “Send Short Film first waves”."});
      }
      if ("timing_only" in wave) {
        if (result) setResult({...result, ...timeNote(wave)});
        return;
      }
      if (wave.event_year !== year || !invitation(wave.competition, year)) throw new Error("Select the active tournament with an available template.");
      const preserve = result && !wave.fresh_intent && !wave.timing &&
        (wave.continuation || (result.competition_id === wave.competition_id && !wave.needs_audience));
      setResult({...wave, ...timeNote(preserve ? result : wave)});
      setSelected(initialSelection(wave));
    } catch (reason) {
      setError(reason);
      setInput(message);
    } finally {
      pending.current = null;
      setBusy(false);
      if (textbox.current?.closest("dialog")?.contains(document.activeElement)) textbox.current.focus();
    }
  }
  if (!open) return null;
  return <><dialog open aria-label="Ask Atlas" inert={origins?.direction === "close"}
    data-morph-on-open={origins?.direction === "open" ? true : undefined}
    data-morph-on-close={origins?.direction === "close" ? true : undefined}
    className={result ? "atlas-helper atlas-review" : "atlas-helper"}
    onKeyDown={event => {
      if (event.key === "Escape" && !event.nativeEvent.isComposing) {
        event.stopPropagation();
        requestClose(event.currentTarget);
      }
    }}>
    <header>
      <svg className="atlas-header-constellation" ref={headerConstellation}
        viewBox="0 0 28 28" width="28" height="28" fill="none" aria-hidden="true">
        <path d="m7 16 8-8 6 11" stroke="currentColor" opacity=".43" />
        {atlasStars.map(({x, y, r}, i) =>
          <path className="atlas-header-star" key={i}
            d={`m${x} ${y-r} ${r} ${r}-${r} ${r}-${r}-${r} ${r}-${r}Z`} fill="currentColor" />)}
      </svg>
      <h2><span className="atlas-caption" aria-hidden="true">MIST workspace{year && ` · ${year}`}</span>Ask Atlas</h2>
      <button type="button" className="atlas-new" onClick={newChat}>New chat</button>
      <button type="button" aria-label="Close dialog" onClick={event => {
        const dialog = event.currentTarget.closest("dialog");
        if (dialog) requestClose(dialog);
      }}><Minus size={18} aria-hidden="true" /></button>
    </header>
    <div className="atlas-columns">
      <section className="atlas-conversation" aria-label="Conversation">
        {semantic && <p id="atlas-demo-notice"><strong>Synthetic demo only.</strong> Use fictional names and details.
          Your message may be sent to Gemini. Never enter personal or confidential information.</p>}
        {semantic && !question && <button type="button" onClick={() => suggest("Let's send some Short Film first waves")}>
          Prepare Short Film first-wave invites ↗
        </button>}
        {!semantic && !question && <div className="atlas-prompts">
          <h3>What are you working on?</h3>
          <button type="button" onClick={() => suggest("Judge coverage for Short Film?")}>Check Short Film judge coverage ↗</button>
          {invitations && <button type="button" onClick={() => suggest("First-wave emails to [names] for Short Film")}>Prepare Short Film first-wave invites ↗</button>}
        </div>}
        {!!history.length && <ol ref={previous} className="atlas-history" aria-label="Earlier messages" tabIndex={0}>
          {history.map((turn, index) => <li key={index}>
            <p className="atlas-question">{turn.question}</p>
            <p>{turn.reply}</p>
          </li>)}
        </ol>}
        <div aria-live="polite">
          {question && <p className="atlas-question">{question}</p>}
          {busy && <p>Checking…</p>}
          <ErrorBox error={error} />
          {lookupChoices.map(choice => <button key={choice} type="button" onClick={() => suggest(choice)}>{choice}</button>)}
          {answer && <p>{answer.text}
            {answer.link && <Link to={answer.link} onClick={close}>{answer.label}</Link>}</p>}
          {!!waiting.length && <div>
            <strong>Waiting for a reply</strong>
            {waiting.map(person => <p key={person.judge_id}>{person.name} · {sentAge(person.age_days)}</p>)}
            {!answer && chosen.length > 0 && (!timing || timing.status === "ready") &&
              <p>Continue with this draft?</p>}
          </div>}
          {!!contacted.length && <div>
            {contacted.map(person => <p key={person.judge_id}>{person.name} · First wave {sentAge(person.age_days)}
              {person.unanswered ? " · Waiting for a reply" : person.status !== "sent" && ` · ${person.status}`}</p>)}
            <p>No follow-up template is available.</p>
          </div>}
          {planner && <PlannerStatus wave={planner} />}
          {result?.needs_audience && <p>Who do you want to send it to?</p>}
          {result && !result.needs_audience && <p>{result.matched.length === 1 ? "I found one eligible judge." : `I found ${result.matched.length} eligible judges.`}
            {!!unresolved.length && " I left out names without a unique eligible match."}</p>}
          {result && result.available_slots === 0 && <p>No open spots. You can still review the template.</p>}
          {result && result.available_slots > 0 && result.matched.length > result.available_slots &&
            <p>Choose up to {result.available_slots} from the list.</p>}
          {timing?.status === "ambiguous" && <p>Did you mean AM or PM?</p>}
          {timing?.status === "needs_date" && <p>Which day should I use for that time? Nothing has been scheduled.</p>}
          {timing?.status === "past" && <p>That time has already passed today. Which other day or time works?</p>}
          {timing?.status === "unclear" && <p>What time should I use for this preview?</p>}
          {timing?.status === "late" && <>
            <p>That’s past the 5 p.m. ET cutoff. Use {timing.proposal} instead? Nothing has been scheduled.</p>
            <button type="button" disabled={busy} onClick={acceptProposal}>Use tomorrow at 8 a.m. ET</button>
          </>}
        </div>
        <form onSubmit={event => { event.preventDefault(); void ask(); }}>
          <Field label="Ask about your workspace"><textarea ref={textbox} aria-describedby={semantic ? "atlas-demo-notice" : undefined} required rows={3} maxLength={2000} readOnly={busy}
            placeholder="Ask about judge coverage or outreach…"
            value={input} onChange={e => setInput(e.target.value)} /></Field>
          <div className="atlas-controls">
            <span className="atlas-caption">Sandbox email</span>
            <button className="primary" disabled={busy || !input.trim()}>Ask</button>
          </div>
        </form>
      </section>
      {result && template && <section className="atlas-invite" aria-label="Review first-wave invite">
        <span className="atlas-caption">Email outreach / {result.competition}</span>
        <h3>Review first-wave invite</h3>
        <div className="atlas-block">
          <p>{result.available_slots} open · {result.confirmed_count} confirmed · {result.reserved_count} reserved</p>
          <span className="atlas-caption">Recipients · {chosen.length} selected</span>
          <div className="atlas-options">
            {result.matched.map(person => <label className="atlas-person" key={person.id}>
              <input type="checkbox" checked={selected.includes(person.id)}
                disabled={busy || (!selected.includes(person.id) && chosen.length >= result.available_slots)}
                onChange={e => setSelected(e.target.checked ? [...selected, person.id] : selected.filter(id => id !== person.id))} />
              <strong>{person.name}</strong>
            </label>)}
          </div>
          {result.excluded_count > 0 && !result.unresolved.length &&
            <p>Excluded {result.excluded_count} nominations without a unique eligible match. Check Recruitment for details.</p>}
          {result.requested_time && (!timing || timing.status === "ready") && <p>Requested timing · {result.requested_time}. Nothing has been scheduled.</p>}
          {unresolved.map(name => <div className="atlas-person atlas-excluded" key={name}>
            <strong>{name}</strong><span>Excluded · needs review</span>
          </div>)}
        </div>
        <div className="atlas-block">
          <span className="atlas-caption">Template preview</span>
          <strong>{template.subject}</strong>
          <details><summary>View email body</summary><MessagePreview body={template.body} /></details>
        </div>
        <div className="atlas-controls">
          <small>Verify the marked fields in the composer before saving.</small>
          <button type="button" className="primary" disabled={!canOpen} onClick={openCampaign}>Open campaign</button>
        </div>
      </section>}
    </div>
  </dialog>
  {origins && createPortal(<>
    <span className="atlas-flight-shell" ref={flight} hidden aria-hidden="true">
      <i className="atlas-flight-source" />
      <i className="atlas-flight-target" />
      <span className="atlas-flight-label">Ask Atlas?</span>
    </span>
    <span className="atlas-star-travel" ref={travel} aria-hidden="true">
      {atlasStars.map((_, index) => <i key={index} />)}
    </span>
  </>, document.body)}
  </>;
}
