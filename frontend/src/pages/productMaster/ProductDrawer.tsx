import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { catalogProduct, type ProductPicture } from "../../api/client";
import ProductPictureView from "../../components/products/ProductPictureView";
import { Drawer, Modal } from "../../components/ui/Overlay";
import { notifyIntentExecuted } from "../../workspace";
import {
  errorText, money, pm, TARGET_HINT, TARGET_LABEL, TARGETS, when,
  type Check, type Enrichment, type MasterItem, type Overview, type SpecNode, type Target,
} from "./pmApi";
import { btn, Card, Field, inputCls, LifecycleChip, LifecycleStepper, Notice, QualityRing, ReadinessBar, Tabs } from "./pmUi";

type Tab = "overview" | "commercial" | "billing" | "provisioning" | "ai" | "releases";

const MASTER_FIELDS: { key: keyof MasterItem; label: string; wide?: boolean; area?: boolean; placeholder?: string }[] = [
  { key: "code", label: "Product code" },
  { key: "product_line", label: "Product line", placeholder: "broadband, mobile, voip, equipment…" },
  { key: "family", label: "Family", placeholder: "e.g. Home Fibre" },
  { key: "category", label: "Category", placeholder: "Consumer / Broadband / Fibre" },
  { key: "brand", label: "Brand" },
  { key: "owner_name", label: "Product manager" },
  { key: "short_description", label: "Short description", wide: true, placeholder: "One line sales and customers see" },
  { key: "long_description", label: "Description", wide: true, area: true },
  { key: "marketing_copy", label: "Marketing copy", wide: true, area: true },
];
const BILLING_FIELDS: { key: string; label: string; options?: string[]; placeholder?: string }[] = [
  { key: "charge_code", label: "Charge code", placeholder: "RC-FIB300" },
  { key: "gl_code", label: "GL account", placeholder: "4100-Broadband Revenue" },
  { key: "tax_category", label: "Tax category", placeholder: "telecom_services_standard" },
  { key: "revenue_type", label: "Revenue type", options: ["recurring_service", "usage", "one_time", "equipment", "installation", "value_added"] },
  { key: "billing_frequency", label: "Billing frequency", options: ["monthly", "quarterly", "annual", "one_time", "per_use", "prepaid_validity"] },
  { key: "proration", label: "Proration", options: ["daily", "none"] },
  { key: "charge_type", label: "Charge type", options: ["recurring", "one_time"] },
  { key: "currency", label: "Currency", placeholder: "INR" },
];
const PROV_FIELDS: { key: string; label: string; placeholder?: string }[] = [
  { key: "service_type", label: "Service type", placeholder: "FTTH broadband, 5G FWA, Mobile prepaid" },
  { key: "fulfilment_pattern", label: "Fulfilment pattern", placeholder: "Install, activate and test" },
  { key: "activation_system", label: "Activation system", placeholder: "OSS activation, HSS / UDM" },
  { key: "lead_time_days", label: "Lead time (days)" },
];
const ASPECTS = [
  ["descriptions", "Descriptions"], ["classification", "Classification"], ["billing", "Billing data"], ["provisioning", "Provisioning data"],
  ["services", "Service decomposition"], ["review", "Data review"],
] as const;

