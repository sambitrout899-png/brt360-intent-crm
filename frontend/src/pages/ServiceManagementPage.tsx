import { useCallback, useEffect, useState } from "react";
import { commsApi, listPositions, request } from "../api/client";
import type { Position } from "../api/types";
import { Drawer, Modal } from "../components/ui/Overlay";
import { useIntentRefresh, useWorkspace } from "../workspace";
import type { CommsOverview } from "./comms/types";
import TicketsPage from "./TicketsPage";

/** Service Management - one module for customer tickets and network outages: alarms -> outages and planned maintenance
 * (backend crm_core/svcops_service.py) -> who is affected -> a network ticket and a CSR ticket per customer -> every
 * affected customer told on the channel that suits them (svcops_notify.py). The Tickets tab is the trouble ticket list. */

type Outage = {
  id: number; number: string; kind: "planned" | "unplanned"; title: string; status: string; severity: string; region: string; root: string | null;
  service_types: string; cause: string; cause_code: string; customer_summary: string; eta_local: string; eta_source: string; starts_local: string;
  ends_local: string; customers: number; services: number; tickets: number; notified: number; alarms: number; open: boolean; source: string;
  parent_ticket_id: number | null; created_at: string;
};
type Impacted = { id: number; party_id: number; name: string; segment: string; services: { label: string }[]; how: string; priority: number; why: string;
  ticket_id: number | null; stages: string[]; messages: number; credit_due: boolean; active: boolean };
type Note = { id: number; at: string; kind: string; status: string; text: string; public: boolean; by: string };
type Message = { id: number; recipient: string; channel: string; address: string; stage: string; subject: string; body: string; why: string; status: string;
  scheduled_for: string; sent_at: string | null; detail: string; provider: string };
type Alarm = { id: number; source: string; node: string; region: string; event_type: string; severity: string; message: string; status: string;
  outage_id: number | null; correlation: string; count: number; raised_at: string; cleared_at: string | null };
type Detail = Outage & {
  description: string; ai_notes: string; items: string[]; impact: Record<string, unknown>; customers_list: Impacted[]; timeline: Note[]; events: Alarm[];
  notifications: { by_stage: Record<string, Record<string, number>>; by_channel: Record<string, number>; recent: Message[]; stages_sent: string[] };
  problem: Problem | null; next: string[];
};
type Problem = { id: number; number: string; title: string; status: string; item: string; root_cause: string; workaround: string; fix: string; source: string;
  occurrences: number; minutes_down: number; outages: string[] };
type ChannelStatus = Record<string, { provider: string; live: boolean; ready: boolean; note: string }>;
type Overview = {
  open_incidents: number; planned_open: number; customers_affected_now: number; sev1_open: number; mttr_minutes: number | null; mtta_minutes: number | null;
  resolved_30d: number; events_24h: number; noise_reduction_pct: number | null; notifications_7d: Record<string, number>; notifications_pending: number;
  notifications_failed_7d: number; problems_open: number; active: Outage[]; csr_team: { name: string }; channels: ChannelStatus;
};
type Preview = { stage: string; customers: number; messages: number; by_channel: Record<string, number>; opted_out: number; unreachable: number;
  throttled: number; samples: { customer: string; to: string; channel: string; address: string; subject: string; body: string; why: string; at: string }[]; composed_by: string };
type Settings = Record<string, unknown> & { csr_team: { name: string }; channels_status: ChannelStatus };

const api = <T,>(path: string, body?: unknown, method = "POST") =>
  request<T>(`/api/service-ops${path}`, body === undefined ? undefined : { method, body: JSON.stringify(body) });
const clean = (e: unknown) => String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1");
const nice = (s: string) => (s || "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const when = (s: string | null) => (s ? new Date(s.endsWith("Z") ? s : `${s}Z`).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");
const INPUT = "w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 outline-none focus:border-sky-500";
const BTN = "rounded-md border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-sky-500 disabled:opacity-40";
const PRIMARY = "rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40";
const HOW_FOUND: Record<string, string> = {
  network: "BRT 360 Inventory", external: "external inventory", "service record": "their service record", area: "address in the area",
};
const SEV_LABEL: Record<string, string> = { sev1: "Critical", sev2: "High", sev3: "Medium", sev4: "Low" };
const SEV: Record<string, string> = { sev1: "bg-red-500/20 text-red-300", sev2: "bg-orange-500/20 text-orange-300", sev3: "bg-amber-500/20 text-amber-200", sev4: "bg-slate-700 text-slate-300" };
const STATUS_TONE: Record<string, string> = {
  detected: "text-red-300", investigating: "text-orange-300", identified: "text-amber-300", monitoring: "text-sky-300", resolved: "text-emerald-300",
  scheduled: "text-sky-300", in_progress: "text-amber-300", completed: "text-emerald-300", cancelled: "text-slate-400",
};
const MSG_TONE: Record<string, string> = { sent: "text-emerald-300", simulated: "text-emerald-300/70", queued: "text-sky-300", scheduled: "text-sky-300", failed: "text-red-300", skipped: "text-slate-500" };
const CHANNEL_ICON: Record<string, string> = { email: "✉️", sms: "💬", whatsapp: "🟢" };
const TABS = [["overview", "Overview"], ["tickets", "Tickets"], ["outages", "Outages & maintenance"], ["alarms", "Network alarms"], ["problems", "Recurring problems"],
  ["messages", "Customer messages"], ["settings", "Settings"]] as const;
type TabKey = (typeof TABS)[number][0];
const TAB_KEY = "brt360.service.tab";

