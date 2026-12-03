import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { request, segmentOfferings } from "../api/client";

/** Campaign management: campaign -> audience -> launch -> responses become prospects and leads -> results. */

type Results = {
  audience: number; reached: number; opened: number; responded: number; leads: number; opportunities: number; orders: number; won: number;
  opted_out: number; bounced: number; revenue: number; response_rate: number; conversion_rate: number;
  cost_per_lead: number | null; roi_pct: number | null; target_pct: number | null;
};
type Member = { id: number; name: string; company: string; email: string; phone: string; status: string; party_id: number | null; lead_id: number | null; interest: string; note: string };
type Campaign = {
  id: number; brt_id: string | null; name: string; objective: string; segment: string; channel: string; status: string;
  start_date: string | null; end_date: string | null; budget: number; actual_cost: number; target_leads: number; offerings: string[];
  subject: string; message: string; region: string; owner_name: string; moves: string[]; results: Results;
  members?: Member[]; launch_problems?: string[];
};

const api = <T,>(path: string, init?: RequestInit) => request<T>(`/api/campaigns${path}`, init);
const post = <T,>(path: string, body: unknown) => api<T>(path, { method: "POST", body: JSON.stringify(body) });
const clean = (e: unknown) => String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1");

const INPUT = "w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 outline-none focus:border-sky-500";
const BTN = "rounded-md border border-slate-600 px-2.5 py-1 text-xs font-semibold text-slate-200 hover:border-sky-500 disabled:opacity-40";
const PRIMARY = "rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40";
const TONE: Record<string, string> = {
  draft: "bg-slate-700 text-slate-200", scheduled: "bg-indigo-500/20 text-indigo-200", active: "bg-emerald-500/20 text-emerald-200",
  paused: "bg-amber-500/20 text-amber-200", completed: "bg-sky-500/20 text-sky-200", cancelled: "bg-red-500/20 text-red-200",
  targeted: "bg-slate-700 text-slate-300", sent: "bg-indigo-500/20 text-indigo-200", opened: "bg-sky-500/20 text-sky-200",
  clicked: "bg-sky-500/30 text-sky-100", responded: "bg-teal-500/20 text-teal-200", lead: "bg-emerald-500/20 text-emerald-200",
  converted: "bg-emerald-600 text-white", opted_out: "bg-red-500/20 text-red-200", bounced: "bg-amber-500/20 text-amber-200",
};
const MOVE_LABEL: Record<string, string> = { scheduled: "Schedule", active: "Launch", paused: "Pause", completed: "Complete", cancelled: "Cancel", draft: "Back to draft" };
const CHANNELS = ["email", "sms", "whatsapp", "social", "web", "event", "telemarketing", "partner", "direct_mail"];
const OBJECTIVES = ["acquisition", "upsell", "retention", "win_back", "awareness"];
const nice = (s: string) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const money = (n: number | null | undefined) => (n == null ? "-" : `₹${Math.round(n).toLocaleString("en-IN")}`);