export default function ProductDrawer({ name, overview, onClose, onChanged }: { name: string; overview: Overview | null; onClose: () => void; onChanged: () => void }) {
  const [item, setItem] = useState<MasterItem | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState("");

  const load = useCallback(() => {
    pm.item(name).then((i) => (setItem(i), setError(""))).catch((e) => setError(errorText(e, "Could not load the product")));
  }, [name]);
  useEffect(load, [load]);

  async function act(fn: () => Promise<unknown>, done: string) {
    setBusy(true);
    setError("");
    try {
      await fn();
      setToast(done);
      window.setTimeout(() => setToast(""), 3500);
      notifyIntentExecuted();
      load();
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const ai = item?.ai_fields ?? [];
  return (
    <Drawer onClose={onClose} width="max-w-4xl" busy={busy} icon="🗂️"
      title={item ? <span className="flex items-center gap-2">{item.name}<LifecycleChip state={item.lifecycle} /></span> : name}
      subtitle={item ? <span>{item.code} · {item.sid_label}{item.product_line ? ` · ${item.product_line}` : ""}{item.offering ? ` · ${money(item.offering.price)} / month` : ""}</span> : "Loading…"}>
      {!item ? (
        error ? <Notice tone="error">{error}</Notice> : <p className="text-sm text-slate-500">Loading…</p>
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-4 rounded-xl border border-slate-800 bg-gradient-to-br from-slate-900/80 to-slate-900/30 p-4">
            <QualityRing value={item.quality} size={64} />
            <div className="min-w-0 flex-1 space-y-3">
              <LifecycleStepper state={item.lifecycle} />
              <div className="grid gap-2 sm:grid-cols-3">
                {TARGETS.map((t) => (
                  <div key={t} className="min-w-0">
                    <div className="mb-1 flex items-center justify-between text-[11px]">
                      <span className="font-semibold text-slate-300">{TARGET_LABEL[t]}</span>
                      <span className={item.readiness[t].ready ? "text-emerald-400" : "text-amber-400"}>
                        {item.sync[t].state === "in_sync" ? `v${item.sync[t].version} ✓` : item.sync[t].state === "changed" ? "changed" : item.readiness[t].ready ? "ready" : `${item.readiness[t].blockers.length} to fix`}
                      </span>
                    </div>
                    <ReadinessBar item={item} target={t} />
                  </div>
                ))}
              </div>
            </div>
          </div>
          {toast && <Notice tone="ok">{toast}</Notice>}
          {error && <Notice tone="error">{error}</Notice>}
          <Tabs value={tab} onChange={setTab} tabs={[
            { id: "overview", label: "Overview" }, { id: "commercial", label: "Commercial" }, { id: "billing", label: "Billing" },
            { id: "provisioning", label: "Provisioning · SID" }, { id: "ai", label: "✨ AI assistant" }, { id: "releases", label: "Releases & history" },
          ]} />
          {tab === "overview" && <OverviewTab item={item} busy={busy} ai={ai} overview={overview} act={act} />}
          {tab === "commercial" && <CommercialTab item={item} />}
          {tab === "billing" && <BillingTab item={item} busy={busy} ai={ai} act={act} />}
          {tab === "provisioning" && <ProvisioningTab item={item} busy={busy} ai={ai} act={act} />}
          {tab === "ai" && <AiTab item={item} busy={busy} act={act} />}
          {tab === "releases" && <ReleasesTab item={item} />}
        </div>
      )}
    </Drawer>
  );
}

type Act = (fn: () => Promise<unknown>, done: string) => Promise<void>;

function useForm(initial: Record<string, string>) {
  const [values, setValues] = useState(initial);
  useEffect(() => setValues(initial), [initial]);
  const changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => (initial[k] ?? "") !== v));
  return { values, set: (k: string, v: string) => setValues((s) => ({ ...s, [k]: v })), changed, reset: () => setValues(initial) };
}