export default function ServiceManagementPage({ onRequestIntent, onOpenFieldService }: { onRequestIntent: (text: string) => void; onOpenFieldService?: () => void }) {
  const [tab, setTabState] = useState<TabKey>(() => {
    try {
      const saved = localStorage.getItem(TAB_KEY);
      return (TABS.some(([k]) => k === saved) ? saved : "overview") as TabKey;
    } catch {
      return "overview";
    }
  });
  const setTab = (k: TabKey) => {
    setTabState(k);
    try { localStorage.setItem(TAB_KEY, k); } catch { /* remembered per browser when it can be */ }
  };
  const [open, setOpen] = useState<string | null>(null);
  const [create, setCreate] = useState<"unplanned" | "planned" | null>(null);
  const [nonce, setNonce] = useState(0);
  const reload = useCallback(() => setNonce((n) => n + 1), []);
  useIntentRefresh(reload);

  return (
    <div className="page space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Service Management</h1>
          <p className="mt-1 text-sm text-slate-400">Customer tickets and network outages in one place. A network alarm becomes an outage by itself - who is affected is found, tickets are raised for the CSR team, and every affected customer is told.</p>
        </div>
        <div className="ml-auto flex gap-2">
          <button type="button" className={BTN} onClick={() => setCreate("planned")}>🛠️ Schedule maintenance</button>
          <button type="button" className={PRIMARY} onClick={() => setCreate("unplanned")}>🚨 Report an outage</button>
        </div>
      </div>
      <nav className="flex flex-wrap gap-1 border-b border-slate-800">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" onClick={() => setTab(k)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === k ? "border-sky-500 text-sky-300" : "border-transparent text-slate-400 hover:text-slate-200"}`}>{label}</button>
        ))}
      </nav>
      {tab === "overview" && <OverviewTab key={nonce} onOpen={setOpen} onTickets={() => setTab("tickets")} />}
      {tab === "tickets" && <TicketsPage embedded onRequestIntent={onRequestIntent} onOpenFieldService={onOpenFieldService} />}
      {tab === "outages" && <OutagesTab key={nonce} onOpen={setOpen} />}
      {tab === "alarms" && <AlarmsTab key={nonce} onOpen={setOpen} onChanged={reload} />}
      {tab === "problems" && <ProblemsTab key={nonce} />}
      {tab === "messages" && <MessagesTab key={nonce} />}
      {tab === "settings" && <SettingsTab key={nonce} />}
      {open && <OutageDrawer number={open} onClose={() => setOpen(null)} onChanged={reload} />}
      {create && <CreateModal kind={create} onClose={() => setCreate(null)} onDone={(n) => { setCreate(null); reload(); if (n) setOpen(n); }} />}
    </div>
  );
}

function useLoad<T>(path: string): { data: T | null; error: string; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    request<T>(`/api/service-ops${path}`).then((d) => { setData(d); setError(""); }).catch((e) => setError(clean(e)));
  }, [path]);
  useEffect(load, [load]);
  return { data, error, reload: load };
}

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-800 px-3 py-2" title={hint}>
      <p className="text-[10px] uppercase tracking-wide text-slate-500">{label}</p>
      <p className="text-lg font-semibold text-slate-100">{value}</p>
    </div>
  );
}

function OutageRow({ o, onOpen }: { o: Outage; onOpen: (n: string) => void }) {
  return (
    <button type="button" onClick={() => onOpen(o.number)} className="flex w-full flex-wrap items-center gap-2 rounded-lg border border-slate-800 px-3 py-2 text-left hover:border-sky-500/60">
      <span className="text-lg">{o.kind === "planned" ? "🛠️" : "🚨"}</span>
      <span className="font-mono text-xs text-slate-400">{o.number}</span>
      <span className={`rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${SEV[o.severity] ?? SEV.sev4}`}>{SEV_LABEL[o.severity] ?? o.severity}</span>
      <span className="min-w-0 flex-1 truncate text-sm font-medium text-slate-100">{o.title || o.root || o.region}</span>
      <span className={`text-xs font-semibold ${STATUS_TONE[o.status] ?? "text-slate-300"}`}>{nice(o.status)}</span>
      <span className="text-xs text-slate-400">{o.customers} customers · {o.tickets} tickets · {o.notified} told</span>
      <span className="text-xs text-slate-500">{o.kind === "planned" ? `${o.starts_local} – ${o.ends_local}` : o.open && o.eta_local ? `ETA ${o.eta_local}` : ""}</span>
    </button>
  );
}

