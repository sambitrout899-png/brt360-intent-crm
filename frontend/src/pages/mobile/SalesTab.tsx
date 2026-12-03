import { useCallback, useEffect, useMemo, useState } from "react";
import { Drawer } from "../../components/ui/Overlay";
import { here, mApi, recall, reason, remember, submit } from "./api";
import type { ExtraField, LeadCard, LeadDetail, LeadForm, LeadList, Me, Position } from "./api";
import { Actions, ago, CARD, Chips, FIELD, GO, Label, Note, Pill, PRIMARY } from "./ui";

type Notify = (text: string, tone?: "emerald" | "amber" | "red") => void;

const STATUS: Record<string, { label: string; tone: "sky" | "violet" | "emerald" | "red" | "slate" }> = {
  open: { label: "Open", tone: "sky" }, converted: { label: "Opportunity", tone: "violet" }, won: { label: "Won", tone: "emerald" },
  lost: { label: "Lost", tone: "red" }, rejected: { label: "Rejected", tone: "slate" },
};
const KINDS = [{ value: "visit", label: "🚶 Visit" }, { value: "call", label: "📞 Call" }, { value: "meeting", label: "🤝 Meeting" }, { value: "demo", label: "🖥️ Demo" }];
const MINUTES = [{ value: 10, label: "10 min" }, { value: 20, label: "20 min" }, { value: 30, label: "30 min" }, { value: 60, label: "1 h" }, { value: 90, label: "1½ h" }];

/** A sales executive's day: what I did today, my leads, a new lead in one screen, a visit logged in two taps. */
export default function SalesTab({ me, notify }: { me: Me; notify: Notify }) {
  const [list, setList] = useState<LeadList | null>(() => recall<LeadList>("leads"));
  const [q, setQ] = useState("");
  const [found, setFound] = useState<LeadCard[] | null>(null);
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<LeadCard | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(() => {
    mApi.leads()
      .then((l) => {
        setList(l);
        remember("leads", l);
        setProblem(null);
      })
      .catch((e) => setProblem(navigator.onLine ? reason(e) : null));
  }, []);
  useEffect(load, [load]);

  useEffect(() => {
    const term = q.trim();
    if (term.length < 2) return;
    const t = window.setTimeout(() => {
      mApi.leads(term).then((l) => setFound(l.leads)).catch(() => {
        // no signal: search what is on the phone
        const low = term.toLowerCase();
        setFound((list?.leads ?? []).filter((l) => l.customer.toLowerCase().includes(low) || (l.phone ?? "").includes(term)));
      });
    }, 300);
    return () => window.clearTimeout(t);
  }, [q, list]);

  const searching = q.trim().length >= 2;
  const results = searching ? found : null;
  const shown = results ?? list?.leads ?? [];
  const t = list?.today;
  const saved = (text: string, tone: "emerald" | "amber" = "emerald") => {
    notify(text, tone);
    load();
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-4 gap-2">
        {[["Touches", t?.touches ?? "–"], ["Minutes", t?.minutes ?? "–"], ["New", t?.new ?? "–"], ["Open", t?.open ?? "–"]].map(([label, value]) => (
          <div key={label} className={`${CARD} px-2 py-2.5 text-center`}>
            <p className="text-xl font-bold tabular-nums text-slate-100">{value}</p>
            <p className="text-[11px] font-medium text-slate-500">{label}{label !== "Open" ? " today" : ""}</p>
          </div>
        ))}
      </div>

      <button type="button" className={PRIMARY} disabled={!me.can_change} onClick={() => setAdding(true)}>＋ New lead</button>

      <input className={FIELD} type="search" inputMode="search" placeholder="Find a lead - name or mobile" value={q} onChange={(e) => setQ(e.target.value)}
        aria-label="Find a lead" />
      {problem && <Note tone="red" onClose={() => setProblem(null)}>{problem}</Note>}

      <section aria-label={results ? "Search results" : "My leads"} className="space-y-2">
        <p className="px-1 text-xs font-semibold uppercase tracking-wider text-slate-500">
          {results ? `${results.length} found` : `My leads · ${list?.total ?? 0}`}
        </p>
        {shown.length === 0 ? (
          <p className="rounded-2xl border border-dashed border-slate-800 px-4 py-10 text-center text-sm text-slate-500">
            {results ? "No lead matches." : list ? "No leads yet - add your first one." : "Loading…"}
          </p>
        ) : (
          shown.map((l) => <LeadRow key={l.id} lead={l} onOpen={() => setOpen(l)} />)
        )}
      </section>

      {adding && <NewLead onClose={() => setAdding(false)} onSaved={(m, tone) => { setAdding(false); saved(m, tone); }} />}
      {open && <LeadSheet card={open} canChange={me.can_change} onClose={() => setOpen(null)} onSaved={saved} />}
    </div>
  );
}

