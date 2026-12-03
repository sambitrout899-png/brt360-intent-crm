import { useCallback, useEffect, useState } from "react";
import { Modal } from "../../components/ui/Overlay";
import { notifyIntentExecuted } from "../../workspace";
import { errorText, pm, type SpecNode } from "./pmApi";
import { btn, Field, inputCls, Notice } from "./pmUi";

/** The service catalog: customer facing services, resource facing services and resources (TM Forum SID), side by side. */

const COLS = [
  { layer: "cfs", title: "Customer facing services", hint: "What the customer gets", tone: "text-sky-300", ring: "hover:border-sky-500/40" },
  { layer: "rfs", title: "Resource facing services", hint: "How the network delivers it", tone: "text-indigo-300", ring: "hover:border-indigo-500/40" },
  { layer: "resource", title: "Resources", hint: "What it uses", tone: "text-emerald-300", ring: "hover:border-emerald-500/40" },
] as const;

export default function ServiceCatalog({ onChanged }: { onChanged: () => void }) {
  const [specs, setSpecs] = useState<SpecNode[]>([]);
  const [focus, setFocus] = useState<SpecNode | null>(null);
  const [adding, setAdding] = useState<"cfs" | "rfs" | "resource" | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [q, setQ] = useState("");

  const load = useCallback(() => {
    pm.services().then((s) => (setSpecs(s.specs), setError(""))).catch((e) => setError(errorText(e)));
  }, []);
  useEffect(load, [load]);

  async function run(fn: () => Promise<unknown>, done: string) {
    setBusy(true);
    setError("");
    try {
      await fn();
      setMsg(done);
      window.setTimeout(() => setMsg(""), 3500);
      notifyIntentExecuted();
      load();
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  // what the focused spec touches - highlighted across the three columns
  const related = new Set<string>();
  if (focus) {
    related.add(focus.name);
    (focus.realised_by ?? []).forEach((n) => related.add(n));
    (focus.used_by ?? []).forEach((n) => related.add(n));
  }
  const term = q.trim().toLowerCase();

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a service or resource…" className={`${inputCls} max-w-sm flex-1`} />
        <button type="button" className={btn.ghost} disabled={busy} onClick={() => run(() => pm.starter(), "SID starter library loaded - only what was missing (INT-168)")}>
          📚 Load the SID starter library
        </button>
      </div>
      {msg && <Notice tone="ok">{msg}</Notice>}
      {error && <Notice tone="error">{error}</Notice>}
      {specs.length === 0 && !error && (
        <Notice>No services yet. Load the starter library - fibre, 5G FWA, mobile, voice, TV, Wi-Fi and business VPN, each realised down to its resources - then shape it to your network.</Notice>
      )}
      <div className="grid gap-4 lg:grid-cols-3">
        {COLS.map((col) => {
          const rows = specs.filter((s) => s.layer === col.layer && (!term || `${s.name} ${s.code} ${s.technology} ${s.system}`.toLowerCase().includes(term)));
          return (
            <section key={col.layer} className="flex min-h-[12rem] flex-col rounded-xl border border-slate-800 bg-slate-900/40">
              <header className="flex items-center gap-2 border-b border-slate-800/70 px-4 py-2.5">
                <div className="flex-1">
                  <h3 className={`text-sm font-semibold ${col.tone}`}>{col.title}</h3>
                  <p className="text-[11px] text-slate-500">{col.hint} · {rows.length}</p>
                </div>
                <button type="button" className="rounded-md px-2 py-1 text-xs text-slate-300 hover:bg-slate-800" onClick={() => setAdding(col.layer)} aria-label={`Add ${col.title}`}>+ Add</button>
              </header>
              <ul className="flex-1 space-y-1.5 overflow-y-auto p-3">
                {rows.map((s) => {
                  const lit = focus ? related.has(s.name) : true;
                  return (
                    <li key={s.id}>
                      <button type="button" onClick={() => setFocus(focus?.id === s.id ? null : s)}
                        className={`w-full rounded-lg border px-3 py-2 text-left transition ${focus?.id === s.id ? "border-sky-500/60 bg-sky-500/10" : `border-slate-800 ${col.ring}`} ${lit ? "" : "opacity-35"}`}>
                        <div className="flex items-center gap-2">
                          <span className="flex-1 truncate text-xs font-semibold text-slate-100">{s.name}</span>
                          {s.lifecycle !== "active" && <span className="rounded bg-slate-700 px-1 text-[9px] uppercase text-slate-300">{s.lifecycle}</span>}
                        </div>
                        <div className="truncate text-[10px] text-slate-500">{[s.code, s.technology, s.system].filter(Boolean).join(" · ")}</div>
                        {(s.realised_by?.length || s.used_by?.length) ? (
                          <div className="mt-1 flex flex-wrap gap-1">
                            {(s.realised_by ?? []).slice(0, 4).map((n) => <span key={n} className="rounded bg-slate-800 px-1.5 text-[10px] text-slate-300">↓ {n}</span>)}
                            {(s.used_by ?? []).length > 0 && <span className="rounded bg-slate-800 px-1.5 text-[10px] text-slate-400">used by {(s.used_by ?? []).length}</span>}
                          </div>
                        ) : null}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>
      {focus && <SpecDetail spec={focus} specs={specs} busy={busy} run={run} onClose={() => setFocus(null)} />}
      {adding && <AddSpec layer={adding} specs={specs} busy={busy} onClose={() => setAdding(null)}
        onSave={(body) => run(() => pm.defineSpec(body), `${body.name} defined (INT-168)`).then(() => setAdding(null))} />}
    </div>
  );
}

function SpecDetail({ spec, specs, busy, run, onClose }: {
  spec: SpecNode; specs: SpecNode[]; busy: boolean; run: (fn: () => Promise<unknown>, done: string) => Promise<void>; onClose: () => void;
}) {
  const below = spec.layer === "cfs" ? "rfs" : spec.layer === "rfs" ? "resource" : null;
  const [pick, setPick] = useState("");
  const options = specs.filter((s) => s.layer === below && !(spec.realised_by ?? []).includes(s.name));
  return (
    <section className="rounded-xl border border-sky-500/30 bg-slate-900/60 p-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-[11px] uppercase tracking-wide text-slate-500">{spec.layer_label} · {spec.code}</div>
          <h3 className="text-base font-semibold text-slate-100">{spec.name}</h3>
          {spec.description && <p className="mt-1 text-xs text-slate-400">{spec.description}</p>}
        </div>
        <button type="button" className="text-lg text-slate-500 hover:text-slate-200" onClick={onClose} aria-label="Close">×</button>
      </div>
      <div className="mt-3 grid gap-3 text-xs sm:grid-cols-3">
        <div><div className="text-slate-500">Technology</div><div className="text-slate-200">{spec.technology || "-"}</div></div>
        <div><div className="text-slate-500">Realised by system</div><div className="text-slate-200">{spec.system || "-"}</div></div>
        <div><div className="text-slate-500">Used by</div><div className="text-slate-200">{(spec.used_by ?? []).join(", ") || "-"}</div></div>
      </div>
      {spec.characteristics.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          {spec.characteristics.map((c) => (
            <span key={c.name} className="rounded-full border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300">{c.name}{c.values.length ? `: ${c.values.join(" | ")}` : ""}</span>
          ))}
        </div>
      )}
      {below && (
        <div className="mt-4 border-t border-slate-800 pt-3">
          <div className="mb-2 text-xs font-semibold text-slate-300">{below === "rfs" ? "Realised by" : "Uses resources"}</div>
          <div className="flex flex-wrap gap-1.5">
            {(spec.realised_by ?? []).map((n) => (
              <button key={n} type="button" disabled={busy} title="Remove"
                className="rounded-full bg-slate-800 px-2.5 py-1 text-[11px] text-slate-200 hover:bg-red-500/15 hover:text-red-300"
                onClick={() => run(() => pm.linkBelow(spec.name, n, true), `${n} removed from ${spec.name}`)}>
                {n} ×
              </button>
            ))}
          </div>
          <div className="mt-2 flex gap-2">
            <select value={pick} onChange={(e) => setPick(e.target.value)} className={`${inputCls} max-w-xs`}>
              <option value="">Add…</option>
              {options.map((o) => <option key={o.id}>{o.name}</option>)}
            </select>
            <button type="button" className={btn.primary} disabled={!pick || busy}
              onClick={() => run(() => pm.linkBelow(spec.name, pick), `${spec.name} → ${pick} (INT-169)`).then(() => setPick(""))}>Link</button>
          </div>
        </div>
      )}
    </section>
  );
}

function AddSpec({ layer, specs, busy, onClose, onSave }: {
  layer: "cfs" | "rfs" | "resource"; specs: SpecNode[]; busy: boolean; onClose: () => void;
  onSave: (body: { layer: string; name: string; technology?: string; system?: string; description?: string; characteristics?: string; realised_by?: string }) => void;
}) {
  const [f, setF] = useState({ name: "", technology: "", system: "", description: "", characteristics: "", realised_by: "" });
  const above = layer === "rfs" ? "cfs" : layer === "resource" ? "rfs" : null;
  const title = { cfs: "Customer facing service", rfs: "Resource facing service", resource: "Resource" }[layer];
  const set = (k: keyof typeof f, v: string) => setF((s) => ({ ...s, [k]: v }));
  return (
    <Modal size="md" onClose={onClose} busy={busy} icon="🧱" title={`New ${title.toLowerCase()}`} subtitle="Runs INT-168 - Define a service or resource specification"
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className={btn.ghost} onClick={onClose}>Cancel</button>
          <button type="button" className={btn.primary} disabled={busy || !f.name.trim()}
            onClick={() => onSave({ layer, ...Object.fromEntries(Object.entries(f).filter(([, v]) => v.trim())), name: f.name.trim() })}>Define</button>
        </div>
      }>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name" wide><input autoFocus value={f.name} onChange={(e) => set("name", e.target.value)} className={inputCls}
          placeholder={{ cfs: "e.g. Internet Access", rfs: "e.g. GPON Access", resource: "e.g. ONT" }[layer]} /></Field>
        <Field label="Technology"><input value={f.technology} onChange={(e) => set("technology", e.target.value)} className={inputCls} placeholder="GPON, 5G NR, IMS" /></Field>
        <Field label="Realised by system"><input value={f.system} onChange={(e) => set("system", e.target.value)} className={inputCls} placeholder="OSS activation, IPAM" /></Field>
        {above && (
          <Field label={layer === "rfs" ? "Realises (customer facing service)" : "Used by (resource facing service)"} wide>
            <select value={f.realised_by} onChange={(e) => set("realised_by", e.target.value)} className={inputCls}>
              <option value="">-</option>
              {specs.filter((s) => s.layer === above).map((s) => <option key={s.id}>{s.name}</option>)}
            </select>
          </Field>
        )}
        <Field label="Description" wide><textarea rows={2} value={f.description} onChange={(e) => set("description", e.target.value)} className={inputCls} /></Field>
        <Field label="Characteristics" wide hint="name: value|value - separated by ;">
          <input value={f.characteristics} onChange={(e) => set("characteristics", e.target.value)} className={inputCls} placeholder="Speed: 100 Mbps|300 Mbps; Static IP: Yes|No" />
        </Field>
      </div>
    </Modal>
  );
}
