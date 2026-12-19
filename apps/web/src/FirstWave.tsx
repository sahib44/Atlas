import { useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { Bot } from "lucide-react";
import { useTournament } from "./CompetitionCoverage";
import { askWorkspace } from "./atlasQuestions";
import "./atlas-helper.css";
import { api, can, type User } from "./api";
import { Modal, Field, ErrorBox } from "./ui";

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
  return /\b(?:first[- ]wave|invite[s]?|invitations?|email|contact|outreach|reach out|in touch)\b/i.test(input)
    && !/\brule\s*book\b/i.test(input);
}

export type Wave = {
  event_year: number; competition_id: string; competition: string;
  matched: {id: string; name: string}[]; unresolved: string[];
  requested_time: string | null; excluded_count: number;
};

export function AtlasLauncher({user}: {user: User}) {
  const launcher = useRef<HTMLButtonElement>(null);
  const [asking, setAsking] = useState(false);
  // Resolve the initial scope before opening. A real tournament change still resets the panel.
  const {year, isPending} = useTournament();
  return <>
    <button ref={launcher} type="button" className="primary atlas-launcher" aria-label="Ask Atlas"
      disabled={isPending} aria-busy={isPending} title={isPending ? "Loading tournament…" : "Ask Atlas"}
      aria-haspopup="dialog" aria-expanded={asking} onClick={() => setAsking(true)}>
      <Bot aria-hidden="true" size={25} />
    </button>
    {asking && <AtlasPanel key={year} user={user} year={year} close={() => {
      setAsking(false);
      requestAnimationFrame(() => launcher.current?.focus());
    }} />}
  </>;
}

function AtlasPanel({year, user, close}: {year: number | null; user: User; close: () => void}) {
  const {pathname} = useLocation();
  const navigate = useNavigate();
  const [answer, setAnswer] = useState<Awaited<ReturnType<typeof askWorkspace>>>();
  const [input, setInput] = useState("");
  const [result, setResult] = useState<Wave>();
  const [error, setError] = useState<unknown>();
  const [busy, setBusy] = useState(false);
  const template = result && invitation(result.competition, result.event_year);
  const textbox = useRef<HTMLTextAreaElement>(null);
  const [question, setQuestion] = useState("");
  const invitations = can(user, "judges") && can(user, "campaigns") && year === 2027;

  function suggest(value: string) {
    setInput(value);
    textbox.current?.focus();
    const start = value.indexOf("[names]");
    if (start !== -1) textbox.current?.setSelectionRange(start, start + 7);
  }

  async function ask() {
    const message = input.trim();
    if (busy || !message) return;
    setQuestion(message);
    setAnswer(undefined);
    setError(undefined);
    setResult(undefined);
    setBusy(true);
    setInput("");
    try {
      if (message.includes("[names]")) throw new Error("Replace [names] with the judges’ full names.");
      if (!isInvitationQuestion(message)) return setAnswer(await askWorkspace(message, user, year));
      if (!invitations) throw new Error("Invitations require campaign access and the active 2027 tournament.");
      const wave = await api<Wave | {unsupported: true}>("/recruitment/ask", "POST", {question: message, event_year: year});
      if ("unsupported" in wave) return setAnswer({text: "Try “Invite Amal West for Short Film” or “Invite all eligible judges for Business Venture”. I can prepare a review only."});
      if (wave.event_year !== year || !invitation(wave.competition, year)) throw new Error("Select the active tournament with an available template.");
      setResult(wave);
    } catch (reason) {
      setError(reason);
      setInput(message);
    } finally {
      setBusy(false);
      textbox.current?.focus();
    }
  }

  return <Modal className={result ? "atlas-helper atlas-review" : "atlas-helper"} onClose={close}
    title={<><span className="atlas-caption" aria-hidden="true">MIST workspace{year && ` · ${year}`}</span>Ask Atlas</>}>
    <div className="atlas-columns">
      <section className="atlas-conversation" aria-label="Conversation">
        {!question && <div className="atlas-prompts">
          <h3>What are you working on?</h3>
          <button type="button" onClick={() => suggest("Judge coverage for Short Film?")}>Check Short Film judge coverage ↗</button>
          {invitations && <button type="button" onClick={() => suggest("First-wave emails to [names] for Short Film")}>Prepare Short Film first-wave invites ↗</button>}
        </div>}
        <div aria-live="polite">
          {question && <p className="atlas-question">{question}</p>}
          {busy && <p>Checking…</p>}
          <ErrorBox error={error} />
          {answer && <p>{answer.text}
            {answer.link && <Link to={answer.link} onClick={close}>{answer.label}</Link>}</p>}
          {result && <p>{result.matched.length === 1 ? "I found one eligible judge." : `I found ${result.matched.length} eligible judges.`}
            {!!result.unresolved.length && " I left out names without a unique eligible match."}</p>}
        </div>
        <form onSubmit={event => { event.preventDefault(); void ask(); }}>
          <Field label="Ask about your workspace"><textarea ref={textbox} required rows={3} maxLength={2000} readOnly={busy}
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
          <span className="atlas-caption">Recipients · {result.matched.length} of {result.matched.length + result.excluded_count}</span>
          {result.matched.map(person => <div className="atlas-person" key={person.id}>
            <strong>{person.name}</strong><span>Included</span>
          </div>)}
          {result.excluded_count > 0 && !result.unresolved.length &&
            <p>Excluded {result.excluded_count} nominations without a unique eligible match. Check Recruitment for details.</p>}
          {result.requested_time && <p>Requested timing · {result.requested_time}. Nothing has been scheduled.</p>}
          {result.unresolved.map(name => <div className="atlas-person atlas-excluded" key={name}>
            <strong>{name}</strong><span>Excluded · needs review</span>
          </div>)}
        </div>
        <div className="atlas-block">
          <span className="atlas-caption">Template preview</span>
          <strong>{template.subject}</strong>
          <details><summary>View email body</summary><MessagePreview body={template.body} /></details>
        </div>
        {!!result.matched.length && <div className="atlas-controls">
          <small>Verify the marked fields in the composer before saving.</small>
          <button type="button" className="primary" onClick={() => {
            if (/^\/campaigns\/new\/?$/.test(pathname) &&
                !window.confirm("Replace the current campaign? Unsaved changes will be lost.")) return;
            close();
            navigate(`/campaigns/new?competition_id=${result.competition_id}&event_year=${year}`,
              {state: {owner: user.id, wave: result}});
          }}>Open campaign</button>
        </div>}
      </section>}
    </div>
  </Modal>;
}
