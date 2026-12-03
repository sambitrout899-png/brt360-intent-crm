import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Drawer, Modal } from "../../components/ui/Overlay";
import { notifyIntentExecuted, useWorkspace } from "../../workspace";
import {
  errorText, sync, when, type Delivery, type EntityKind, type MapRule, type Mapping, type SyncKind, type SyncOverview, type SyncPreview,
  type SyncPreviewRow, type SyncRun, type SyncSystem, type SystemBody, type Xref,
} from "./pmApi";
import { btn, Card, Field, inputCls, Notice, Stat, Tabs } from "./pmUi";

/** Catalog sync: the billing, provisioning, orchestration and inventory systems the Product Master keeps in step -
 * what each receives, its field mapping and value maps, cross-references to its records, push and reconcile
 * (INT-173 connect, INT-174 sync, INT-175 reconcile / cross-reference). */

const KIND_ICON: Record<SyncKind, string> = { billing: "💳", provisioning: "🛰️", orchestration: "🎛️", inventory: "📦" };
const ENTITY_LABEL: Record<EntityKind, string> = { product: "Products", service: "Services", resource: "Resources" };
const ACTION_TONE: Record<string, string> = {
  create: "bg-emerald-500/15 text-emerald-300", update: "bg-sky-500/15 text-sky-300", retire: "bg-red-500/10 text-red-300",
  none: "bg-slate-700 text-slate-300", blocked: "bg-amber-500/15 text-amber-300",
};
const OUTCOME_TONE: Record<string, string> = {
  created: "bg-emerald-500/15 text-emerald-300", updated: "bg-sky-500/15 text-sky-300", retired: "bg-red-500/10 text-red-300",
  sent: "bg-indigo-500/15 text-indigo-300", failed: "bg-red-500/15 text-red-300", blocked: "bg-amber-500/15 text-amber-300",
  in_sync: "bg-emerald-500/15 text-emerald-300", changed_here: "bg-sky-500/15 text-sky-300", linked: "bg-slate-700 text-slate-300",
  linked_now: "bg-emerald-500/15 text-emerald-300", match_found: "bg-indigo-500/15 text-indigo-300", only_there: "bg-amber-500/15 text-amber-300",
  missing_there: "bg-red-500/15 text-red-300", not_there: "bg-slate-700 text-slate-300",
};
const STATE_LABEL: Record<string, string> = {
  in_sync: "in step", changed_here: "changed here", linked: "linked", linked_now: "cross-referenced now", match_found: "matches by code / name",
  only_there: "only there", missing_there: "missing there", not_there: "never sent",
};
const XREF_TONE: Record<string, string> = {
  linked: "bg-emerald-500/15 text-emerald-300", sent: "bg-indigo-500/15 text-indigo-300", manual: "bg-sky-500/15 text-sky-300",
  failed: "bg-red-500/15 text-red-300", retired: "bg-slate-700 text-slate-400",
};
const RUN_TONE: Record<string, string> = {
  completed: "bg-emerald-400", partial: "bg-amber-400", failed: "bg-red-400", nothing: "bg-slate-500",
};