function LeadRow({ lead, onOpen }: { lead: LeadCard; onOpen: () => void }) {
  const s = STATUS[lead.status] ?? STATUS.open;
  return (
    <button type="button" onClick={onOpen} className={`${CARD} flex w-full items-center gap-3 px-4 py-3 text-left active:bg-slate-800/60`}>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[15px] font-semibold text-slate-100">{lead.customer}</p>
        <p className="truncate text-xs text-slate-400">{[lead.product, lead.place].filter(Boolean).join(" · ") || "No product yet"}</p>
        <p className="mt-0.5 text-[11px] text-slate-500">{lead.last_touch ? `Last touch ${ago(lead.last_touch)}` : `Added ${ago(lead.created_at)}`}</p>
      </div>
      <Pill tone={s.tone}>{s.label}</Pill>
    </button>
  );
}

/* ------------------------------------------------------------------ one lead */

function LeadSheet({ card, canChange, onClose, onSaved }: { card: LeadCard; canChange: boolean; onClose: () => void; onSaved: (m: string, tone?: "emerald" | "amber") => void }) {
  const [lead, setLead] = useState<LeadDetail | null>(null);
  const [kind, setKind] = useState("visit");
  const [minutes, setMinutes] = useState(20);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    mApi.lead(card.id).then(setLead).catch(() => setLead(null));
  }, [card.id]);

  const log = async () => {
    setBusy(true);
    setProblem(null);
    try {
      const pos = kind === "visit" ? await here() : null;
      const out = await submit("lead.visit", { lead_id: card.id, kind, minutes, notes, ...(pos ?? {}) }, `${KINDS.find((k) => k.value === kind)?.label ?? kind} · ${card.customer}`);
      onSaved(out.queued ? String(out.message) : out.warning ? `Logged - ${out.warning}` : "Logged", out.warning || out.queued ? "amber" : "emerald");
      onClose();
    } catch (e) {
      setProblem(reason(e));
    } finally {
      setBusy(false);
    }
  };

  const s = STATUS[card.status] ?? STATUS.open;
  return (
    <Drawer onClose={onClose} busy={busy} title={card.customer} subtitle={<span className="flex flex-wrap items-center gap-2"><Pill tone={s.tone}>{s.label}</Pill>{card.product}</span>} width="max-w-xl"
      footer={canChange ? <button type="button" className={GO} disabled={busy} onClick={log}>{busy ? "Saving…" : "Save"}</button> : undefined}>
      <div className="space-y-5">
        <Actions phone={lead?.phone ?? card.phone} lat={card.lat} lon={card.lon} />
        {lead?.email && <p className="truncate text-sm text-slate-400">✉️ {lead.email}</p>}
        {card.place && <p className="text-sm text-slate-400">📍 {card.place}</p>}

        {canChange && (
          <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-950/30 p-4">
            <p className="text-sm font-semibold text-slate-200">Log what you did</p>
            <Chips label="What" options={KINDS} value={kind} onChange={setKind} />
            <Chips label="How long" options={MINUTES} value={minutes} onChange={setMinutes} />
            <label className="block">
              <Label hint="optional">Notes</Label>
              <textarea className={`${FIELD} min-h-20 py-2.5`} rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="What was agreed, what's next" />
            </label>
            {kind === "visit" && <p className="text-xs text-slate-500">📍 Your position is used to work out the travel from your base.</p>}
            {problem && <Note tone="red">{problem}</Note>}
          </div>
        )}

        <div>
          <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">History</p>
          {!lead ? (
            <p className="text-sm text-slate-500">{navigator.onLine ? "Loading…" : "Shown when you're online."}</p>
          ) : lead.work.length === 0 ? (
            <p className="text-sm text-slate-500">Nothing logged yet.</p>
          ) : (
            <ul className="space-y-2">
              {lead.work.map((w, i) => (
                <li key={i} className="rounded-xl border border-slate-800 px-3 py-2 text-sm">
                  <p className="font-medium text-slate-200">{w.kind} · {w.minutes} min{w.km ? ` · ${w.km} km` : ""}</p>
                  <p className="text-xs text-slate-500">{ago(w.at)} · {w.by}</p>
                  {w.notes && <p className="mt-1 text-xs text-slate-400">{w.notes}</p>}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </Drawer>
  );
}

/* ------------------------------------------------------------------ a new lead */

function NewLead({ onClose, onSaved }: { onClose: () => void; onSaved: (m: string, tone?: "emerald" | "amber") => void }) {
  const [segment, setSegment] = useState<"B2B" | "B2C">(() => (readSegment() === "B2C" ? "B2C" : "B2B"));
  const [form, setForm] = useState<LeadForm | null>(() => recall<LeadForm>(`lead-form-${segment}`));
  const [v, setV] = useState({ name: "", phone: "", product: "", notes: "", area: "", source: "" });
  const [met, setMet] = useState(true);
  const [minutes, setMinutes] = useState(20);
  const [extra, setExtra] = useState<Record<string, string>>({});
  const [pos, setPos] = useState<Position | null | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    mApi.leadForm(segment).then((f) => {
      setForm(f);
      remember(`lead-form-${segment}`, f);
    }).catch(() => setForm(recall<LeadForm>(`lead-form-${segment}`)));
    try {
      window.localStorage.setItem("brt360.m.segment", segment);
    } catch {
      /* per-phone convenience */
    }
  }, [segment]);
  useEffect(() => {
    void here(12000).then(setPos);
  }, []);

  const extras = useMemo(() => [...(form?.party_fields ?? []).map((f) => ({ ...f, on: "party" as const })),
    ...(form?.lead_fields ?? []).map((f) => ({ ...f, on: "lead" as const }))], [form]);
  const missing = !v.name.trim() || extras.some((f) => f.data_type !== "boolean" && !String(extra[`${f.on}.${f.key}`] ?? "").trim());

  const save = async () => {
    setBusy(true);
    setProblem(null);
    const pick = (on: "party" | "lead") => Object.fromEntries(extras.filter((f) => f.on === on).map((f) => [f.key, extra[`${f.on}.${f.key}`] ?? ""]));
    try {
      const out = await submit("lead.new", {
        name: v.name.trim(), phone: v.phone.trim(), segment, product: v.product.trim(), notes: v.notes.trim(), area: v.area.trim(),
        source: v.source, met, minutes: met ? minutes : 0, party_fields: pick("party"), lead_fields: pick("lead"),
        ...(pos ? { lat: pos.lat, lon: pos.lon, accuracy: pos.accuracy } : {}),
      }, `New lead · ${v.name.trim()}`);
      onSaved(out.queued ? String(out.message) : `${out.message ?? "Lead saved"}${out.warning ? ` - ${out.warning}` : ""}`, out.queued || out.warning ? "amber" : "emerald");
    } catch (e) {
      setProblem(reason(e));
      setBusy(false);
    }
  };

  const set = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setV({ ...v, [k]: e.target.value });
  return (
    <Drawer onClose={onClose} busy={busy} title="New lead" width="max-w-xl"
      footer={<button type="button" className={PRIMARY} disabled={busy || missing} onClick={save}>{busy ? "Saving…" : "Save lead"}</button>}>
      <div className="space-y-4">
        <Chips label="Customer type" options={[{ value: "B2B", label: "🏢 Business" }, { value: "B2C", label: "🏠 Consumer" }]} value={segment} onChange={setSegment} />
        <label className="block">
          <Label>{segment === "B2B" ? "Company name" : "Full name"}</Label>
          <input className={FIELD} value={v.name} onChange={set("name")} autoComplete="organization" enterKeyHint="next" />
        </label>
        <label className="block">
          <Label>Mobile number</Label>
          <input className={FIELD} type="tel" inputMode="tel" value={v.phone} onChange={set("phone")} placeholder="10 digits" autoComplete="tel" />
        </label>
        <label className="block">
          <Label hint="what they're interested in">Product</Label>
          <input className={FIELD} list="m-products" value={v.product} onChange={set("product")} placeholder="Start typing…" />
          <datalist id="m-products">{(form?.products ?? []).map((p) => <option key={p} value={p} />)}</datalist>
        </label>
        <label className="block">
          <Label hint="optional">What they need</Label>
          <textarea className={`${FIELD} min-h-20 py-2.5`} rows={2} value={v.notes} onChange={set("notes")} placeholder="In the customer's words" />
        </label>

        {extras.length > 0 && (
          <div className="space-y-4 rounded-2xl border border-amber-500/25 bg-amber-500/5 p-4">
            <p className="text-xs text-amber-200">Your organisation also needs these:</p>
            {extras.map((f) => <Extra key={`${f.on}.${f.key}`} field={f} value={extra[`${f.on}.${f.key}`] ?? ""} onChange={(x) => setExtra({ ...extra, [`${f.on}.${f.key}`]: x })} />)}
          </div>
        )}

        <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-950/30 p-4">
          <label className="flex min-h-11 items-center justify-between gap-3">
            <span className="text-sm font-medium text-slate-200">I met them just now</span>
            <input type="checkbox" className="h-6 w-6 accent-emerald-500" checked={met} onChange={(e) => setMet(e.target.checked)} />
          </label>
          {met && <Chips label="How long" options={MINUTES} value={minutes} onChange={setMinutes} />}
          <p className="text-xs text-slate-500">
            {pos === undefined ? "📍 Finding where you are…" : pos ? `📍 Location captured (±${pos.accuracy} m) - the lead is placed on the map here` : "📍 Location is off - the lead isn't placed on the map"}
          </p>
          <label className="block">
            <Label hint="optional">Area / city</Label>
            <input className={FIELD} value={v.area} onChange={set("area")} placeholder="e.g. Whitefield" />
          </label>
          {(form?.sources.length ?? 0) > 0 && (
            <label className="block">
              <Label hint="optional">Source</Label>
              <select className={FIELD} value={v.source} onChange={set("source")}>
                <option value="">Field visit</option>
                {form!.sources.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}
              </select>
            </label>
          )}
        </div>
        {problem && <Note tone="red">{problem}</Note>}
      </div>
    </Drawer>
  );
}

function Extra({ field, value, onChange }: { field: ExtraField; value: string; onChange: (v: string) => void }) {
  if (field.options.length > 0 && field.options.length <= 5) {
    return (
      <div>
        <Label>{field.label}</Label>
        <Chips label={field.label} options={field.options.map((o) => ({ value: o, label: o }))} value={value || null} onChange={onChange} />
      </div>
    );
  }
  return (
    <label className="block">
      <Label>{field.label}</Label>
      {field.options.length > 0 ? (
        <select className={FIELD} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">Choose…</option>
          {field.options.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      ) : field.data_type === "boolean" ? (
        <input type="checkbox" className="h-6 w-6 accent-emerald-500" checked={value === "true"} onChange={(e) => onChange(e.target.checked ? "true" : "")} />
      ) : (
        <input className={FIELD} value={value} onChange={(e) => onChange(e.target.value)}
          type={field.data_type === "date" ? "date" : field.data_type === "number" || field.data_type === "currency" ? "number" : field.data_type === "email" ? "email" : field.data_type === "phone" ? "tel" : "text"}
          inputMode={field.data_type === "number" || field.data_type === "currency" ? "decimal" : undefined} />
      )}
    </label>
  );
}

function readSegment(): string | null {
  try {
    return window.localStorage.getItem("brt360.m.segment");
  } catch {
    return null;
  }
}