function Pill({ s }: { s: string }) {
  return <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${TONE[s] ?? "bg-slate-700 text-slate-200"}`}>{nice(s)}</span>;
}

function Kpi({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-lg border border-slate-800 px-3 py-2" title={hint}>
      <p className="text-[10px] uppercase tracking-wide text-slate-500">{label}</p>
      <p className="text-lg font-semibold text-slate-100">{value}</p>
    </div>
  );
}

const BLANK = { name: "", segment: "B2B", channel: "email", objective: "acquisition", start_date: "", end_date: "", budget: "", actual_cost: "", target_leads: "",
  region: "", subject: "", message: "", offerings: [] as string[] };
type Draft = typeof BLANK;

function Editor({ initial, onSave, onCancel }: { initial: Draft; onSave: (d: Draft) => Promise<void>; onCancel: () => void }) {
  const [d, setD] = useState<Draft>(initial);
  const [products, setProducts] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => { segmentOfferings({ segment: d.segment }).then(setProducts).catch(() => setProducts([])); }, [d.segment]);
  const set = (k: keyof Draft) => (e: { target: { value: string } }) => setD({ ...d, [k]: e.target.value });
  const field = (label: string, el: ReactNode, wide = false) => (
    <label className={`block ${wide ? "sm:col-span-2" : ""}`}><span className="mb-1 block text-[11px] text-slate-500">{label}</span>{el}</label>
  );
  return (
    <div className="space-y-3 rounded-xl border border-slate-700 p-4">
      <div className="grid gap-3 sm:grid-cols-4">
        {field("Name", <input autoFocus value={d.name} onChange={set("name")} className={INPUT} />, true)}
        {field("Segment", <select value={d.segment} onChange={set("segment")} className={INPUT}><option>B2B</option><option>B2C</option></select>)}
        {field("Channel", <select value={d.channel} onChange={set("channel")} className={INPUT}>{CHANNELS.map((c) => <option key={c} value={c}>{nice(c)}</option>)}</select>)}
        {field("Objective", <select value={d.objective} onChange={set("objective")} className={INPUT}>{OBJECTIVES.map((c) => <option key={c} value={c}>{nice(c)}</option>)}</select>)}
        {field("Starts", <input type="date" value={d.start_date} onChange={set("start_date")} className={INPUT} />)}
        {field("Ends", <input type="date" value={d.end_date} onChange={set("end_date")} className={INPUT} />)}
        {field("Region for its leads", <input value={d.region} onChange={set("region")} className={INPUT} />)}
        {field("Budget (₹)", <input type="number" min={0} value={d.budget} onChange={set("budget")} className={INPUT} />)}
        {field("Spent (₹)", <input type="number" min={0} value={d.actual_cost} onChange={set("actual_cost")} className={INPUT} />)}
        {field("Target leads", <input type="number" min={0} value={d.target_leads} onChange={set("target_leads")} className={INPUT} />)}
      </div>
      <div>
        <span className="mb-1 block text-[11px] text-slate-500">Products it promotes</span>
        <div className="flex flex-wrap gap-1.5">
          {products.map((p) => {
            const on = d.offerings.includes(p);
            return (
              <button key={p} type="button" onClick={() => setD({ ...d, offerings: on ? d.offerings.filter((x) => x !== p) : [...d.offerings, p] })}
                className={`rounded-full border px-2.5 py-0.5 text-xs ${on ? "border-sky-500 bg-sky-500/15 text-sky-100" : "border-slate-700 text-slate-400 hover:text-slate-200"}`}>{p}</button>
            );
          })}
          {!products.length && <span className="text-xs text-slate-500">No {d.segment} products in the catalog.</span>}
        </div>
      </div>
      {d.channel === "email" && <input value={d.subject} onChange={set("subject")} placeholder="Email subject" className={INPUT} />}
      <textarea value={d.message} onChange={set("message")} rows={3} placeholder="Message - {{first_name}}, {{company}}, {{offer}} are filled in per person" className={INPUT} />
      <div className="flex justify-end gap-2">
        <button type="button" className={BTN} onClick={onCancel}>Cancel</button>
        <button type="button" className={PRIMARY} disabled={!d.name.trim() || busy} onClick={async () => { setBusy(true); try { await onSave(d); } finally { setBusy(false); } }}>Save</button>
      </div>
    </div>
  );
}

function toBody(d: Draft) {
  const num = (v: string) => (v === "" ? undefined : Number(v));
  return { ...d, start_date: d.start_date || null, end_date: d.end_date || null, budget: num(d.budget), actual_cost: num(d.actual_cost), target_leads: num(d.target_leads) };
}

function Audience({ c, onDone, setError }: { c: Campaign; onDone: (c: Campaign) => void; setError: (s: string) => void }) {
  const [mode, setMode] = useState<"" | "paste" | "rule">("");
  const [text, setText] = useState("");
  const [rule, setRule] = useState({ status: "", industry: "", region: "", limit: "200" });
  const go = async (body: unknown) => {
    try {
      const out = await post<{ added: number; skipped: number; campaign: Campaign }>(`/${c.id}/audience`, body);
      onDone(out.campaign);
      setMode("");
      setText("");
      setError(out.skipped ? `${out.added} added · ${out.skipped} skipped (already in, or no email / phone)` : "");
    } catch (e) { setError(clean(e)); }
  };
  const contacts = text.split(/\n+/).map((l) => l.split(/[,;\t]/).map((x) => x.trim())).filter((p) => p[0])
    .map(([name, company = "", email = "", phone = ""]) => ({ name, company, email: email.includes("@") ? email : "", phone: email.includes("@") ? phone : email || phone }));
  if (!mode) {
    return (
      <div className="flex gap-2">
        <button type="button" className={BTN} onClick={() => setMode("paste")}>+ Contacts</button>
        <button type="button" className={BTN} onClick={() => setMode("rule")}>+ From customers</button>
      </div>
    );
  }
  return (
    <div className="space-y-2 rounded-lg border border-slate-700 p-3">
      {mode === "paste" ? (
        <textarea autoFocus value={text} onChange={(e) => setText(e.target.value)} rows={4} className={INPUT} placeholder={"One per line: name, company, email, phone\nAsha Rao, Rao Textiles, asha@rao.in, 9876543210"} />
      ) : (
        <div className="grid gap-2 sm:grid-cols-4">
          <select value={rule.status} onChange={(e) => setRule({ ...rule, status: e.target.value })} className={INPUT}><option value="">Prospects and customers</option><option value="prospect">Prospects</option><option value="account">Customers</option></select>
          <input value={rule.industry} onChange={(e) => setRule({ ...rule, industry: e.target.value })} placeholder="Industry" className={INPUT} />
          <input value={rule.region} onChange={(e) => setRule({ ...rule, region: e.target.value })} placeholder="Region / state / city" className={INPUT} />
          <input type="number" value={rule.limit} onChange={(e) => setRule({ ...rule, limit: e.target.value })} placeholder="At most" className={INPUT} />
        </div>
      )}
      <div className="flex justify-end gap-2">
        <button type="button" className={BTN} onClick={() => setMode("")}>Cancel</button>
        <button type="button" className={PRIMARY} disabled={mode === "paste" && !contacts.length}
          onClick={() => go(mode === "paste" ? { contacts } : { rule: { ...rule, segment: c.segment, limit: Number(rule.limit) || 200 } })}>
          {mode === "paste" ? `Add ${contacts.length}` : "Add matching"}
        </button>
      </div>
    </div>
  );
}

export default function CampaignsPage({ onOpenRecord }: { onOpenRecord?: (type: "lead" | "party", id: number) => void }) {
  const [list, setList] = useState<Campaign[]>([]);
  const [open, setOpen] = useState<Campaign | null>(null);
  const [editing, setEditing] = useState<"new" | "edit" | null>(null);
  const [filter, setFilter] = useState("");
  const [error, setError] = useState("");
  const [walkIn, setWalkIn] = useState<{ name: string; company: string; email: string; phone: string; interest: string } | null>(null);

  const load = useCallback(() => api<Campaign[]>("").then(setList).catch((e) => setError(clean(e))), []);
  useEffect(() => { void load(); }, [load]);
  const show = (id: number) => api<Campaign>(`/${id}`).then(setOpen).catch((e) => setError(clean(e)));
  const refresh = (c: Campaign) => { setOpen(c); void load(); };
  const act = async (fn: () => Promise<Campaign>) => { setError(""); try { refresh(await fn()); } catch (e) { setError(clean(e)); } };
  const respond = async (body: Record<string, unknown>) => {
    if (!open) return;
    setError("");
    try {
      const out = await post<{ lead_id: number; prospect_created: boolean; already: boolean }>(`/${open.id}/responses`, body);
      setError(out.already ? "Already a lead" : `Lead created${out.prospect_created ? " - with a new prospect" : ""}`);
      setWalkIn(null);
      await show(open.id);
      void load();
    } catch (e) { setError(clean(e)); }
  };
  const shown = useMemo(() => list.filter((c) => !filter || c.status === filter), [list, filter]);
  const r = open?.results;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-lg font-semibold text-slate-100">Campaigns</h2>
        <select value={filter} onChange={(e) => setFilter(e.target.value)} className={`${INPUT} w-auto`}>
          <option value="">All</option>{["draft", "scheduled", "active", "paused", "completed", "cancelled"].map((s) => <option key={s} value={s}>{nice(s)}</option>)}
        </select>
        <button type="button" className={`${PRIMARY} ml-auto`} onClick={() => { setOpen(null); setEditing("new"); }}>+ New campaign</button>
      </div>
      {error && <p className="text-sm text-amber-300">{error}</p>}
      {editing === "new" && (
        <Editor initial={BLANK} onCancel={() => setEditing(null)}
          onSave={async (d) => { try { const c = await post<Campaign>("", toBody(d)); setEditing(null); refresh(c); } catch (e) { setError(clean(e)); } }} />
      )}
      <div className="grid gap-4 lg:grid-cols-[18rem_1fr]">
        <div className="space-y-1">
          {shown.map((c) => (
            <button key={c.id} type="button" onClick={() => { setEditing(null); void show(c.id); }}
              className={`w-full rounded-lg border px-3 py-2 text-left ${open?.id === c.id ? "border-sky-500 bg-sky-500/10" : "border-slate-800 hover:border-slate-600"}`}>
              <div className="flex items-center gap-2"><span className="min-w-0 flex-1 truncate text-sm font-medium text-slate-100">{c.name}</span><Pill s={c.status} /></div>
              <p className="mt-0.5 text-[11px] text-slate-500">{c.segment} · {nice(c.channel)} · {c.results.leads}{c.target_leads ? `/${c.target_leads}` : ""} leads</p>
            </button>
          ))}
          {!shown.length && <p className="text-xs text-slate-500">No campaigns yet.</p>}
        </div>

        {open && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-semibold text-slate-100">{open.name}</h3>
              <Pill s={open.status} />
              <span className="text-xs text-slate-500">{open.segment} · {nice(open.channel)} · {nice(open.objective)}{open.start_date ? ` · ${open.start_date} → ${open.end_date ?? "…"}` : ""}</span>
              <span className="ml-auto flex flex-wrap gap-1.5">
                {!["completed", "cancelled"].includes(open.status) && <button type="button" className={BTN} onClick={() => setEditing("edit")}>Edit</button>}
                {open.moves.map((m) => (
                  <button key={m} type="button" className={m === "active" ? PRIMARY : BTN} disabled={m === "active" && !!open.launch_problems?.length}
                    title={m === "active" && open.launch_problems?.length ? `First: ${open.launch_problems.join(", ")}` : ""}
                    onClick={() => act(() => post<Campaign>(`/${open.id}/status/${m}`, {}))}>{MOVE_LABEL[m] ?? nice(m)}</button>
                ))}
              </span>
            </div>
            {!!open.launch_problems?.length && <p className="text-xs text-amber-300">To launch: {open.launch_problems.join(" · ")}</p>}
            {editing === "edit" && (
              <Editor
                initial={{ ...BLANK, ...open, start_date: open.start_date ?? "", end_date: open.end_date ?? "", budget: String(open.budget || ""),
                  actual_cost: String(open.actual_cost || ""), target_leads: String(open.target_leads || "") }}
                onCancel={() => setEditing(null)}
                onSave={async (d) => { try { refresh(await api<Campaign>(`/${open.id}`, { method: "PUT", body: JSON.stringify(toBody(d)) })); setEditing(null); } catch (e) { setError(clean(e)); } }} />
            )}
            {r && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-8">
                <Kpi label="Audience" value={r.audience} />
                <Kpi label="Reached" value={r.reached} />
                <Kpi label="Leads" value={r.target_pct != null ? `${r.leads} · ${r.target_pct}%` : r.leads} hint="Against the target" />
                <Kpi label="Response" value={`${r.response_rate}%`} />
                <Kpi label="Opportunities" value={r.opportunities} />
                <Kpi label="Orders" value={r.orders} />
                <Kpi label="Cost / lead" value={money(r.cost_per_lead)} />
                <Kpi label="ROI" value={r.roi_pct == null ? "-" : `${r.roi_pct}%`} hint="A year of the orders' monthly value against the spend" />
              </div>
            )}
            {open.offerings.length > 0 && <p className="text-xs text-slate-400">Promotes: {open.offerings.join(", ")}</p>}

            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <p className="text-sm font-semibold text-slate-200">Audience</p>
                {["active", "paused"].includes(open.status) && !walkIn && (
                  <button type="button" className={BTN} onClick={() => setWalkIn({ name: "", company: "", email: "", phone: "", interest: open.offerings[0] ?? "" })}>+ Response</button>
                )}
                <span className="ml-auto">{!["completed", "cancelled"].includes(open.status) && <Audience c={open} onDone={refresh} setError={setError} />}</span>
              </div>
              {walkIn && (
                <div className="grid gap-2 rounded-lg border border-emerald-700/50 p-3 sm:grid-cols-6">
                  <input value={walkIn.name} onChange={(e) => setWalkIn({ ...walkIn, name: e.target.value })} placeholder="Name" className={INPUT} />
                  {open.segment === "B2B" && <input value={walkIn.company} onChange={(e) => setWalkIn({ ...walkIn, company: e.target.value })} placeholder="Company" className={INPUT} />}
                  <input value={walkIn.email} onChange={(e) => setWalkIn({ ...walkIn, email: e.target.value })} placeholder="Email" className={INPUT} />
                  <input value={walkIn.phone} onChange={(e) => setWalkIn({ ...walkIn, phone: e.target.value })} placeholder="Phone" className={INPUT} />
                  <select value={walkIn.interest} onChange={(e) => setWalkIn({ ...walkIn, interest: e.target.value })} className={INPUT}>
                    <option value="">Interested in…</option>{open.offerings.map((o) => <option key={o}>{o}</option>)}
                  </select>
                  <span className="flex gap-1">
                    <button type="button" className={BTN} onClick={() => setWalkIn(null)}>✕</button>
                    <button type="button" className={PRIMARY} disabled={!walkIn.name.trim() || !(walkIn.email || walkIn.phone)} onClick={() => respond(walkIn)}>Make lead</button>
                  </span>
                </div>
              )}
              <div className="overflow-x-auto rounded-lg border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-900/60 text-slate-500"><tr><th className="px-3 py-1.5">Name</th><th>Company</th><th>Contact</th><th>Status</th><th className="pr-3 text-right">Action</th></tr></thead>
                  <tbody>
                    {(open.members ?? []).map((m) => (
                      <tr key={m.id} className="border-t border-slate-800 text-slate-300">
                        <td className="px-3 py-1.5 text-slate-100">{m.name}</td>
                        <td>{m.company}</td>
                        <td className="text-slate-400">{m.email || m.phone}</td>
                        <td><Pill s={m.status} /></td>
                        <td className="space-x-2 pr-3 text-right">
                          {m.lead_id ? (
                            <button type="button" className="text-sky-400 hover:underline" onClick={() => onOpenRecord?.("lead", m.lead_id as number)}>Lead #{m.lead_id}</button>
                          ) : ["active", "paused"].includes(open.status) && m.status !== "opted_out" ? (
                            <>
                              <button type="button" className="text-emerald-300 hover:underline" onClick={() => respond({ member_id: m.id })}>Responded → lead</button>
                              <button type="button" className="text-slate-500 hover:text-red-300" onClick={() => post(`/members/${m.id}/opted_out`, {}).then(() => show(open.id))}>Opt out</button>
                            </>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                    {!open.members?.length && <tr><td colSpan={5} className="px-3 py-3 text-slate-500">No one yet.</td></tr>}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