function Chip({ tone, children, title }: { tone: string; children: ReactNode; title?: string }) {
  return <span title={title} className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-semibold ${tone}`}>{children}</span>;
}

export default function SyncCenter({ onChanged }: { onChanged?: () => void }) {
  const ws = useWorkspace();
  const [data, setData] = useState<SyncOverview | null>(null);
  const [error, setError] = useState("");
  const [note, setNote] = useState<{ tone: "ok" | "warn" | "error"; text: string; run?: string } | null>(null);
  const [view, setView] = useState<"systems" | "xrefs" | "runs">("systems");
  const [editing, setEditing] = useState<SyncSystem | "new" | null>(null);
  const [previewing, setPreviewing] = useState<SyncSystem | null>(null);
  const [runOpen, setRunOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string>("");

  const load = useCallback(() => {
    sync.overview().then((d) => (setData(d), setError(""))).catch((e) => setError(errorText(e, "Could not load the catalog sync")));
  }, []);
  useEffect(load, [load]);

  async function act(key: string, fn: () => Promise<{ message?: string; number?: string; status?: string }>) {
    setBusy(key);
    setNote(null);
    try {
      const out = await fn();
      notifyIntentExecuted();
      setNote({ tone: out.status === "failed" ? "error" : out.status === "partial" ? "warn" : "ok", text: out.message || "Done", run: out.number });
      load();
      onChanged?.();
    } catch (e) {
      setNote({ tone: "error", text: errorText(e) });
    } finally {
      setBusy("");
    }
  }

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!data) return <div className="space-y-2">{[0, 1, 2].map((i) => <div key={i} className="h-24 animate-pulse rounded-xl bg-slate-800/50" />)}</div>;
  const k = data.kpis;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold text-slate-100">Sync &amp; cross-references</h2>
          <p className="text-xs text-slate-400">
            Billing, provisioning, orchestration and inventory systems kept in step with the catalog - only what is new, changed or retired goes,
            each record mapped to the system's fields and cross-referenced to its id there.
          </p>
        </div>
        {ws.canRun("INT-174") && data.systems.some((s) => s.is_active) && (
          <button type="button" className={btn.ghost} disabled={!!busy} onClick={() => act("all", async () => {
            const outs = [];
            for (const s of data.systems.filter((x) => x.is_active)) outs.push(await sync.run(s.code));
            const failed = outs.some((o) => o.status === "failed");
            return { message: outs.map((o) => o.message).join(" · "), status: failed ? "partial" : "completed" };
          })}>{busy === "all" ? "Syncing…" : "🔄 Sync every system"}</button>
        )}
        {ws.canRun("INT-173") && <button type="button" className={btn.primary} onClick={() => setEditing("new")}>🔌 Connect a system</button>}
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Stat label="Connected systems" value={k.systems} hint={`${k.active} switched on`} icon="🔌" />
        <Stat label="Cross-references" value={k.xrefs} hint="records linked to their id over there" icon="🧭" />
        <Stat label="Waiting to sync" value={k.pending} hint="new, changed or retired" tone={k.pending ? "text-amber-300" : "text-slate-100"} icon="🔄" />
        <Stat label="Failed" value={k.failed} hint="records whose last send failed" tone={k.failed ? "text-red-300" : "text-slate-100"} icon="⚠️" />
      </div>

      {note && (
        <Notice tone={note.tone}>
          {note.text}
          {note.run && <button type="button" className="ml-2 underline" onClick={() => setRunOpen(note.run!)}>Details</button>}
        </Notice>
      )}

      <Tabs value={view} onChange={setView} tabs={[
        { id: "systems", label: `Systems · ${data.systems.length}` }, { id: "xrefs", label: `Cross-references · ${k.xrefs}` }, { id: "runs", label: "Sync runs" },
      ]} />

      {view === "systems" && (data.systems.length === 0 ? (
        <EmptyState data={data} canConnect={ws.canRun("INT-173")} onPick={(key) => act(`tpl:${key}`, async () => {
          const out = await sync.connect({ template: key });
          return { message: `${out.system_code} connected - preview it, reconcile what it already holds, then sync`, status: "completed" };
        })} />
      ) : (
        <div className="grid gap-3 lg:grid-cols-2">
          {data.systems.map((s) => (
            <SystemCard key={s.code} s={s} busy={busy}
              canSync={ws.canRun("INT-174")} canReconcile={ws.canRun("INT-175")} canEdit={ws.canRun("INT-173")}
              onPreview={() => setPreviewing(s)} onEdit={() => setEditing(s)} onRun={() => setRunOpen(s.last_run?.number ?? null)}
              onSync={() => act(`sync:${s.code}`, () => sync.run(s.code))}
              onReconcile={() => act(`rec:${s.code}`, () => sync.reconcile(s.code))}
              onToggle={() => act(`tog:${s.code}`, async () => {
                await sync.change(s.code, { is_active: !s.is_active });
                return { message: `${s.name} switched ${s.is_active ? "off" : "on"}`, status: "completed" };
              })} />
          ))}
        </div>
      ))}
      {view === "xrefs" && <XrefTable systems={data.systems} canEdit={ws.canRun("INT-175")} onChanged={load} />}
      {view === "runs" && <RunsList runs={data.runs} onOpen={(r) => setRunOpen(r.number)} />}

      {editing && <SystemEditor data={data} system={editing === "new" ? null : editing} onClose={() => setEditing(null)}
        onSaved={(msg) => (setEditing(null), setNote({ tone: "ok", text: msg }), notifyIntentExecuted(), load())} />}
      {previewing && <PreviewModal system={previewing} onClose={() => setPreviewing(null)} />}
      {runOpen && <RunDrawer number={runOpen} onClose={() => setRunOpen(null)} />}
    </div>
  );
}

function EmptyState({ data, canConnect, onPick }: { data: SyncOverview; canConnect: boolean; onPick: (key: string) => void }) {
  return (
    <div className="space-y-3">
      <Notice>No system is connected yet. Start from a template - each one runs simulated until you point it at the real system through an Integration Hub operation.</Notice>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {data.templates.map((t) => (
          <button key={t.key} type="button" disabled={!canConnect} onClick={() => onPick(t.key)}
            className="rounded-xl border border-slate-800 bg-slate-900/40 p-4 text-left transition hover:border-sky-500/40 disabled:opacity-60">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-100"><span aria-hidden>{KIND_ICON[t.kind]}</span>{t.name}</div>
            <p className="mt-1 text-xs text-slate-400">{t.description}</p>
            <div className="mt-2 flex flex-wrap gap-1">
              {t.entities.map((e) => <Chip key={e} tone="bg-slate-800 text-slate-300">{ENTITY_LABEL[e]}</Chip>)}
              <Chip tone="bg-slate-800 text-slate-400">{t.delivery === "builtin_inventory" ? "built in" : t.delivery}</Chip>
            </div>
          </button>
        ))}
      </div>
    </div>
  );
}

function SystemCard({ s, busy, canSync, canReconcile, canEdit, onPreview, onEdit, onSync, onReconcile, onToggle, onRun }: {
  s: SyncSystem; busy: string; canSync: boolean; canReconcile: boolean; canEdit: boolean; onPreview: () => void; onEdit: () => void;
  onSync: () => void; onReconcile: () => void; onToggle: () => void; onRun: () => void;
}) {
  const pending = s.pending ? s.pending.create + s.pending.update + s.pending.retire : 0;
  const linked = Object.entries(s.xrefs).reduce((n, [st, c]) => n + (st === "failed" ? 0 : c), 0);
  const rules = Object.values(s.mapping).reduce((n, r) => n + (r?.length ?? 0), 0);
  return (
    <section className={`rounded-xl border bg-slate-900/40 ${s.is_active ? "border-slate-800" : "border-slate-800/60 opacity-70"}`}>
      <div className="flex flex-wrap items-start gap-3 border-b border-slate-800/70 px-4 py-3">
        <span className="text-2xl" aria-hidden>{KIND_ICON[s.kind]}</span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="truncate text-sm font-semibold text-slate-100">{s.name}</h3>
            <span className="font-mono text-[10px] text-slate-500">{s.code}</span>
            {!s.is_active && <Chip tone="bg-slate-700 text-slate-300">off</Chip>}
          </div>
          <div className="mt-1 flex flex-wrap gap-1">
            <Chip tone="bg-slate-800 text-slate-300">{s.kind_label}</Chip>
            <Chip tone={s.delivery === "hub" ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-800 text-slate-400"} title={s.delivery_label}>
              {s.delivery === "hub" ? `Hub · ${s.hub.push_operation}` : s.delivery === "builtin_inventory" ? "BRT 360 Inventory" : "simulated"}
            </Chip>
            <Chip tone={s.trigger === "on_publish" ? "bg-indigo-500/15 text-indigo-300" : "bg-slate-800 text-slate-400"}>{s.trigger_label}</Chip>
            {s.entities.map((e) => <Chip key={e} tone="bg-slate-800 text-slate-300">{ENTITY_LABEL[e]}</Chip>)}
            {rules > 0 && <Chip tone="bg-violet-500/15 text-violet-300">{rules} mapping rule{rules === 1 ? "" : "s"}</Chip>}
          </div>
        </div>
      </div>
      <div className="grid grid-cols-4 gap-2 px-4 py-3 text-center">
        {([
          ["New", s.pending?.create ?? 0, "text-emerald-300"], ["Changed", s.pending?.update ?? 0, "text-sky-300"],
          ["In step", s.in_step ?? 0, "text-slate-100"], ["Held back", s.blocked ?? 0, (s.blocked ?? 0) ? "text-amber-300" : "text-slate-100"],
        ] as const).map(([label, n, tone]) => (
          <div key={label}><div className={`text-lg font-bold tabular-nums ${tone}`}>{n}</div><div className="text-[10px] uppercase tracking-wide text-slate-500">{label}</div></div>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 pb-2 text-[11px] text-slate-500">
        <span><span className="font-semibold text-slate-300">{linked}</span> cross-referenced</span>
        {(s.pending?.retire ?? 0) > 0 && <span className="text-red-300">{s.pending!.retire} to retire</span>}
        {(s.xrefs.failed ?? 0) > 0 && <span className="text-red-300">{s.xrefs.failed} failed</span>}
        {(s.xrefs.sent ?? 0) > 0 && <span className="text-indigo-300">{s.xrefs.sent} waiting for the system's id</span>}
        {s.last_run && (
          <button type="button" onClick={onRun} className="ml-auto inline-flex items-center gap-1.5 hover:text-slate-300">
            <span className={`h-2 w-2 rounded-full ${RUN_TONE[s.last_run.status]}`} aria-hidden />
            {s.last_run.number} · {when(s.last_run.created_at)}
          </button>
        )}
      </div>
      <div className="flex flex-wrap gap-2 border-t border-slate-800/70 px-4 py-2.5">
        <button type="button" className={btn.ghost} onClick={onPreview}>Preview</button>
        {canSync && <button type="button" className={btn.primary} disabled={!s.is_active || !!busy} onClick={onSync}>
          {busy === `sync:${s.code}` ? "Syncing…" : pending ? `Sync ${pending}` : "Sync"}
        </button>}
        {canReconcile && <button type="button" className={btn.ghost} disabled={!s.is_active || !!busy} onClick={onReconcile}>
          {busy === `rec:${s.code}` ? "Reconciling…" : "Reconcile"}
        </button>}
        {canEdit && <>
          <button type="button" className={`${btn.ghost} ml-auto`} onClick={onEdit}>Settings &amp; mapping</button>
          <button type="button" className={btn.ghost} disabled={!!busy} onClick={onToggle}>{s.is_active ? "Switch off" : "Switch on"}</button>
        </>}
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- connect / change a system

function mapText(m?: Record<string, string>): string {
  return Object.entries(m ?? {}).map(([a, b]) => `${a}=${b}`).join("; ");
}
function textMap(t: string): Record<string, string> | undefined {
  const out: Record<string, string> = {};
  for (const pair of t.split(/[;\n]/)) {
    const i = pair.indexOf("=");
    if (i > 0 && pair.slice(0, i).trim()) out[pair.slice(0, i).trim()] = pair.slice(i + 1).trim();
  }
  return Object.keys(out).length ? out : undefined;
}
interface RuleRow { target: string; source: string; value: string; transform: string; map: string; default: string; required: boolean }
const toRows = (rules?: MapRule[]): RuleRow[] => (rules ?? []).map((r) => ({
  target: r.target, source: r.source ?? "", value: r.value == null ? "" : String(r.value), transform: r.transform ?? "", map: mapText(r.map),
  default: r.default ?? "", required: !!r.required,
}));
const toRules = (rows: RuleRow[]): MapRule[] => rows.filter((r) => r.target.trim() || r.source.trim() || r.value.trim()).map((r) => ({
  target: r.target.trim(), ...(r.source.trim() ? { source: r.source.trim() } : {}), ...(r.value.trim() ? { value: r.value.trim() } : {}),
  ...(r.transform ? { transform: r.transform } : {}), ...(textMap(r.map) ? { map: textMap(r.map) } : {}), ...(r.default.trim() ? { default: r.default.trim() } : {}),
  ...(r.required ? { required: true } : {}),
}));

function SystemEditor({ data, system, onClose, onSaved }: { data: SyncOverview; system: SyncSystem | null; onClose: () => void; onSaved: (msg: string) => void }) {
  const [template, setTemplate] = useState<string>(system ? "" : data.templates[0]?.key ?? "");
  const tpl = data.templates.find((t) => t.key === template);
  const seed = system ?? (tpl ? { ...tpl, trigger: "manual", keep_unmapped: true, hub: {}, filters: tpl.filters ?? {}, mapping: tpl.mapping ?? {}, is_active: true } : null);
  const [f, setF] = useState(() => formOf(seed));
  const [rules, setRules] = useState<Record<EntityKind, RuleRow[]>>(() => rulesOf(seed?.mapping));
  const [tab, setTab] = useState<EntityKind>(f.entities[0] ?? "product");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [tried, setTried] = useState<SyncPreview | null>(null);
  const [pick, setPick] = useState(0);

  function formOf(s: Partial<SyncSystem> | null) {
    return {
      code: s?.code ?? "", name: s?.name ?? "", kind: (s?.kind ?? "billing") as SyncKind, delivery: (s?.delivery ?? "simulated") as Delivery,
      entities: (s?.entities ?? ["product"]) as EntityKind[], trigger: (s?.trigger ?? "manual") as string, keep_unmapped: s?.keep_unmapped ?? true,
      product_lines: (s?.filters?.product_lines ?? []).join(", "), sid_types: (s?.filters?.sid_types ?? []).join(", "),
      technologies: (s?.filters?.technologies ?? []).join(", "), only_used: !!s?.filters?.only_used, description: s?.description ?? "",
      push_operation: s?.hub?.push_operation ?? "", pull_operation: s?.hub?.pull_operation ?? "", reply_id_path: s?.hub?.reply_id_path ?? "",
      pull_items_path: s?.hub?.pull_items_path ?? "", pull_id_path: s?.hub?.pull_id_path ?? "", pull_code_path: s?.hub?.pull_code_path ?? "",
    };
  }
  function rulesOf(m?: Mapping): Record<EntityKind, RuleRow[]> {
    return { product: toRows(m?.product), service: toRows(m?.service), resource: toRows(m?.resource) };
  }
  function chooseTemplate(key: string) {
    setTemplate(key);
    const t = data.templates.find((x) => x.key === key);
    if (!t) return;
    const s = { ...t, trigger: "manual" as const, keep_unmapped: true, hub: {}, filters: t.filters ?? {}, mapping: t.mapping ?? {} };
    setF(formOf(s));
    setRules(rulesOf(t.mapping));
    setTab(t.entities[0]);
    setTried(null);
  }
  const set = <K extends keyof typeof f>(key: K, v: (typeof f)[K]) => setF((s) => ({ ...s, [key]: v }));
  const mapping = (): Mapping => Object.fromEntries((["product", "service", "resource"] as EntityKind[])
    .filter((e) => f.entities.includes(e)).map((e) => [e, toRules(rules[e])]).filter(([, r]) => (r as MapRule[]).length)) as Mapping;
  const body = (): SystemBody => ({
    ...(system ? {} : template ? { template } : {}), ...(f.code && !system ? { code: f.code } : {}), name: f.name || undefined, kind: f.kind,
    delivery: f.delivery, entities: f.entities, trigger: f.trigger, keep_unmapped: f.keep_unmapped, description: f.description,
    filters: { product_lines: split(f.product_lines), sid_types: split(f.sid_types), technologies: split(f.technologies), only_used: f.only_used },
    mapping: mapping(),
    hub: f.delivery === "hub" ? { push_operation: f.push_operation, pull_operation: f.pull_operation, reply_id_path: f.reply_id_path,
      pull_items_path: f.pull_items_path, pull_id_path: f.pull_id_path, pull_code_path: f.pull_code_path } : undefined,
  });

  async function save() {
    setBusy(true);
    setError("");
    try {
      if (system) {
        const out = await sync.change(system.code, body());
        onSaved(`${system.name}: ${out.changed?.length ? out.changed.join(", ") : "saved"}`);
      } else {
        const out = await sync.connect(body());
        onSaved(`${out.system_code} connected - preview it, reconcile what it already holds, then sync`);
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  async function tryIt() {
    if (!system) return;
    setError("");
    try {
      const out = await sync.preview(system.code, mapping(), f.keep_unmapped);
      setTried(out);
      setPick(Math.max(0, out.rows.findIndex((r) => r.kind === tab)));
    } catch (e) {
      setError(errorText(e));
    }
  }
  const fieldList = tried?.fields[tab] ?? [];
  const row = tried?.rows[pick];

  return (
    <Modal size="full" onClose={onClose} busy={busy} icon={KIND_ICON[f.kind]} title={system ? `${system.name} - settings & mapping` : "Connect a system"}
      subtitle={system ? `${system.code} · changes run as INT-173` : "Billing, provisioning, orchestration or inventory - kept in step with the catalog (INT-173)"}
      footer={
        <div className="flex items-center justify-end gap-2">
          <button type="button" className={btn.ghost} onClick={onClose}>Cancel</button>
          <button type="button" className={btn.primary} disabled={busy || (!system && !template && !f.name && !f.code)} onClick={save}>
            {busy ? "Saving…" : system ? "Save" : "Connect"}
          </button>
        </div>
      }>
      <div className="space-y-4">
        {error && <Notice tone="error">{error}</Notice>}
        {!system && (
          <Field label="Start from">
            <div className="grid gap-2 sm:grid-cols-3 xl:grid-cols-6">
              {data.templates.map((t) => (
                <button key={t.key} type="button" onClick={() => chooseTemplate(t.key)}
                  className={`rounded-lg border px-2.5 py-2 text-left text-[11px] ${template === t.key ? "border-sky-500/60 bg-sky-500/10 text-sky-200" : "border-slate-700 text-slate-400 hover:text-slate-200"}`}>
                  <span className="block font-semibold">{KIND_ICON[t.kind]} {t.name}</span>
                </button>
              ))}
              <button type="button" onClick={() => (setTemplate(""), setF(formOf(null)), setRules(rulesOf()))}
                className={`rounded-lg border px-2.5 py-2 text-left text-[11px] ${!template ? "border-sky-500/60 bg-sky-500/10 text-sky-200" : "border-slate-700 text-slate-400 hover:text-slate-200"}`}>
                <span className="block font-semibold">✳️ From scratch</span>
              </button>
            </div>
          </Field>
        )}

        <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
          <Card title="The system">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Name"><input value={f.name} onChange={(e) => set("name", e.target.value)} className={inputCls} placeholder={tpl?.name ?? "e.g. Oracle BRM"} /></Field>
              <Field label="Code" hint={system ? "Fixed once connected" : "Blank = from its name"}>
                <input value={f.code} disabled={!!system} onChange={(e) => set("code", e.target.value.toUpperCase())} className={inputCls} placeholder={tpl?.code ?? "e.g. BRM"} />
              </Field>
              <Field label="Kind">
                <select value={f.kind} onChange={(e) => set("kind", e.target.value as SyncKind)} className={inputCls}>
                  {data.options.kinds.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
                </select>
              </Field>
              <Field label="When it syncs">
                <select value={f.trigger} onChange={(e) => set("trigger", e.target.value)} className={inputCls}>
                  {data.options.triggers.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
                </select>
              </Field>
              <Field label="Reached through" wide>
                <div className="grid gap-2 sm:grid-cols-3">
                  {data.options.deliveries.filter((o) => o.key !== "builtin_inventory" || f.kind === "inventory").map((o) => (
                    <button key={o.key} type="button" onClick={() => (set("delivery", o.key), o.key === "builtin_inventory" && set("entities", ["resource"]))}
                      className={`rounded-lg border px-2.5 py-2 text-left text-[11px] ${f.delivery === o.key ? "border-sky-500/60 bg-sky-500/10 text-sky-200" : "border-slate-700 text-slate-400 hover:text-slate-200"}`}>
                      {o.label}
                    </button>
                  ))}
                </div>
              </Field>
              {f.delivery === "hub" && (
                <div className="grid gap-3 rounded-lg border border-slate-800 p-3 sm:col-span-2 sm:grid-cols-2">
                  <p className="text-[11px] text-slate-500 sm:col-span-2">
                    Operations are set up in Admin → Integration Hub (URL, auth, retries, sync or queued). Each record goes as
                    {" "}<code className="text-slate-300">{"{action, entityType, externalId, code, name, document}"}</code>.
                  </p>
                  <Field label="Push operation"><input value={f.push_operation} onChange={(e) => set("push_operation", e.target.value.toUpperCase())} className={inputCls} placeholder="BRM_OFFER_SYNC" /></Field>
                  <Field label="Id in its answer"><input value={f.reply_id_path} onChange={(e) => set("reply_id_path", e.target.value)} className={inputCls} placeholder="id" /></Field>
                  <Field label="Pull operation (reconcile)"><input value={f.pull_operation} onChange={(e) => set("pull_operation", e.target.value.toUpperCase())} className={inputCls} placeholder="BRM_OFFER_LIST" /></Field>
                  <Field label="List in its answer"><input value={f.pull_items_path} onChange={(e) => set("pull_items_path", e.target.value)} className={inputCls} placeholder="items" /></Field>
                  <Field label="Id of a listed record"><input value={f.pull_id_path} onChange={(e) => set("pull_id_path", e.target.value)} className={inputCls} placeholder="id" /></Field>
                  <Field label="Code of a listed record"><input value={f.pull_code_path} onChange={(e) => set("pull_code_path", e.target.value)} className={inputCls} placeholder="code" /></Field>
                </div>
              )}
              <Field label="Records it receives" wide>
                <div className="flex flex-wrap gap-2">
                  {data.options.entities.map((o) => {
                    const on = f.entities.includes(o.key);
                    const locked = f.delivery === "builtin_inventory" && o.key !== "resource";
                    return (
                      <label key={o.key} className={`inline-flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs ${on ? "border-sky-500/50 text-sky-200" : "border-slate-700 text-slate-400"} ${locked ? "opacity-40" : ""}`}>
                        <input type="checkbox" className="accent-sky-500" disabled={locked} checked={on}
                          onChange={() => set("entities", on ? f.entities.filter((x) => x !== o.key) : [...f.entities, o.key])} />
                        {o.label}
                      </label>
                    );
                  })}
                </div>
              </Field>
              <Field label="Only product lines" hint="Blank = all"><input value={f.product_lines} onChange={(e) => set("product_lines", e.target.value)} className={inputCls} placeholder="broadband, mobile" /></Field>
              <Field label="Only SID types" hint="Blank = all"><input value={f.sid_types} onChange={(e) => set("sid_types", e.target.value)} className={inputCls} placeholder="product_offering" /></Field>
              <Field label="Only technologies" hint="Services / resources"><input value={f.technologies} onChange={(e) => set("technologies", e.target.value)} className={inputCls} placeholder="GPON, 5G" /></Field>
              <label className="mt-5 inline-flex items-center gap-2 text-xs text-slate-300">
                <input type="checkbox" className="accent-sky-500" checked={f.only_used} onChange={(e) => set("only_used", e.target.checked)} />
                Only services / resources products use
              </label>
            </div>
          </Card>

          <Card title="Field mapping" action={
            <label className="inline-flex items-center gap-2 text-[11px] text-slate-400" title="Fields no rule names go as they are">
              <input type="checkbox" className="accent-sky-500" checked={f.keep_unmapped} onChange={(e) => set("keep_unmapped", e.target.checked)} />
              Send unmapped fields
            </label>
          }>
            <div className="space-y-3">
              <p className="text-[11px] text-slate-500">
                Rules turn our document into the system's: its field name ← our field (or a fixed value), with a value map
                (<code className="text-slate-300">telecom_services_standard=GST18</code>), a transform, a default, required.
                No rules = our document as it is. Every document also carries <code className="text-slate-300">externalIds</code> - the record's ids in the other systems.
              </p>
              <div className="flex flex-wrap gap-1">
                {f.entities.map((e) => (
                  <button key={e} type="button" onClick={() => setTab(e)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold ${tab === e ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-500/40" : "text-slate-400 hover:bg-slate-800"}`}>
                    {ENTITY_LABEL[e]} <span className="opacity-60">{toRules(rules[e]).length}</span>
                  </button>
                ))}
              </div>
              <datalist id="pm-sync-fields">{fieldList.map((p) => <option key={p} value={p} />)}</datalist>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[42rem] text-xs">
                  <thead className="text-left text-[10px] uppercase tracking-wide text-slate-500">
                    <tr><th className="pb-1 pr-2">Their field</th><th className="pb-1 pr-2">From our field</th><th className="pb-1 pr-2">or fixed value</th>
                      <th className="pb-1 pr-2">Value map</th><th className="pb-1 pr-2">Transform</th><th className="pb-1 pr-2">Default</th><th className="pb-1 pr-2">Req.</th><th /></tr>
                  </thead>
                  <tbody>
                    {rules[tab].map((r, i) => {
                      const upd = (patch: Partial<RuleRow>) => setRules((s) => ({ ...s, [tab]: s[tab].map((x, j) => (j === i ? { ...x, ...patch } : x)) }));
                      return (
                        <tr key={i}>
                          <td className="py-0.5 pr-2"><input value={r.target} onChange={(e) => upd({ target: e.target.value })} className={inputCls} placeholder="taxCode" /></td>
                          <td className="py-0.5 pr-2"><input list="pm-sync-fields" value={r.source} onChange={(e) => upd({ source: e.target.value })} className={inputCls} placeholder="taxCategory" /></td>
                          <td className="py-0.5 pr-2"><input value={r.value} onChange={(e) => upd({ value: e.target.value })} className={inputCls} placeholder="BRT360" /></td>
                          <td className="py-0.5 pr-2"><input value={r.map} onChange={(e) => upd({ map: e.target.value })} className={inputCls} placeholder="ours=theirs; …" /></td>
                          <td className="py-0.5 pr-2">
                            <select value={r.transform} onChange={(e) => upd({ transform: e.target.value })} className={inputCls}>
                              <option value="">-</option>{data.options.transforms.map((t) => <option key={t}>{t}</option>)}
                            </select>
                          </td>
                          <td className="py-0.5 pr-2"><input value={r.default} onChange={(e) => upd({ default: e.target.value })} className={inputCls} /></td>
                          <td className="py-0.5 pr-2 text-center"><input type="checkbox" className="accent-sky-500" checked={r.required} onChange={(e) => upd({ required: e.target.checked })} aria-label="Required" /></td>
                          <td className="py-0.5"><button type="button" className="text-slate-500 hover:text-red-300" aria-label="Remove rule"
                            onClick={() => setRules((s) => ({ ...s, [tab]: s[tab].filter((_, j) => j !== i) }))}>✕</button></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={btn.ghost} onClick={() => setRules((s) => ({ ...s, [tab]: [...s[tab], { target: "", source: "", value: "", transform: "", map: "", default: "", required: false }] }))}>
                  ＋ Rule
                </button>
                {system ? <button type="button" className={btn.ghost} onClick={tryIt}>▶ Try the mapping</button>
                  : <span className="self-center text-[11px] text-slate-500">Connect it first, then try the mapping on real records here.</span>}
              </div>
              {tried && (
                <div className="space-y-2 rounded-lg border border-slate-800 p-3">
                  {tried.rows.length === 0 ? <p className="text-xs text-slate-500">Nothing in this system's scope yet.</p> : (
                    <>
                      <select value={pick} onChange={(e) => setPick(Number(e.target.value))} className={inputCls}>
                        {tried.rows.map((r, i) => <option key={i} value={i}>{ENTITY_LABEL[r.kind]} · {r.name} - {r.action}</option>)}
                      </select>
                      {row?.action === "blocked" && <Notice tone="warn">{row.blockers.join("; ")}</Notice>}
                      <div className="grid gap-2 md:grid-cols-2">
                        <div><div className="mb-1 text-[10px] uppercase tracking-wide text-slate-500">Ours</div>
                          <pre className="max-h-72 overflow-auto rounded bg-slate-950 p-2 text-[10px] leading-relaxed text-slate-400">{JSON.stringify(row ? tried.samples[row.kind] : null, null, 2)}</pre></div>
                        <div><div className="mb-1 text-[10px] uppercase tracking-wide text-slate-500">What {system?.code} gets</div>
                          <pre className="max-h-72 overflow-auto rounded bg-slate-950 p-2 text-[10px] leading-relaxed text-emerald-200/90">{JSON.stringify(row?.document ?? null, null, 2)}</pre></div>
                      </div>
                      <p className="text-[10px] text-slate-500">"Ours" shows the first record of that kind; the right side is the record you picked.</p>
                    </>
                  )}
                </div>
              )}
            </div>
          </Card>
        </div>
      </div>
    </Modal>
  );
}

function split(t: string): string[] {
  return t.split(",").map((x) => x.trim()).filter(Boolean);
}

// ---------------------------------------------------------------- preview, runs, cross-references

function PreviewModal({ system, onClose }: { system: SyncSystem; onClose: () => void }) {
  const [p, setP] = useState<SyncPreview | null>(null);
  const [error, setError] = useState("");
  const [doc, setDoc] = useState<SyncPreviewRow | null>(null);
  useEffect(() => {
    sync.preview(system.code).then(setP).catch((e) => setError(errorText(e)));
  }, [system.code]);
  return (
    <Modal size="xl" onClose={onClose} icon="👁️" title={`What ${system.name} would get`} subtitle="A preview - nothing is sent or saved">
      {error && <Notice tone="error">{error}</Notice>}
      {!p && !error && <p className="text-sm text-slate-500">Working it out…</p>}
      {p && (
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2 text-xs">
            {(["create", "update", "retire", "none", "blocked"] as const).map((a) => (
              <Chip key={a} tone={ACTION_TONE[a]}>{p.counts[a] ?? 0} {a === "none" ? "in step" : a === "blocked" ? "held back" : a}</Chip>
            ))}
            {p.total > p.rows.length && <span className="text-slate-500">showing {p.rows.length} of {p.total}</span>}
          </div>
          {p.rows.length === 0 ? <Notice>Nothing is in this system's scope yet - an approved product, or an active service / resource of the kinds it receives.</Notice> : (
            <div className="overflow-x-auto rounded-xl border border-slate-800">
              <table className="w-full text-xs">
                <thead className="bg-slate-900/70 text-left text-[10px] uppercase tracking-wide text-slate-500">
                  <tr><th className="px-3 py-2">Record</th><th className="px-3 py-2">Kind</th><th className="px-3 py-2">Id there</th><th className="px-3 py-2">Would</th><th /></tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {p.rows.map((r) => (
                    <tr key={`${r.kind}${r.entity_id}`}>
                      <td className="px-3 py-2"><div className="font-semibold text-slate-100">{r.name}</div><div className="font-mono text-[10px] text-slate-500">{r.code}</div></td>
                      <td className="px-3 py-2 text-slate-400">{r.kind === "service" ? r.layer.toUpperCase() : ENTITY_LABEL[r.kind]}</td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-300">{r.external_id || "-"}</td>
                      <td className="px-3 py-2">
                        <Chip tone={ACTION_TONE[r.action]}>{r.action === "none" ? "nothing - in step" : r.action === "blocked" ? "held back" : r.action}</Chip>
                        {r.blockers.length > 0 && <div className="mt-0.5 text-[10px] text-amber-300">{r.blockers.join("; ")}</div>}
                      </td>
                      <td className="px-3 py-2 text-right">{r.document && <button type="button" className="text-sky-300 hover:underline" onClick={() => setDoc(r)}>Document</button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
      {doc && (
        <Modal size="lg" stacked onClose={() => setDoc(null)} icon="📄" title={doc.name} subtitle={`As ${system.code} gets it (${doc.action})`}>
          <pre className="max-h-[60vh] overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-300">{JSON.stringify(doc.document, null, 2)}</pre>
        </Modal>
      )}
    </Modal>
  );
}

function RunsList({ runs, onOpen }: { runs: SyncRun[]; onOpen: (r: SyncRun) => void }) {
  if (!runs.length) return <Notice>No sync run yet.</Notice>;
  return (
    <ul className="space-y-2">
      {runs.map((r) => (
        <li key={r.id}>
          <button type="button" onClick={() => onOpen(r)} className="flex w-full flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-2.5 text-left hover:border-sky-500/40">
            <span className={`h-2.5 w-2.5 rounded-full ${RUN_TONE[r.status]}`} aria-hidden />
            <span className="font-mono text-xs font-bold text-slate-100">{r.number}</span>
            <Chip tone="bg-slate-800 text-slate-300">{r.kind === "push" ? "sync" : "reconcile"}</Chip>
            {r.trigger === "on_publish" && <Chip tone="bg-indigo-500/15 text-indigo-300">with a publication</Chip>}
            <span className="text-xs text-slate-300">{r.system_name}</span>
            <span className="min-w-0 flex-1 truncate text-xs text-slate-500">{r.message}</span>
            <span className="text-[11px] text-slate-500">{when(r.created_at)}{r.started_by ? ` · ${r.started_by}` : ""}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function RunDrawer({ number, onClose }: { number: string; onClose: () => void }) {
  const [r, setR] = useState<SyncRun | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("all");
  useEffect(() => {
    sync.runDetail(number).then(setR).catch((e) => setError(errorText(e)));
  }, [number]);
  const rows = (r?.results ?? []).filter((x) => filter === "all" || (x.outcome ?? x.state) === filter);
  const kinds = [...new Set((r?.results ?? []).map((x) => x.outcome ?? x.state ?? ""))];
  return (
    <Drawer onClose={onClose} width="max-w-3xl" icon="🔄" title={r ? `${r.kind === "push" ? "Sync" : "Reconciliation"} ${r.number}` : number}
      subtitle={r ? `${r.system_name} · ${when(r.created_at)}${r.started_by ? ` · ${r.started_by}` : ""}` : ""}>
      {error && <Notice tone="error">{error}</Notice>}
      {r && (
        <div className="space-y-3">
          <Notice tone={r.status === "failed" ? "error" : r.status === "partial" ? "warn" : "ok"}>{r.message}</Notice>
          <div className="flex flex-wrap gap-1.5">
            <button type="button" onClick={() => setFilter("all")} className={`rounded-full px-2.5 py-0.5 text-[11px] ${filter === "all" ? "bg-sky-500/20 text-sky-200" : "text-slate-400"}`}>All {r.results?.length ?? 0}</button>
            {kinds.map((k) => (
              <button key={k} type="button" onClick={() => setFilter(k)} className={`rounded-full px-2.5 py-0.5 text-[11px] ${filter === k ? "bg-sky-500/20 text-sky-200" : "text-slate-400"}`}>
                {STATE_LABEL[k] ?? k} {(r.results ?? []).filter((x) => (x.outcome ?? x.state) === k).length}
              </button>
            ))}
          </div>
          <div className="overflow-x-auto rounded-xl border border-slate-800">
            <table className="w-full text-xs">
              <thead className="bg-slate-900/70 text-left text-[10px] uppercase tracking-wide text-slate-500">
                <tr><th className="px-3 py-2">Record</th><th className="px-3 py-2">Id there</th><th className="px-3 py-2">Outcome</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {rows.map((x, i) => {
                  const o = x.outcome ?? x.state ?? "";
                  return (
                    <tr key={i}>
                      <td className="px-3 py-2">
                        <div className="font-semibold text-slate-100">{x.name || x.external_name || <span className="text-slate-500">(not in the catalog)</span>}</div>
                        <div className="font-mono text-[10px] text-slate-500">{x.kind ? `${x.kind} · ` : ""}{x.code || x.external_code}</div>
                      </td>
                      <td className="px-3 py-2 font-mono text-[11px] text-slate-300">{x.external_id || "-"}{x.external_code && x.code ? <div className="text-[10px] text-slate-500">{x.external_code}</div> : null}</td>
                      <td className="px-3 py-2">
                        <Chip tone={OUTCOME_TONE[o] ?? "bg-slate-800 text-slate-300"}>{STATE_LABEL[o] ?? o}</Chip>
                        {x.error && <div className="mt-0.5 text-[10px] text-red-300">{x.error}</div>}
                        {x.note && <div className="mt-0.5 text-[10px] text-slate-500">{x.note}</div>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </Drawer>
  );
}

function XrefTable({ systems, canEdit, onChanged }: { systems: SyncSystem[]; canEdit: boolean; onChanged: () => void }) {
  const [rows, setRows] = useState<Xref[] | null>(null);
  const [error, setError] = useState("");
  const [system, setSystem] = useState("");
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [form, setForm] = useState({ system: systems[0]?.code ?? "", name: "", external_id: "", external_code: "" });
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "ok" | "error"; text: string } | null>(null);

  const load = useCallback(() => {
    sync.xrefs({ system, status }).then((r) => (setRows(r), setError(""))).catch((e) => setError(errorText(e)));
  }, [system, status]);
  useEffect(load, [load]);
  const term = q.trim().toLowerCase();
  const shown = useMemo(() => (rows ?? []).filter((r) => !term || `${r.name} ${r.code} ${r.external_id} ${r.external_code}`.toLowerCase().includes(term)), [rows, term]);

  async function run(fn: () => Promise<unknown>, ok: string) {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      notifyIntentExecuted();
      setMsg({ tone: "ok", text: ok });
      load();
      onChanged();
    } catch (e) {
      setMsg({ tone: "error", text: errorText(e) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      {canEdit && systems.length > 0 && (
        <Card title="Cross-reference a record by hand" action={<span className="text-[11px] text-slate-500">INT-175 · the next sync updates it there - never a second one</span>}>
          <div className="grid gap-2 sm:grid-cols-[10rem_minmax(0,1fr)_10rem_10rem_auto]">
            <select value={form.system} onChange={(e) => setForm((s) => ({ ...s, system: e.target.value }))} className={inputCls} aria-label="System">
              {systems.map((s) => <option key={s.code} value={s.code}>{s.code}</option>)}
            </select>
            <input value={form.name} onChange={(e) => setForm((s) => ({ ...s, name: e.target.value }))} className={inputCls} placeholder="Our product, service or resource (name or code)" />
            <input value={form.external_id} onChange={(e) => setForm((s) => ({ ...s, external_id: e.target.value }))} className={inputCls} placeholder="Its id there" />
            <input value={form.external_code} onChange={(e) => setForm((s) => ({ ...s, external_code: e.target.value }))} className={inputCls} placeholder="Its code there" />
            <button type="button" className={btn.primary} disabled={busy || !form.name.trim() || !form.external_id.trim()}
              onClick={() => run(() => sync.link({ system: form.system, name: form.name.trim(), external_id: form.external_id.trim(), external_code: form.external_code.trim() }),
                `${form.name} is ${form.external_id} in ${form.system}`).then(() => setForm((s) => ({ ...s, name: "", external_id: "", external_code: "" })))}>
              Link
            </button>
          </div>
        </Card>
      )}
      {msg && <Notice tone={msg.tone}>{msg.text}</Notice>}
      <div className="flex flex-wrap gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find by name, our code, their id or code…" className={`${inputCls} min-w-[14rem] flex-1`} />
        <select value={system} onChange={(e) => setSystem(e.target.value)} className={`${inputCls} w-auto`} aria-label="System">
          <option value="">Every system</option>{systems.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value)} className={`${inputCls} w-auto`} aria-label="Status">
          <option value="">Any status</option>{["linked", "sent", "manual", "failed", "retired"].map((s) => <option key={s}>{s}</option>)}
        </select>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {!rows ? <p className="text-sm text-slate-500">Loading…</p> : shown.length === 0 ? (
        <Notice>No cross-references{system || status || term ? " match" : " yet - sync a system, or reconcile it to link what it already holds"}.</Notice>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-800">
          <table className="w-full text-xs">
            <thead className="bg-slate-900/70 text-left text-[10px] uppercase tracking-wide text-slate-500">
              <tr><th className="px-3 py-2">Ours</th><th className="px-3 py-2">System</th><th className="px-3 py-2">Theirs</th><th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Last</th>{canEdit && <th />}</tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {shown.map((x) => (
                <tr key={x.id}>
                  <td className="px-3 py-2">
                    <div className="font-semibold text-slate-100">{x.name}</div>
                    <div className="font-mono text-[10px] text-slate-500">{x.kind} · {x.code}{x.code_changed && <span className="ml-1 text-amber-300" title="Our code changed since it was linked">· code changed</span>}</div>
                  </td>
                  <td className="px-3 py-2 text-slate-300">{KIND_ICON[x.system_kind]} {x.system}</td>
                  <td className="px-3 py-2"><div className="font-mono text-[11px] text-slate-200">{x.external_id || "-"}</div>{x.external_code && <div className="font-mono text-[10px] text-slate-500">{x.external_code}</div>}</td>
                  <td className="px-3 py-2">
                    <Chip tone={XREF_TONE[x.status]}>{x.status}</Chip>
                    <span className="ml-1 text-[10px] text-slate-500">by {x.linked_by}</span>
                    {x.last_error && <div className="mt-0.5 max-w-xs text-[10px] text-red-300">{x.last_error}</div>}
                  </td>
                  <td className="px-3 py-2 text-[11px] text-slate-500">{x.last_action}{x.synced_at ? ` · ${when(x.synced_at)}` : ""}</td>
                  {canEdit && <td className="px-3 py-2 text-right">
                    <button type="button" className="text-[11px] text-slate-500 hover:text-red-300" disabled={busy}
                      onClick={() => run(() => sync.unlink(x.system, x.code || x.name, x.kind), `${x.name} unlinked from ${x.system}`)}>Unlink</button>
                  </td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