function OverviewTab({ item, busy, ai, overview, act }: { item: MasterItem; busy: boolean; ai: string[]; overview: Overview | null; act: Act }) {
  const initial = useMemo(() => ({
    ...Object.fromEntries(MASTER_FIELDS.map((f) => [f.key, String(item[f.key] ?? "")])),
    sid_type: item.sid_type, tags: item.tags.join(", "), channels: item.channels.join(", "),
    launch_date: item.launch_date ?? "", end_of_sale: item.end_of_sale ?? "",
  }), [item]);
  const form = useForm(initial);
  const [confirm, setConfirm] = useState<{ action: string; label: string } | null>(null);
  const [note, setNote] = useState("");
  const [replacement, setReplacement] = useState("");
  const locked = item.lifecycle === "retired";
  const nCh = Object.keys(form.changed).length;
  const others = (overview?.items ?? []).filter((i) => i.name !== item.name && i.offering?.status === "active").map((i) => i.name);

  return (
    <div className="space-y-4">
      <Card title="Lifecycle" action={<span className="text-[11px] text-slate-500">Each step runs INT-170 and is kept in the history</span>}>
        <div className="flex flex-wrap gap-2">
          {item.actions.length === 0 && <span className="text-xs text-slate-500">Retired - its record is kept as it was.</span>}
          {item.actions.map((a) => (
            <button key={a.action} type="button" disabled={busy} onClick={() => (setNote(""), setConfirm(a))}
              className={a.action === "retire" ? btn.danger : a.action === "approve" || a.action === "launch" ? btn.primary : btn.ghost}>
              {a.label}
            </button>
          ))}
        </div>
      </Card>
      <Card title="Master data" action={nCh ? <span className="text-[11px] text-amber-300">{nCh} unsaved change{nCh > 1 ? "s" : ""}</span> : null}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="SID type">
            <select disabled={locked} value={form.values.sid_type} onChange={(e) => form.set("sid_type", e.target.value)} className={inputCls}>
              {(overview?.options.sid_types ?? [{ key: item.sid_type, label: item.sid_label }]).map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
            </select>
          </Field>
          {MASTER_FIELDS.map((f) => (
            <Field key={f.key} wide={f.wide} label={f.label}>
              {f.area ? (
                <textarea disabled={locked} rows={3} value={form.values[f.key]} placeholder={f.placeholder} onChange={(e) => form.set(f.key, e.target.value)} className={inputCls} />
              ) : (
                <input disabled={locked} value={form.values[f.key]} placeholder={f.placeholder} onChange={(e) => form.set(f.key, e.target.value)} className={inputCls} />
              )}
              {ai.includes(String(f.key)) && <span className="mt-1 inline-block text-[10px] text-violet-300">✨ written by the AI model{item.provenance?.[String(f.key)]?.model ? ` (${item.provenance[String(f.key)].model})` : ""}</span>}
            </Field>
          ))}
          <Field label="Tags" hint="Separated by commas"><input disabled={locked} value={form.values.tags} onChange={(e) => form.set("tags", e.target.value)} className={inputCls} /></Field>
          <Field label="Sales channels" hint={(overview?.options.channels ?? []).join(", ")}>
            <input disabled={locked} value={form.values.channels} onChange={(e) => form.set("channels", e.target.value)} className={inputCls} />
          </Field>
          <Field label="Launch date"><input disabled={locked} type="date" value={form.values.launch_date} onChange={(e) => form.set("launch_date", e.target.value)} className={inputCls} /></Field>
          <Field label="End of sale"><input disabled={locked} type="date" value={form.values.end_of_sale} onChange={(e) => form.set("end_of_sale", e.target.value)} className={inputCls} /></Field>
        </div>
        {!locked && (
          <div className="mt-4 flex justify-end gap-2">
            <button type="button" className={btn.ghost} disabled={!nCh || busy} onClick={form.reset}>Undo</button>
            <button type="button" className={btn.primary} disabled={!nCh || busy}
              onClick={() => act(() => pm.update(item.name, form.changed), "Master data saved (INT-166)")}>
              Save master data
            </button>
          </div>
        )}
      </Card>
      {confirm && (
        <Modal size="sm" onClose={() => setConfirm(null)} busy={busy} icon="🚦" title={`${confirm.label} - ${item.name}`}
          subtitle={confirm.action === "approve" ? "Approved products can be published to CRM, Billing and Provisioning." : undefined}
          footer={
            <div className="flex justify-end gap-2">
              <button type="button" className={btn.ghost} onClick={() => setConfirm(null)}>Cancel</button>
              <button type="button" className={confirm.action === "retire" ? btn.danger : btn.primary} disabled={busy || (confirm.action === "reject" && !note.trim())}
                onClick={() => act(() => pm.lifecycle(item.name, confirm.action, note, replacement || undefined), `${confirm.label}: done`).then(() => setConfirm(null))}>
                {confirm.label}
              </button>
            </div>
          }>
          <div className="space-y-3">
            {confirm.action === "retire" && item.offering?.status === "active" && (
              <Field label="Customers move to">
                <select value={replacement} onChange={(e) => setReplacement(e.target.value)} className={inputCls}>
                  <option value="">Choose the replacement…</option>
                  {others.map((o) => <option key={o}>{o}</option>)}
                </select>
              </Field>
            )}
            <Field label={confirm.action === "reject" ? "Why does it go back? (required)" : "Note"}>
              <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} className={inputCls} />
            </Field>
          </div>
        </Modal>
      )}
    </div>
  );
}

function CommercialTab({ item }: { item: MasterItem }) {
  const [p, setP] = useState<ProductPicture | null>(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    if (!item.offering) return;
    catalogProduct(item.name).then(setP).catch((e) => setErr(errorText(e)));
  }, [item.name, item.offering]);
  useEffect(load, [load]);
  if (!item.offering) {
    return <Notice>{item.name} is a {item.sid_label.toLowerCase()} - offerings that include it carry the prices. Give a product a list price to sell it on its own.</Notice>;
  }
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-4">
        <MiniStat label="List price" value={`${money(item.offering.price)} / mo`} />
        <MiniStat label="Segment" value={item.offering.segment} />
        <MiniStat label="Catalog version" value={`v${item.offering.version}`} />
        <MiniStat label="Sales status" value={item.offering.status} />
      </div>
      {err && <Notice tone="error">{err}</Notice>}
      {p ? <div className="rounded-xl border border-slate-800 p-4"><ProductPictureView p={p} onChanged={load} /></div> : !err && <p className="text-xs text-slate-500">Loading…</p>}
    </div>
  );
}

function MiniStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900/50 px-3 py-2">
      <div className="text-[10px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="mt-0.5 truncate text-sm font-semibold capitalize text-slate-100">{value}</div>
    </div>
  );
}

function Checklist({ checks }: { checks: Check[] }) {
  return (
    <ul className="space-y-1.5">
      {checks.map((c) => (
        <li key={c.key} className="flex items-start gap-2 text-xs">
          <span className={`mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full text-[9px] font-bold ${
            c.ok ? "bg-emerald-500/20 text-emerald-300" : c.severity === "blocker" ? "bg-red-500/20 text-red-300" : "bg-amber-500/20 text-amber-300"}`}>
            {c.ok ? "✓" : c.severity === "blocker" ? "!" : "·"}
          </span>
          <span className="min-w-0">
            <span className={c.ok ? "text-slate-300" : "text-slate-100"}>{c.label}</span>
            {!c.ok && c.fix && <span className="block text-[11px] text-slate-500">{c.fix}</span>}
          </span>
        </li>
      ))}
    </ul>
  );
}

function DataForm({ item, busy, ai, act, fields, store, title }: {
  item: MasterItem; busy: boolean; ai: string[]; act: Act; title: string;
  fields: { key: string; label: string; options?: string[]; placeholder?: string }[]; store: Record<string, string | number>;
}) {
  const initial = useMemo(() => Object.fromEntries(fields.map((f) => [f.key, String(store[f.key] ?? "")])), [fields, store]);
  const form = useForm(initial);
  const locked = item.lifecycle === "retired";
  const nCh = Object.keys(form.changed).length;
  return (
    <Card title={title}>
      <div className="grid gap-3 sm:grid-cols-2">
        {fields.map((f) => (
          <Field key={f.key} label={f.label}>
            {f.options ? (
              <select disabled={locked} value={form.values[f.key]} onChange={(e) => form.set(f.key, e.target.value)} className={inputCls}>
                <option value="">-</option>
                {f.options.map((o) => <option key={o} value={o}>{o.replace(/_/g, " ")}</option>)}
              </select>
            ) : (
              <input disabled={locked} value={form.values[f.key]} placeholder={f.placeholder} onChange={(e) => form.set(f.key, e.target.value)} className={inputCls} />
            )}
            {ai.includes(f.key) && <span className="mt-1 inline-block text-[10px] text-violet-300">✨ AI</span>}
          </Field>
        ))}
      </div>
      {!locked && (
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className={btn.ghost} disabled={!nCh || busy} onClick={form.reset}>Undo</button>
          <button type="button" className={btn.primary} disabled={!nCh || busy} onClick={() => act(() => pm.update(item.name, form.changed), `${title} saved (INT-166)`)}>Save</button>
        </div>
      )}
    </Card>
  );
}

function BillingTab({ item, busy, ai, act }: { item: MasterItem; busy: boolean; ai: string[]; act: Act }) {
  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_16rem]">
      <DataForm item={item} busy={busy} ai={ai} act={act} title="Billing data" fields={BILLING_FIELDS} store={item.billing} />
      <Card title={<span>Billing readiness <span className="block text-[10px] font-normal text-slate-500">{TARGET_HINT.billing}</span></span>}>
        <Checklist checks={item.checks?.billing ?? []} />
      </Card>
    </div>
  );
}

function SpecTree({ nodes, depth = 0 }: { nodes: SpecNode[]; depth?: number }) {
  const tone = { cfs: "border-sky-500/40 bg-sky-500/10 text-sky-200", rfs: "border-indigo-500/40 bg-indigo-500/10 text-indigo-200", resource: "border-emerald-500/40 bg-emerald-500/10 text-emerald-200" };
  const tag = { cfs: "CFS", rfs: "RFS", resource: "RES" };
  return (
    <ul className={depth ? "ml-5 border-l border-slate-800 pl-4" : ""}>
      {nodes.map((n) => (
        <li key={`${n.layer}-${n.id}-${n.link_id}`} className="relative py-1.5">
          {depth > 0 && <span className="absolute -left-4 top-1/2 h-px w-3 bg-slate-800" aria-hidden />}
          <div className={`inline-flex max-w-full items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs ${tone[n.layer]}`}>
            <span className="rounded bg-black/20 px-1 py-px text-[9px] font-bold tracking-wide">{tag[n.layer]}</span>
            <span className="truncate font-semibold">{n.name}</span>
            {(n.technology || n.system) && <span className="hidden truncate text-[10px] opacity-70 sm:inline">{[n.technology, n.system].filter(Boolean).join(" · ")}</span>}
            {(n.min_qty !== 1 || n.max_qty !== 1) && <span className="text-[10px] opacity-70">{n.min_qty}..{n.max_qty}</span>}
            {n.condition && <span className="text-[10px] italic opacity-70">if {n.condition}</span>}
          </div>
          {n.children && n.children.length > 0 && <SpecTree nodes={n.children} depth={depth + 1} />}
          {n.layer !== "resource" && (!n.children || n.children.length === 0) && (
            <div className="ml-5 mt-1 text-[11px] text-amber-300">No {n.layer === "cfs" ? "resource facing service" : "resources"} yet - add them in the Service catalog</div>
          )}
        </li>
      ))}
    </ul>
  );
}

