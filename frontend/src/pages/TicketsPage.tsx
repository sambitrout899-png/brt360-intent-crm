import { useCallback, useEffect, useState } from "react";
import { commsApi, request } from "../api/client";
import { Modal } from "../components/ui/Overlay";
import { useIntentRefresh, useWorkspace } from "../workspace";
import type { CommsOverview } from "./comms/types";

/** Trouble tickets (the Tickets tab of Service Management): one search box that understands plain language - its words
 * become filters you can see and remove - plus a filter for every ticket parameter (backend crm_core/ticket_search.py).
 * Open tickets get an engineer (ranked by skills, region, workload and free slots); closed ones are reopened with why,
 * and can get an engineer in the same step. Field work itself lives in Field Service. */

type Row = {
  id: number; number: string; status: string; sub_status: string; severity: string; priority: string; category: string; product_line: string;
  sla_class: string; description: string; created_at: string; updated_at: string; closed_at: string | null;
  customer: { id: number; name: string; segment: string } | null; origin: string; parent_ticket_id: number | null; outage: string; service_item: string;
  group: string; owner: string; reopened_count: number; resolution: string; children: number; overdue: boolean; committed_at: string | null;
  visit: { work_order_id: number; status: string; window: string; technician: string | null } | null;
  root_cause: { probable_cause: string; confidence: number; field_dispatch_required: boolean; escalated_to_human: boolean } | null;
};
type Result = { query: string; read_by: string; filters: Record<string, unknown>; chips: { key: string; label: string; value: string }[]; total: number;
  capped: boolean; facets: Record<string, Record<string, number>>; results: Row[] };
type Candidate = { technician_id: number; name: string; qualified: boolean; missing_skills: string[]; score: number; available: boolean;
  next_start: string | null; next_end: string | null; late: boolean; went_before: boolean; jobs_that_day: number; parts_note: string };
type Ranked = { ticket_id: number; status: string; reopened: boolean; previous: { name: string; status: string; window: string }[]; candidates: Candidate[]; message: string };

