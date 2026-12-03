import { useCallback, useEffect, useMemo, useState } from "react";
import { Modal } from "../components/ui/Overlay";
import { useIntentRefresh, useWorkspace } from "../workspace";
import { errorText, LIFECYCLE, LIFECYCLE_LABEL, money, pm, TARGET_LABEL, TARGETS, type Lifecycle, type Overview, type Publication } from "./productMaster/pmApi";
import { btn, Field, inputCls, LifecycleChip, Notice, QualityRing, Stat, SyncDots, Tabs } from "./productMaster/pmUi";
import ProductDrawer from "./productMaster/ProductDrawer";
import ServiceCatalog from "./productMaster/ServiceCatalog";
import { LifecycleBoard, PublicationDrawer, PublicationsList, PublishModal } from "./productMaster/Publishing";
import SyncCenter from "./productMaster/SyncCenter";

type View = "products" | "board" | "services" | "releases" | "sync";

/** The Product Master: one governed, SID-based record of every product - its master, billing and provisioning data, its
 * CFS / RFS / resource decomposition and lifecycle - published as numbered catalog releases to CRM, Billing and
 * Provisioning, with an AI data steward. Every change runs as an intent (INT-166..172). */
export default function CatalogPage() {
  const ws = useWorkspace();
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [view, setView] = useState<View>("products");
  const [open, setOpen] = useState<string | null>(null);
  const [pubOpen, setPubOpen] = useState<number | null>(null);
  const [publishing, setPublishing] = useState(false);
  const [creating, setCreating] = useState(false);
  const [done, setDone] = useState<Publication | null>(null);
  const [q, setQ] = useState("");
  const [stage, setStage] = useState<Lifecycle | "all" | "live">("live");
  const [sid, setSid] = useState("all");

  const load = useCallback(() => {
    pm.overview().then((d) => (setData(d), setError(""))).catch((e) => setError(errorText(e, "Could not load the Product Master")));
  }, []);
  useEffect(load, [load]);
  useIntentRefresh(load);

  const term = q.trim().toLowerCase();
  const items = useMemo(() => (data?.items ?? []).filter((i) =>
    (!term || `${i.name} ${i.code} ${i.product_line} ${i.category} ${i.tags.join(" ")}`.toLowerCase().includes(term))
    && (stage === "all" || (stage === "live" ? i.lifecycle !== "retired" : i.lifecycle === stage))
    && (sid === "all" || i.sid_type === sid)), [data, term, stage, sid]);
  const k = data?.kpis;

  return (
    <div className="page space-y-6">
      <header className="relative overflow-hidden rounded-2xl border border-slate-800 bg-gradient-to-br from-sky-500/10 via-slate-900/60 to-violet-500/10 px-5 py-5">
        <div className="flex flex-wrap items-end gap-4">
          <div className="min-w-0 flex-1">
            <div className="text-[11px] font-semibold uppercase tracking-[0.18em] text-sky-300">Product Master · TM Forum SID</div>
            <h1 className="mt-1 text-2xl font-bold text-slate-100">Product Catalog</h1>
            <p className="mt-1 max-w-2xl text-sm text-slate-400">
              One governed record of every product - designed, reviewed and published as numbered releases to CRM, Billing and Provisioning,
              each layer getting only what is ready for it.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            {ws.canRun("INT-166") && <button type="button" className={btn.ghost} onClick={() => setCreating(true)}>＋ New product</button>}
            {ws.openProductModeller && <button type="button" className={btn.ghost} onClick={() => ws.openProductModeller?.()}>Product Modeller</button>}
            {ws.canRun("INT-171") && <button type="button" className={btn.primary} disabled={!data} onClick={() => setPublishing(true)}>📡 Publish catalog</button>}
          </div>
        </div>
        {k && (
          <div className="mt-5 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Products" value={k.products} hint={`${k.launched} launched · ${k.in_design} in design`} icon="🗂️" />
            <Stat label="In review" value={k.in_review} hint="waiting for approval" tone={k.in_review ? "text-amber-300" : "text-slate-100"} icon="🚦" />
            <Stat label="Data quality" value={`${k.quality}%`} hint="average of live products" tone={k.quality >= 85 ? "text-emerald-300" : k.quality >= 60 ? "text-amber-300" : "text-red-300"} icon="🩺" />
            <Stat label="Out of sync" value={k.out_of_sync} hint="changed since published" tone={k.out_of_sync ? "text-amber-300" : "text-slate-100"} icon="🔄" />
            <Stat label="Catalog release" value={k.catalog_version ? `v${k.catalog_version}` : "-"} hint={data?.publications[0]?.number ?? "never published"} icon="📡" />
            <Stat label="Services" value={(k.services.cfs ?? 0) + (k.services.rfs ?? 0) + (k.services.resource ?? 0)}
              hint={`${k.services.cfs ?? 0} CFS · ${k.services.rfs ?? 0} RFS · ${k.services.resource ?? 0} resources`} icon="🧱" />
          </div>
        )}
        {k && (
          <div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-xs text-slate-400">
            {TARGETS.map((t) => <span key={t}><span className="font-semibold text-slate-200">{k.ready[t]}</span> of {k.products} ready for {TARGET_LABEL[t]}</span>)}
          </div>
        )}
      </header>

      {error && <Notice tone="error">{error}</Notice>}
      {done && (
        <Notice tone={done.status === "published" ? "ok" : "warn"}>
          <span className="font-semibold">{done.number}</span> {done.status} -{" "}
          {done.targets.map((t) => `${TARGET_LABEL[t]}: ${done.results[t]?.published.length ?? 0} published${Object.keys(done.results[t]?.blocked ?? {}).length ? `, ${Object.keys(done.results[t].blocked).length} held back` : ""}${done.results[t]?.status === "failed" ? " (failed)" : ""}`).join(" · ")}
          {(done.synced ?? []).length > 0 && <> · synced {done.synced!.map((r) => `${r.system_name ?? r.system}: ${r.message}`).join(" · ")}</>}
          <button type="button" className="ml-2 underline" onClick={() => setPubOpen(done.id)}>Details</button>
        </Notice>
      )}

      <Tabs value={view} onChange={setView} tabs={[
        { id: "products", label: `Products${data ? ` · ${data.items.length}` : ""}` }, { id: "board", label: "Lifecycle board" },
        { id: "services", label: "Service catalog" }, { id: "releases", label: `Releases${k?.catalog_version ? ` · ${k.catalog_version}` : ""}` },
        { id: "sync", label: "🔄 Sync & cross-references" },
      ]} />

      {!data && !error && <div className="space-y-2">{[0, 1, 2, 3].map((i) => <div key={i} className="h-16 animate-pulse rounded-xl bg-slate-800/50" />)}</div>}

      {data && view === "products" && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find by name, code, line, category or tag…" className={`${inputCls} min-w-[14rem] flex-1`} />
            <select value={sid} onChange={(e) => setSid(e.target.value)} className={`${inputCls} w-auto`} aria-label="SID type">
              <option value="all">Every SID type</option>
              {data.options.sid_types.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
            </select>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(["live", ...LIFECYCLE, "all"] as const).map((s) => {
              const count = s === "all" ? data.items.length : s === "live" ? data.items.filter((i) => i.lifecycle !== "retired").length
                : data.lifecycle.find((l) => l.key === s)?.count ?? 0;
              return (
                <button key={s} type="button" onClick={() => setStage(s)}
                  className={`rounded-full px-3 py-1 text-xs font-semibold transition ${stage === s ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-500/40" : "text-slate-400 hover:bg-slate-800"}`}>
                  {s === "live" ? "Live" : s === "all" ? "All" : LIFECYCLE_LABEL[s]} <span className="tabular-nums opacity-60">{count}</span>
                </button>
              );
            })}
          </div>
          {items.length === 0 ? (
            <Notice>No products here. Create one, or switch the filter.</Notice>
          ) : (
            <ul className="space-y-2">
              {items.map((i) => (
                <li key={i.id}>
                  <button type="button" onClick={() => setOpen(i.name)}
                    className="group flex w-full flex-wrap items-center gap-4 rounded-xl border border-slate-800 bg-slate-900/40 px-4 py-3 text-left transition hover:border-sky-500/40 hover:bg-slate-900/70">
                    <QualityRing value={i.quality} />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate font-semibold text-slate-100 group-hover:text-sky-200">{i.name}</span>
                        <LifecycleChip state={i.lifecycle} />
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">{i.sid_label}</span>
                      </div>
                      <div className="mt-0.5 truncate text-xs text-slate-500">
                        <span className="font-mono">{i.code}</span>
                        {i.product_line && ` · ${i.product_line}`}
                        {i.short_description ? ` · ${i.short_description}` : " · no description yet"}
                      </div>
                    </div>
                    <div className="hidden w-32 text-right sm:block">
                      {i.offering ? <><div className="text-sm font-semibold tabular-nums text-slate-100">{money(i.offering.price)}</div><div className="text-[10px] text-slate-500">/ month · {i.offering.segment}</div></>
                        : <div className="text-[11px] text-slate-500">component</div>}
                    </div>
                    <div className="hidden min-w-[9rem] md:block">
                      <div className="truncate text-[11px] text-slate-400">{i.services.length ? i.services.join(", ") : <span className="text-amber-300/80">no services</span>}</div>
                    </div>
                    <SyncDots item={i} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {data && view === "board" && <LifecycleBoard items={data.items} onOpen={setOpen} />}
      {data && view === "services" && <ServiceCatalog onChanged={load} />}
      {data && view === "releases" && <ReleasesView onOpen={(p) => setPubOpen(p.id)} />}
      {data && view === "sync" && <SyncCenter onChanged={load} />}

      {open && <ProductDrawer name={open} overview={data} onClose={() => setOpen(null)} onChanged={load} />}
      {pubOpen !== null && <PublicationDrawer id={pubOpen} onClose={() => setPubOpen(null)} />}
      {publishing && data && <PublishModal items={data.items} onClose={() => setPublishing(false)} onDone={(p) => (setPublishing(false), setDone(p), load())} />}
      {creating && data && <NewProduct data={data} onClose={() => setCreating(false)} onCreated={(name) => (setCreating(false), load(), setOpen(name))} />}
    </div>
  );
}

function ReleasesView({ onOpen }: { onOpen: (p: Publication) => void }) {
  const [pubs, setPubs] = useState<Publication[] | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    pm.publications().then(setPubs).catch((e) => setError(errorText(e)));
  }, []);
  if (error) return <Notice tone="error">{error}</Notice>;
  return pubs ? <PublicationsList pubs={pubs} onOpen={onOpen} /> : <p className="text-sm text-slate-500">Loading…</p>;
}

function NewProduct({ data, onClose, onCreated }: { data: Overview; onClose: () => void; onCreated: (name: string) => void }) {
  const [f, setF] = useState({ name: "", sid_type: "product_offering", list_price: "", segment: "B2C", product_line: "", short_description: "", owner_name: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (key: keyof typeof f, v: string) => setF((s) => ({ ...s, [key]: v }));
  const sellable = f.sid_type !== "product_specification";

  async function save() {
    setBusy(true);
    setError("");
    try {
      const values: Record<string, unknown> = { sid_type: f.sid_type, product_line: f.product_line, short_description: f.short_description, owner_name: f.owner_name };
      if (sellable && f.list_price) Object.assign(values, { list_price: Number(f.list_price), segment: f.segment });
      await pm.create(f.name.trim(), Object.fromEntries(Object.entries(values).filter(([, v]) => v !== "")));
      onCreated(f.name.trim());
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal size="md" onClose={onClose} busy={busy} icon="🗂️" title="New product" subtitle="Starts as a concept in the Product Master (INT-166) - then enrich it with AI, map its services and send it for review"
      footer={
        <div className="flex justify-end gap-2">
          <button type="button" className={btn.ghost} onClick={onClose}>Cancel</button>
          <button type="button" className={btn.primary} disabled={busy || !f.name.trim()} onClick={save}>{busy ? "Creating…" : "Create"}</button>
        </div>
      }>
      <div className="space-y-3">
        {error && <Notice tone="error">{error}</Notice>}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name" wide><input autoFocus value={f.name} onChange={(e) => set("name", e.target.value)} className={inputCls} placeholder="e.g. Home Fiber 300" /></Field>
          <Field label="SID type" wide>
            <div className="grid gap-2 sm:grid-cols-3">
              {data.options.sid_types.map((o) => (
                <button key={o.key} type="button" onClick={() => set("sid_type", o.key)}
                  className={`rounded-lg border px-2.5 py-2 text-left text-[11px] ${f.sid_type === o.key ? "border-sky-500/60 bg-sky-500/10 text-sky-200" : "border-slate-700 text-slate-400 hover:text-slate-200"}`}>
                  <span className="block font-semibold">{o.label}</span>
                  <span className="opacity-70">{o.key === "product_offering" ? "sold on its own" : o.key === "bundled_offering" ? "products sold together" : "a building block"}</span>
                </button>
              ))}
            </div>
          </Field>
          {sellable && <Field label="Monthly list price" hint="The sales catalog gets a draft offering - on sale once published to CRM">
            <input type="number" min={0} value={f.list_price} onChange={(e) => set("list_price", e.target.value)} className={inputCls} placeholder="e.g. 999" />
          </Field>}
          {sellable && <Field label="Segment">
            <select value={f.segment} onChange={(e) => set("segment", e.target.value)} className={inputCls}>
              {["B2C", "B2B", "B2B-SMB", "B2B-Enterprise"].map((s) => <option key={s}>{s}</option>)}
            </select>
          </Field>}
          <Field label="Product line"><input value={f.product_line} onChange={(e) => set("product_line", e.target.value)} className={inputCls} placeholder="broadband, mobile, voip…" /></Field>
          <Field label="Product manager"><input value={f.owner_name} onChange={(e) => set("owner_name", e.target.value)} className={inputCls} /></Field>
          <Field label="Short description" wide hint="Leave it blank to let the AI assistant write it">
            <input value={f.short_description} onChange={(e) => set("short_description", e.target.value)} className={inputCls} />
          </Field>
        </div>
      </div>
    </Modal>
  );
}