function ProvisioningTab({ item, busy, ai, act }: { item: MasterItem; busy: boolean; ai: string[]; act: Act }) {
  const [specs, setSpecs] = useState<SpecNode[]>([]);
  const [pick, setPick] = useState("");
  const [condition, setCondition] = useState("");
  useEffect(() => {
    pm.services().then((s) => setSpecs(s.specs.filter((x) => x.layer === "cfs"))).catch(() => setSpecs([]));
  }, [item]);
  const mapped = new Set(item.services.map((s) => s.toLowerCase()));
  const options = specs.filter((s) => !mapped.has(s.name.toLowerCase()));
  const suggested = (item.suggested_services ?? []).filter((s) => !mapped.has(s.toLowerCase()));
  const locked = item.lifecycle === "retired";
  return (
    <div className="space-y-4">
      <Card title={<span>Decomposition <span className="block text-[10px] font-normal text-slate-500">Product → customer facing service → resource facing service → resource (TM Forum SID)</span></span>}>
        <div className="mb-3 inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs font-semibold text-slate-100">
          <span className="rounded bg-slate-700 px-1 py-px text-[9px] font-bold">PRODUCT</span>{item.name}
        </div>
        {item.tree && item.tree.length ? <SpecTree nodes={item.tree} depth={1} /> : <p className="text-xs text-slate-500">Not mapped to any service yet.</p>}
        {item.tree && item.tree.length > 0 && !locked && (
          <div className="mt-3 flex flex-wrap gap-2">
            {item.tree.map((n) => (
              <button key={n.id} type="button" disabled={busy} className="rounded-full border border-slate-700 px-2 py-0.5 text-[11px] text-slate-400 hover:border-red-500/40 hover:text-red-300"
                onClick={() => act(() => pm.mapService(item.name, n.name, { unmap: true }), `${n.name} removed from ${item.name}`)}>
                × {n.name}
              </button>
            ))}
          </div>
        )}
        {!locked && (
          <div className="mt-4 space-y-2 border-t border-slate-800 pt-4">
            {suggested.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-slate-500">Usually realised by:</span>
                {suggested.map((s) => (
                  <button key={s} type="button" disabled={busy || !specs.some((x) => x.name === s)} title={specs.some((x) => x.name === s) ? "" : "Load the SID starter library first (Service catalog)"}
                    className="rounded-full bg-sky-500/15 px-2.5 py-1 font-semibold text-sky-300 hover:bg-sky-500/25 disabled:opacity-40"
                    onClick={() => act(() => pm.mapService(item.name, s), `${item.name} is realised by ${s}`)}>
                    + {s}
                  </button>
                ))}
              </div>
            )}
            <div className="flex flex-wrap gap-2">
              <select value={pick} onChange={(e) => setPick(e.target.value)} className={`${inputCls} max-w-xs`}>
                <option value="">Map to a customer facing service…</option>
                {options.map((s) => <option key={s.id}>{s.name}</option>)}
              </select>
              <input value={condition} onChange={(e) => setCondition(e.target.value)} placeholder="Only when… (optional)" className={`${inputCls} max-w-xs`} />
              <button type="button" className={btn.primary} disabled={!pick || busy}
                onClick={() => act(() => pm.mapService(item.name, pick, { condition }), `${item.name} is realised by ${pick}`).then(() => (setPick(""), setCondition("")))}>
                Map
              </button>
            </div>
          </div>
        )}
      </Card>
      <div className="grid gap-4 lg:grid-cols-[1fr_16rem]">
        <DataForm item={item} busy={busy} ai={ai} act={act} title="Provisioning data" fields={PROV_FIELDS} store={item.provisioning} />
        <Card title={<span>Provisioning readiness <span className="block text-[10px] font-normal text-slate-500">{TARGET_HINT.provisioning}</span></span>}>
          <Checklist checks={item.checks?.provisioning ?? []} />
        </Card>
      </div>
    </div>
  );
}

