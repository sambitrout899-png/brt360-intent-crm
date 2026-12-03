import { useEffect, useMemo, useState } from "react";
import { Drawer, Modal } from "../../components/ui/Overlay";
import { notifyIntentExecuted } from "../../workspace";
import { errorText, pm, TARGET_HINT, TARGET_LABEL, TARGETS, when, type MasterItem, type PreviewRow, type Publication, type Target } from "./pmApi";
import { btn, Field, inputCls, LifecycleChip, Notice } from "./pmUi";

const STATUS_TONE: Record<string, string> = {
  published: "bg-emerald-500/15 text-emerald-300", partial: "bg-amber-500/15 text-amber-300", failed: "bg-red-500/15 text-red-300",
  blocked: "bg-amber-500/15 text-amber-300", skipped: "bg-slate-700 text-slate-300",
};

/** Publish: choose products and layers, see what each layer would get, then release a numbered catalog version (INT-171). */
export function PublishModal({ items, onClose, onDone }: { items: MasterItem[]; onClose: () => void; onDone: (p: Publication) => void }) {
  const eligible = useMemo(() => items.filter((i) => i.lifecycle === "approved" || i.lifecycle === "launched"), [items]);
  const [chosen, setChosen] = useState<Set<string>>(() => new Set(eligible.filter((i) => Object.values(i.sync).some((s) => s.state !== "in_sync")).map((i) => i.name)));
  const [targets, setTargets] = useState<Set<Target>>(new Set(TARGETS));
  const [notes, setNotes] = useState("");
  const [rows, setRows] = useState<PreviewRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!chosen.size || !targets.size) return setRows([]);
    let live = true;
    pm.preview([...chosen], [...targets]).then((p) => live && setRows(p.items)).catch((e) => live && setError(errorText(e)));
    return () => {
      live = false;
    };
  }, [chosen, targets]);

  const toggle = <T,>(set: Set<T>, v: T) => {
    const next = new Set(set);
    if (next.has(v)) next.delete(v);
    else next.add(v);
    return next;
  };
  const shown = TARGETS.filter((t) => targets.has(t));
  const blocked = rows.reduce((n, r) => n + shown.filter((t) => !r.targets[t]?.ready).length, 0);

  async function go() {
    setBusy(true);
    setError("");
    try {
      const p = await pm.publish([...chosen], [...targets], notes);
      notifyIntentExecuted();
      onDone(p);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal size="xl" onClose={onClose} busy={busy} icon="📡" title="Publish the catalog" subtitle="One numbered release - each layer gets only the products ready for it (INT-171)"
      footer={
        <div className="flex items-center justify-end gap-3">
          {blocked > 0 && <span className="text-xs text-amber-300">{blocked} product / layer pair{blocked === 1 ? "" : "s"} held back - see why below</span>}
          <button type="button" className={btn.ghost} onClick={onClose}>Cancel</button>
          <button type="button" className={btn.primary} disabled={busy || !chosen.size || !targets.size} onClick={go}>
            {busy ? "Publishing…" : `Publish ${chosen.size} product${chosen.size === 1 ? "" : "s"}`}
          </button>
        </div>
      }>
      <div className="space-y-4">
        {error && <Notice tone="error">{error}</Notice>}
        <div className="grid gap-2 sm:grid-cols-3">
          {TARGETS.map((t) => (
            <button key={t} type="button" onClick={() => setTargets((s) => toggle(s, t))}
              className={`rounded-xl border px-3 py-2.5 text-left transition ${targets.has(t) ? "border-sky-500/50 bg-sky-500/10" : "border-slate-800 opacity-60 hover:opacity-100"}`}>
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <span className={`flex h-4 w-4 items-center justify-center rounded border text-[10px] ${targets.has(t) ? "border-sky-400 bg-sky-500 text-white" : "border-slate-600"}`}>{targets.has(t) ? "✓" : ""}</span>
                {TARGET_LABEL[t]}
              </div>
              <div className="mt-0.5 text-[11px] text-slate-500">{TARGET_HINT[t]}</div>
            </button>
          ))}
        </div>
        {eligible.length === 0 ? (
          <Notice>Nothing is approved yet - a product is published once it has been through review and approval.</Notice>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-800">
            <table className="w-full text-xs">
              <thead className="bg-slate-900/70 text-left text-[11px] uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="w-8 px-3 py-2">
                    <input type="checkbox" aria-label="All" checked={chosen.size === eligible.length}
                      onChange={(e) => setChosen(new Set(e.target.checked ? eligible.map((i) => i.name) : []))} className="accent-sky-500" />
                  </th>
                  <th className="px-3 py-2">Product</th>
                  {shown.map((t) => <th key={t} className="px-3 py-2">{TARGET_LABEL[t]}</th>)}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {eligible.map((i) => {
                  const row = rows.find((r) => r.name === i.name);
                  return (
                    <tr key={i.name} className={chosen.has(i.name) ? "" : "opacity-50"}>
                      <td className="px-3 py-2"><input type="checkbox" aria-label={i.name} checked={chosen.has(i.name)} onChange={() => setChosen((s) => toggle(s, i.name))} className="accent-sky-500" /></td>
                      <td className="px-3 py-2"><div className="font-semibold text-slate-100">{i.name}</div><div className="text-[10px] text-slate-500">{i.code}</div></td>
                      {shown.map((t) => {
                        const cell = row?.targets[t] ?? { ready: i.readiness[t].ready, blockers: i.readiness[t].blockers, state: i.sync[t].state };
                        return (
                          <td key={t} className="px-3 py-2 align-top">
                            {cell.ready ? (
                              <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${cell.state === "in_sync" ? "bg-slate-700 text-slate-300" : "bg-emerald-500/15 text-emerald-300"}`}>
                                {cell.state === "in_sync" ? "unchanged" : cell.state === "changed" ? "update" : "new"}
                              </span>
                            ) : (
                              <span className="text-[11px] text-amber-300" title={cell.blockers.join(", ")}>needs {cell.blockers.slice(0, 2).join(", ")}{cell.blockers.length > 2 ? "…" : ""}</span>
                            )}
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
        <Field label="Release notes"><textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} className={inputCls} placeholder="e.g. Festive season price plans" /></Field>
      </div>
    </Modal>
  );
}

export function PublicationsList({ pubs, onOpen }: { pubs: Publication[]; onOpen: (p: Publication) => void }) {
  if (!pubs.length) return <Notice>No catalog release yet. Approve a product and publish - CRM, Billing and Provisioning each get their own document.</Notice>;
  return (
    <ol className="relative space-y-3 border-l border-slate-800 pl-5">
      {pubs.map((p) => (
        <li key={p.id} className="relative">
          <span className={`absolute -left-[27px] top-3 h-3 w-3 rounded-full border-2 border-slate-950 ${p.status === "published" ? "bg-emerald-400" : p.status === "partial" ? "bg-amber-400" : "bg-red-400"}`} aria-hidden />
          <button type="button" onClick={() => onOpen(p)} className="w-full rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-3 text-left hover:border-sky-500/40">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-sm font-bold text-slate-100">{p.number}</span>
              <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold capitalize ${STATUS_TONE[p.status]}`}>{p.status}</span>
              <span className="text-xs text-slate-500">{when(p.created_at)}{p.published_by ? ` · ${p.published_by}` : ""}</span>
              <span className="ml-auto flex gap-1">
                {p.targets.map((t) => <span key={t} className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${STATUS_TONE[p.results[t]?.status ?? "skipped"]}`}>{TARGET_LABEL[t]}</span>)}
              </span>
            </div>
            <div className="mt-1 truncate text-xs text-slate-400">{p.items.join(" · ")}</div>
            {p.notes && <div className="mt-1 text-xs italic text-slate-500">{p.notes}</div>}
          </button>
        </li>
      ))}
    </ol>
  );
}

export function PublicationDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const [p, setP] = useState<Publication | null>(null);
  const [error, setError] = useState("");
  const [doc, setDoc] = useState<Target | null>(null);
  useEffect(() => {
    pm.publication(id).then(setP).catch((e) => setError(errorText(e)));
  }, [id]);
  return (
    <Drawer onClose={onClose} width="max-w-3xl" icon="📡" title={p ? `Catalog release ${p.number}` : "Catalog release"}
      subtitle={p ? `Version ${p.version} · ${when(p.created_at)}${p.published_by ? ` · ${p.published_by}` : ""}` : ""}>
      {error && <Notice tone="error">{error}</Notice>}
      {p && (
        <div className="space-y-3">
          {p.notes && <Notice>{p.notes}</Notice>}
          {p.targets.map((t) => {
            const r = p.results[t];
            return (
              <section key={t} className="rounded-xl border border-slate-800 bg-slate-900/40 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold text-slate-100">{TARGET_LABEL[t]}</h3>
                  <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold capitalize ${STATUS_TONE[r?.status ?? "skipped"]}`}>{r?.status}</span>
                  {r?.reference && <span className="font-mono text-[11px] text-slate-400">{r.reference}</span>}
                  <button type="button" className="ml-auto text-xs text-sky-300 hover:underline" onClick={() => setDoc(t)}>View document</button>
                </div>
                {r?.message && <p className="mt-1 text-xs text-slate-400">{r.message}</p>}
                {r?.published.length > 0 && <div className="mt-2 flex flex-wrap gap-1">{r.published.map((n) => <span key={n} className="rounded bg-emerald-500/10 px-2 py-0.5 text-[11px] text-emerald-200">✓ {n}</span>)}</div>}
                {Object.entries(r?.blocked ?? {}).map(([n, why]) => (
                  <div key={n} className="mt-1 text-[11px] text-amber-300">Held back {n}: {why.join(", ")}</div>
                ))}
              </section>
            );
          })}
        </div>
      )}
      {doc && p && (
        <Modal size="xl" onClose={() => setDoc(null)} stacked icon="📄" title={`${TARGET_LABEL[doc]} - ${p.number}`} subtitle={TARGET_HINT[doc]}>
          <pre className="max-h-[60vh] overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-300">{JSON.stringify(p.payloads?.[doc], null, 2)}</pre>
        </Modal>
      )}
    </Drawer>
  );
}

/** A compact lifecycle board: products by stage. */
export function LifecycleBoard({ items, onOpen }: { items: MasterItem[]; onOpen: (name: string) => void }) {
  const stages = ["concept", "design", "review", "approved", "launched", "retired"] as const;
  return (
    <div className="grid gap-3 overflow-x-auto md:grid-cols-3 xl:grid-cols-6">
      {stages.map((s) => {
        const rows = items.filter((i) => i.lifecycle === s);
        return (
          <section key={s} className="min-w-[12rem] rounded-xl border border-slate-800 bg-slate-900/30">
            <header className="flex items-center justify-between border-b border-slate-800/70 px-3 py-2">
              <LifecycleChip state={s} />
              <span className="text-xs tabular-nums text-slate-500">{rows.length}</span>
            </header>
            <ul className="space-y-2 p-2">
              {rows.map((i) => (
                <li key={i.name}>
                  <button type="button" onClick={() => onOpen(i.name)} className="w-full rounded-lg border border-slate-800 bg-slate-950/40 px-2.5 py-2 text-left hover:border-sky-500/40">
                    <div className="truncate text-xs font-semibold text-slate-100">{i.name}</div>
                    <div className="mt-1 flex items-center justify-between text-[10px] text-slate-500">
                      <span className="truncate">{i.code}</span>
                      <span className={i.quality >= 85 ? "text-emerald-400" : i.quality >= 60 ? "text-amber-400" : "text-red-400"}>{i.quality}%</span>
                    </div>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
