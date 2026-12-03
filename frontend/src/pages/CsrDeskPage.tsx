import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request } from "../api/client";
import { Modal } from "../components/ui/Overlay";
import { useIntentRefresh, useWorkspace } from "../workspace";
import { RequestDetail } from "./fieldservice/Requests";
import { Drawer } from "./fieldservice/ui";

/** The CSR desk - a call in four steps the CSR always sees: find the caller, verify them (the answers on record sit next
 * to each question), help them (what they most likely called about first; every action sits on the service, bill or
 * ticket it is done on), wrap up (the summary writes itself, the outcome is suggested). The interaction is logged with
 * the first thing the CSR does and picked up again if the page is left mid-call; its reason follows the first action. */

type Brief = { id: number; brt_id: string | null; name: string; email: string | null; phone: string | null; segment: string | null; status: string | null; matched_on?: string; since?: string | null };
type Interaction = {
  id: number; channel: string; reason: string; caller_name: string; verified: boolean; verification_note: string; notes: string;
  actions: { code: string; label: string; at: string }[]; status: string; wrap_code: string; started_at: string; handle_seconds: number | null;
};
type Action = {
  code: string; label: string; needs_verified: boolean; fields: string[]; preset?: Record<string, unknown>; group: string; icon: string;
  reason: string; on: "" | "service" | "bill" | "order"; fits: string;
};
type Suggestion = { code: string; label: string; why: string; tone: "sky" | "amber" | "violet" | "slate" | "emerald"; ticket_id?: number; order_id?: number };
type TimelineItem = { at: string | null; kind: "contact" | "ticket" | "order" | "bill"; icon: string; title: string; detail: string; ticket_id?: number; order_id?: number };
type Service = { id: number; label: string; status: string; kind?: "fixed" | "mobile"; in_progress?: { order_id: number; action: string; status: string } | null };
type Invoice = { number: string; total: number; balance_due: number; status: string; due_date: string };
type Insights = { tenure_months: number | null; monthly_spend: number; contacts_30d: number; contacts_7d: number; overdue: number; mood: "steady" | "at_risk"; flags: string[] };
type Context = {
  customer: Brief; balance: number | null;
  identity: { status: string; at: string; provider?: string; id_type?: string; last4?: string; detail?: string } | null;
  open_tickets: { id: number; status: string; priority: string; description: string; at?: string | null }[];
  orders: { id: number; status: string; monthly_price: number; at?: string | null }[];
  lines: { id: number; msisdn: string; status: string; plan: string; asset_id: number | null }[];
  services: Service[]; invoices: Invoice[]; payments: { amount: number; method: string; at: string; status: string }[];
  outages?: { number: string; kind: string; title: string; status: string; summary: string; eta_local: string; starts_local: string; ends_local: string;
    services: string[]; ticket_id: number | null; told: string[] }[];
  actions: Action[]; history: Interaction[]; groups: string[]; suggestions: Suggestion[]; timeline: TimelineItem[];
  verify_facts: { question: string; answer: string }[]; insights: Insights;
  open_interaction: Interaction | null;
};
type Focus = { msisdn: string; asset_id: string; order_id: string; ticket_id: string; invoice: string };
type Meta = { channels: string[]; reasons: string[]; wrap_codes: string[]; restricted?: boolean; position?: string };
type Tab = "services" | "bills" | "cases" | "all";

const api = <T,>(path: string, body?: unknown, method = "POST") => request<T>(`/api/csr${path}`, body === undefined ? undefined : { method, body: JSON.stringify(body) });
const clean = (e: unknown) => String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1");
const nice = (s: string) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const money = (n: number) => `₹${Math.round(Number(n)).toLocaleString("en-IN")}`;
const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
const clock = (secs: number) => `${String(Math.floor(secs / 60)).padStart(2, "0")}:${String(secs % 60).padStart(2, "0")}`;
const when = (iso: string | null | undefined) => {
  if (!iso) return "";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  const days = Math.round((Date.now() - d.getTime()) / 86400000);
  if (days === 0) return "today";
  if (days === 1) return "yesterday";
  if (days > 1 && days < 30) return `${days} days ago`;
  if (days < 0 && days > -30) return `in ${-days} days`;
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
};
const tenure = (m: number | null) => m == null ? "—" : m < 1 ? "New" : m < 12 ? `${m} mo` : `${Math.floor(m / 12)} yr${m >= 24 ? "s" : ""}${m % 12 ? ` ${m % 12} mo` : ""}`;
const overdue = (i: Invoice) => Number(i.balance_due) > 0 && !!i.due_date && i.due_date < new Date().toISOString().slice(0, 10);

const CHANNEL_ICON: Record<string, string> = { phone: "📞", chat: "💬", email: "✉️", walk_in: "🚶", social: "📣", portal: "🌐" };
const TONE: Record<string, string> = {
  sky: "border-sky-500/40 bg-sky-500/[0.07]", amber: "border-amber-500/45 bg-amber-500/[0.08]", violet: "border-violet-500/40 bg-violet-500/[0.07]",
  slate: "border-slate-700 bg-slate-800/30", emerald: "border-emerald-500/40 bg-emerald-500/[0.08]",
};
/** Asked when nothing is on record to compare with - two answered make a verified caller. */
const QUESTIONS = ["Date of birth", "Registered address", "Last bill amount", "Last payment", "Registered e-mail", "Account / BRT ID"];
const ORDER_ACTIONS = new Set(["INT-71"]);
const RECENT_KEY = "brt360.csr.recent";
const AHT_TARGET = 360; // seconds - the timer turns amber past it, red past twice it

const focusOf = (c: Context): Focus => {
  const service = c.services.find((s) => s.status === "active") ?? c.services[0];
  const line = c.lines.find((l) => service && l.asset_id === service.id) ?? (service ? undefined : c.lines.find((l) => l.status === "active") ?? c.lines[0]);
  const bill = c.invoices.find((i) => Number(i.balance_due) > 0) ?? c.invoices[0];
  return {
    msisdn: line?.msisdn ?? "",
    asset_id: String(service?.id ?? line?.asset_id ?? ""),
    order_id: String(c.orders.find((o) => !/cancel|terminat/i.test(o.status))?.id ?? c.orders[0]?.id ?? ""),
    ticket_id: String(c.open_tickets[0]?.id ?? ""),
    invoice: bill?.number ?? "",
  };
};

/** The action's fields the desk can fill from the customer and the record it is done on. */
const prefill = (c: Context, f: Focus, fields: string[], code: string): Record<string, unknown> => {
  const known: Record<string, unknown> = {
    party_id: c.customer.id, company_name: c.customer.name, entity_type: "party", entity_id: c.customer.id,
    msisdn: f.msisdn || undefined, asset_id: f.asset_id ? Number(f.asset_id) : undefined,
    order_id: f.order_id && ORDER_ACTIONS.has(code) ? Number(f.order_id) : undefined,
    ticket_id: f.ticket_id ? Number(f.ticket_id) : undefined, invoice: f.invoice || undefined,
  };
  const out: Record<string, unknown> = { party_id: c.customer.id };
  for (const k of fields) if (known[k] !== undefined) out[k] = known[k];
  return out;
};

