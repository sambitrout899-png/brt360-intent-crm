import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Lead, Opportunity, Quote } from "../api/types";
import { useIncremental, useList } from "../api/useData";
import { useIntentRefresh, useWorkspace } from "../workspace";
import { QuoteWorkbench } from "../components/orders/OrderWorkbench";
import PresalesNetwork from "../components/PresalesNetwork";
import { RecordButtonRow } from "../components/RecordButtons";
import { useRecordButtons } from "../components/useRecordButtons";
import LeadEffortPanel from "../components/LeadEffortPanel";
import LeadInsights from "../components/LeadInsights";
import SalesAnalyst from "../components/SalesAnalyst";
import { Drawer } from "./fieldservice/ui";

/* The Sales Pipeline: one search over every lead, opportunity and quote (number, customer, product, owner, region ...),
   quick filters (mine, when, status, owner, region), sortable lists where a row opens its record - and the stage board. */

const COLUMN_CARDS = 25; // a board column draws its first cards; "Show all" draws the rest
const STAGES: Opportunity["stage"][] = ["draft", "qualified", "configured", "in_feasibility", "feasibility_failed", "feasible", "quoted", "won", "lost"];
// Always shown; the Sales-to-Order stages appear once an opportunity is in them.
const CORE_STAGES = new Set(["qualified", "quoted", "won", "lost"]);
// An opportunity exists only once its lead is approved: a new one (its stage still "draft", which tenants' own state
// models and flows build on) is a qualified deal, and the board shows it under Qualified (CRM-BUG-018).
const boardStage = (o: Opportunity) => (o.stage === "draft" ? "qualified" : o.stage);

const STAGE_META: Record<string, { label: string; color: string }> = {
  draft: { label: "Draft", color: "#94a3b8" },
  qualified: { label: "Qualified", color: "#38bdf8" },
  configured: { label: "Configured", color: "#818cf8" },
  in_feasibility: { label: "With presales", color: "#a78bfa" },
  feasibility_failed: { label: "Not feasible", color: "#fb923c" },
  feasible: { label: "Feasible", color: "#2dd4bf" },
  quoted: { label: "Quoted", color: "#fbbf24" },
  won: { label: "Won", color: "#34d399" },
  lost: { label: "Lost", color: "#f87171" },
};

const LEAD_STATUS: Record<string, { label: string; cls: string }> = {
  pending_qualification: { label: "To qualify", cls: "bg-amber-500/15 text-amber-300" },
  qualified: { label: "Qualified", cls: "bg-emerald-500/15 text-emerald-300" },
  rejected: { label: "Rejected", cls: "bg-red-500/15 text-red-300" },
};

const QUOTE_STATUS: Record<string, { label: string; cls: string }> = {
  draft: { label: "Draft", cls: "bg-slate-500/15 text-slate-300" },
  pending_approval: { label: "Awaiting approval", cls: "bg-amber-500/15 text-amber-300" },
  approved: { label: "Approved", cls: "bg-emerald-500/15 text-emerald-300" },
  rejected: { label: "Rejected", cls: "bg-red-500/15 text-red-300" },
  cancelled: { label: "Cancelled", cls: "bg-slate-500/15 text-slate-500" },
  superseded: { label: "Superseded", cls: "bg-slate-500/15 text-slate-500" },
};

const money = (n: number) => (Math.abs(n) >= 1e7 ? `₹${(n / 1e7).toFixed(2)} Cr` : Math.abs(n) >= 1e5 ? `₹${(n / 1e5).toFixed(2)} L` : `₹${Math.round(n).toLocaleString()}`);
const BTN = "rounded-md border border-slate-700 px-2.5 py-1 text-xs font-semibold text-slate-300 transition hover:border-sky-500 hover:text-sky-300";
const BTN_PRIMARY = "rounded-md bg-sky-600/20 px-2.5 py-1 text-xs font-semibold text-sky-300 transition hover:bg-sky-600/30";
const SELECT = "rounded-lg border border-slate-700 bg-slate-900/60 px-2 py-1.5 text-xs text-slate-200 focus:border-sky-500 focus:outline-none";