function OverviewTab({ onOpen, onTickets }: { onOpen: (n: string) => void; onTickets: () => void }) {
  const { data, error } = useLoad<Overview>("/overview");
  const [tickets, setTickets] = useState<CommsOverview["tickets"] | null>(null);
  useEffect(() => { commsApi<CommsOverview["tickets"]>("/tickets/analysis").then(setTickets).catch(() => setTickets(null)); }, []);
  if (error) return <p className="text-sm text-red-400">{error}</p>;
  if (!data) return <p className="text-sm text-slate-500">Loading…</p>;
  const sent = Object.entries(data.notifications_7d);
  return (
    <div className="space-y-4">
      {tickets && (
        <div>
          <div className="mb-1 flex items-center"><h3 className="text-sm font-semibold text-slate-200">Tickets</h3>
            <button type="button" className="ml-auto text-xs text-sky-300 hover:underline" onClick={onTickets}>All tickets →</button></div>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
            <Stat label="Open tickets" value={tickets.open} />
            <Stat label="Raised (30 days)" value={tickets.total} hint={`${tickets.today} today`} />
            <Stat label="Time to resolve a ticket" value={tickets.mean_hours_to_resolve != null ? `${tickets.mean_hours_to_resolve} h` : "-"} hint="Average, last 30 days" />
            <Stat label="Satisfaction" value={tickets.satisfaction != null ? `${tickets.satisfaction}/100` : "-"} hint={`${tickets.fallout_open} order fallout open`} />
          </div>
        </div>
      )}
      <h3 className="text-sm font-semibold text-slate-200">Network</h3>
      <div className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-8">
        <Stat label="Open outages" value={data.open_incidents} />
        <Stat label="Critical open" value={data.sev1_open} />
        <Stat label="Customers affected" value={data.customers_affected_now} />
        <Stat label="Maintenance planned" value={data.planned_open} />
        <Stat label="Time to respond" value={data.mtta_minutes == null ? "-" : `${data.mtta_minutes} min`} hint="Typical time from an outage starting to someone working on it, last 30 days" />
        <Stat label="Time to restore" value={data.mttr_minutes == null ? "-" : `${data.mttr_minutes} min`} hint="Typical time from an outage starting to service back, last 30 days" />
        <Stat label="Alarms (24 h)" value={data.events_24h} />
        <Stat label="Alarms handled automatically" value={data.noise_reduction_pct == null ? "-" : `${data.noise_reduction_pct}%`} hint="Alarms that needed no new outage: repeats, ones that joined an outage, ones during maintenance" />
      </div>
      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <section className="space-y-2">
          <h3 className="text-sm font-semibold text-slate-200">Now</h3>
          {data.active.length === 0 && <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-3 text-sm text-emerald-200">✓ No open outages or maintenance.</p>}
          {data.active.map((o) => <OutageRow key={o.id} o={o} onOpen={onOpen} />)}
        </section>
        <aside className="space-y-3">
          <div className="rounded-lg border border-slate-800 p-3 text-xs text-slate-300">
            <p className="mb-1 font-semibold text-slate-200">CSR team</p>
            {data.csr_team.name ? <p>Customer tickets go to <b>{data.csr_team.name}</b>.</p>
              : <p className="text-amber-300">No CSR position found - pick one in Settings, or name a position “CSR …” / “Customer care …”.</p>}
          </div>
          <div className="rounded-lg border border-slate-800 p-3 text-xs text-slate-300">
            <p className="mb-1 font-semibold text-slate-200">Customer messages (7 days)</p>
            <p>{sent.length ? sent.map(([c, n]) => `${CHANNEL_ICON[c] ?? ""} ${n} ${c}`).join(" · ") : "None yet"}</p>
            <p className="mt-1 text-slate-400">{data.notifications_pending} waiting · {data.notifications_failed_7d} failed</p>
          </div>
          <div className="rounded-lg border border-slate-800 p-3 text-xs text-slate-300">
            <p className="mb-1 font-semibold text-slate-200">Channels</p>
            {Object.entries(data.channels).map(([c, s]) => (
              <p key={c}>{CHANNEL_ICON[c]} {c}: <span className={s.live && s.ready ? "text-emerald-300" : "text-amber-300"}>{s.provider}</span> <span className="text-slate-500">- {s.note}</span></p>
            ))}
          </div>
          <p className="text-xs text-slate-500">{data.problems_open} recurring problem(s) open · {data.resolved_30d} outage(s) fixed in 30 days</p>
        </aside>
      </div>
    </div>
  );
}

function OutagesTab({ onOpen }: { onOpen: (n: string) => void }) {
  const [status, setStatus] = useState("open");
  const [kind, setKind] = useState("");
  const { data, error } = useLoad<Outage[]>(`/outages?status=${status}&kind=${kind}`);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <select className={`${INPUT} w-auto`} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="open">Open</option><option value="closed">Closed</option><option value="">All</option>
        </select>
        <select className={`${INPUT} w-auto`} value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">Outages and maintenance</option><option value="unplanned">Outages</option><option value="planned">Planned maintenance</option>
        </select>
      </div>
      {error && <p className="text-sm text-red-400">{error}</p>}
      {data?.length === 0 && <p className="text-sm text-slate-500">Nothing here.</p>}
      <div className="space-y-2">{data?.map((o) => <OutageRow key={o.id} o={o} onOpen={onOpen} />)}</div>
    </div>
  );
}