/** What the call came to - suggested, the CSR can pick another. */
const suggestOutcome = (i: Interaction | null): string => {
  const codes = new Set((i?.actions ?? []).map((a) => a.code));
  if (codes.has("INT-10")) return "ticket_raised";
  if (codes.has("INT-104") || codes.has("INT-107") || codes.has("INT-46")) return "order_placed";
  return codes.size ? "resolved" : "no_action";
};
const summaryOf = (i: Interaction | null, call: { channel: string; reason: string; caller_name: string }): string => {
  const reason = i?.reason ?? call.reason;
  const parts = [`${nice(i?.channel ?? call.channel).replace("Walk in", "Walk-in")} contact${reason === "general" ? "" : ` about ${nice(reason).toLowerCase()}`}`
    + ((i?.caller_name || call.caller_name) ? ` with ${i?.caller_name || call.caller_name}` : "") + "."];
  parts.push(i?.verified ? `Caller verified (${i.verification_note.replace(/^Security questions: /, "questions: ")}).` : "Caller not verified.");
  const done = [...new Set((i?.actions ?? []).map((a) => a.label))];
  parts.push(done.length ? `Done: ${done.join(", ")}.` : "No action taken.");
  return parts.join(" ");
};

function readRecent(): Brief[] {
  try { return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]") as Brief[]; } catch { return []; }
}
function remember(b: Brief) {
  try { localStorage.setItem(RECENT_KEY, JSON.stringify([b, ...readRecent().filter((r) => r.id !== b.id)].slice(0, 8))); } catch { /* private mode */ }
}

const Label = ({ children }: { children: React.ReactNode }) => <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">{children}</p>;
const Kbd = ({ children }: { children: React.ReactNode }) => <kbd className="rounded border border-slate-700 bg-slate-900 px-1 font-mono text-[10px] text-slate-400">{children}</kbd>;