function AiTab({ item, busy, act }: { item: MasterItem; busy: boolean; act: Act }) {
  const [aspects, setAspects] = useState<string[]>(ASPECTS.map(([k]) => k));
  const [result, setResult] = useState<Enrichment | null>(null);
  const [thinking, setThinking] = useState(false);
  const [err, setErr] = useState("");
  const [keep, setKeep] = useState<Record<string, boolean>>({});
  const [keepSvc, setKeepSvc] = useState<Record<string, boolean>>({});

  async function ask() {
    setThinking(true);
    setErr("");
    setResult(null);
    try {
      const r = await pm.enrich(item.name, aspects);
      setResult(r);
      setKeep(Object.fromEntries(r.proposals.map((p) => [p.field, p.fills_gap])));
      setKeepSvc(Object.fromEntries(r.services.map((s) => [s.cfs, !s.mapped])));
    } catch (e) {
      setErr(errorText(e, "The AI assistant could not answer"));
    } finally {
      setThinking(false);
    }
  }
  const chosen = result ? result.proposals.filter((p) => keep[p.field]) : [];
  const chosenSvc = result ? result.services.filter((s) => keepSvc[s.cfs] && !s.mapped) : [];
  const locked = item.lifecycle === "retired";

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-violet-500/30 bg-gradient-to-br from-violet-500/10 via-slate-900/40 to-sky-500/10 p-4">
        <div className="flex flex-wrap items-start gap-3">
          <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500/20 text-xl" aria-hidden>✨</span>
          <div className="min-w-0 flex-1">
            <h3 className="text-sm font-semibold text-slate-100">Product data steward</h3>
            <p className="mt-0.5 text-xs text-slate-400">
              The AI model reads {item.name} - its price, model, bundle and data - and proposes what is missing or could be better, with its
              reasons. Nothing is saved until you accept it; every accepted value remembers it came from the AI.
            </p>
          </div>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {ASPECTS.map(([k, label]) => {
            const on = aspects.includes(k);
            return (
              <button key={k} type="button" onClick={() => setAspects((a) => (on ? a.filter((x) => x !== k) : [...a, k]))}
                className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ring-1 ring-inset transition ${on ? "bg-violet-500/20 text-violet-200 ring-violet-400/40" : "text-slate-400 ring-slate-700 hover:text-slate-200"}`}>
                {on ? "✓ " : ""}{label}
              </button>
            );
          })}
          <button type="button" className={`${btn.ai} ml-auto`} disabled={thinking || !aspects.length || locked} onClick={ask}>
            {thinking ? "Thinking…" : result ? "Ask again" : "Propose"}
          </button>
        </div>
      </div>
      {thinking && (
        <div className="space-y-2" aria-live="polite">
          {[0, 1, 2].map((i) => <div key={i} className="h-12 animate-pulse rounded-lg bg-slate-800/60" />)}
        </div>
      )}
      {err && <Notice tone="error">{err}</Notice>}
      {result && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className={`rounded-full px-2 py-0.5 font-semibold ${result.source === "ai" ? "bg-violet-500/20 text-violet-200" : "bg-slate-700 text-slate-200"}`}>
              {result.source === "ai" ? `AI · ${result.model}` : "Standard rules"}
            </span>
            {result.summary && <span className="text-slate-300">{result.summary}</span>}
          </div>
          {result.note && <Notice tone="warn">{result.note}</Notice>}
          {result.findings.length > 0 && (
            <Card title="Review findings">
              <ul className="space-y-2">
                {result.findings.map((f, i) => (
                  <li key={i} className="flex gap-2 text-xs">
                    <span className={`h-fit rounded px-1.5 py-px text-[10px] font-bold uppercase ${f.severity === "high" ? "bg-red-500/20 text-red-300" : f.severity === "medium" ? "bg-amber-500/20 text-amber-300" : "bg-slate-700 text-slate-300"}`}>{f.severity}</span>
                    <span><span className="text-slate-100">{f.text}</span>{f.fix && <span className="block text-slate-500">→ {f.fix}</span>}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <Card title={`Proposed values (${result.proposals.length})`}
            action={result.proposals.length > 0 && (
              <span className="flex gap-2 text-[11px]">
                <button type="button" className="text-sky-300 hover:underline" onClick={() => setKeep(Object.fromEntries(result.proposals.map((p) => [p.field, true])))}>All</button>
                <button type="button" className="text-slate-400 hover:underline" onClick={() => setKeep({})}>None</button>
              </span>
            )}>
            {result.proposals.length === 0 ? <p className="text-xs text-slate-500">Nothing to change - the record already says this.</p> : (
              <ul className="divide-y divide-slate-800/70">
                {result.proposals.map((p) => (
                  <li key={p.field} className="flex gap-3 py-2.5">
                    <input type="checkbox" aria-label={`Accept ${p.label}`} checked={!!keep[p.field]} onChange={(e) => setKeep((k) => ({ ...k, [p.field]: e.target.checked }))}
                      className="mt-1 h-4 w-4 shrink-0 accent-violet-500" />
                    <div className="min-w-0 flex-1 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-slate-100">{p.label}</span>
                        {p.fills_gap ? <span className="rounded bg-emerald-500/15 px-1.5 text-[10px] text-emerald-300">fills a gap</span>
                          : <span className="rounded bg-amber-500/15 px-1.5 text-[10px] text-amber-300">replaces</span>}
                      </div>
                      {p.current && <div className="mt-1 text-slate-500 line-through decoration-slate-600">{p.current}</div>}
                      <div className="mt-0.5 whitespace-pre-wrap text-slate-200">{p.proposed}</div>
                      {p.reason && <div className="mt-0.5 italic text-slate-500">{p.reason}</div>}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {result.services.length > 0 && (
            <Card title="Proposed decomposition">
              <ul className="space-y-2">
                {result.services.map((s) => (
                  <li key={s.cfs} className="flex gap-3 text-xs">
                    <input type="checkbox" aria-label={`Map ${s.cfs}`} disabled={s.mapped} checked={s.mapped || !!keepSvc[s.cfs]}
                      onChange={(e) => setKeepSvc((k) => ({ ...k, [s.cfs]: e.target.checked }))} className="mt-1 h-4 w-4 shrink-0 accent-violet-500" />
                    <div className="min-w-0">
                      <div className="font-semibold text-sky-200">{s.cfs}
                        {s.mapped ? <span className="ml-2 text-[10px] text-slate-500">already mapped</span> : !s.exists && <span className="ml-2 rounded bg-violet-500/15 px-1 text-[10px] text-violet-300">new service</span>}
                      </div>
                      {s.rfs.map((r) => (
                        <div key={r.name} className="ml-3 text-slate-400">↳ <span className="text-indigo-200">{r.name}</span>
                          {r.resources.length > 0 && <span className="text-slate-500"> · {r.resources.join(", ")}</span>}
                        </div>
                      ))}
                      {s.reason && <div className="italic text-slate-500">{s.reason}</div>}
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <div className="sticky bottom-0 flex items-center justify-end gap-3 rounded-xl border border-slate-800 bg-slate-950/90 px-4 py-3 backdrop-blur">
            <span className="text-xs text-slate-400">{chosen.length} value{chosen.length === 1 ? "" : "s"}{chosenSvc.length ? ` · ${chosenSvc.length} service${chosenSvc.length === 1 ? "" : "s"}` : ""} selected</span>
            <button type="button" className={btn.ai} disabled={busy || (!chosen.length && !chosenSvc.length)}
              onClick={() => act(() => pm.apply(item.name, {
                values: Object.fromEntries(chosen.map((p) => [p.field, p.proposed])), services: chosenSvc,
                reasons: Object.fromEntries(chosen.map((p) => [p.field, p.reason])), source: result.source, model: result.model,
              }), "Accepted proposals written (INT-167)").then(() => setResult(null))}>
              Accept selected
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function ReleasesTab({ item }: { item: MasterItem }) {
  const [doc, setDoc] = useState<Target | null>(null);
  return (
    <div className="space-y-4">
      <Card title="What each layer receives" action={<span className="text-[11px] text-slate-500">The document the next publication sends</span>}>
        <div className="grid gap-2 sm:grid-cols-3">
          {TARGETS.map((t) => (
            <button key={t} type="button" onClick={() => setDoc(t)} className="rounded-lg border border-slate-800 px-3 py-2 text-left hover:border-sky-500/40 hover:bg-slate-800/40">
              <div className="text-xs font-semibold text-slate-100">{TARGET_LABEL[t]}</div>
              <div className="text-[11px] text-slate-500">{TARGET_HINT[t]}</div>
              <div className="mt-1 text-[11px] text-slate-400">{item.sync[t].state === "never" ? "Never published" : `Last v${item.sync[t].version} · ${when(item.sync[t].published_at)}`}</div>
            </button>
          ))}
        </div>
      </Card>
      <Card title="Cross-references" action={<span className="text-[11px] text-slate-500">Its id in each connected system · Catalog → Sync</span>}>
        {(item.xrefs ?? []).length === 0 ? <p className="text-xs text-slate-500">Not linked to any connected system yet.</p> : (
          <ul className="divide-y divide-slate-800/70">
            {(item.xrefs ?? []).map((x) => (
              <li key={x.id} className="flex flex-wrap items-center gap-2 py-2 text-xs">
                <span className="font-semibold text-slate-100">{x.system_name}</span>
                <span className="font-mono text-slate-300">{x.external_id || "-"}</span>
                {x.external_code && <span className="font-mono text-[10px] text-slate-500">{x.external_code}</span>}
                <span className={`ml-auto rounded px-1.5 py-px text-[10px] font-semibold ${x.status === "failed" ? "bg-red-500/15 text-red-300" : x.status === "linked" ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-700 text-slate-300"}`}
                  title={x.last_error || undefined}>{x.status}</span>
                <span className="text-[10px] text-slate-500">{x.synced_at ? when(x.synced_at) : ""}</span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Publications">
        {(item.publications ?? []).length === 0 ? <p className="text-xs text-slate-500">Not published yet.</p> : (
          <ul className="divide-y divide-slate-800/70">
            {(item.publications ?? []).map((p) => (
              <li key={p.id} className="flex flex-wrap items-center gap-2 py-2 text-xs">
                <span className="font-mono font-semibold text-slate-100">{p.number}</span>
                <span className="text-slate-500">{when(p.created_at)}{p.published_by ? ` · ${p.published_by}` : ""}</span>
                <span className="ml-auto flex gap-1">
                  {p.targets.map((t) => {
                    const r = p.results[t];
                    const mine = r?.published.includes(item.name);
                    return <span key={t} className={`rounded px-1.5 py-px text-[10px] font-semibold ${mine ? "bg-emerald-500/15 text-emerald-300" : r?.blocked[item.name] ? "bg-amber-500/15 text-amber-300" : "bg-red-500/15 text-red-300"}`}>{TARGET_LABEL[t]}</span>;
                  })}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Lifecycle history">
        <ol className="relative ml-2 border-l border-slate-800">
          {[...(item.history ?? [])].reverse().map((h, i) => (
            <li key={i} className="mb-3 ml-4">
              <span className="absolute -left-1.5 mt-1 h-3 w-3 rounded-full border-2 border-slate-950 bg-sky-400" aria-hidden />
              <div className="text-xs text-slate-100"><span className="font-semibold capitalize">{h.action.replace(/_/g, " ")}</span>{h.from ? ` · ${h.from} → ${h.to}` : ` · ${h.to}`}</div>
              <div className="text-[11px] text-slate-500">{when(h.at)}{h.by ? ` · ${h.by}` : ""}</div>
              {h.note && <div className="mt-0.5 text-[11px] italic text-slate-400">“{h.note}”</div>}
            </li>
          ))}
        </ol>
      </Card>
      {item.provenance && Object.keys(item.provenance).length > 0 && (
        <Card title="Where the data came from">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
            {Object.entries(item.provenance).map(([field, p]) => (
              <Fragment key={field}>
                <dt className="text-slate-400">{field.replace(/_/g, " ")}</dt>
                <dd className="text-slate-300">
                  <span className={`mr-2 rounded px-1 text-[10px] font-bold uppercase ${p.by === "ai" ? "bg-violet-500/20 text-violet-300" : p.by === "rules" ? "bg-sky-500/15 text-sky-300" : "bg-slate-700 text-slate-300"}`}>{p.by}</span>
                  {when(p.at)}{p.who ? ` · ${p.who}` : ""}{p.model ? ` · ${p.model}` : ""}
                </dd>
              </Fragment>
            ))}
          </dl>
        </Card>
      )}
      {doc && (
        <Modal size="xl" onClose={() => setDoc(null)} icon="📄" title={`${TARGET_LABEL[doc]} document - ${item.name}`} subtitle={TARGET_HINT[doc]}>
          <pre className="max-h-[60vh] overflow-auto rounded-lg bg-slate-950 p-3 text-[11px] leading-relaxed text-slate-300">{JSON.stringify(item.payloads?.[doc], null, 2)}</pre>
        </Modal>
      )}
    </div>
  );
}
