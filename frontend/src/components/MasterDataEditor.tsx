// Admin -> Master data: find a prospect / customer, contact, billing profile, address or premises and correct any of
// its values - whatever state it is in. Every save says what changed and is kept in the record's change history.
// Transactions (leads, opportunities, quotes, orders, services...) change through their own processes, not here.
import { useEffect, useState } from "react";

import { problem } from "../api/customRecords";
import {
  getMasterRecord,
  saveMasterRecord,
  searchMasterData,
  type MasterField,
  type MasterKind,
  type MasterRecord,
  type MasterRow,
} from "../api/masterData";
import { Drawer } from "./ui/Overlay";

export const MASTER_KINDS: { key: MasterKind; label: string; icon: string }[] = [
  { key: "party", label: "Prospects & customers", icon: "🏢" },
  { key: "contact", label: "Contacts", icon: "👤" },
  { key: "billing_profile", label: "Billing profiles", icon: "🧾" },
  { key: "address", label: "Addresses", icon: "📍" },
  { key: "premise", label: "Premises", icon: "🏠" },
];
const ICON: Record<MasterKind, string> = Object.fromEntries(MASTER_KINDS.map((k) => [k.key, k.icon])) as Record<MasterKind, string>;

type Value = string | number | boolean | null;
const input = "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-200 disabled:opacity-60";

/** The admin screen: pick a kind, search, open a record. */
export function MasterDataSection() {
  const [kind, setKind] = useState<MasterKind>("party");
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<MasterRow[] | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<{ kind: MasterKind; id: number } | null>(null);

  function load(k = kind, text = q) {
    setError("");
    searchMasterData(k, text).then(setRows).catch((e) => setError(problem(e, "Couldn't search.")));
  }
  useEffect(() => {
    const t = setTimeout(() => load(kind, q), 250);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, q]);

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-100">Master data</h2>
        <p className="text-sm text-slate-400">
          Correct any value of a prospect or customer, a contact, a billing profile, an address or a premises - whatever state
          it is in. The record's own rules still apply (formats, a B2C customer's mobile and ID, the account hierarchy, the
          billing system's rules), and every change is kept with who made it and why. Leads, opportunities, quotes, orders and
          installed services are transactions: they change through their sales and service processes.
        </p>
      </div>
      <div className="flex flex-wrap gap-1 border-b border-slate-800">
        {MASTER_KINDS.map((k) => (
          <button key={k.key} type="button" onClick={() => { setKind(k.key); setRows(null); }}
            className={`-mb-px border-b-2 px-4 py-2 text-sm font-semibold ${kind === k.key ? "border-sky-500 text-sky-300" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
            {k.icon} {k.label}
          </button>
        ))}
      </div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name, email, phone, ID or number…"
        className="w-full max-w-xl rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-200" />
      {error && <p className="text-sm text-red-400">{error}</p>}
      {rows !== null && rows.length === 0 && <p className="text-sm text-slate-500">Nothing found.</p>}
      <div className="divide-y divide-slate-800 rounded-xl border border-slate-800">
        {(rows ?? []).map((r) => (
          <button key={r.id} type="button" onClick={() => setOpen({ kind, id: r.id })}
            className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-slate-900">
            <span className="text-lg">{ICON[kind]}</span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm font-semibold text-slate-200">{r.title}</span>
              <span className="block truncate text-xs text-slate-500">{r.subtitle}</span>
            </span>
            <span className="text-xs text-slate-500">{r.brt_id ?? `#${r.id}`}</span>
          </button>
        ))}
      </div>
      {open && <MasterRecordEditor kind={open.kind} id={open.id} onClose={() => { setOpen(null); load(); }} />}
    </div>
  );
}