function AlarmsTab({ onOpen, onChanged }: { onOpen: (n: string) => void; onChanged: () => void }) {
  const [status, setStatus] = useState("");
  const { data, error, reload } = useLoad<Alarm[]>(`/events?status=${status}`);
  const [form, setForm] = useState({ node: "", severity: "major", event_type: "node_down", message: "" });
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const send = async () => {
    setBusy(true);
    setMsg("");
    try {
      const out = await api<{ action: string; outage_number?: string }>("/events", { ...form, source: "manual" });
      setMsg(`${nice(out.action)}${out.outage_number ? ` - ${out.outage_number}` : ""}`);
      reload();
      onChanged();
    } catch (e) { setMsg(clean(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-3">
      <div className="rounded-lg border border-slate-800 p-3">
        <p className="mb-2 text-xs text-slate-400">Alarms come by themselves when equipment goes down in BRT 360 Inventory (by hand or in an NMS discovery scan), and from an outside NMS through the Integration Hub or POST /api/service-ops/events/batch. Raise one by hand here:</p>
        <div className="grid gap-2 sm:grid-cols-[1fr_8rem_9rem_2fr_auto]">
          <input className={INPUT} placeholder="Equipment, e.g. BLR-EX-01" value={form.node} onChange={(e) => setForm({ ...form, node: e.target.value })} />
          <select className={INPUT} value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}>
            {["critical", "major", "minor", "warning", "clear"].map((s) => <option key={s}>{s}</option>)}
          </select>
          <select className={INPUT} value={form.event_type} onChange={(e) => setForm({ ...form, event_type: e.target.value })}>
            {["node_down", "link_down", "fibre_cut", "power", "high_latency", "packet_loss", "degraded"].map((s) => <option key={s} value={s}>{nice(s)}</option>)}
          </select>
          <input className={INPUT} placeholder="Message" value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })} />
          <button type="button" className={PRIMARY} disabled={busy || !form.node} onClick={send}>Send alarm</button>
        </div>
        {msg && <p className="mt-2 text-xs text-sky-300">{msg}</p>}
      </div>
      <select className={`${INPUT} w-auto`} value={status} onChange={(e) => setStatus(e.target.value)}>
        <option value="">All alarms</option><option value="open">Open</option><option value="cleared">Cleared</option><option value="suppressed">Suppressed</option>
      </select>
      {error && <p className="text-sm text-red-400">{error}</p>}
      <div className="overflow-x-auto rounded-lg border border-slate-800">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-900 text-slate-400"><tr>{["Raised", "Equipment", "Alarm", "Severity", "Count", "Status", "Why"].map((h) => <th key={h} className="px-3 py-2">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-slate-800">
            {data?.map((a) => (
              <tr key={a.id} className="text-slate-300">
                <td className="px-3 py-2 whitespace-nowrap">{when(a.raised_at)}</td>
                <td className="px-3 py-2">{a.node || a.region}</td>
                <td className="px-3 py-2">{nice(a.event_type)} <span className="text-slate-500">{a.message.slice(0, 60)}</span></td>
                <td className="px-3 py-2">{a.severity}</td>
                <td className="px-3 py-2">{a.count}</td>
                <td className="px-3 py-2">{nice(a.status)}</td>
                <td className="px-3 py-2 text-slate-400">{a.correlation}{a.outage_id && <button type="button" className="ml-1 text-sky-300 underline" onClick={() => onOpen(String(a.outage_id))}>open</button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ProblemsTab() {
  const { data, error, reload } = useLoad<Problem[]>("/problems");
  const [edit, setEdit] = useState<Partial<Problem> | null>(null);
  const [err, setErr] = useState("");
  const save = async () => {
    if (!edit) return;
    try {
      await api(edit.id ? `/problems/${edit.id}` : "/problems", edit, edit.id ? "PUT" : "POST");
      setEdit(null);
      reload();
    } catch (e) { setErr(clean(e)); }
  };
  return (
    <div className="space-y-3">
      <div className="flex"><p className="text-xs text-slate-400">Repeated outages on the same equipment open a recurring problem by themselves - its cause, workaround and fix are kept here.</p>
        <button type="button" className={`${BTN} ml-auto`} onClick={() => setEdit({ title: "", status: "new" })}>New problem</button></div>
      {error && <p className="text-sm text-red-400">{error}</p>}
      {data?.length === 0 && <p className="text-sm text-slate-500">No recurring problems.</p>}
      {data?.map((p) => (
        <button key={p.id} type="button" onClick={() => setEdit(p)} className="block w-full rounded-lg border border-slate-800 px-3 py-2 text-left hover:border-sky-500/60">
          <p className="text-sm text-slate-100"><span className="font-mono text-xs text-slate-400">{p.number}</span> {p.title} <span className="text-xs text-amber-300">{nice(p.status)}</span></p>
          <p className="text-xs text-slate-400">{p.occurrences} outage(s) ·{Math.round(p.minutes_down)} min down · {p.outages.join(", ")}{p.workaround && ` · workaround: ${p.workaround.slice(0, 80)}`}</p>
        </button>
      ))}
      {edit && (
        <Modal onClose={() => setEdit(null)} title={edit.number ?? "New problem"} size="md"
          footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={() => setEdit(null)}>Cancel</button><button type="button" className={PRIMARY} onClick={save}>Save</button></div>}>
          <div className="space-y-2 text-xs text-slate-400">
            <label className="block">Title<input className={INPUT} value={edit.title ?? ""} onChange={(e) => setEdit({ ...edit, title: e.target.value })} /></label>
            <label className="block">Status<select className={INPUT} value={edit.status ?? "new"} onChange={(e) => setEdit({ ...edit, status: e.target.value })}>
              {["new", "investigating", "known_error", "resolved", "closed"].map((s) => <option key={s} value={s}>{nice(s)}</option>)}</select></label>
            {(["root_cause", "workaround", "fix"] as const).map((k) => (
              <label key={k} className="block">{nice(k)}<textarea className={INPUT} rows={3} value={(edit[k] as string) ?? ""} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })} /></label>
            ))}
            {err && <p className="text-red-400">{err}</p>}
          </div>
        </Modal>
      )}
    </div>
  );
}

function MessagesTab() {
  const [status, setStatus] = useState("");
  const { data, error, reload } = useLoad<Message[]>(`/notifications?status=${status}`);
  const [msg, setMsg] = useState("");
  const sendNow = async () => {
    try {
      const out = await api<Record<string, number>>("/notifications/dispatch", {});
      setMsg(Object.entries(out).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(", ") || "Nothing was due");
      reload();
    } catch (e) { setMsg(clean(e)); }
  };
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <select className={`${INPUT} w-auto`} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">All messages</option>{["queued", "scheduled", "sent", "simulated", "failed", "skipped"].map((s) => <option key={s} value={s}>{nice(s)}</option>)}
        </select>
        <button type="button" className={BTN} onClick={sendNow}>Send what is due now</button>
        {msg && <span className="text-xs text-sky-300">{msg}</span>}
      </div>
      {error && <p className="text-sm text-red-400">{error}</p>}
      <MessageList rows={data ?? []} />
    </div>
  );
}