const SEVERITY_STYLES: Record<string, string> = {
  critical: "bg-red-500/15 text-red-400 border-red-500/30",
  high: "bg-amber-500/15 text-amber-400 border-amber-500/30",
  medium: "bg-sky-500/15 text-sky-400 border-sky-500/30",
  low: "bg-slate-500/15 text-slate-400 border-slate-500/30",
};
const ACTION = "rounded-md border px-2.5 py-1 text-xs font-bold";
const ACTION_SKY = `${ACTION} border-sky-500/40 bg-sky-500/10 text-sky-400 hover:bg-sky-500/20`;
const ACTION_SLATE = `${ACTION} border-slate-700 text-slate-300 hover:border-sky-500 hover:text-sky-300`;
const INPUT = "w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 outline-none focus:border-sky-500";
const clean = (e: unknown) => String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1");
const when = (s: string | null) => (s ? new Date(s.endsWith("Z") || s.includes("+") ? s : `${s}Z`).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");
const nice = (s: string) => (s || "").replace(/_/g, " ");

/** Every filter the search takes, with how the panel shows it. */
const FIELDS: { key: string; label: string; type: "select" | "text" | "date" | "bool"; options?: [string, string][] }[] = [
  { key: "status", label: "Status", type: "select", options: [["open", "Open"], ["resolved", "Resolved"], ["diagnosing", "Diagnosing"], ["pending_verification", "Pending verification"]] },
  { key: "severity", label: "Severity", type: "select", options: [["critical", "Critical"], ["high", "High"], ["medium", "Medium"], ["low", "Low"]] },
  { key: "priority", label: "Priority", type: "select", options: [["P1", "P1"], ["P2", "P2"], ["P3", "P3"], ["P4", "P4"]] },
  { key: "origin", label: "Raised by", type: "select", options: [["customer", "Customer"], ["network", "Network ticket"], ["proactive", "For an outage"], ["fallout", "Order fallout"]] },
  { key: "product_line", label: "Product", type: "select", options: [["connectivity", "Broadband / fibre"], ["mobile", "Mobile"], ["voip", "Voice"], ["billing", "Billing"]] },
  { key: "segment", label: "Customer type", type: "select", options: [["B2B", "Business"], ["B2C", "Consumer"]] },
  { key: "sla_class", label: "SLA", type: "select", options: [["premium", "Premium"], ["standard", "Standard"]] },
  { key: "customer", label: "Customer (name, phone, email)", type: "text" },
  { key: "assignee", label: "Assigned to (person or team)", type: "text" },
  { key: "technician", label: "Technician", type: "text" },
  { key: "category", label: "Category", type: "text" },
  { key: "node", label: "Equipment", type: "text" },
  { key: "outage", label: "Outage number", type: "text" },
  { key: "created_from", label: "Raised from", type: "date" },
  { key: "created_to", label: "Raised until", type: "date" },
  { key: "unassigned", label: "Unassigned", type: "bool" },
  { key: "dispatched", label: "Technician sent", type: "bool" },
  { key: "overdue", label: "Overdue", type: "bool" },
  { key: "reopened", label: "Reopened", type: "bool" },
];
const EXAMPLES = ["critical open broadband tickets", "reopened this week", "unassigned P1 older than 2 days", "for Acme with no technician", "overdue business tickets"];
const FILTER_KEY = "brt360.tickets.filters";

export default function TicketsPage({ onRequestIntent, onOpenFieldService, embedded = false }: {
  onRequestIntent: (text: string) => void; onOpenFieldService?: () => void;
  /** shown as the Tickets tab of Service Management - no page title of its own */
  embedded?: boolean;
}) {
  const { runIntent, canRun } = useWorkspace();
  const [q, setQ] = useState("");
  const [filters, setFilters] = useState<Record<string, string>>(() => {
    try { return JSON.parse(localStorage.getItem(FILTER_KEY) || "{}"); } catch { return {}; }
  });
  const [sort, setSort] = useState("newest");
  const [panel, setPanel] = useState(false);
  const [data, setData] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [stats, setStats] = useState<CommsOverview["tickets"] | null>(null);
  const [assigning, setAssigning] = useState<Row | null>(null);
  const [reopening, setReopening] = useState<Row | null>(null);

  const run = useCallback((text: string, f: Record<string, string>, s: string) => {
    setBusy(true);
    setError("");
    const params = new URLSearchParams({ q: text, sort: s, limit: "200", ...Object.fromEntries(Object.entries(f).filter(([, v]) => v !== "")) });
    request<Result>(`/api/service-ops/tickets/search?${params}`)
      .then((out) => {
        setData(out);
        // the words become filters you can see: what was understood moves into the panel, the rest stays as words
        const next: Record<string, string> = {};
        for (const [k, v] of Object.entries(out.filters)) {
          if (k === "text" || v === null || v === undefined || v === "") continue;
          next[k] = typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v) ? v.slice(0, 10) : String(v);
        }
        setFilters(next);
        setQ(typeof out.filters.text === "string" ? out.filters.text : "");
        try { localStorage.setItem(FILTER_KEY, JSON.stringify(next)); } catch { /* per browser, when it can be */ }
      })
      .catch((e) => setError(clean(e)))
      .finally(() => setBusy(false));
  }, []);
  const reload = useCallback(() => {
    run(q, filters, sort);
    commsApi<CommsOverview["tickets"]>("/tickets/analysis").then(setStats).catch(() => setStats(null));
  }, [run, q, filters, sort]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { reload(); }, []);
  useIntentRefresh(reload);

  const setFilter = (k: string, v: string) => {
    const next = { ...filters, [k]: v };
    if (!v) delete next[k];
    run(q, next, sort);
  };
  const facet = (key: string, value: string) => setFilter(key, filters[key] === value ? "" : value);

  return (
    <div className={embedded ? "space-y-5" : "page space-y-5"}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-0 flex-1">
          {!embedded && <h1 className="text-2xl font-bold text-slate-100">Trouble Tickets</h1>}
          <p className={`${embedded ? "" : "mt-1 "}text-sm text-slate-400`}>Complaints and their diagnosis, network tickets with the customer tickets under them, order fallout. Engineers, scheduling and dispatch are in Field Service.</p>
        </div>
        {canRun("INT-98") ? <button onClick={() => runIntent("INT-98")} className="rounded-lg border border-slate-700 bg-slate-800/60 px-3 py-2 text-xs font-bold text-slate-300 hover:border-sky-500 hover:text-sky-400">
          Log order fallout
        </button> : null}
        {onOpenFieldService && (
          <button onClick={onOpenFieldService} className="rounded-lg border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-xs font-bold text-sky-300 hover:bg-sky-500/20">
            Field Service →
          </button>
        )}
      </div>

      {stats && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            ["Last 30 days", String(stats.total), `${stats.today} today`],
            ["Open", String(stats.open), `${stats.network_parents} network ticket(s)`],
            ["Time to resolve", stats.mean_hours_to_resolve !== null ? `${stats.mean_hours_to_resolve} h` : "—", "average"],
            ["Satisfaction", stats.satisfaction !== null ? `${stats.satisfaction}/100` : "—", `${stats.fallout_open} fallout open`],
          ].map(([label, value, sub]) => (
            <div key={label} className="rounded-2xl border border-slate-800 bg-slate-900/60 px-4 py-3">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</p>
              <p className="mt-1 text-xl font-bold text-slate-100">{value}</p>
              <p className="text-[11px] text-slate-500">{sub}</p>
            </div>
          ))}
        </div>
      )}

      {/* ---------- search ---------- */}
      <div className="space-y-2 rounded-2xl border border-slate-800 bg-slate-900/40 p-3">
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); run(q, filters, sort); }}>
          <input value={q} onChange={(e) => setQ(e.target.value)} className={`${INPUT} min-w-[16rem] flex-1`}
            placeholder="Search in your own words - “critical broadband tickets for Acme reopened this week”, “TT-000123”, “INC-000004”, a phone number…" />
          <select value={sort} onChange={(e) => { setSort(e.target.value); run(q, filters, e.target.value); }} className={`${INPUT} w-auto`}>
            <option value="newest">Newest first</option><option value="oldest">Oldest first</option><option value="priority">By priority</option>
            <option value="severity">By severity</option><option value="updated">Recently updated</option>
          </select>
          <button type="submit" disabled={busy} className="rounded-md bg-sky-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50">{busy ? "Searching…" : "Search"}</button>
          <button type="button" onClick={() => setPanel(!panel)} className={ACTION_SLATE}>{panel ? "Hide filters" : "All filters"}</button>
        </form>
        {Object.keys(filters).length === 0 && !q && (
          <p className="text-xs text-slate-500">Try: {EXAMPLES.map((ex, i) => (
            <button key={ex} type="button" className="text-sky-300 hover:underline" onClick={() => run(ex, {}, sort)}>{ex}{i < EXAMPLES.length - 1 ? " · " : ""}</button>
          ))}</p>
        )}
        {data && data.chips.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-slate-500">Understood{data.read_by !== "rules" ? ` (${data.read_by})` : ""}:</span>
            {data.chips.map((c) => (
              <span key={c.key} className="flex items-center gap-1 rounded-full bg-sky-500/15 px-2 py-0.5 text-[11px] text-sky-200">
                {c.key === "text" ? <>words “{c.value}”</> : <>{c.label}: <b>{c.value}</b></>}
                <button type="button" aria-label={`Remove ${c.label}`} className="ml-0.5 text-sky-300 hover:text-white"
                  onClick={() => (c.key === "text" ? run("", filters, sort) : setFilter(c.key, ""))}>×</button>
              </span>
            ))}
            <button type="button" className="text-[11px] text-slate-400 hover:text-slate-200" onClick={() => { setQ(""); run("", {}, sort); }}>Clear all</button>
          </div>
        )}
        {panel && (
          <div className="grid gap-2 border-t border-slate-800 pt-2 sm:grid-cols-2 lg:grid-cols-4">
            {FIELDS.map((f) => (
              <label key={f.key} className="block text-[11px] text-slate-400">{f.label}
                {f.type === "select" ? (
                  <select className={INPUT} value={filters[f.key] ?? ""} onChange={(e) => setFilter(f.key, e.target.value)}>
                    <option value="">Any</option>{f.options!.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                ) : f.type === "bool" ? (
                  <select className={INPUT} value={filters[f.key] ?? ""} onChange={(e) => setFilter(f.key, e.target.value)}>
                    <option value="">Any</option><option value="true">Yes</option><option value="false">No</option>
                  </select>
                ) : (
                  <input type={f.type === "date" ? "date" : "text"} className={INPUT} defaultValue={filters[f.key] ?? ""} key={`${f.key}-${filters[f.key] ?? ""}`}
                    onBlur={(e) => e.target.value !== (filters[f.key] ?? "") && setFilter(f.key, e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && setFilter(f.key, (e.target as HTMLInputElement).value)} />
                )}
              </label>
            ))}
          </div>
        )}
        {data && (
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
            {(["status", "severity", "priority", "origin"] as const).map((k) => Object.keys(data.facets[k] ?? {}).length > 1 && (
              <span key={k} className="flex flex-wrap items-center gap-1">{nice(k === "origin" ? "raised by" : k)}:
                {Object.entries(data.facets[k]).sort((a, b) => b[1] - a[1]).map(([v, n]) => (
                  <button key={v} type="button" onClick={() => facet(k, v)}
                    className={`rounded px-1.5 ${filters[k] === v ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:text-white"}`}>{nice(v)} {n}</button>
                ))}
              </span>
            ))}
          </div>
        )}
      </div>

      {error && <p className="text-sm text-red-400">{error}</p>}
      {data && <p className="text-xs text-slate-500">{data.total}{data.capped ? "+" : ""} ticket(s){data.total > data.results.length ? ` - showing the first ${data.results.length}` : ""}</p>}

      <div className="space-y-3">
        {data?.results.map((t) => {
          const closed = t.status === "resolved" || t.status === "closed";
          return (
            <div key={t.id} className={`rounded-xl border bg-slate-900/60 p-4 ${t.overdue ? "border-red-500/40" : "border-slate-700"} ${closed ? "opacity-80" : ""}`}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs text-slate-500">{t.number}</span>
                <span className={`rounded-md border px-2 py-0.5 text-xs font-bold ${SEVERITY_STYLES[t.severity] ?? SEVERITY_STYLES.low}`}>{t.severity}</span>
                <span className="rounded-md bg-slate-800 px-2 py-0.5 text-xs text-slate-300">{t.priority}</span>
                <span className="text-xs text-slate-500">{t.sla_class} SLA</span>
                <span className="text-xs text-slate-400">{nice(t.status)}{t.sub_status ? ` · ${nice(t.sub_status)}` : ""}</span>
                {t.reopened_count > 0 && <span className="rounded-md bg-amber-500/15 px-2 py-0.5 text-xs text-amber-300">reopened ×{t.reopened_count}</span>}
                {t.overdue && <span className="rounded-md bg-red-500/15 px-2 py-0.5 text-xs text-red-300">overdue</span>}
                {t.origin === "network" && <span className="rounded-md bg-violet-500/15 px-2 py-0.5 text-xs text-violet-300">network{t.service_item ? ` · ${t.service_item}` : ""}</span>}
                {t.origin === "proactive" && <span className="rounded-md bg-violet-500/10 px-2 py-0.5 text-xs text-violet-300">raised for {t.outage}</span>}
                {t.origin === "fallout" && <span className="rounded-md bg-red-500/15 px-2 py-0.5 text-xs text-red-300">order fallout</span>}
                {t.children > 0 && <span className="rounded-md bg-slate-800 px-2 py-0.5 text-xs text-slate-300">{t.children} child ticket(s)</span>}
                {t.parent_ticket_id && <span className="text-xs text-slate-500">under #{t.parent_ticket_id}</span>}
                <div className="ml-auto flex flex-wrap gap-2">
                  {!t.root_cause && !closed && (
                    <button onClick={() => onRequestIntent(`Diagnose the root cause. ticket_id: ${t.id}`)} className={ACTION_SKY}>Diagnose</button>
                  )}
                  {!closed && (
                    <>
                      {canRun("INT-12") && t.origin !== "network" && (
                        <button onClick={() => setAssigning(t)} className={`${ACTION} border-emerald-500/40 bg-emerald-500/10 text-emerald-400 hover:bg-emerald-500/20`}>
                          {t.visit?.technician ? "Change technician" : "Assign technician"}
                        </button>
                      )}
                      {canRun("INT-99") ? <button onClick={() => runIntent("INT-99", { ticket_id: t.id })} className={ACTION_SLATE}>Solutions</button> : null}
                      {canRun("INT-95") ? <button onClick={() => runIntent("INT-95", { parent_ticket_id: t.id })} className={ACTION_SLATE} title="Make this the parent of other tickets (an outage)">Link children</button> : null}
                      {canRun("INT-96") ? <button onClick={() => runIntent("INT-96", { ticket_id: t.id, ticket_action: "resolve" })} className={ACTION_SKY}>Resolve</button> : null}
                    </>
                  )}
                  {closed && (
                    <>
                      {canRun("INT-97") ? <button onClick={() => runIntent("INT-97", { ticket_id: t.id })} className={ACTION_SLATE}>Survey</button> : null}
                      {canRun("INT-96") ? <button onClick={() => setReopening(t)} className={ACTION_SKY}>Reopen</button> : null}
                    </>
                  )}
                </div>
              </div>
              <p className="mt-2 whitespace-pre-line text-sm text-slate-300">{t.description}</p>
              <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
                {t.customer && <span>👤 {t.customer.name} <span className="text-slate-600">{t.customer.segment}</span></span>}
                {(t.owner || t.group) && <span>🧑‍💼 {t.owner || t.group}</span>}
                {t.visit && <span className="text-emerald-300/80">🧰 {t.visit.technician ?? "no engineer yet"} · {nice(t.visit.status)}{t.visit.window && t.visit.window !== "not scheduled yet" ? ` · ${t.visit.window}` : ""}</span>}
                <span>raised {when(t.created_at)}</span>
                {t.committed_at && !closed && <span className={t.overdue ? "text-red-300" : ""}>due {when(t.committed_at)}</span>}
                {closed && t.resolution && <span>✓ {t.resolution.slice(0, 120)}</span>}
              </p>
              {t.root_cause && (
                <div className="mt-2 rounded-lg bg-slate-950 px-3 py-2 text-xs text-slate-400">
                  <span className="font-semibold text-slate-300">Root cause:</span> {t.root_cause.probable_cause} (confidence {t.root_cause.confidence})
                  {t.root_cause.escalated_to_human && <span className="ml-2 text-amber-400">⚠ escalated to human</span>}
                </div>
              )}
            </div>
          );
        })}
        {data && data.results.length === 0 && <p className="text-sm text-slate-500">No tickets match - remove a filter above.</p>}
        {!data && !error && <p className="text-sm text-slate-500">Loading tickets…</p>}
      </div>

      {assigning && <EngineerModal ticket={assigning} mode="assign" onClose={() => setAssigning(null)} onDone={() => { setAssigning(null); reload(); }} />}
      {reopening && <EngineerModal ticket={reopening} mode="reopen" onClose={() => setReopening(null)} onDone={() => { setReopening(null); reload(); }} />}
    </div>
  );
}

/** Send an engineer (an open ticket) - or reopen a closed one with why, and optionally send an engineer in the same step. */
function EngineerModal({ ticket, mode, onClose, onDone }: { ticket: Row; mode: "assign" | "reopen"; onClose: () => void; onDone: () => void }) {
  const [ranked, setRanked] = useState<Ranked | null>(null);
  const [pick, setPick] = useState<number | null>(null);
  const [at, setAt] = useState("");
  const [force, setForce] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  useEffect(() => {
    request<Ranked>(`/api/service-ops/tickets/${ticket.id}/technicians`, { method: "POST", body: "{}" }).then(setRanked).catch((e) => setError(clean(e)));
  }, [ticket.id]);
  const chosen = ranked?.candidates.find((c) => c.technician_id === pick);
  const start = at ? new Date(at).toISOString() : chosen?.next_start ? `${chosen.next_start}Z`.replace("ZZ", "Z") : "";

  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      if (mode === "reopen") {
        const out = await request<{ visit?: { technician_name: string; scheduled_window: string }; visit_error?: string }>(
          `/api/service-ops/tickets/${ticket.id}/reopen`, { method: "POST", body: JSON.stringify({ reason, technician_id: pick, start, force }) });
        if (out.visit_error) {
          setResult(`Reopened - but the engineer couldn't be booked: ${out.visit_error}`);
          return;
        }
        onDone();
      } else {
        await request(`/api/service-ops/tickets/${ticket.id}/assign`, { method: "POST", body: JSON.stringify({ technician_id: pick, start, force }) });
        onDone();
      }
    } catch (e) { setError(clean(e)); } finally { setBusy(false); }
  };
  const ready = mode === "reopen" ? reason.trim().length > 2 : pick !== null;
  return (
    <Modal onClose={onClose} busy={busy} size="lg" icon={mode === "reopen" ? "↩️" : "🧰"}
      title={mode === "reopen" ? `Reopen ${ticket.number}` : `Send a technician - ${ticket.number}`}
      subtitle={ticket.description.split("\n")[0].slice(0, 140)}
      footer={<div className="flex items-center justify-end gap-2">
        {result && <span className="mr-auto text-xs text-amber-300">{result}</span>}
        <button type="button" onClick={result ? onDone : onClose} className={ACTION_SLATE}>{result ? "Close" : "Cancel"}</button>
        {!result && <button type="button" disabled={busy || !ready} onClick={submit} className="rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40">
          {busy ? "Working…" : mode === "reopen" ? (pick ? "Reopen and send the technician" : "Reopen") : "Book the visit"}</button>}
      </div>}>
      <div className="space-y-3 text-xs text-slate-400">
        {mode === "reopen" && (
          <label className="block">Why is it reopened? (kept on the ticket and the technician's job card)
            <textarea className={INPUT} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. the customer says the line drops every evening again" />
          </label>
        )}
        {ranked?.previous.length ? (
          <p>Visited before: {ranked.previous.map((p) => `${p.name} (${nice(p.status)}${p.window ? `, ${p.window}` : ""})`).join(" · ")}</p>
        ) : null}
        {ranked?.message && <p className="text-amber-300">{ranked.message}</p>}
        {!ranked && !error && <p>Finding the best engineers…</p>}
        {ranked && ranked.candidates.length > 0 && (
          <>
            <p className="font-semibold text-slate-300">{mode === "reopen" ? "Send a technician too (optional)" : "Pick the engineer"} - best match first</p>
            <ul className="max-h-72 space-y-1 overflow-y-auto">
              {ranked.candidates.map((c) => (
                <li key={c.technician_id}>
                  <button type="button" onClick={() => setPick(pick === c.technician_id ? null : c.technician_id)}
                    className={`flex w-full flex-wrap items-center gap-2 rounded-lg border px-3 py-2 text-left ${pick === c.technician_id ? "border-sky-500 bg-sky-500/10" : "border-slate-800 hover:border-slate-600"} ${!c.qualified ? "opacity-60" : ""}`}>
                    <span className="font-semibold text-slate-100">{c.name}</span>
                    {c.went_before && <span className="rounded bg-amber-500/15 px-1.5 text-[10px] text-amber-300">went last time</span>}
                    {!c.qualified && <span className="rounded bg-red-500/15 px-1.5 text-[10px] text-red-300">lacks {c.missing_skills.join(", ")}</span>}
                    {c.late && <span className="rounded bg-red-500/15 px-1.5 text-[10px] text-red-300">after the due time</span>}
                    <span className="ml-auto text-slate-400">{c.available && c.next_start ? `free ${when(c.next_start)}` : "no free slot in 7 days"} · {c.jobs_that_day} job(s) that day · score {c.score}</span>
                  </button>
                </li>
              ))}
            </ul>
            {pick !== null && (
              <div className="grid gap-2 sm:grid-cols-2">
                <label className="block">Visit at (blank = their first free slot)
                  <input type="datetime-local" className={INPUT} value={at} onChange={(e) => setAt(e.target.value)} />
                </label>
                <label className="flex items-end gap-2 pb-2"><input type="checkbox" checked={force} onChange={(e) => setForce(e.target.checked)} />
                  Book even if they lack a skill, are busy or off shift</label>
              </div>
            )}
          </>
        )}
        {error && <p className="text-red-400">{error}</p>}
      </div>
    </Modal>
  );
}