type Tab = "leads" | "opportunities" | "quotes" | "board" | "analyst";
type When = "any" | "today" | "7" | "30" | "90";
type Sort = { key: string; dir: 1 | -1 };
const WHEN: [When, string][] = [["any", "Any time"], ["today", "Today"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"]];
const REMEMBER = "brt360.pipeline.tab";

/** server times are UTC without a zone */
const ts = (s?: string | null) => (s ? Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : `${s}Z`) : 0);
const day = (s?: string | null) => (s ? new Date(ts(s)).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—");
function since(when: When): number {
  if (when === "any") return 0;
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  if (when !== "today") d.setDate(d.getDate() - Number(when) + 1);
  return d.getTime();
}
/** every word typed must be found; "#982" or "982" finds record 982 */
function matcher(q: string) {
  const words = q.toLowerCase().replace(/#/g, " ").split(/\s+/).filter(Boolean);
  return (hay: string) => words.every((w) => hay.includes(w));
}
const cmp = (a: unknown, b: unknown) =>
  typeof a === "number" && typeof b === "number" ? a - b : String(a ?? "").localeCompare(String(b ?? ""), undefined, { numeric: true, sensitivity: "base" });

function Stat({ label, value, sub, tone, onClick }: { label: string; value: string; sub?: string; tone?: string; onClick?: () => void }) {
  return (
    <button type="button" onClick={onClick} disabled={!onClick}
      className="min-w-0 rounded-2xl border border-slate-800 bg-slate-900/60 px-4 py-3 text-left transition enabled:hover:border-sky-500/60 disabled:cursor-default">
      <p className="truncate text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</p>
      <p className={`mt-0.5 truncate text-xl font-bold ${tone ?? "text-slate-100"}`}>{value}</p>
      {sub && <p className="truncate text-[11px] text-slate-500">{sub}</p>}
    </button>
  );
}

function Pill({ cls, children }: { cls: string; children: React.ReactNode }) {
  return <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ${cls}`}>{children}</span>;
}

function Th({ label, k, sort, setSort, right }: { label: string; k?: string; sort: Sort; setSort: (s: Sort) => void; right?: boolean }) {
  const on = k && sort.key === k;
  return (
    <th className={`whitespace-nowrap px-3 py-2 font-semibold ${right ? "text-right" : ""}`}>
      {k ? (
        <button type="button" onClick={() => setSort({ key: k, dir: on ? (sort.dir === 1 ? -1 : 1) : k === "id" || k === "created" || k === "value" ? -1 : 1 })}
          className={`inline-flex items-center gap-1 uppercase tracking-wide hover:text-sky-300 ${on ? "text-sky-300" : ""}`}>
          {label}
          <span className="text-[9px]">{on ? (sort.dir === 1 ? "▲" : "▼") : ""}</span>
        </button>
      ) : label}
    </th>
  );
}

export default function PipelinePage({ onRequestIntent, isAdmin = false, userId = 0, userName = "" }:
  { onRequestIntent: (text: string) => void; isAdmin?: boolean; userId?: number; userName?: string }) {
  // shown at once from what was read last, refreshed behind; the first time, the first page first
  const leadList = useList<Lead>("/api/leads");
  const oppList = useList<Opportunity>("/api/opportunities");
  const quoteList = useList<Quote>("/api/quotes");
  const leads = leadList.rows;
  const opportunities = oppList.rows;
  const quotes = quoteList.rows;
  const { openRecord } = useWorkspace();
  const [workbench, setWorkbench] = useState<number | null>(null);
  const [network, setNetwork] = useState<Opportunity | null>(null); // Presales' network check for a deal
  const [wideStages, setWideStages] = useState<Set<string>>(new Set()); // board columns showing all their cards
  const [effortLead, setEffortLead] = useState<number | null>(null); // a lead's effort, cost and location
  const [insights, setInsights] = useState(false); // every lead by geography and salesperson

  // ---------------- what is being looked for
  const [tab, setTabState] = useState<Tab>(() => {
    try {
      const t = localStorage.getItem(REMEMBER);
      return t === "leads" || t === "opportunities" || t === "quotes" || t === "board" || t === "analyst" ? t : "leads";
    } catch {
      return "leads";
    }
  });
  const setTab = (t: Tab) => {
    setTabState(t);
    try {
      localStorage.setItem(REMEMBER, t);
    } catch {
      /* remembered only where the browser allows */
    }
  };
  const [q, setQ] = useState("");
  const [mine, setMine] = useState(false);
  const [when, setWhen] = useState<When>("any");
  const [owner, setOwner] = useState("");
  const [region, setRegion] = useState("");
  const [leadStatus, setLeadStatus] = useState("");
  const [stage, setStage] = useState("");
  const [quoteStatus, setQuoteStatus] = useState("");
  const [sort, setSort] = useState<Sort>({ key: "created", dir: -1 });
  const search = useRef<HTMLInputElement>(null);
  useEffect(() => setSort({ key: tab === "opportunities" ? "updated" : "created", dir: -1 }), [tab]);

  const load = useCallback(() => {
    leadList.reload();
    oppList.reload();
    quoteList.reload();
  }, [leadList.reload, oppList.reload, quoteList.reload]);
  useIntentRefresh(load);

  // ---------------- how the three hang together: a deal's lead (owner, region), a quote's deal
  const leadById = useMemo(() => new Map(leads.map((l) => [l.id, l])), [leads]);
  const oppById = useMemo(() => new Map(opportunities.map((o) => [o.id, o])), [opportunities]);
  // each opportunity's latest live quote, worked out once (not a scan of every quote per card)
  const latestByOpp = useMemo(() => {
    const m = new Map<number, Quote>();
    for (const x of quotes) {
      if (x.status === "superseded" || x.status === "cancelled") continue;
      const was = m.get(x.opportunity_id);
      if (!was || x.id > was.id) m.set(x.opportunity_id, x);
    }
    return m;
  }, [quotes]);
  const oppLead = (o?: Opportunity) => (o ? leadById.get(o.lead_id) : undefined);
  const quoteLead = (x: Quote) => oppLead(oppById.get(x.opportunity_id));
  const owners = useMemo(() => [...new Set(leads.map((l) => l.owner_name).filter(Boolean))].sort(), [leads]);
  const regions = useMemo(() => [...new Set(leads.map((l) => l.region).filter(Boolean))].sort(), [leads]);

  // ---------------- the filters, the same for all three
  const match = useMemo(() => matcher(q), [q]);
  const from = since(when);
  const me = userName.trim().toLowerCase();
  const isMine = (createdBy: number | null | undefined, lead?: Lead) =>
    (!!userId && createdBy === userId) || (!!me && (lead?.owner_name ?? "").trim().toLowerCase() === me);
  const common = (created: string, createdBy: number | null | undefined, lead: Lead | undefined, hay: string) =>
    (!mine || isMine(createdBy, lead)) && (!from || ts(created) >= from) && (!owner || lead?.owner_name === owner)
    && (!region || lead?.region === region) && (!q || match(hay));

  const leadRows = useMemo(() => leads.filter((l) => (!leadStatus || l.status === leadStatus)
    && common(l.created_at, l.created_by, l, `${l.id} lead ${l.party_name ?? ""} ${l.interested_offering_name ?? ""} ${l.source} ${l.region} ${l.owner_name} ${l.created_by_name ?? ""} ${LEAD_STATUS[l.status]?.label ?? l.status}`.toLowerCase())),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [leads, leadStatus, mine, from, owner, region, q, userId, me]);
  const oppRows = useMemo(() => opportunities.filter((o) => {
    const l = oppLead(o);
    const st = boardStage(o);
    return (!stage || (stage === "open" ? st !== "won" && st !== "lost" : st === stage))
      && common(o.created_at, o.created_by, l, `${o.id} opportunity deal ${o.name} ${o.party_name ?? ""} ${o.offering_name ?? ""} ${STAGE_META[st]?.label ?? st} lead ${o.lead_id} ${l?.owner_name ?? ""} ${l?.region ?? ""} ${l?.source ?? ""} ${o.config?.site_address ?? ""}`.toLowerCase());
  }),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [opportunities, leadById, stage, mine, from, owner, region, q, userId, me]);
  const quoteRows = useMemo(() => quotes.filter((x) => {
    const l = quoteLead(x);
    const open = x.status === "draft" || x.status === "pending_approval";
    return (!quoteStatus || (quoteStatus === "open" ? open : quoteStatus === "closed" ? ["rejected", "cancelled", "superseded"].includes(x.status) : x.status === quoteStatus))
      && common(x.created_at, x.created_by, l, `${x.id} quote ${x.party_name ?? ""} ${x.opportunity_name ?? ""} opportunity ${x.opportunity_id} ${x.items.map((i) => i.product_offering_name).join(" ")} ${QUOTE_STATUS[x.status]?.label ?? x.status} ${l?.owner_name ?? ""} ${l?.region ?? ""} ${x.purchase_order?.po_number ?? ""}`.toLowerCase());
  }),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [quotes, oppById, leadById, quoteStatus, mine, from, owner, region, q, userId, me]);

  // ---------------- sorted
  const sortKey = (row: Lead | Opportunity | Quote, kind: "lead" | "opp" | "quote"): unknown => {
    const k = sort.key;
    if (k === "id") return row.id;
    if (k === "created") return ts(row.created_at);
    if (kind === "lead") {
      const l = row as Lead;
      return { customer: l.party_name, product: l.interested_offering_name, status: l.status, source: l.source, region: l.region, owner: l.owner_name }[k];
    }
    if (kind === "opp") {
      const o = row as Opportunity;
      return { updated: ts(o.updated_at), name: o.name, customer: o.party_name, product: o.offering_name, stage: STAGES.indexOf(boardStage(o)),
        value: latestByOpp.get(o.id)?.total_price ?? 0, owner: oppLead(o)?.owner_name }[k];
    }
    const x = row as Quote;
    return { customer: x.party_name, deal: x.opportunity_name, status: x.status, value: x.total_price, discount: x.requested_discount_pct, owner: quoteLead(x)?.owner_name }[k];
  };
  const sorted = <T extends Lead | Opportunity | Quote>(rows: T[], kind: "lead" | "opp" | "quote") =>
    [...rows].sort((a, b) => sort.dir * cmp(sortKey(a, kind), sortKey(b, kind)) || b.id - a.id);
  const sLeads = useMemo(() => sorted(leadRows, "lead"), [leadRows, sort]); // eslint-disable-line react-hooks/exhaustive-deps
  const sOpps = useMemo(() => sorted(oppRows, "opp"), [oppRows, sort, latestByOpp]); // eslint-disable-line react-hooks/exhaustive-deps
  const sQuotes = useMemo(() => sorted(quoteRows, "quote"), [quoteRows, sort]); // eslint-disable-line react-hooks/exhaustive-deps

  const filterKey = `${tab}|${q}|${mine}|${when}|${owner}|${region}|${leadStatus}|${stage}|${quoteStatus}|${sort.key}|${sort.dir}`;
  const leadPage = useIncremental(sLeads, 50, filterKey);
  const oppPage = useIncremental(sOpps, 50, filterKey);
  const quotePage = useIncremental(sQuotes, 50, filterKey);

  // ---------------- the board (the same filters)
  const byStage = useMemo(() => {
    const m = new Map<string, Opportunity[]>();
    for (const o of oppRows) m.set(boardStage(o), [...(m.get(boardStage(o)) ?? []), o]);
    return m;
  }, [oppRows]);
  const stages = STAGES.filter((s) => CORE_STAGES.has(s) || byStage.has(s));
  const columnCards = (s: string) => {
    const items = byStage.get(s) ?? [];
    return wideStages.has(s) ? items : items.slice(0, COLUMN_CARDS);
  };

  // only the rows on screen ask for their buttons
  const buttons = useRecordButtons(
    tab === "leads" ? leadPage.visible.map((l) => `lead:${l.id}`)
      : tab === "opportunities" ? oppPage.visible.map((o) => `opportunity:${o.id}`)
      : tab === "quotes" ? quotePage.visible.map((x) => `quote:${x.id}`)
      : tab === "board" ? stages.filter((s) => s !== "won" && s !== "lost").flatMap((s) => columnCards(s).map((o) => `opportunity:${o.id}`))
      : []
  );

  // ---------------- the numbers (all records, not the filtered ones)
  const open = opportunities.filter((o) => o.stage !== "won" && o.stage !== "lost");
  const pipelineValue = open.reduce((n, o) => n + (latestByOpp.get(o.id)?.total_price ?? 0), 0);
  const won = opportunities.filter((o) => o.stage === "won").length;
  const lost = opportunities.filter((o) => o.stage === "lost").length;
  const awaiting = quotes.filter((x) => x.status === "pending_approval").length;
  const toQualify = leads.filter((l) => l.status === "pending_qualification").length;
  const loading = [leadList.state, oppList.state, quoteList.state].some((s) => s === "loading" || s === "partial");

  const filtered = !!(q || mine || when !== "any" || owner || region || leadStatus || stage || quoteStatus);
  const clear = () => {
    setQ("");
    setMine(false);
    setWhen("any");
    setOwner("");
    setRegion("");
    setLeadStatus("");
    setStage("");
    setQuoteStatus("");
  };
  const go = (t: Tab, set?: () => void) => {
    clear();
    set?.();
    setTab(t);
  };

  const TABS: [Tab, string, number][] = [["leads", "Leads", leadRows.length], ["opportunities", "Opportunities", oppRows.length], ["quotes", "Quotes", quoteRows.length],
    ["board", "Board", oppRows.length], ["analyst", "✨ AI analyst", 0]];
  const stop = (e: React.MouseEvent) => e.stopPropagation();
  const empty = (what: string, state: string) => (
    <tr>
      <td colSpan={12} className="py-10 text-center text-sm text-slate-500">
        {state === "loading" ? `Loading ${what}…` : filtered ? `No ${what} match.` : `No ${what} yet.`}
        {filtered && state !== "loading" && <button type="button" onClick={clear} className="ml-2 font-semibold text-sky-300 hover:underline">Clear the filters</button>}
      </td>
    </tr>
  );
  const ROW = "cursor-pointer border-t border-slate-800/80 hover:bg-sky-500/5";
  const TD = "whitespace-nowrap px-3 py-2";

  return (
    <div className="page space-y-5">
      {/* ---------------- header */}
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="text-2xl font-bold text-slate-100">Sales Pipeline</h1>
          <p className="mt-1 hidden text-sm text-slate-400 sm:block">Find any lead, deal or quote - by number, customer, product, owner or region - and open it.</p>
        </div>
        <button type="button" onClick={() => onRequestIntent("Qualify this lead. company_name: ")} className="rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs font-semibold text-sky-300 hover:bg-sky-500/20">
          + New lead
        </button>
        <button type="button" onClick={() => setInsights(true)} className="rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-300 hover:border-sky-500 hover:text-sky-300">
          Lead insights
        </button>
        <button type="button" onClick={load} className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300 hover:border-slate-500">
          {loading ? "Loading…" : "↻ Refresh"}
        </button>
      </div>

      {/* ---------------- the numbers - each one a shortcut to its list */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Leads to qualify" value={String(toQualify)} sub={`of ${leads.length} leads`} tone={toQualify ? "text-amber-300" : undefined}
          onClick={() => go("leads", () => setLeadStatus("pending_qualification"))} />
        <Stat label="Open deals" value={String(open.length)} sub={`${money(pipelineValue)} quoted, still open`} tone="text-sky-300" onClick={() => go("opportunities", () => setStage("open"))} />
        <Stat label="Awaiting approval" value={String(awaiting)} sub={`quote${awaiting === 1 ? "" : "s"}`} tone={awaiting ? "text-amber-300" : undefined}
          onClick={() => go("quotes", () => setQuoteStatus("pending_approval"))} />
        <Stat label="Win rate" value={won + lost ? `${Math.round((won / (won + lost)) * 100)}%` : "—"} sub={`${won} won · ${lost} lost`} tone="text-emerald-300"
          onClick={() => go("opportunities", () => setStage("won"))} />
      </div>

      {/* ---------------- find: one search, the tabs, the filters */}
      <div className="sticky top-0 z-10 space-y-3 rounded-2xl border border-slate-800 bg-slate-950/95 p-3 backdrop-blur">
        <div className={`relative ${tab === "analyst" ? "hidden" : ""}`}>
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500">⌕</span>
          <input ref={search} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setQ("")}
            placeholder="Search by number, customer, product, owner, region, source, status…"
            className="w-full rounded-xl border border-slate-700 bg-slate-900/70 py-2.5 pl-9 pr-20 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none" />
          {q && (
            <button type="button" onClick={() => { setQ(""); search.current?.focus(); }} className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md px-2 py-1 text-xs text-slate-400 hover:text-sky-300">
              Clear
            </button>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap rounded-lg border border-slate-700 bg-slate-900/60 p-0.5">
            {TABS.map(([k, label, n]) => (
              <button key={k} type="button" onClick={() => setTab(k)}
                className={`rounded-md px-3 py-1.5 text-xs font-semibold ${tab === k ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"}`}>
                {label}
                {k !== "board" && k !== "analyst" && <span className={`ml-1.5 rounded-full px-1.5 text-[10px] ${tab === k ? "bg-white/20" : "bg-slate-800 text-slate-300"}`}>{n}</span>}
              </button>
            ))}
          </div>
          <span className="flex-1" />
          {tab !== "analyst" && <>
          <label className={`flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold ${mine ? "border-sky-500 bg-sky-500/10 text-sky-300" : "border-slate-700 text-slate-300"}`}
            title="Created by me, or owned by me">
            <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} className="accent-sky-500" />
            Mine
          </label>
          <select value={when} onChange={(e) => setWhen(e.target.value as When)} className={SELECT} aria-label="Created">
            {WHEN.map(([k, l]) => <option key={k} value={k}>{k === "any" ? "Created: any time" : `Created: ${l.toLowerCase()}`}</option>)}
          </select>
          {tab === "leads" && (
            <select value={leadStatus} onChange={(e) => setLeadStatus(e.target.value)} className={SELECT} aria-label="Status">
              <option value="">Every status</option>
              {Object.entries(LEAD_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
          )}
          {(tab === "opportunities" || tab === "board") && (
            <select value={stage} onChange={(e) => setStage(e.target.value)} className={SELECT} aria-label="Stage">
              <option value="">Every stage</option>
              <option value="open">Open (not won or lost)</option>
              {STAGES.filter((s) => s !== "draft").map((s) => <option key={s} value={s}>{STAGE_META[s].label}</option>)}
            </select>
          )}
          {tab === "quotes" && (
            <select value={quoteStatus} onChange={(e) => setQuoteStatus(e.target.value)} className={SELECT} aria-label="Status">
              <option value="">Every status</option>
              <option value="open">Open (draft or awaiting approval)</option>
              {Object.entries(QUOTE_STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              <option value="closed">Closed (rejected, cancelled, superseded)</option>
            </select>
          )}
          {owners.length > 0 && (
            <select value={owner} onChange={(e) => setOwner(e.target.value)} className={SELECT} aria-label="Owner">
              <option value="">Every owner</option>
              {owners.map((o) => <option key={o} value={o}>{o}</option>)}
            </select>
          )}
          {regions.length > 0 && (
            <select value={region} onChange={(e) => setRegion(e.target.value)} className={SELECT} aria-label="Region">
              <option value="">Every region</option>
              {regions.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          )}
          {filtered && <button type="button" onClick={clear} className="text-xs font-semibold text-sky-300 hover:underline">Clear all</button>}
          </>}
        </div>
        {q && tab !== "board" && tab !== "analyst" && (
          <p className="text-[11px] text-slate-500">
            “{q}” found {leadRows.length} lead{leadRows.length === 1 ? "" : "s"}, {oppRows.length} opportunit{oppRows.length === 1 ? "y" : "ies"} and {quoteRows.length} quote{quoteRows.length === 1 ? "" : "s"} - switch tabs to see each.
          </p>
        )}
      </div>

      {/* ---------------- leads */}
      {tab === "leads" && (
        <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/40">
          <div className="thin-scroll overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900 text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <Th label="Lead" k="id" sort={sort} setSort={setSort} />
                  <Th label="Customer" k="customer" sort={sort} setSort={setSort} />
                  <Th label="Product" k="product" sort={sort} setSort={setSort} />
                  <Th label="Status" k="status" sort={sort} setSort={setSort} />
                  <Th label="Source" k="source" sort={sort} setSort={setSort} />
                  <Th label="Region" k="region" sort={sort} setSort={setSort} />
                  <Th label="Owner" k="owner" sort={sort} setSort={setSort} />
                  <Th label="Created" k="created" sort={sort} setSort={setSort} />
                  <Th label="Actions" sort={sort} setSort={setSort} />
                </tr>
              </thead>
              <tbody>
                {sLeads.length === 0 && empty("leads", leadList.state)}
                {leadPage.visible.map((l) => {
                  const st = LEAD_STATUS[l.status] ?? { label: l.status, cls: "bg-slate-500/15 text-slate-300" };
                  return (
                    <tr key={l.id} className={ROW} onClick={() => openRecord("lead", l.id)} title="Open the lead">
                      <td className={`${TD} font-semibold text-sky-300`}>#{l.id}</td>
                      <td className={`${TD} max-w-[16rem] truncate font-medium text-slate-100`}>{l.party_name || "—"}</td>
                      <td className={`${TD} max-w-[14rem] truncate text-slate-300`}>{l.interested_offering_name || <span className="text-slate-500">No product yet</span>}</td>
                      <td className={TD}>
                        <Pill cls={st.cls}>{st.label}</Pill>
                        {l.approval_chain?.current_tier && <span className="ml-1.5 text-[11px] text-slate-500">waiting for {l.approval_chain.current_tier}</span>}
                      </td>
                      <td className={`${TD} text-slate-300`}>{l.source || "—"}</td>
                      <td className={`${TD} text-slate-300`}>{l.region || "—"}</td>
                      <td className={`${TD} text-slate-300`}>{l.owner_name || "—"}</td>
                      <td className={`${TD} text-slate-400`} title={l.created_by_name ? `by ${l.created_by_name}` : undefined}>{day(l.created_at)}</td>
                      <td className={TD} onClick={stop}>
                        <div className="flex items-center gap-1.5">
                          <RecordButtonRow list={buttons[`lead:${l.id}`]} className="flex gap-1.5" buttonClass={BTN_PRIMARY} />
                          <button type="button" onClick={() => setEffortLead(l.id)} className={BTN}>Effort &amp; cost</button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {leadPage.hasMore && <div ref={leadPage.sentinel} className="py-3 text-center text-xs text-slate-500">Loading more leads…</div>}
        </div>
      )}

      {/* ---------------- opportunities */}
      {tab === "opportunities" && (
        <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/40">
          <div className="thin-scroll overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900 text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <Th label="Opp." k="id" sort={sort} setSort={setSort} />
                  <Th label="Deal" k="name" sort={sort} setSort={setSort} />
                  <Th label="Customer" k="customer" sort={sort} setSort={setSort} />
                  <Th label="Product" k="product" sort={sort} setSort={setSort} />
                  <Th label="Stage" k="stage" sort={sort} setSort={setSort} />
                  <Th label="Quoted / month" k="value" sort={sort} setSort={setSort} right />
                  <Th label="Owner" k="owner" sort={sort} setSort={setSort} />
                  <Th label="Updated" k="updated" sort={sort} setSort={setSort} />
                  <Th label="Actions" sort={sort} setSort={setSort} />
                </tr>
              </thead>
              <tbody>
                {sOpps.length === 0 && empty("opportunities", oppList.state)}
                {oppPage.visible.map((o) => {
                  const meta = STAGE_META[boardStage(o)];
                  const lq = latestByOpp.get(o.id);
                  return (
                    <tr key={o.id} className={ROW} onClick={() => openRecord("opportunity", o.id)} title="Open the opportunity">
                      <td className={`${TD} font-semibold text-sky-300`}>#{o.id}</td>
                      <td className={`${TD} max-w-[16rem] truncate font-medium text-slate-100`}>{o.name}</td>
                      <td className={`${TD} max-w-[14rem] truncate text-slate-300`}>{o.party_name || "—"}</td>
                      <td className={`${TD} max-w-[14rem] truncate text-slate-300`}>{o.offering_name ? `${o.offering_name}${(o.quantity ?? 1) > 1 ? ` × ${o.quantity}` : ""}` : <span className="text-slate-500">—</span>}</td>
                      <td className={TD}>
                        <span className="inline-flex items-center gap-1.5 text-slate-200"><span className="h-2 w-2 rounded-full" style={{ background: meta.color }} />{meta.label}</span>
                      </td>
                      <td className={`${TD} text-right tabular-nums text-slate-200`}>{lq ? money(lq.total_price) : "—"}</td>
                      <td className={`${TD} text-slate-300`}>{oppLead(o)?.owner_name || "—"}</td>
                      <td className={`${TD} text-slate-400`}>{day(o.updated_at)}</td>
                      <td className={TD} onClick={stop}>
                        <div className="flex items-center gap-1.5">
                          <RecordButtonRow list={buttons[`opportunity:${o.id}`]} className="flex gap-1.5" buttonClass={BTN_PRIMARY} />
                          {(o.stage === "in_feasibility" ? (buttons[`opportunity:${o.id}`] ?? []).some((b) => b.intent === "INT-18")
                            : ["feasible", "feasibility_failed"].includes(o.stage)) && (
                            <button type="button" onClick={() => setNetwork(o)} className={BTN}>{o.stage === "in_feasibility" ? "Check network" : "Network"}</button>
                          )}
                          <button type="button" onClick={() => setEffortLead(o.lead_id)} className={BTN} title={`Effort & cost of lead #${o.lead_id}`}>Effort &amp; cost</button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {oppPage.hasMore && <div ref={oppPage.sentinel} className="py-3 text-center text-xs text-slate-500">Loading more opportunities…</div>}
        </div>
      )}

      {/* ---------------- quotes */}
      {tab === "quotes" && (
        <div className="overflow-hidden rounded-2xl border border-slate-800 bg-slate-900/40">
          <div className="thin-scroll overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900 text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <Th label="Quote" k="id" sort={sort} setSort={setSort} />
                  <Th label="Customer" k="customer" sort={sort} setSort={setSort} />
                  <Th label="Deal" k="deal" sort={sort} setSort={setSort} />
                  <Th label="Status" k="status" sort={sort} setSort={setSort} />
                  <Th label="Per month" k="value" sort={sort} setSort={setSort} right />
                  <Th label="Discount" k="discount" sort={sort} setSort={setSort} right />
                  <Th label="Owner" k="owner" sort={sort} setSort={setSort} />
                  <Th label="Created" k="created" sort={sort} setSort={setSort} />
                  <Th label="Actions" sort={sort} setSort={setSort} />
                </tr>
              </thead>
              <tbody>
                {sQuotes.length === 0 && empty("quotes", quoteList.state)}
                {quotePage.visible.map((x) => {
                  const st = QUOTE_STATUS[x.status] ?? QUOTE_STATUS.draft;
                  const disc = x.price_override?.active?.effective_discount_pct ?? x.requested_discount_pct;
                  return (
                    <tr key={x.id} className={ROW} onClick={() => openRecord("quote", x.id)} title="Open the quote">
                      <td className={`${TD} font-semibold text-sky-300`}>
                        #{x.id}
                        {x.revision_number > 1 && <span className="ml-1 text-[10px] font-normal text-slate-500">rev {x.revision_number}</span>}
                      </td>
                      <td className={`${TD} max-w-[14rem] truncate font-medium text-slate-100`}>{x.party_name || "—"}</td>
                      <td className={`${TD} max-w-[16rem] truncate text-slate-300`}>
                        {x.opportunity_name || `Opportunity #${x.opportunity_id}`}
                        {x.change && <span className="ml-1.5 text-[11px] text-amber-300">change of service #{x.change.asset_id}</span>}
                      </td>
                      <td className={TD}>
                        <Pill cls={st.cls}>{st.label}</Pill>
                        {x.approval_chain?.current_tier && x.status === "pending_approval" && <span className="ml-1.5 text-[11px] text-slate-500">with {x.approval_chain.current_tier}</span>}
                      </td>
                      <td className={`${TD} text-right font-semibold tabular-nums text-slate-100`}>{money(x.total_price)}</td>
                      <td className={`${TD} text-right tabular-nums text-slate-300`}>{disc ? `−${disc}%` : "—"}</td>
                      <td className={`${TD} text-slate-300`}>{quoteLead(x)?.owner_name || "—"}</td>
                      <td className={`${TD} text-slate-400`}>{day(x.created_at)}</td>
                      <td className={TD} onClick={stop}>
                        <div className="flex items-center gap-1.5">
                          <RecordButtonRow list={buttons[`quote:${x.id}`]} className="flex gap-1.5" buttonClass={BTN_PRIMARY} />
                          {!["cancelled", "superseded"].includes(x.status) && (
                            <button type="button" onClick={() => setWorkbench(x.id)} className={BTN}>Lines &amp; pricing</button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {quotePage.hasMore && <div ref={quotePage.sentinel} className="py-3 text-center text-xs text-slate-500">Loading more quotes…</div>}
        </div>
      )}

      {/* ---------------- the board: equal columns, swipe on a phone */}
      {tab === "board" && (
        <div className="thin-scroll -mx-1 snap-x overflow-x-auto px-1 pb-2">
          <div className="grid auto-cols-[minmax(15rem,1fr)] grid-flow-col gap-3">
            {stages.map((s) => {
              const meta = STAGE_META[s];
              const items = byStage.get(s) ?? [];
              const drawn = columnCards(s);
              const value = items.reduce((n, o) => n + (latestByOpp.get(o.id)?.total_price ?? 0), 0);
              return (
                <div key={s} className="flex min-h-[14rem] snap-start flex-col rounded-2xl border border-slate-800 bg-slate-900/40">
                  <div className="flex items-center gap-2 border-b border-slate-800 px-3 py-2.5">
                    <span className="h-2.5 w-2.5 rounded-full" style={{ background: meta.color }} />
                    <span className="flex-1 truncate text-xs font-semibold uppercase tracking-wider text-slate-300">{meta.label}</span>
                    <span className="rounded-full bg-slate-800 px-2 text-xs text-slate-300">{items.length}</span>
                  </div>
                  <p className="px-3 pt-2 text-[11px] text-slate-500">{value ? money(value) : "—"}</p>
                  <div className="flex-1 space-y-2 p-2">
                    {drawn.map((o) => (
                      <div key={o.id} className="rounded-xl border border-slate-800 bg-slate-950/70 p-3" style={{ boxShadow: `inset 3px 0 0 ${meta.color}` }}>
                        <button type="button" onClick={() => openRecord("opportunity", o.id)} className="block w-full truncate text-left text-sm font-medium text-slate-100 hover:text-sky-300">
                          {o.name}
                        </button>
                        {o.party_name && <p className="truncate text-[11px] text-slate-400">{o.party_name}</p>}
                        {o.offering_name && (
                          <p className="truncate text-xs text-sky-300/90">
                            {o.offering_name}
                            {(o.quantity ?? 1) > 1 ? ` × ${o.quantity}` : ""}
                          </p>
                        )}
                        <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
                          <span>#{o.id}{oppLead(o)?.owner_name ? ` · ${oppLead(o)!.owner_name}` : ""}</span>
                          {latestByOpp.get(o.id) && <span className="font-semibold text-slate-300">{money(latestByOpp.get(o.id)!.total_price)}</span>}
                        </div>
                        <RecordButtonRow list={buttons[`opportunity:${o.id}`]} className="mt-2 flex flex-wrap gap-1.5" buttonClass={`${BTN_PRIMARY} flex-1`} />
                        {(o.stage === "in_feasibility" ? (buttons[`opportunity:${o.id}`] ?? []).some((b) => b.intent === "INT-18")
                          : ["feasible", "feasibility_failed"].includes(o.stage)) && (
                          <button type="button" onClick={() => setNetwork(o)} className={`${BTN} mt-1.5 w-full`}>
                            {o.stage === "in_feasibility" ? "Check the network & reserve" : "Network & reservation"}
                          </button>
                        )}
                      </div>
                    ))}
                    {items.length > drawn.length && (
                      <button type="button" onClick={() => setWideStages((w) => new Set(w).add(s))}
                        className="w-full rounded-xl border border-dashed border-slate-700 py-2 text-[11px] font-semibold text-slate-400 hover:border-sky-500 hover:text-sky-300">
                        Show all {items.length} ({items.length - drawn.length} more)
                      </button>
                    )}
                    {items.length === 0 && <p className="rounded-xl border border-dashed border-slate-800 py-6 text-center text-[11px] text-slate-600">{oppList.state === "loading" ? "Loading…" : "Nothing here"}</p>}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ---------------- the AI analyst: questions, what stands out, every combination */}
      {tab === "analyst" && <SalesAnalyst onOpenLead={(id) => openRecord("lead", id)} />}

      <Drawer open={network !== null} onClose={() => setNetwork(null)} title={network ? `Network feasibility · ${network.name}` : ""}
        subtitle="BRT 360 Network Inventory at the deal's site - check, reserve, decide">
        {network && <PresalesNetwork key={network.id} opportunityId={network.id} onChanged={load} />}
      </Drawer>
      <Drawer open={effortLead !== null} onClose={() => setEffortLead(null)} title={effortLead ? `Lead #${effortLead} · effort & cost` : ""}
        subtitle="Who owned and worked it, for how long, what it cost - and where it is" wide>
        {effortLead && <LeadEffortPanel key={effortLead} leadId={effortLead} userId={userId} isAdmin={isAdmin} />}
      </Drawer>
      <Drawer open={insights} onClose={() => setInsights(false)} title="Lead insights"
        subtitle="Every lead as of any date - by country, state, district, city - and by salesperson, with time, travel and cost" wide>
        {insights && <LeadInsights isAdmin={isAdmin} onOpenLead={(id) => setEffortLead(id)} />}
      </Drawer>
      <Drawer open={workbench !== null} onClose={() => setWorkbench(null)} title={workbench ? `Quote ${workbench}` : ""} subtitle="Lines, discounts, promotions, verification, forecast and agreement" wide>
        {workbench && <QuoteWorkbench quoteId={workbench} />}
      </Drawer>
    </div>
  );
}
