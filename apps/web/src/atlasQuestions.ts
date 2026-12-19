import { api, can, type User } from "./api";
import { approvalWorkspace } from "./Approvals";

type Answer = { text: string; link?: string; label?: string };
type Competition = { id: string; category_slug: string; name: string; confirmed_count: number; required_count: number };
const normalize = (value: string) => value.trim().replace(/\s+/g, " ").toLowerCase();

export async function askWorkspace(input: string, user: User, year: number | null): Promise<Answer> {
  const query = normalize(input).replace(/[?.]$/, "");
  if (/\brule\s*book\b/.test(query)) return {text: "Verified rulebook answers aren’t available for this season."};
  if (/^(?:what(?:’s|'s| is) (?:awaiting my review|pending(?: for me)?)|(?:my )?pending (?:reviews?|approvals?|submissions?))$/.test(query)) {
    const workspace = approvalWorkspace(user);
    if (!workspace) return {text: "Your role has no approval workspace."};
    const lead = workspace.to === "/approvals";
    const {pending_count: count} = await api<{pending_count:number}>(lead ? "/approvals?page_size=1" : "/submissions?page_size=1");
    return {
      text: lead ? `${count} pending ${count === 1 ? "review" : "reviews"} in your queue.`
        : `You have ${count} ${count === 1 ? "submission" : "submissions"} awaiting Lead review.`,
      link: workspace.to, label: workspace.label,
    };
  }
  const coverage = query.match(/^(?:(?:what(?:’s|'s| is) (?:the )?)?(?:judge )?(?:coverage|(?:open )?(?:judge )?slots)|how many (?:judge )?slots (?:are )?(?:open|left)) (?:for|in) (.+)$/);
  if (coverage && can(user, "judges")) {
    const {default_year: active} = await api<{default_year:number|null}>("/competitions/tournaments");
    const requested = coverage[1].match(/^(.*?)(?: (?:in |for )?(20\d\d))?$/)!;
    if (!active || active !== year || (requested[2] && Number(requested[2]) !== active))
      return {text:"Coverage lookup requires the active tournament.", link:"/competitions", label:"Select tournament"};
    const matches: Competition[] = [];
    for (let page = 1; ; page++) {
      const result = await api<{items:Competition[];total:number}>(`/competitions?event_year=${active}&page_size=100&page=${page}`);
      matches.push(...result.items.filter(item => normalize(item.name) === requested[1]));
      if (page * 100 >= result.total || !result.items.length) break;
    }
    if (matches.length !== 1) return {text:`No unique active competition matches that name for ${active}.`, link:`/competitions?event_year=${active}`, label:"Browse competitions"};
    const item = matches[0];
    const open = item.required_count - item.confirmed_count;
    return {
      text:`${item.name} · ${active} — ${item.confirmed_count} of ${item.required_count} judges confirmed. ${open} ${open === 1 ? "slot" : "slots"} open.`,
      link:`/competitions/${item.category_slug}/${item.id}?event_year=${active}`, label:"Open competition",
    };
  }
  return {text:"Try “Judge coverage for Short Film?” or “What is awaiting my review?” For invitations, try “Invite all eligible judges for Short Film”."};
}