function MessageList({ rows }: { rows: Message[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!rows.length) return <p className="text-sm text-slate-500">No messages.</p>;
  return (
    <ul className="divide-y divide-slate-800 rounded-lg border border-slate-800">
      {rows.map((m) => (
        <li key={m.id} className="px-3 py-2 text-xs">
          <button type="button" className="flex w-full flex-wrap items-center gap-2 text-left" onClick={() => setOpen(open === m.id ? null : m.id)}>
            <span>{CHANNEL_ICON[m.channel] ?? "•"}</span>
            <span className="font-semibold text-slate-200">{m.recipient}</span>
            <span className="text-slate-500">{m.address}</span>
            <span className="rounded bg-slate-800 px-1.5 text-slate-300">{m.stage}</span>
            <span className={`ml-auto font-semibold ${MSG_TONE[m.status] ?? "text-slate-300"}`}>{nice(m.status)}</span>
            <span className="text-slate-500">{when(m.sent_at ?? m.scheduled_for)}</span>
          </button>
          {open === m.id && (
            <div className="mt-2 space-y-1 rounded-md bg-slate-900 p-2 text-slate-300">
              {m.subject && m.channel === "email" && <p className="font-semibold">{m.subject}</p>}
              <p className="whitespace-pre-wrap">{m.body}</p>
              <p className="text-slate-500">Why: {m.why}{m.detail && ` · ${m.detail}`}</p>
            </div>
          )}
        </li>
      ))}
    </ul>
  );
}

function OutageDrawer({ number, onClose, onChanged }: { number: string; onClose: () => void; onChanged: () => void }) {
  const ws = useWorkspace();
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [view, setView] = useState<"timeline" | "customers" | "messages" | "alarms">("timeline");
  const [form, setForm] = useState({ status: "", eta: "", cause: "", note: "", public: false });
  const [preview, setPreview] = useState<Preview | null>(null);
  const load = useCallback(() => {
    request<Detail>(`/api/service-ops/outages/${encodeURIComponent(number)}`).then(setD).catch((e) => setError(clean(e)));
  }, [number]);
  useEffect(load, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      load();
      onChanged();
    } catch (e) { setError(clean(e)); } finally { setBusy(false); }
  };
  const update = () => act(async () => {
    await api(`/outages/${d!.number}/update`, form);
    setForm({ status: "", eta: "", cause: "", note: "", public: false });
  });
  const showPreview = (stage = "") => act(async () => setPreview(await request<Preview>(`/api/service-ops/outages/${d!.number}/preview?stage=${stage}`)));
  const notify = (stage = "") => act(async () => { await api(`/outages/${d!.number}/notify`, { stage }); setPreview(null); });

  return (
    <Drawer onClose={onClose} busy={busy} width="max-w-4xl" icon={d?.kind === "planned" ? "🛠️" : "🚨"}
      title={d ? `${d.number} · ${d.title}` : number}
      subtitle={d && <span><span className={`font-semibold ${STATUS_TONE[d.status] ?? ""}`}>{nice(d.status)}</span> · {SEV_LABEL[d.severity] ?? d.severity} ·{d.customers} customers · {d.services} services · {d.tickets} tickets{d.kind === "planned" ? ` · ${d.starts_local} – ${d.ends_local}` : d.eta_local ? ` · ETA ${d.eta_local} (${d.eta_source})` : ""}</span>}>
      {!d ? <p className="text-sm text-slate-500">{error || "Loading…"}</p> : (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-lg border border-slate-800 p-3 text-xs text-slate-300">
              <p className="mb-1 font-semibold text-slate-200">What customers are told</p>
              <p>{d.customer_summary}</p>
              <p className="mt-2 text-slate-400">Cause: {d.cause || "-"} · Root: {d.root || d.region || "-"}</p>
              {d.items.length > 1 && <p className="text-slate-400">Equipment: {d.items.join(", ")}</p>}
              <p className="mt-1 text-slate-500">{d.ai_notes}</p>
              {d.parent_ticket_id && <p className="mt-1 text-slate-300">Network ticket #{d.parent_ticket_id} (Tickets page)</p>}
              {d.problem && <p className="mt-1 text-amber-300">Problem {d.problem.number}: {d.problem.title}</p>}
            </div>
            <div className="rounded-lg border border-slate-800 p-3 text-xs text-slate-400">
              <p className="mb-2 font-semibold text-slate-200">Update</p>
              <div className="grid grid-cols-2 gap-2">
                <select className={INPUT} value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })} disabled={!d.next.length}>
                  <option value="">Status: {nice(d.status)}</option>{d.next.map((s) => <option key={s} value={s}>→ {nice(s)}</option>)}
                </select>
                <input className={INPUT} placeholder="ETA, e.g. 17:30" value={form.eta} onChange={(e) => setForm({ ...form, eta: e.target.value })} />
                <input className={`${INPUT} col-span-2`} placeholder="Cause" value={form.cause} onChange={(e) => setForm({ ...form, cause: e.target.value })} />
                <textarea className={`${INPUT} col-span-2`} rows={2} placeholder="Note" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
              </div>
              <div className="mt-2 flex items-center gap-2">
                <label className="flex items-center gap-1"><input type="checkbox" checked={form.public} onChange={(e) => setForm({ ...form, public: e.target.checked })} /> customers hear the note</label>
                <button type="button" className={`${PRIMARY} ml-auto`} disabled={busy || !(form.status || form.eta || form.cause || form.note)} onClick={update}>Save</button>
              </div>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={BTN} disabled={busy} onClick={() => showPreview()}>Preview customer message</button>
            <button type="button" className={BTN} disabled={busy} onClick={() => act(() => api(`/outages/${d.number}/reanalyse`, {}))}>Find the impact again</button>
            {error && <span className="text-xs text-red-400">{error}</span>}
          </div>
          {preview && (
            <div className="space-y-2 rounded-lg border border-sky-500/30 bg-sky-500/5 p-3 text-xs text-slate-300">
              <p className="font-semibold text-slate-100">“{nice(preview.stage)}” would go to {preview.customers} customer(s): {preview.messages} message(s) ·{" "}
                {Object.entries(preview.by_channel).map(([c, n]) => `${n} ${c}`).join(", ")}
                {preview.opted_out ? ` · ${preview.opted_out} opted out` : ""}{preview.unreachable ? ` · ${preview.unreachable} unreachable` : ""} · words by {preview.composed_by}</p>
              {preview.samples.map((s, i) => (
                <div key={i} className="rounded-md bg-slate-900 p-2">
                  <p className="text-slate-400">{CHANNEL_ICON[s.channel]} {s.customer} · {s.to} · {s.address} · {s.at} - <i>{s.why}</i></p>
                  {s.channel === "email" && <p className="font-semibold">{s.subject}</p>}
                  <p className="whitespace-pre-wrap">{s.body}</p>
                </div>
              ))}
              <div className="flex gap-2">
                <button type="button" className={PRIMARY} disabled={busy} onClick={() => notify(preview.stage)}>Send it now</button>
                <button type="button" className={BTN} onClick={() => setPreview(null)}>Close</button>
              </div>
            </div>
          )}
          <nav className="flex gap-1 border-b border-slate-800 text-sm">
            {([["timeline", "Timeline"], ["customers", `Customers (${d.customers_list.filter((c) => c.active).length})`],
              ["messages", `Messages (${d.notified})`], ["alarms", `Alarms (${d.events.length})`]] as const).map(([k, label]) => (
              <button key={k} type="button" onClick={() => setView(k)} className={`-mb-px border-b-2 px-3 py-1.5 ${view === k ? "border-sky-500 text-sky-300" : "border-transparent text-slate-400"}`}>{label}</button>
            ))}
          </nav>
          {view === "timeline" && (
            <ul className="space-y-2 text-xs">
              {d.timeline.map((t) => (
                <li key={t.id} className="flex gap-2">
                  <span className="w-36 shrink-0 text-slate-500">{when(t.at)}</span>
                  <span className="text-slate-300">{t.public && <span className="mr-1 rounded bg-sky-500/20 px-1 text-sky-300">customers</span>}{t.text} <span className="text-slate-500">- {t.by}</span></span>
                </li>
              ))}
            </ul>
          )}
          {view === "customers" && (
            <div className="overflow-x-auto rounded-lg border border-slate-800">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-900 text-slate-400"><tr>{["Customer", "Services", "Found by", "Priority", "Ticket", "Told"].map((h) => <th key={h} className="px-3 py-2">{h}</th>)}</tr></thead>
                <tbody className="divide-y divide-slate-800">
                  {d.customers_list.map((c) => (
                    <tr key={c.id} className={c.active ? "text-slate-300" : "text-slate-600 line-through"}>
                      <td className="px-3 py-2"><button type="button" className="text-sky-300 hover:underline" onClick={() => ws.openCustomer360 ? ws.openCustomer360(c.party_id) : ws.openRecord("party", c.party_id)}>{c.name}</button> <span className="text-slate-500">{c.segment}</span>{c.credit_due && <span className="ml-1 text-amber-300">credit due</span>}</td>
                      <td className="px-3 py-2">{c.services.map((s) => s.label).join(", ") || "-"}</td>
                      <td className="px-3 py-2">{HOW_FOUND[c.how] ?? c.how}</td>
                      <td className="px-3 py-2" title={c.why}>{c.priority}</td>
                      <td className="px-3 py-2">{c.ticket_id ? `#${c.ticket_id}` : "-"}</td>
                      <td className="px-3 py-2">{c.stages.join(", ") || "-"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {view === "messages" && <MessageList rows={d.notifications.recent} />}
          {view === "alarms" && (
            <ul className="divide-y divide-slate-800 rounded-lg border border-slate-800 text-xs">
              {d.events.map((e) => (
                <li key={e.id} className="px-3 py-2 text-slate-300">{when(e.raised_at)} · <b>{e.severity}</b> {nice(e.event_type)} on {e.node || e.region} ×{e.count} · {nice(e.status)} <span className="text-slate-500">- {e.correlation}</span></li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Drawer>
  );
}

function CreateModal({ kind, onClose, onDone }: { kind: "unplanned" | "planned"; onClose: () => void; onDone: (number?: string) => void }) {
  const [f, setF] = useState({ node: "", region: "", severity: "critical", event_type: "outage", service_type: "", starts_at: "", ends_at: "", title: "", description: "", notify: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async () => {
    setBusy(true);
    setError("");
    try {
      const out = await api<{ outage_number?: string }>("/outages", { kind, ...f, message: f.description });
      onDone(out.outage_number);
    } catch (e) { setError(clean(e)); } finally { setBusy(false); }
  };
  const planned = kind === "planned";
  return (
    <Modal onClose={onClose} busy={busy} size="md" icon={planned ? "🛠️" : "🚨"} title={planned ? "Schedule planned maintenance" : "Report an outage"}
      subtitle={planned ? "Affected customers are found and told ahead, reminded, and told when it starts and ends." : "Its cause and urgency are worked out, affected customers found, tickets raised for the CSR team and customers told."}
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button>
        <button type="button" className={PRIMARY} disabled={busy || !(f.node || f.region) || (planned && !(f.starts_at && f.ends_at))} onClick={submit}>{busy ? "Working…" : planned ? "Schedule" : "Report outage"}</button></div>}>
      <div className="space-y-2 text-xs text-slate-400">
        <label className="block">Equipment (inventory items, comma-separated)<input className={INPUT} placeholder="e.g. BLR-EX-01" value={f.node} onChange={(e) => setF({ ...f, node: e.target.value })} /></label>
        <label className="block">…or area<input className={INPUT} placeholder="e.g. Koramangala, 560034" value={f.region} onChange={(e) => setF({ ...f, region: e.target.value })} /></label>
        <label className="block">Service affected<select className={INPUT} value={f.service_type} onChange={(e) => setF({ ...f, service_type: e.target.value })}>
          <option value="">Work it out</option>{["broadband", "mobile", "voice", "tv"].map((s) => <option key={s}>{s}</option>)}</select></label>
        {planned ? (
          <div className="grid grid-cols-2 gap-2">
            <label className="block">Starts (local)<input type="datetime-local" className={INPUT} value={f.starts_at} onChange={(e) => setF({ ...f, starts_at: e.target.value })} /></label>
            <label className="block">Ends (local)<input type="datetime-local" className={INPUT} value={f.ends_at} onChange={(e) => setF({ ...f, ends_at: e.target.value })} /></label>
            <label className="col-span-2 block">Title (blank = written for you)<input className={INPUT} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></label>
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-2">
            <label className="block">Severity<select className={INPUT} value={f.severity} onChange={(e) => setF({ ...f, severity: e.target.value })}>{["critical", "major", "minor"].map((s) => <option key={s}>{s}</option>)}</select></label>
            <label className="block">What happened<select className={INPUT} value={f.event_type} onChange={(e) => setF({ ...f, event_type: e.target.value })}>
              {["outage", "node_down", "fibre_cut", "power", "link_down", "degraded"].map((s) => <option key={s} value={s}>{nice(s)}</option>)}</select></label>
          </div>
        )}
        <label className="block">Details<textarea className={INPUT} rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} /></label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={f.notify} onChange={(e) => setF({ ...f, notify: e.target.checked })} disabled={!planned} /> Tell the affected customers{!planned && " (by the Settings policy)"}</label>
        {error && <p className="text-red-400">{error}</p>}
      </div>
    </Modal>
  );
}

/** Where the network comes from: BRT 360 Inventory (watched for equipment going down) and / or an external inventory
 * asked which customers' services run on its equipment. */
function NetworkSection({ s, ext, set, setExt }: { s: Settings; ext: Record<string, string>; set: (k: string, v: unknown) => void; setExt: (k: string, v: string) => void }) {
  const [node, setNode] = useState("");
  const [found, setFound] = useState<{ found_in: string; customers: string[]; services: number; note?: string; source: string } | null>(null);
  const [err, setErr] = useState("");
  const [source, setSource] = useState<{ source: string; brt_inventory_in_use: boolean } | null>(null);
  useEffect(() => { request<{ source: string; brt_inventory_in_use: boolean }>("/api/service-ops/network/source").then(setSource).catch(() => setSource(null)); }, []);
  const test = async () => {
    setErr("");
    try { setFound(await api("/network/test-lookup", { node })); } catch (e) { setErr(clean(e)); }
  };
  const text = (k: string, label: string, hint?: string) => (
    <label className="block" title={hint}>{label}<input className={INPUT} value={ext[k] ?? ""} onChange={(e) => setExt(k, e.target.value)} /></label>
  );
  return (
    <section className="space-y-2 rounded-lg border border-slate-800 p-3 lg:col-span-3">
      <h3 className="text-sm font-semibold text-slate-200">Network</h3>
      <p>Now using: <b className="text-slate-200">{source ? { brt: "BRT 360 Inventory", external: "the external inventory", none: "customers' service records and addresses" }[source.source] ?? source.source : "…"}</b>
        {source && !source.brt_inventory_in_use && " - BRT 360 Inventory holds no equipment"}</p>
      <div className="grid gap-3 md:grid-cols-3">
        <div className="space-y-2">
          <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(s.watch_inventory)} onChange={(e) => set("watch_inventory", e.target.checked)} />
            Equipment going down in BRT 360 Inventory raises the alarm (and back up clears it)</label>
          <label className="block">Who says what an outage takes down
            <select className={INPUT} value={String(s.inventory_source ?? "auto")} onChange={(e) => set("inventory_source", e.target.value)}>
              <option value="auto">Automatic - BRT 360 Inventory for the equipment it holds, else the external inventory</option>
              <option value="brt">BRT 360 Inventory only</option>
              <option value="external">The external inventory</option>
              <option value="none">Neither - customers' service records and addresses</option>
            </select></label>
        </div>
        <div className="space-y-2">
          <label className="block">External inventory is reached
            <select className={INPUT} value={ext.mode ?? "simulated"} onChange={(e) => setExt("mode", e.target.value)}>
              <option value="simulated">Simulated OSS (logged in the Integration Hub) - to try it out</option>
              <option value="hub">Through an Integration Hub operation - the real system</option>
            </select></label>
          {ext.mode === "hub" && text("operation", "Integration Hub operation", "Called with {nodes: [...]}; answers the services on them")}
          {ext.mode === "hub" && <div className="grid grid-cols-2 gap-2">
            {text("items_path", "List of services at")}{text("service_id_path", "Service id at")}
            {text("service_name_path", "Service name at")}{text("customer_path", "Customer at", "Matched to a BRT ID, party id, email, phone or name")}
          </div>}
        </div>
        <div className="space-y-2">
          <label className="block">Test: which customers would an outage on this equipment hit?
            <div className="flex gap-2"><input className={INPUT} placeholder="e.g. BLR-EX-01 or an external node id" value={node} onChange={(e) => setNode(e.target.value)} />
              <button type="button" className={BTN} disabled={!node.trim()} onClick={test}>Test</button></div></label>
          {found && <p className="text-slate-300">Found in <b>{found.found_in}</b>: {found.customers.length ? found.customers.slice(0, 8).join(", ") : "no customers"}{found.customers.length > 8 ? ` +${found.customers.length - 8}` : ""} · {found.services} service(s){found.note ? ` - ${found.note}` : ""}</p>}
          {err && <p className="text-red-400">{err}</p>}
          <p className="text-slate-500">Save the settings before testing a change. An outside NMS can also send many alarms at once to POST /api/service-ops/events/batch.</p>
        </div>
      </div>
    </section>
  );
}

function SettingsTab() {
  const { data, error, reload } = useLoad<Settings>("/settings");
  const [s, setS] = useState<Settings | null>(null);
  const [positions, setPositions] = useState<Position[]>([]);
  const [msg, setMsg] = useState("");
  useEffect(() => { if (data) setS(data); }, [data]);
  useEffect(() => { listPositions().then(setPositions).catch(() => setPositions([])); }, []);
  if (error) return <p className="text-sm text-red-400">{error}</p>;
  if (!s) return <p className="text-sm text-slate-500">Loading…</p>;
  const set = (k: string, v: unknown) => setS({ ...s, [k]: v });
  const stages = (s.notify_stages ?? {}) as Record<string, boolean>;
  const chans = (s.channels ?? {}) as Record<string, boolean>;
  const save = async () => {
    try {
      const { csr_team: _a, channels_status: _b, ...body } = s;
      void _a; void _b;
      await api("/settings", body, "PUT");
      setMsg("Saved");
      reload();
    } catch (e) { setMsg(clean(e)); }
  };
  const num = (k: string, label: string, hint?: string) => (
    <label className="block" title={hint}>{label}<input type="number" className={INPUT} value={String(s[k] ?? "")} onChange={(e) => set(k, Number(e.target.value))} /></label>
  );
  const check = (k: string, label: string) => (
    <label className="flex items-center gap-2"><input type="checkbox" checked={Boolean(s[k])} onChange={(e) => set(k, e.target.checked)} /> {label}</label>
  );
  const ext = (s.external_inventory ?? {}) as Record<string, string>;
  const setExt = (k: string, v: string) => set("external_inventory", { ...ext, [k]: v });
  return (
    <div className="grid gap-4 text-xs text-slate-400 lg:grid-cols-3">
      <NetworkSection s={s} ext={ext} set={set} setExt={setExt} />
      <section className="space-y-2 rounded-lg border border-slate-800 p-3">
        <h3 className="text-sm font-semibold text-slate-200">Network alarms → outages</h3>
        {check("auto_raise", "Critical / major alarms open an outage by themselves")}
        {num("correlation_minutes", "Correlation window (minutes)")}
        {num("storm_count", "Minor alarms in one place that make a storm")}
        <label className="block">When the network comes back (every alarm cleared)
          <select className={INPUT} value={String(s.auto_close ?? "after_quiet")} onChange={(e) => set("auto_close", e.target.value)}>
            <option value="immediately">Close the outage and its tickets, tell the customers - straight away</option>
            <option value="after_quiet">The same, once no alarm came back for the quiet time</option>
            <option value="off">Wait for a person to resolve it</option>
          </select></label>
        {s.auto_close !== "immediately" && s.auto_close !== "off" && num("auto_resolve_minutes", "Quiet time (minutes)", "If an alarm comes back in this time the outage stays open")}
        {check("close_customer_tickets", "Customers' own tickets linked to the outage close with it")}
        {check("cancel_field_visits", "Cancel technician visits booked for those tickets (not started)")}
        {check("use_ai", "AI reads outages and writes customer messages")}
      </section>
      <section className="space-y-2 rounded-lg border border-slate-800 p-3">
        <h3 className="text-sm font-semibold text-slate-200">Tickets</h3>
        {check("auto_tickets", "Raise a network ticket and a CSR ticket per customer")}
        <label className="block">CSR team (customer tickets)<select className={INPUT} value={String(s.csr_position_id ?? "")} onChange={(e) => set("csr_position_id", e.target.value ? Number(e.target.value) : null)}>
          <option value="">Find it by name{s.csr_team?.name ? ` (now: ${s.csr_team.name})` : ""}</option>
          {positions.filter((p) => p.is_active).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        <label className="block">Network operations team (network ticket)<select className={INPUT} value={String(s.noc_position_id ?? "")} onChange={(e) => set("noc_position_id", e.target.value ? Number(e.target.value) : null)}>
          <option value="">Find it by name</option>{positions.filter((p) => p.is_active).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
        {num("ticket_cap", "Customer tickets per outage (the rest are told only)")}
        {check("close_child_tickets", "Fixing the outage resolves its customer tickets")}
        {num("recurring_count", "Outages on the same equipment …")}
        {num("recurring_days", "… within days that open a recurring problem")}
      </section>
      <section className="space-y-2 rounded-lg border border-slate-800 p-3">
        <h3 className="text-sm font-semibold text-slate-200">Customer messages</h3>
        {check("auto_notify", "Tell affected customers automatically")}
        <div className="flex flex-wrap gap-2">{Object.keys(stages).map((k) => (
          <label key={k} className="flex items-center gap-1"><input type="checkbox" checked={stages[k]} onChange={(e) => set("notify_stages", { ...stages, [k]: e.target.checked })} /> {k}</label>))}</div>
        <div className="flex flex-wrap gap-3">{Object.keys(chans).map((k) => (
          <label key={k} className="flex items-center gap-1"><input type="checkbox" checked={chans[k]} onChange={(e) => set("channels", { ...chans, [k]: e.target.checked })} /> {CHANNEL_ICON[k]} {k}
            <span className={s.channels_status?.[k]?.live ? "text-emerald-300" : "text-amber-300"}>({s.channels_status?.[k]?.provider})</span></label>))}</div>
        <div className="grid grid-cols-3 gap-2">
          <label className="block">Quiet from<input className={INPUT} value={String(s.quiet_start ?? "")} onChange={(e) => set("quiet_start", e.target.value)} /></label>
          <label className="block">until<input className={INPUT} value={String(s.quiet_end ?? "")} onChange={(e) => set("quiet_end", e.target.value)} /></label>
          <label className="block">UTC offset<input className={INPUT} value={String(s.utc_offset ?? "")} onChange={(e) => set("utc_offset", e.target.value)} /></label>
        </div>
        {check("urgent_ignores_quiet", "A business customer's outage is sent even in quiet hours")}
        <div className="grid grid-cols-2 gap-2">
          {num("advance_hours", "Advance notice (h)")}{num("reminder_hours", "Reminder (h before)")}
          {num("max_messages", "Max messages per outage")}{num("update_gap_minutes", "Min gap between updates (min)")}
          {num("credit_after_hours", "Service credit after (h)")}
        </div>
        <label className="block">Support phone (in messages)<input className={INPUT} value={String(s.support_phone ?? "")} onChange={(e) => set("support_phone", e.target.value)} /></label>
        <p className="text-slate-500">Providers are set on the server: NOTIFY_EMAIL=smtp, NOTIFY_SMS=twilio|webhook, NOTIFY_WHATSAPP=twilio|meta|webhook. Until then messages are recorded, not sent.</p>
      </section>
      <div className="lg:col-span-3 flex items-center gap-2"><button type="button" className={PRIMARY} onClick={save}>Save settings</button>{msg && <span className="text-sky-300">{msg}</span>}</div>
    </div>
  );
}