export default function CsrDeskPage() {
  const ws = useWorkspace();
  const [meta, setMeta] = useState<Meta | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Brief[]>([]);
  const [cursor, setCursor] = useState(0);
  const [searching, setSearching] = useState(false);
  const [showHits, setShowHits] = useState(false);
  const [recent, setRecent] = useState<Brief[]>(readRecent);
  const [ctx, setCtx] = useState<Context | null>(null);
  const [focus, setFocus] = useState<Focus | null>(null);
  const [ticket, setTicket] = useState<number | null>(null);
  const [live, setLive] = useState<Interaction | null>(null);
  const [call, setCall] = useState({ channel: "phone", reason: "general", caller_name: "" });
  const [reasonPicked, setReasonPicked] = useState(false);
  const [asked, setAsked] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [tab, setTab] = useState<Tab>("services");
  const [find, setFind] = useState("");
  const [lane, setLane] = useState<"all" | TimelineItem["kind"]>("all");
  const [openedAt, setOpenedAt] = useState<number>(Date.now());
  const [now, setNow] = useState(Date.now());
  const [endedSecs, setEndedSecs] = useState<number | null>(null); // the wrapped-up call's length - the clock stops there
  const [flashVerify, setFlashVerify] = useState(false);
  const [wrapping, setWrapping] = useState<{ summary: string; code: string; busy: boolean } | null>(null);
  const [editCall, setEditCall] = useState(false);
  const searchRef = useRef<HTMLInputElement>(null);
  const verifyRef = useRef<HTMLDivElement>(null);

  useEffect(() => { api<Meta>("/meta").then(setMeta).catch(() => null); }, []);
  useEffect(() => { const t = window.setInterval(() => setNow(Date.now()), 1000); return () => window.clearInterval(t); }, []);
  useEffect(() => {
    if (q.trim().length < 2) { setHits([]); return; }
    setSearching(true);
    const t = window.setTimeout(() => api<Brief[]>(`/customers?q=${encodeURIComponent(q.trim())}`).then((h) => { setHits(h); setCursor(0); })
      .catch(() => setHits([])).finally(() => setSearching(false)), 200);
    return () => window.clearTimeout(t);
  }, [q]);

  const load = useCallback((id: number, fresh = false) => api<Context>(`/customers/${id}`).then((c) => {
    setCtx(c);
    setFocus((f) => {
      const next = focusOf(c);
      if (!f || fresh) return next;
      const has = { msisdn: c.lines.some((l) => l.msisdn === f.msisdn), asset_id: c.services.some((s) => String(s.id) === f.asset_id),
        order_id: c.orders.some((o) => String(o.id) === f.order_id), ticket_id: c.open_tickets.some((t) => String(t.id) === f.ticket_id),
        invoice: c.invoices.some((i) => i.number === f.invoice) };
      return Object.fromEntries(Object.entries(next).map(([k, v]) => [k, has[k as keyof Focus] ? f[k as keyof Focus] : v])) as Focus;
    });
    if (fresh) {
      // the CSR's own call with this customer still open: carry on with it
      const open = c.open_interaction;
      setLive(open);
      if (open) { setCall({ channel: open.channel, reason: open.reason, caller_name: open.caller_name }); setReasonPicked(open.reason !== "general"); }
      setOpenedAt(open ? new Date(open.started_at + (open.started_at.endsWith("Z") ? "" : "Z")).getTime() : Date.now());
      // open where the caller most likely needs help
      const first = c.suggestions[0];
      const on = first && c.actions.find((a) => a.code === first.code && a.label === first.label)?.on;
      setTab(first?.ticket_id || on === "order" ? "cases" : on === "bill" ? "bills" : c.services.length ? "services" : c.invoices.length ? "bills" : "all");
    }
  }).catch((e) => setError(clean(e))), []);
  useIntentRefresh(() => { if (ctx) void load(ctx.customer.id); });

  const openCustomer = (b: Brief) => {
    setLive(null); setFocus(null); setAsked([]); setNote(""); setError(""); setDone(""); setFind(""); setEditCall(false); setEndedSecs(null);
    setCall({ channel: "phone", reason: "general", caller_name: "" }); setReasonPicked(false);
    setShowHits(false); setQ("");
    remember(b); setRecent(readRecent());
    void load(b.id, true);
  };
  const nextCaller = () => {
    setCtx(null); setLive(null); setDone(""); setError(""); setWrapping(null);
    window.setTimeout(() => searchRef.current?.focus(), 0);
  };

  /** The interaction - started with the first thing the CSR does for the caller. */
  const ensureLive = async (reason?: string): Promise<Interaction | null> => {
    if (live && live.status === "open") return live;
    if (!ctx) return null;
    try {
      const i = await api<Interaction>("/interactions", { party_id: ctx.customer.id, ...call, reason: !reasonPicked && reason ? reason : call.reason });
      setLive(i); setCall((c) => ({ ...c, reason: i.reason }));
      // a new call after one was wrapped up: its own clock from now
      if (endedSecs !== null) { setEndedSecs(null); setOpenedAt(Date.now()); setDone(""); }
      return i;
    } catch (e) { setError(clean(e)); return null; }
  };
  const step = async (fn: (i: Interaction) => Promise<Interaction>, reason?: string) => {
    setError("");
    const i = await ensureLive(reason);
    if (!i) return null;
    try { const next = await fn(i); setLive(next); return next; } catch (e) { setError(clean(e)); return null; }
  };
  const saveCall = async (patch: Partial<typeof call>) => {
    const next = { ...call, ...patch };
    setCall(next);
    if (patch.reason) setReasonPicked(true);
    if (live) {
      try { setLive(await api<Interaction>(`/interactions/${live.id}`, patch, "PATCH")); } catch (e) { setError(clean(e)); }
    }
  };

  const verified = !!live?.verified;
  const act = async (a: Action, at?: Partial<Focus>) => {
    if (!ctx) return;
    const f = { ...(focus ?? focusOf(ctx)), ...(at ?? {}) };
    if (at) setFocus(f);
    if (a.needs_verified && !verified) {
      setError(`Verify the caller before “${a.label}”`);
      setFlashVerify(true); window.setTimeout(() => setFlashVerify(false), 1600);
      verifyRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    // the call's reason follows the first thing done for the caller, unless the CSR chose one
    const first = !live || live.actions.length === 0;
    const ok = await step(async (i) => {
      let cur = i;
      if (first && !reasonPicked && i.reason === "general" && a.reason && a.reason !== "general") {
        cur = await api<Interaction>(`/interactions/${i.id}`, { reason: a.reason }, "PATCH");
        setCall((c) => ({ ...c, reason: a.reason }));
      }
      return api<Interaction>(`/interactions/${cur.id}/actions`, { code: a.code, label: a.label });
    }, a.reason);
    if (!ok) return;
    ws.runIntent(a.code, { ...prefill(ctx, f, a.fields, a.code), ...(a.preset ?? {}) });
  };
  const runSuggestion = (s: Suggestion) => {
    if (!ctx) return;
    const a = actions.find((x) => x.code === s.code && x.label === s.label);
    if (s.ticket_id) { setTicket(s.ticket_id); return; }
    if (s.code === "INT-13") { void ensureLive().then(() => ws.runIntent("INT-13", { party_id: ctx.customer.id })); return; }
    if (a) { void act(a, s.order_id ? { order_id: String(s.order_id) } : undefined); return; }
    if (s.code && ws.canRun(s.code)) void ensureLive().then(() => ws.runIntent(s.code, { party_id: ctx.customer.id, ...(s.order_id ? { order_id: s.order_id } : {}) }));
  };
  const openWrap = () => setWrapping({ summary: summaryOf(live, call), code: suggestOutcome(live), busy: false });
  const wrap = async () => {
    if (!wrapping) return;
    setWrapping({ ...wrapping, busy: true });
    const text = [wrapping.summary.trim(), note.trim()].filter(Boolean).join("\n");
    const res = await step((i) => api<Interaction>(`/interactions/${i.id}/wrap`, { wrap_code: wrapping.code, notes: text }));
    if (res) {
      setDone(`Call wrapped up · ${nice(res.wrap_code)}${res.handle_seconds != null ? ` · ${clock(res.handle_seconds)}` : ""}`);
      setEndedSecs(res.handle_seconds ?? secs);
      setLive(null); setNote(""); setAsked([]); setWrapping(null); setReasonPicked(false);
      setCall({ channel: "phone", reason: "general", caller_name: "" });
      if (ctx) void load(ctx.customer.id);
    } else setWrapping((w) => w && { ...w, busy: false });
  };
  const saveNote = () => { if (note.trim()) void step((i) => api<Interaction>(`/interactions/${i.id}/notes`, { text: note })).then((r) => r && setNote("")); };

  const actions = useMemo(() => (ctx?.actions ?? []).filter((a) => ws.canRun(a.code)), [ctx, ws]);
  const suggestions = (ctx?.suggestions ?? []).filter((s) => !(s.code === "INT-13" && live?.verified)).slice(0, 4);

  // keys: "/" find a caller · 1-4 the likely reasons · Alt+W wrap up
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
      if (e.altKey && (e.key === "w" || e.key === "W") && ctx) { e.preventDefault(); if (live || endedSecs === null) openWrap(); return; }
      if (typing || e.ctrlKey || e.metaKey || e.altKey || wrapping || ticket !== null) return;
      if (e.key === "/") { e.preventDefault(); searchRef.current?.focus(); setShowHits(true); return; }
      const n = Number(e.key);
      if (ctx && n >= 1 && n <= suggestions.length) { e.preventDefault(); runSuggestion(suggestions[n - 1]); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const secs = endedSecs ?? Math.max(0, Math.floor((now - openedAt) / 1000));
  const timeline = (ctx?.timeline ?? []).filter((t) => lane === "all" || t.kind === lane);

  /* ------------------------------------------------------------ find the caller */
  const search = (big: boolean) => (
    <div className="relative">
      <div className={`flex items-center gap-2 rounded-2xl border border-slate-700 bg-slate-900/80 shadow-sm focus-within:border-sky-500 focus-within:ring-4 focus-within:ring-sky-500/15 ${big ? "px-5 py-4" : "px-4 py-2"}`}>
        <span className="text-slate-500" aria-hidden>🔍</span>
        <input ref={searchRef} value={q} onChange={(e) => { setQ(e.target.value); setShowHits(true); }} onFocus={() => setShowHits(true)} onBlur={() => window.setTimeout(() => setShowHits(false), 150)}
          onKeyDown={(e) => {
            if (e.key === "Escape") { setShowHits(false); (e.target as HTMLInputElement).blur(); }
            if (e.key === "ArrowDown") { e.preventDefault(); setCursor((c) => Math.min(c + 1, hits.length - 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setCursor((c) => Math.max(c - 1, 0)); }
            if (e.key === "Enter" && hits[cursor]) openCustomer(hits[cursor]);
          }}
          placeholder={big ? "Name, phone, mobile number, e-mail, BRT ID, service ID or order number" : "Find another caller…"}
          className={`min-w-0 flex-1 bg-transparent text-slate-100 outline-none placeholder:text-slate-500 ${big ? "text-base" : "text-sm"}`} aria-label="Find the caller" />
        {searching ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-slate-600 border-t-sky-400" aria-label="Searching" /> : <Kbd>/</Kbd>}
      </div>
      {showHits && q.trim().length >= 2 && (
        <div className="absolute left-0 right-0 top-full z-40 mt-1.5 overflow-hidden rounded-xl border border-slate-700 bg-slate-900 shadow-2xl" role="listbox">
          {hits.length === 0 ? <p className="px-4 py-3 text-sm text-slate-500">{searching ? "Searching…" : "No customer matches that."}</p> : hits.map((h, i) => (
            <button key={h.id} type="button" role="option" aria-selected={i === cursor} onMouseEnter={() => setCursor(i)} onMouseDown={(e) => { e.preventDefault(); openCustomer(h); }}
              className={`flex w-full items-center gap-3 px-4 py-2.5 text-left ${i === cursor ? "bg-sky-500/10" : ""}`}>
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sky-500/15 text-xs font-bold text-sky-200">{initials(h.name)}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-semibold text-slate-100">{h.name}</span>
                <span className="block truncate text-xs text-slate-500">{[h.phone, h.email, h.brt_id].filter(Boolean).join(" · ")}</span>
              </span>
              {h.segment && <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-300">{h.segment}</span>}
              <span className="hidden text-[10px] text-sky-300 sm:inline">by {h.matched_on}</span>
              {i === cursor && <Kbd>↵</Kbd>}
            </button>
          ))}
        </div>
      )}
    </div>
  );

  /* ------------------------------------------------------------ no caller yet */
  if (!ctx) {
    return (
      <div className="mx-auto max-w-3xl space-y-8 py-12">
        <div className="text-center">
          <span className="inline-flex h-16 w-16 items-center justify-center rounded-3xl bg-gradient-to-br from-sky-500/25 to-violet-500/25 text-3xl" aria-hidden>🎧</span>
          <h2 className="mt-4 text-2xl font-bold text-slate-100">Who's calling?</h2>
          <p className="mt-1 text-sm text-slate-400">Find the customer - everything for the call is then on one screen.</p>
        </div>
        {search(true)}
        {meta?.restricted && <p className="text-center text-[11px] text-amber-300">Showing only customers your position can see ({meta.position}).</p>}
        {error && <p className="text-center text-sm text-amber-300">{error}</p>}
        {recent.length > 0 && (
          <div>
            <div className="mb-2 flex items-center"><Label>Recent callers</Label>
              <button type="button" className="ml-auto text-[11px] text-slate-500 hover:text-slate-300"
                onClick={() => { try { localStorage.removeItem(RECENT_KEY); } catch { /* private mode */ } setRecent([]); }}>Clear</button>
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              {recent.map((r) => (
                <button key={r.id} type="button" onClick={() => openCustomer(r)}
                  className="flex items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/40 px-3 py-2.5 text-left transition hover:-translate-y-0.5 hover:border-sky-500/60 hover:shadow-md">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-800 text-xs font-bold text-slate-300">{initials(r.name)}</span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-semibold text-slate-100">{r.name}</span>
                    <span className="block truncate text-xs text-slate-500">{[r.segment, r.phone, r.brt_id].filter(Boolean).join(" · ")}</span>
                  </span>
                  <span className="text-slate-600" aria-hidden>→</span>
                </button>
              ))}
            </div>
          </div>
        )}
        <p className="flex flex-wrap items-center justify-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
          <span><Kbd>/</Kbd> find a caller</span><span><Kbd>1</Kbd>–<Kbd>4</Kbd> likely reasons</span><span><Kbd>Alt</Kbd>+<Kbd>W</Kbd> wrap up</span>
        </p>
      </div>
    );
  }

  const c = ctx.customer;
  const ins = ctx.insights;
  const kycOk = ctx.identity?.status === "verified";
  const hasHelped = (live?.actions.length ?? 0) > 0;
  const stage = !live && !hasHelped ? (verified ? 2 : 1) : !verified && !hasHelped ? 1 : 2;
  const ahtTone = endedSecs !== null ? "text-slate-500" : secs > AHT_TARGET * 2 ? "text-rose-300" : secs > AHT_TARGET ? "text-amber-300" : "text-slate-200";
  const facts = ctx.verify_facts.length >= 2 ? ctx.verify_facts : QUESTIONS.map((question) => ({ question, answer: "" }));

  const fitsService = (a: Action, s: Service) => a.fits === "all" || a.fits === "service" || a.fits === s.kind || (a.fits === c.segment);
  const serviceActions = (s: Service) => {
    const status = String(ctx.lines.find((x) => x.asset_id === s.id)?.status ?? s.status);
    const paused = /suspend|barred/.test(status);
    // only what fits the service now: suspend an active one, resume a suspended one
    return actions.filter((a) => a.on === "service" && fitsService(a, s) && !(paused ? /^Suspend/.test(a.label) : /^Resume/.test(a.label)));
  };
  const billActions = actions.filter((a) => a.on === "bill");
  const otherActions = actions.filter((a) => !a.on);

  const chip = (a: Action, at: Partial<Focus>, disabled?: string) => {
    const locked = a.needs_verified && !verified;
    return (
      <button key={`${a.code}-${a.label}`} type="button" disabled={!!disabled} onClick={() => void act(a, at)} title={disabled || (locked ? "Verify the caller first" : a.code)}
        className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-35 ${locked
          ? "border-slate-800 text-slate-400 hover:border-amber-500/50" : "border-slate-700 text-slate-200 hover:border-sky-500 hover:bg-sky-500/[0.08]"}`}>
        <span aria-hidden>{a.icon}</span>{a.label.replace(" the service", "")}{locked && <span className="text-[10px] opacity-70" aria-label="needs a verified caller">🔒</span>}
      </button>
    );
  };

  const tabs: [Tab, string, number | null][] = [
    ["services", "Services", ctx.services.length],
    ["bills", "Bills & payments", ctx.invoices.length],
    ["cases", "Tickets & orders", ctx.open_tickets.length + ctx.orders.length],
    ["all", "All actions", null],
  ];
  const allShown = actions.filter((a) => !find.trim() || `${a.label} ${a.group}`.toLowerCase().includes(find.trim().toLowerCase()));

  return (
    <div className="space-y-4 pb-4">
      {/* ---------------------------------------------------------- the call bar: who, how, how long, where we are */}
      <section className="sticky top-0 z-30 -mx-1 rounded-2xl border border-slate-800 bg-slate-950/90 px-4 py-3 shadow-lg backdrop-blur">
        <div className="flex flex-wrap items-center gap-3">
          <span className={`relative flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl text-base font-bold text-slate-100 ${ins.mood === "at_risk" ? "bg-gradient-to-br from-amber-500/35 to-rose-500/30" : "bg-gradient-to-br from-sky-500/30 to-violet-500/30"}`}>
            {initials(c.name)}
            {live && <span className="absolute -right-0.5 -top-0.5 h-3 w-3 animate-pulse rounded-full bg-emerald-400 ring-2 ring-slate-950" aria-label="On a call" />}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <h2 className="truncate text-lg font-bold text-slate-100">{c.name}</h2>
              {c.segment && <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-[10px] font-bold text-sky-200">{c.segment}</span>}
              {c.status && <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-300">{nice(c.status)}</span>}
              <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${kycOk ? "bg-emerald-500/15 text-emerald-200" : "bg-slate-800 text-slate-400"}`} title={ctx.identity?.detail || undefined}>
                {kycOk ? `🪪 KYC verified${ctx.identity?.provider ? ` · ${ctx.identity.provider}` : ""}` : "🪪 No KYC"}
              </span>
              {ins.mood === "at_risk" && <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-bold text-amber-200" title={ins.flags.join(" · ")}>⚠ Handle with care</span>}
            </div>
            <p className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-slate-400">
              {c.brt_id && <span className="font-mono">{c.brt_id}</span>}
              {c.phone && <span>📞 {c.phone}</span>}
              {c.email && <span className="truncate">✉️ {c.email}</span>}
            </p>
          </div>

          {/* how and why - set by the desk, changeable */}
          <div className="flex items-center gap-2">
            {editCall ? (
              <div className="flex flex-wrap items-center gap-1.5">
                <select aria-label="Channel" value={call.channel} onChange={(e) => void saveCall({ channel: e.target.value })}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200">
                  {(meta?.channels ?? [call.channel]).map((ch) => <option key={ch} value={ch}>{CHANNEL_ICON[ch] ?? "•"} {nice(ch)}</option>)}
                </select>
                <select aria-label="Reason" value={call.reason} onChange={(e) => void saveCall({ reason: e.target.value })}
                  className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200">
                  {(meta?.reasons ?? [call.reason]).map((r) => <option key={r} value={r}>{nice(r)}</option>)}
                </select>
                {c.segment !== "B2C" && (
                  <input value={call.caller_name} onChange={(e) => setCall({ ...call, caller_name: e.target.value })} onBlur={() => live && void saveCall({ caller_name: call.caller_name })}
                    placeholder="Caller (their contact)" className="w-36 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100 outline-none focus:border-sky-500" />
                )}
                <button type="button" onClick={() => setEditCall(false)} className="rounded-lg px-2 py-1 text-xs font-semibold text-sky-300 hover:bg-sky-500/10">Done</button>
              </div>
            ) : (
              <button type="button" onClick={() => setEditCall(true)} title="Change how and why they got in touch"
                className="flex items-center gap-1.5 rounded-lg border border-slate-800 px-2.5 py-1.5 text-xs text-slate-300 hover:border-slate-600">
                <span aria-hidden>{CHANNEL_ICON[call.channel] ?? "•"}</span>{nice(call.channel)} · <span className="font-semibold">{nice(call.reason)}</span>
                {call.caller_name && <span className="text-slate-500">· {call.caller_name}</span>}<span className="text-slate-600" aria-hidden>✎</span>
              </button>
            )}
            <span className={`font-mono text-lg font-semibold tabular-nums ${ahtTone}`}
              title={endedSecs !== null ? "Length of the call just wrapped up" : `Time on this call (target ${clock(AHT_TARGET)})`}>
              {endedSecs !== null && <span className="mr-1 align-middle font-sans text-[10px] font-semibold uppercase tracking-wide">Ended</span>}{clock(secs)}
            </span>
            <button type="button" onClick={openWrap} disabled={endedSecs !== null && !live} title={endedSecs !== null && !live ? "This call is wrapped up" : "Alt+W"}
              className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white shadow hover:bg-emerald-500 disabled:opacity-40">
              Wrap up
            </button>
          </div>
        </div>

        {/* where the call is */}
        <ol className="mt-3 grid grid-cols-4 gap-1.5 text-[11px] font-semibold" aria-label="Call steps">
          {["Caller found", verified ? "Verified" : "Verify", hasHelped ? `Helped · ${live!.actions.length}` : "Help", "Wrap up"].map((label, i) => {
            const state = i === 0 || (i === 1 && verified) || (i === 2 && hasHelped) ? "done" : i === stage ? "now" : "next";
            return (
              <li key={label} className={`flex items-center gap-1.5 rounded-lg px-2 py-1 ${state === "done" ? "bg-emerald-500/10 text-emerald-200" : state === "now" ? "bg-sky-500/15 text-sky-100 ring-1 ring-sky-500/40" : "text-slate-500"}`}>
                <span className={`flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[9px] ${state === "done" ? "bg-emerald-500 text-white" : state === "now" ? "bg-sky-500 text-white" : "bg-slate-800 text-slate-400"}`}>
                  {state === "done" ? "✓" : i + 1}
                </span>
                <span className="truncate">{label}</span>
              </li>
            );
          })}
        </ol>
      </section>

      {/* what the CSR must know before saying hello */}
      {((ctx.outages ?? []).length > 0 || ins.flags.length > 0) && (
        <div className="space-y-2">
          {(ctx.outages ?? []).map((o) => (
            <div key={o.number} className={`flex flex-wrap items-start gap-3 rounded-xl border px-3 py-2.5 text-sm ${o.kind === "planned" ? TONE.sky : TONE.amber}`}>
              <span className="text-xl" aria-hidden>{o.kind === "planned" ? "🛠️" : "🚨"}</span>
              <div className="min-w-0 flex-1">
                <p className="font-semibold text-slate-100">{o.kind === "planned" ? "Planned maintenance" : "In a network outage"} · {o.number}
                  <span className="ml-2 text-xs font-normal text-slate-400">{o.kind === "planned" ? `${o.starts_local} – ${o.ends_local}` : o.eta_local ? `back by ${o.eta_local}` : "no ETA yet"}</span></p>
                <p className="text-xs text-slate-300">{o.summary || o.title}{o.services.length > 0 && <span className="text-slate-400"> · {o.services.join(", ")}</span>}</p>
              </div>
              <span className="text-[11px] text-slate-400">Told: {o.told.length ? o.told.join(", ") : "not yet"}</span>
            </div>
          ))}
          {ins.flags.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {ins.flags.map((f) => <span key={f} className="rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-xs font-semibold text-amber-200">⚠ {f}</span>)}
            </div>
          )}
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-200" role="alert">
          <span className="flex-1">{error}</span><button type="button" onClick={() => setError("")} className="text-xs text-amber-300 hover:underline">Dismiss</button>
        </div>
      )}
      {done && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-200">
          <span className="flex-1">✓ {done}</span>
          <button type="button" onClick={nextCaller} className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500">Next caller →</button>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-[17rem_minmax(0,1fr)] 2xl:grid-cols-[18rem_minmax(0,1fr)_19rem]">
        {/* ---------------------------------------------------------- verify + this call */}
        <aside className="space-y-3">
          <div ref={verifyRef} className={`rounded-2xl border p-3 transition ${verified ? TONE.emerald : flashVerify ? "border-amber-400 bg-amber-500/10 ring-4 ring-amber-400/30" : "border-slate-800 bg-slate-900/30"}`}>
            <div className="flex items-center gap-2">
              <span className="text-lg" aria-hidden>{verified ? "✅" : "🔐"}</span>
              <p className="text-sm font-semibold text-slate-100">{verified ? "Caller verified" : "Verify the caller"}</p>
              {!verified && <span className="ml-auto text-[11px] font-semibold text-slate-400">{asked.length}/2</span>}
            </div>
            {verified ? <p className="mt-1 text-xs text-emerald-200">{live?.verification_note}</p> : (
              <>
                <p className="mt-1 text-[11px] text-slate-400">Ask, compare with what's on record (hover to reveal), tick what matches.</p>
                <ul className="mt-2 space-y-1">
                  {facts.map((f) => {
                    const on = asked.includes(f.question);
                    return (
                      <li key={f.question}>
                        <button type="button" onClick={() => setAsked((a) => on ? a.filter((x) => x !== f.question) : [...a, f.question])} aria-pressed={on}
                          className={`group flex w-full items-start gap-2 rounded-lg border px-2 py-1.5 text-left transition ${on ? "border-emerald-500/60 bg-emerald-500/10" : "border-slate-800 hover:border-slate-600"}`}>
                          <span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] ${on ? "border-emerald-500 bg-emerald-500 text-white" : "border-slate-600"}`}>{on ? "✓" : ""}</span>
                          <span className="min-w-0 flex-1">
                            <span className="block text-[11px] font-semibold text-slate-200">{f.question}</span>
                            {f.answer && <span className="block truncate text-[11px] text-slate-400 blur-[3px] transition group-hover:blur-none group-focus-visible:blur-none" title={f.answer}>{f.answer}</span>}
                          </span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
                <button type="button" disabled={asked.length < 2}
                  onClick={() => void step((i) => api<Interaction>(`/interactions/${i.id}/verify`, { method: "security_questions", note: asked.join(", ") }))}
                  className="mt-2 w-full rounded-lg bg-emerald-600 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-35">
                  {asked.length < 2 ? `Tick ${2 - asked.length} more` : "Caller verified"}
                </button>
                <div className="mt-2 flex items-center gap-1.5 text-[11px]">
                  <span className="text-slate-500">or</span>
                  <button type="button" className="font-semibold text-sky-300 hover:underline" onClick={async () => { await ensureLive(); ws.runIntent("INT-13", { party_id: c.id }); }}>run an ID check</button>
                  <span className="text-slate-600">→</span>
                  <button type="button" className="font-semibold text-sky-300 hover:underline"
                    onClick={() => void step((i) => api<Interaction>(`/interactions/${i.id}/verify`, { method: "id_check" }))}>it passed</button>
                </div>
              </>
            )}
          </div>

          <div className="rounded-2xl border border-slate-800 bg-slate-900/30 p-3">
            <div className="flex items-center"><Label>This call</Label>{live && <span className="ml-auto text-[10px] text-slate-500">#{live.id}</span>}</div>
            {live && live.actions.length > 0 ? (
              <ul className="mt-2 space-y-1">
                {live.actions.map((a, i) => (
                  <li key={i} className="flex items-center gap-2 text-xs text-slate-300">
                    <span className="flex h-4 w-4 items-center justify-center rounded-full bg-emerald-500/20 text-[9px] text-emerald-300">✓</span>
                    <span className="flex-1 truncate">{a.label}</span><span className="text-[10px] text-slate-500">{new Date(a.at + (a.at.endsWith("Z") ? "" : "Z")).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                  </li>
                ))}
              </ul>
            ) : <p className="mt-1 text-[11px] text-slate-500">{live ? "Nothing done yet." : "Logged as soon as you verify, act or add a note."}</p>}
            {live?.notes && <p className="mt-2 whitespace-pre-line rounded-lg bg-slate-800/40 px-2 py-1.5 text-[11px] text-slate-300">{live.notes}</p>}
            <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="Note… (Ctrl+Enter to save)"
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveNote(); } }}
              className="mt-2 w-full resize-y rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-sky-500" />
          </div>

          <div className="grid grid-cols-2 gap-2">
            {([
              ["Balance due", ctx.balance == null ? "—" : money(ctx.balance), Number(ctx.balance) > 0 ? "text-amber-300" : "text-slate-100"],
              ["Pays / month", ins.monthly_spend ? money(ins.monthly_spend) : "—", "text-slate-100"],
              ["Customer for", tenure(ins.tenure_months), "text-slate-100"],
              ["Contacts · 30 days", String(ins.contacts_30d), ins.contacts_7d >= 2 ? "text-amber-300" : "text-slate-100"],
            ] as const).map(([k, v, tone]) => (
              <div key={k} className="rounded-xl border border-slate-800 bg-slate-900/30 px-3 py-2">
                <p className="text-[10px] font-semibold text-slate-500">{k}</p>
                <p className={`text-sm font-bold ${tone}`}>{v}</p>
              </div>
            ))}
          </div>
          <button type="button" className="w-full rounded-lg border border-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-300 hover:border-sky-500"
            onClick={() => ws.openCustomer360 ? ws.openCustomer360(c.id) : ws.openRecord("party", c.id)}>Open Customer 360 ↗</button>
        </aside>

        {/* ---------------------------------------------------------- help */}
        <section className="min-w-0 space-y-4">
          {suggestions.length > 0 && (
            <div>
              <div className="mb-2 flex items-center gap-2"><Label>✨ Likely why they called</Label><span className="text-[10px] text-slate-600">press the number</span></div>
              <div className="grid gap-2 sm:grid-cols-2">
                {suggestions.map((s, n) => {
                  const a = actions.find((x) => x.code === s.code && x.label === s.label);
                  return (
                    <button key={s.label} type="button" onClick={() => runSuggestion(s)}
                      className={`group flex items-start gap-3 rounded-xl border p-3 text-left transition hover:-translate-y-0.5 hover:shadow-lg ${TONE[s.tone] ?? TONE.slate}`}>
                      <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-900/70 font-mono text-xs font-bold text-slate-300 ring-1 ring-slate-700">{n + 1}</span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
                          <span aria-hidden>{a?.icon ?? (s.ticket_id ? "🎫" : s.code === "INT-13" ? "🪪" : "➜")}</span>{s.label}
                          {a?.needs_verified && !verified && <span className="text-xs" title="Verify the caller first">🔒</span>}
                        </span>
                        <span className="mt-0.5 block text-xs text-slate-400">{s.why}</span>
                      </span>
                      <span className="self-center text-slate-500 transition group-hover:translate-x-0.5" aria-hidden>→</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="rounded-2xl border border-slate-800 bg-slate-900/20">
            <div className="thin-scroll flex gap-1 overflow-x-auto overflow-y-hidden border-b border-slate-800 px-2" role="tablist">
              {tabs.filter(([k, , n]) => n !== 0 || tab === k).map(([k, label, n]) => (
                <button key={k} type="button" role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                  className={`-mb-px shrink-0 border-b-2 px-3 py-2.5 text-xs font-semibold ${tab === k ? "border-sky-500 text-sky-200" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
                  {label}{n !== null && <span className={`ml-1.5 rounded-full px-1.5 text-[10px] ${tab === k ? "bg-sky-500/20" : "bg-slate-800"}`}>{n}</span>}
                </button>
              ))}
            </div>

            <div className="space-y-2 p-3">
              {tab === "services" && (ctx.services.length === 0 ? <p className="py-6 text-center text-xs text-slate-500">No services yet.</p> : ctx.services.map((s) => {
                const l = ctx.lines.find((x) => x.asset_id === s.id);
                const status = String(l?.status ?? s.status);
                const busy = s.in_progress;
                const on = String(s.id) === focus?.asset_id;
                const at = { asset_id: String(s.id), msisdn: l?.msisdn ?? "" };
                return (
                  <div key={s.id} className={`rounded-xl border p-3 transition ${on ? "border-sky-500/50 bg-sky-500/[0.04]" : "border-slate-800"}`}>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-800 text-lg" aria-hidden>{s.kind === "mobile" ? "📱" : "🔌"}</span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold text-slate-100">{l ? l.msisdn : s.label}</p>
                        <p className="truncate text-[11px] text-slate-400">{l ? (l.plan || s.label) : nice(s.kind ?? "fixed")}</p>
                      </div>
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${status === "active" ? "bg-emerald-500/15 text-emerald-200" : "bg-amber-500/15 text-amber-200"}`}>{nice(status)}</span>
                    </div>
                    {busy && (
                      <p className="mt-2 rounded-lg bg-violet-500/10 px-2 py-1 text-[11px] text-violet-200">
                        ⏳ Order #{busy.order_id} ({busy.action}, {nice(busy.status)}) is in progress - another change starts once it is done.{" "}
                        <button type="button" className="font-semibold underline" onClick={() => ws.runIntent("INT-71", { order_id: busy.order_id })}>Track it</button>
                      </p>
                    )}
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {serviceActions(s).map((a) => chip(a, at, a.code === "INT-107" && busy ? `Order #${busy.order_id} is still in progress on this service` : undefined))}
                    </div>
                  </div>
                );
              }))}

              {tab === "bills" && (
                <>
                  {ctx.invoices.length === 0 ? <p className="py-6 text-center text-xs text-slate-500">No bills yet.</p> : ctx.invoices.slice(0, 8).map((i, n) => {
                    const due = Number(i.balance_due) > 0;
                    // a settled bill is a line - the latest one and anything still owed get the full card
                    if (!due && n > 0) return (
                      <div key={i.number} className="group flex flex-wrap items-center gap-2 rounded-lg px-2 py-1.5 text-xs hover:bg-slate-800/30">
                        <span aria-hidden>🧾</span>
                        <span className="font-semibold text-slate-200">{i.number}</span>
                        <span className="text-slate-400">{money(i.total)}{i.due_date ? ` · ${when(i.due_date)}` : ""}</span>
                        <span className="rounded-full bg-emerald-500/10 px-1.5 text-[10px] font-semibold text-emerald-300">{nice(i.status)}</span>
                        <span className="ml-auto flex gap-1 opacity-60 transition group-hover:opacity-100">
                          {billActions.filter((a) => /explain|duplicate|adjust/i.test(a.label)).map((a) => (
                            <button key={a.label} type="button" onClick={() => void act(a, { invoice: i.number })} title={a.label}
                              className="rounded-md px-1.5 py-0.5 text-[11px] font-semibold text-sky-300 hover:bg-sky-500/10">{a.label.replace(" a bill", "").replace("Bill adjustment", "Adjust")}</button>
                          ))}
                        </span>
                      </div>
                    );
                    return (
                      <div key={i.number} className={`rounded-xl border p-3 ${overdue(i) ? "border-amber-500/40" : "border-slate-800"}`}>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-800 text-lg" aria-hidden>🧾</span>
                          <div className="min-w-0 flex-1">
                            <p className="text-sm font-semibold text-slate-100">{i.number} · {money(i.total)}</p>
                            <p className="text-[11px] text-slate-400">{i.due_date ? `Due ${when(i.due_date)}` : ""}</p>
                          </div>
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${overdue(i) ? "bg-rose-500/15 text-rose-200" : due ? "bg-amber-500/15 text-amber-200" : "bg-emerald-500/15 text-emerald-200"}`}>
                            {overdue(i) ? `Overdue · ${money(i.balance_due)}` : due ? `${money(i.balance_due)} due` : nice(i.status)}
                          </span>
                        </div>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {billActions.filter((a) => due || !/payment|arrangement/i.test(a.label)).map((a) => chip(a, { invoice: i.number }))}
                        </div>
                      </div>
                    );
                  })}
                  {ctx.payments.length > 0 && (
                    <div className="rounded-xl border border-slate-800 p-3">
                      <Label>Last payments</Label>
                      <ul className="mt-1.5 space-y-1">
                        {ctx.payments.map((p, n) => (
                          <li key={n} className="flex items-center gap-2 text-xs text-slate-300">
                            <span aria-hidden>💳</span><span className="font-semibold">{money(p.amount)}</span><span className="text-slate-500">{nice(p.method || "")}</span>
                            <span className="ml-auto text-[11px] text-slate-500">{when(p.at)}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              )}

              {tab === "cases" && (
                <>
                  {ctx.open_tickets.length === 0 && ctx.orders.length === 0 && <p className="py-6 text-center text-xs text-slate-500">No open tickets or orders.</p>}
                  {ctx.open_tickets.map((t) => (
                    <button key={`t${t.id}`} type="button" onClick={() => setTicket(t.id)}
                      className="flex w-full items-center gap-3 rounded-xl border border-slate-800 p-3 text-left hover:border-violet-500/50">
                      <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-violet-500/10 text-lg" aria-hidden>🎫</span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-semibold text-slate-100">Ticket #{t.id} <span className="font-normal text-slate-400">· {nice(t.priority || "")}</span></span>
                        <span className="block truncate text-[11px] text-slate-400">{t.description}</span>
                      </span>
                      <span className="rounded-full bg-violet-500/15 px-2 py-0.5 text-[10px] font-semibold text-violet-200">{nice(t.status)}</span>
                      {t.at && <span className="hidden text-[10px] text-slate-500 sm:inline">{when(t.at)}</span>}
                    </button>
                  ))}
                  {ctx.orders.map((o) => (
                    <div key={`o${o.id}`} className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 p-3">
                      <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-800 text-lg" aria-hidden>📦</span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-semibold text-slate-100">Order #{o.id}</span>
                        <span className="block text-[11px] text-slate-400">{nice(String(o.status))}{Number(o.monthly_price) > 0 ? ` · ${money(o.monthly_price)}/mo` : ""}{o.at ? ` · ${when(o.at)}` : ""}</span>
                      </span>
                      {actions.filter((a) => a.on === "order").map((a) => chip(a, { order_id: String(o.id) }))}
                    </div>
                  ))}
                  {actions.filter((a) => a.group === "Faults & tickets" && !a.on).map((a) => chip(a, {}))}
                </>
              )}

              {tab === "all" && (
                <>
                  <input value={find} onChange={(e) => setFind(e.target.value)} autoFocus placeholder="What does the customer want? e.g. payment, SIM, move - Enter runs the first"
                    onKeyDown={(e) => { if (e.key === "Enter" && allShown[0]) void act(allShown[0]); }}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-sky-500" />
                  {(ctx.groups ?? []).map((g) => {
                    const list = allShown.filter((a) => a.group === g);
                    if (!list.length) return null;
                    return (
                      <div key={g}>
                        <p className="mb-1.5 mt-2 text-[11px] font-semibold text-slate-400">{g}</p>
                        <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-3 2xl:grid-cols-4">
                          {list.map((a) => {
                            const locked = a.needs_verified && !verified;
                            const asset = ctx.services.find((s) => String(s.id) === focus?.asset_id);
                            const blocked = a.code === "INT-107" && (!asset || !!asset.in_progress);
                            return (
                              <button key={`${a.code}-${a.label}`} type="button" disabled={blocked} onClick={() => void act(a)}
                                title={blocked ? (!asset ? "Pick the service on the Services tab first" : "An order is still in progress on this service") : locked ? "Verify the caller first" : a.code}
                                className={`flex items-center gap-2 rounded-xl border px-2.5 py-2 text-left transition disabled:cursor-not-allowed disabled:opacity-35 ${locked ? "border-slate-800" : "border-slate-700 hover:-translate-y-0.5 hover:border-sky-500 hover:bg-sky-500/[0.06]"}`}>
                                <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-800 text-sm" aria-hidden>{a.icon}</span>
                                <span className="min-w-0 flex-1 text-xs font-semibold leading-tight text-slate-200">{a.label}</span>
                                {locked && <span className="text-[10px] opacity-70" aria-label="needs a verified caller">🔒</span>}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                  {allShown.length === 0 && <p className="py-4 text-center text-xs text-slate-500">Nothing matches “{find}”.</p>}
                </>
              )}

              {tab !== "all" && otherActions.length > 0 && (
                <div className="border-t border-slate-800 pt-3">
                  <Label>For the customer</Label>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">{otherActions.filter((a) => tab !== "cases" || a.group !== "Faults & tickets").map((a) => chip(a, {}))}</div>
                </div>
              )}
            </div>
          </div>
        </section>

        {/* ---------------------------------------------------------- the customer's story */}
        <aside className="rounded-2xl border border-slate-800 bg-slate-900/20 p-3 lg:col-span-2 2xl:col-span-1 2xl:max-h-[calc(100vh-13rem)] 2xl:overflow-y-auto">
          <p className="text-sm font-semibold text-slate-100">History</p>
          <div className="mt-2 flex flex-wrap gap-1">
            {(["all", "contact", "ticket", "order", "bill"] as const).map((k) => (
              <button key={k} type="button" onClick={() => setLane(k)}
                className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${lane === k ? "bg-sky-500/20 text-sky-100" : "text-slate-400 hover:text-slate-200"}`}>
                {k === "all" ? "All" : `${nice(k)}s`}
              </button>
            ))}
          </div>
          {timeline.length === 0 ? <p className="mt-4 text-xs text-slate-500">Nothing yet - a first contact.</p> : (
            <ol className="relative mt-3 space-y-3 border-l border-slate-800 pl-4">
              {timeline.map((t, i) => (
                <li key={i} className="relative">
                  <span className="absolute -left-[1.45rem] flex h-5 w-5 items-center justify-center rounded-full bg-slate-900 text-[11px] ring-2 ring-slate-800" aria-hidden>{t.icon}</span>
                  {t.ticket_id || t.order_id ? (
                    <button type="button" className="text-left text-xs font-semibold text-sky-300 hover:underline"
                      onClick={() => t.ticket_id ? setTicket(t.ticket_id) : ws.runIntent("INT-71", { order_id: t.order_id })}>{t.title}</button>
                  ) : <p className="text-xs font-semibold text-slate-200">{t.title}</p>}
                  <p className="text-[11px] text-slate-400">{t.detail}</p>
                  {t.at && <p className="text-[10px] text-slate-500">{when(t.at)}</p>}
                </li>
              ))}
            </ol>
          )}
        </aside>
      </div>

      {wrapping && (
        <Modal onClose={() => !wrapping.busy && setWrapping(null)} title="Wrap up the call" icon="✅" size="md" busy={wrapping.busy}
          subtitle={`${c.name} · ${clock(secs)}`}
          footer={
            <div className="flex items-center justify-end gap-2">
              <button type="button" onClick={() => setWrapping(null)} disabled={wrapping.busy} className="rounded-lg px-3 py-1.5 text-sm text-slate-300 hover:bg-slate-800">Back to the call</button>
              <button type="button" onClick={() => void wrap()} disabled={wrapping.busy}
                className="rounded-lg bg-emerald-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50">{wrapping.busy ? "Saving…" : "Wrap up"}</button>
            </div>
          }>
          <div className="space-y-4">
            <div>
              <Label>Outcome</Label>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {(meta?.wrap_codes ?? []).map((w) => (
                  <button key={w} type="button" onClick={() => setWrapping({ ...wrapping, code: w })}
                    className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${wrapping.code === w ? "border-emerald-500 bg-emerald-500/15 text-emerald-100" : "border-slate-700 text-slate-400 hover:border-slate-500"}`}>
                    {nice(w)}{w === suggestOutcome(live) && <span className="ml-1 text-[10px] font-normal text-slate-500">suggested</span>}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <Label>Summary for the customer's history</Label>
              <textarea value={wrapping.summary} onChange={(e) => setWrapping({ ...wrapping, summary: e.target.value })} rows={4}
                className="mt-1.5 w-full resize-y rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-sky-500" />
              <p className="mt-1 text-[11px] text-slate-500">Written from what happened on the call - edit if needed.{note.trim() && " Your unsaved note is added too."}</p>
            </div>
          </div>
        </Modal>
      )}

      <Drawer open={ticket !== null} onClose={() => setTicket(null)} title={ticket ? `Ticket #${ticket}` : ""} wide>
        {ticket !== null && <RequestDetail id={ticket} onChanged={() => void load(c.id)} onRequestIntent={ws.requestIntent} />}
      </Drawer>
    </div>
  );
}