/** One record: every value, editable by an admin; its related master data; its change history. */
export function MasterRecordEditor({ kind, id, onClose, stacked = false }: { kind: MasterKind; id: number; onClose: () => void; stacked?: boolean }) {
  const [record, setRecord] = useState<MasterRecord | null>(null);
  const [draft, setDraft] = useState<Record<string, Value>>({});
  const [editing, setEditing] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState<Record<string, { label: string; from: string; to: string }> | null>(null);
  const [child, setChild] = useState<MasterRow | null>(null);

  function load() {
    getMasterRecord(kind, id).then((r) => { setRecord(r); setDraft(valuesOf(r)); }).catch((e) => setError(problem(e, "Couldn't open the record.")));
  }
  useEffect(load, [kind, id]); // eslint-disable-line react-hooks/exhaustive-deps

  const original = record ? valuesOf(record) : {};
  const changed = Object.fromEntries(Object.entries(draft).filter(([k, v]) => norm(v) !== norm(original[k])));

  async function save() {
    if (!record) return;
    if (Object.keys(changed).length === 0) { setError("Nothing changed."); return; }
    setBusy(true);
    setError("");
    try {
      const out = await saveMasterRecord(kind, id, changed, reason);
      setRecord(out.record);
      setDraft(valuesOf(out.record));
      setSaved(out.changed);
      setEditing(false);
      setReason("");
    } catch (e) {
      setError(problem(e, "Couldn't save."));
    } finally {
      setBusy(false);
    }
  }

  function cancel() {
    if (record) setDraft(valuesOf(record));
    setEditing(false);
    setError("");
  }

  const footer = record && (editing ? (
    <>
      <input value={reason} onChange={(e) => setReason(e.target.value)} maxLength={300} placeholder="Why (kept in the history)"
        className="mr-auto min-w-[14rem] flex-1 rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-200" />
      <button type="button" onClick={cancel} disabled={busy} className="rounded-md px-3 py-1.5 text-sm text-slate-300 hover:bg-slate-800">Cancel</button>
      <button type="button" onClick={save} disabled={busy || Object.keys(changed).length === 0}
        className="rounded-md bg-sky-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50">
        {busy ? "Saving…" : `Save ${Object.keys(changed).length || ""} change${Object.keys(changed).length === 1 ? "" : "s"}`}
      </button>
    </>
  ) : (
    <button type="button" onClick={() => { setEditing(true); setSaved(null); setError(""); }}
      className="rounded-md bg-sky-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-sky-500">✏️ Edit values</button>
  ));

  return (
    <Drawer onClose={onClose} busy={busy} stacked={stacked} width="max-w-3xl" icon={ICON[kind]}
      title={record ? record.title : "Loading…"}
      subtitle={record && <>{record.entity_label}{record.brt_id ? ` · ${record.brt_id}` : ""}{record.state ? ` · ${record.state}` : ""}{record.subtitle ? ` · ${record.subtitle}` : ""}</>}
      footer={footer}>
      {error && <p className="mb-3 rounded-md border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-300">{error}</p>}
      {saved && (
        <div className="mb-3 rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-300">
          Saved: {Object.values(saved).map((c) => `${c.label} ${c.from || "(blank)"} → ${c.to || "(blank)"}`).join("; ")}
        </div>
      )}
      {record?.sections.map((s) => (
        <section key={s.title} className="mb-5">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">{s.title}</h3>
          <div className="grid gap-x-4 gap-y-3 sm:grid-cols-2">
            {s.fields.map((f) => (
              <label key={f.key} className={f.type === "textarea" ? "sm:col-span-2" : ""}>
                <span className="text-xs font-medium text-slate-400">
                  {f.label}{f.required && editing ? " *" : ""}{f.readonly ? " (from the system)" : ""}
                </span>
                {editing && !f.readonly ? (
                  <FieldEdit field={f} value={draft[f.key] ?? null} onChange={(v) => setDraft((d) => ({ ...d, [f.key]: v }))} />
                ) : (
                  <span className={`mt-1 block min-h-[1.75rem] text-sm ${norm(draft[f.key]) !== norm(original[f.key]) ? "text-amber-300" : "text-slate-200"}`}>
                    {f.display || <span className="text-slate-600">—</span>}
                  </span>
                )}
                {f.help && editing && <span className="mt-0.5 block text-[11px] text-slate-500">{f.help}</span>}
              </label>
            ))}
          </div>
        </section>
      ))}
      {record && record.related.length > 0 && (
        <section className="mb-5">
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Related master data</h3>
          <div className="divide-y divide-slate-800 rounded-lg border border-slate-800">
            {record.related.map((r) => (
              <button key={`${r.entity_type}:${r.id}`} type="button" onClick={() => setChild(r)}
                className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-slate-900">
                <span>{ICON[r.entity_type]}</span>
                <span className="text-xs text-slate-500">{r.entity_label}</span>
                <span className="min-w-0 flex-1 truncate font-medium text-slate-200">{r.title}</span>
                <span className="truncate text-xs text-slate-500">{r.subtitle}</span>
              </button>
            ))}
          </div>
        </section>
      )}
      {record && (
        <section>
          <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Change history</h3>
          {record.history.length === 0 && <p className="text-sm text-slate-500">No corrections yet.</p>}
          <ul className="space-y-2">
            {record.history.map((h) => (
              <li key={h.id} className="rounded-lg border border-slate-800 px-3 py-2 text-sm">
                <div className="text-xs text-slate-500">
                  {new Date(h.at.endsWith("Z") ? h.at : `${h.at}Z`).toLocaleString()} · {h.by || "someone"}{h.reason ? ` · “${h.reason}”` : ""}
                </div>
                {Object.entries(h.changes).map(([k, c]) => (
                  <div key={k} className="text-slate-300">
                    <span className="text-slate-400">{c.label}:</span> {c.from || "(blank)"} → <span className="text-slate-100">{c.to || "(blank)"}</span>
                  </div>
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}
      {child && <MasterRecordEditor kind={child.entity_type} id={child.id} stacked onClose={() => { setChild(null); load(); }} />}
    </Drawer>
  );
}

function valuesOf(r: MasterRecord): Record<string, Value> {
  return Object.fromEntries(r.sections.flatMap((s) => s.fields).map((f) => [f.key, f.value]));
}

function norm(v: Value | undefined): string {
  if (v === null || v === undefined) return "";
  if (typeof v === "boolean") return v ? "true" : "false";
  return String(v).trim();
}

function FieldEdit({ field: f, value, onChange }: { field: MasterField; value: Value; onChange: (v: Value) => void }) {
  if (f.type === "boolean") {
    return <input type="checkbox" checked={value === true} onChange={(e) => onChange(e.target.checked)} className="mt-2 block h-4 w-4" />;
  }
  if (f.type === "picklist") {
    const options = f.options ?? [];
    const current = value === null ? "" : String(value);
    return (
      <select value={current} onChange={(e) => onChange(e.target.value || null)} className={input}>
        <option value="">{f.required ? "— pick —" : "—"}</option>
        {options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        {current && !options.some((o) => o.value === current) && <option value={current}>{current}</option>}
      </select>
    );
  }
  if (f.type === "party") return <PartyPicker value={value === null ? null : String(value)} display={f.display} onChange={onChange} />;
  if (f.type === "textarea") {
    return <textarea value={value === null ? "" : String(value)} onChange={(e) => onChange(e.target.value)} rows={3} className={input} />;
  }
  const kind = f.type === "integer" || f.type === "number" ? "number" : f.type === "email" ? "email" : f.type === "phone" ? "tel" : f.type === "date" ? "date" : "text";
  return (
    <input type={kind} step={f.type === "number" ? "any" : undefined} value={value === null ? "" : String(value)}
      onChange={(e) => onChange(e.target.value)} className={input} />
  );
}

/** An account, found by name - for a parent in the hierarchy. */
function PartyPicker({ value, display, onChange }: { value: string | null; display: string; onChange: (v: Value) => void }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<MasterRow[]>([]);
  const [label, setLabel] = useState(display);
  useEffect(() => {
    if (q.trim().length < 2) { setRows([]); return; }
    const t = setTimeout(() => searchMasterData("party", q).then((r) => setRows(r.slice(0, 8))).catch(() => setRows([])), 250);
    return () => clearTimeout(t);
  }, [q]);
  return (
    <div className="relative">
      <div className="flex gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={value ? label || `#${value}` : "Search an account…"} className={input} />
        {value && (
          <button type="button" onClick={() => { onChange(null); setLabel(""); }} title="Top of the hierarchy"
            className="mt-1 rounded-md border border-slate-700 px-2 text-xs text-slate-400 hover:text-slate-200">Clear</button>
        )}
      </div>
      {rows.length > 0 && (
        <div className="absolute z-10 mt-1 w-full overflow-hidden rounded-md border border-slate-700 bg-slate-900 shadow-lg">
          {rows.map((r) => (
            <button key={r.id} type="button" onClick={() => { onChange(String(r.id)); setLabel(r.title); setQ(""); setRows([]); }}
              className="block w-full px-3 py-1.5 text-left text-sm text-slate-200 hover:bg-slate-800">
              {r.title} <span className="text-xs text-slate-500">{r.subtitle}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
