import { useCallback, useEffect, useMemo, useState } from "react";
import {
  errText, LIFECYCLE_LABEL, matApi, type ListLine, type MatLocation, type MatMeta, type MatOverview, type MatSettings, type Material, type Movement,
  type PurchaseOrder, type ServedOrder, type StockRow, type Vendor,
} from "../api/materials";
import OrderMaterials, { MAT_STATUS } from "../components/materials/OrderMaterials";
import { HOW, PoVendorSide, VendorForm, VendorsTab } from "../components/materials/MaterialsVendors";
import { LifecycleModal, LifecycleStepper, LifecycleTab, UNIT_TONE } from "../components/materials/MaterialsLifecycle";
import { Drawer, Modal } from "../components/ui/Overlay";
import { useIntentRefresh } from "../workspace";
import { fmtWhen } from "./fieldservice/style";
import { BTN, BTN_DANGER, BTN_GO, BTN_PRIMARY, CARD, Chip, Empty, Field, INPUT, Notice, Panel, Section, Stat, Tabs } from "./fieldservice/ui";

type Tab = "overview" | "materials" | "stock" | "orders" | "purchasing" | "vendors" | "lifecycle" | "setup";
const LIFE_TONE: Record<string, "slate" | "sky" | "emerald" | "amber" | "red" | "violet"> = {
  draft: "slate", active: "emerald", phase_out: "amber", end_of_life: "red", obsolete: "slate",
};
const money = (n: number) => n.toLocaleString(undefined, { maximumFractionDigits: 0 });
const qty = (n: number) => (Number.isInteger(n) ? String(n) : n.toFixed(2));
const PO_TONE: Record<string, "slate" | "sky" | "emerald" | "amber" | "red" | "violet"> = {
  requested: "amber", approved: "sky", ordered: "violet", partially_received: "violet", received: "emerald", cancelled: "slate",
};
const KIND_TONE: Record<string, "slate" | "sky" | "emerald" | "amber" | "red" | "violet"> = {
  receipt: "emerald", issue: "violet", transfer: "sky", adjust: "amber", return: "emerald", block: "amber", scrap: "red", consume: "slate",
  reserve: "sky", release: "slate",
};

/** Material Management - a module of its own (like Learning): materials, warehouses, stock, purchasing, and the materials
 * of every order journey (reserved when fulfilment starts, out with the engineer, installed when the job closes). */
export default function MaterialsPage({ isAdmin = false }: { isAdmin?: boolean }) {
  const [tab, setTab] = useState<Tab>("overview");
  const [ov, setOv] = useState<MatOverview | null>(null);
  const [meta, setMeta] = useState<MatMeta | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [order, setOrder] = useState<number | null>(null);
  const [material, setMaterial] = useState<number | null>(null);
  const [nonce, setNonce] = useState(0);

  const reload = useCallback(() => {
    matApi.overview().then(setOv).catch((e) => setProblem(errText(e)));
    setNonce((n) => n + 1);
  }, []);
  useEffect(() => {
    reload();
    matApi.meta().then(setMeta).catch(() => undefined);
  }, [reload]);
  useIntentRefresh(reload);

  const run = async (what: Promise<unknown>, done?: string) => {
    setProblem(null);
    try {
      await what;
      if (done) setNote(done);
      reload();
      return true;
    } catch (e) {
      setProblem(errText(e));
      return false;
    }
  };

  const k = ov?.kpis;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-bold text-slate-100">📦 Material Management</h1>
          <p className="text-sm text-slate-400">Materials from first order to disposal - stock, the materials of every order journey, vendors trading system to system, every unit's life, warranty and returns.</p>
        </div>
      </div>
      <Tabs value={tab} onChange={setTab} items={[
        { id: "overview", label: "Overview" }, { id: "materials", label: "Materials", count: k?.materials },
        { id: "stock", label: "Stock" }, { id: "orders", label: "Order materials", count: k?.orders_waiting },
        { id: "purchasing", label: "Purchasing", count: (k?.requisitions ?? 0) + (k?.purchase_orders ?? 0) }, { id: "vendors", label: "Vendors" },
        { id: "lifecycle", label: "Lifecycle & units" }, { id: "setup", label: "Setup" },
      ]} />
      <Notice text={problem} onClose={() => setProblem(null)} />
      <Notice text={note} tone="emerald" onClose={() => setNote(null)} />

      {tab === "overview" && ov && <OverviewTab ov={ov} isAdmin={isAdmin} run={run} openOrder={setOrder} openMaterial={setMaterial} goSetup={() => setTab("setup")} />}
      {tab === "materials" && meta && <MaterialsTab key={nonce} meta={meta} run={run} open={setMaterial} />}
      {tab === "stock" && <StockTab key={nonce} run={run} />}
      {tab === "orders" && <OrdersTab key={nonce} open={setOrder} />}
      {tab === "purchasing" && <PurchasingTab key={nonce} run={run} isAdmin={isAdmin} openOrder={setOrder} />}
      {tab === "vendors" && <VendorsTab key={nonce} run={run} isAdmin={isAdmin} />}
      {tab === "lifecycle" && <LifecycleTab key={nonce} run={run} openMaterial={setMaterial} />}
      {tab === "setup" && meta && <SetupTab key={nonce} meta={meta} run={run} isAdmin={isAdmin} settings={ov?.settings ?? null} />}

      {order !== null && (
        <Drawer onClose={() => (setOrder(null), reload())} title={`Order #${order} - materials`} width="max-w-3xl">
          <OrderMaterials orderId={order} />
        </Drawer>
      )}
      {material !== null && meta && <MaterialDrawer id={material} meta={meta} onClose={() => (setMaterial(null), reload())} run={run} />}
    </div>
  );
}

type Run = (what: Promise<unknown>, done?: string) => Promise<boolean>;

/* ---------------------------------------------------------------- overview */

function OverviewTab({ ov, isAdmin, run, openOrder, openMaterial, goSetup }: {
  ov: MatOverview; isAdmin: boolean; run: Run; openOrder: (id: number) => void; openMaterial: (id: number) => void; goSetup: () => void;
}) {
  const k = ov.kpis;
  return (
    <div className="space-y-4">
      {!ov.set_up && (
        <Panel title="Getting started">
          <p className="text-sm text-slate-300">Add your warehouses and materials, and say what each product needs (its material list) - then every order journey reserves, issues and installs its materials on its own.</p>
          <div className="mt-3 flex flex-wrap gap-2">
            {isAdmin && <button type="button" className={BTN_PRIMARY} onClick={() => run(matApi.starter(true), "A starting catalog is loaded - edit any figure under Materials and Setup")}>Load a starting catalog</button>}
            <button type="button" className={BTN} onClick={goSetup}>Set it up myself</button>
          </div>
          {isAdmin && <p className="mt-2 text-[11px] text-slate-500">Typical telecom materials (ONT, routers, 5G CPE, SIMs, cable), a central warehouse, a returns store, material lists for fixed, fixed wireless and mobile, and opening stock - placeholder figures.</p>}
        </Panel>
      )}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-8">
        <Stat label="Stock value" value={money(k.stock_value)} />
        <Stat label="Materials" value={k.materials} sub={`${k.locations} locations`} />
        <Stat label="Out of stock" value={k.out_of_stock} tone={k.out_of_stock ? "text-red-300" : undefined} />
        <Stat label="At reorder point" value={k.below_reorder} tone={k.below_reorder ? "text-amber-300" : undefined} />
        <Stat label="Orders waiting" value={k.orders_waiting} sub="for stock" tone={k.orders_waiting ? "text-amber-300" : undefined} />
        <Stat label="Orders served" value={k.orders_served} sub="materials in play" />
        <Stat label="Requisitions" value={k.requisitions} sub={`${k.purchase_orders} on order`} />
        <Stat label="Moves today" value={k.movements_today} />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Orders waiting for stock">
          {ov.shortages.length === 0 ? <p className="text-sm text-slate-500">No order is short of anything.</p> : (
            <ul className="divide-y divide-slate-800/70 text-sm">
              {ov.shortages.map((s, i) => (
                <li key={i} className="flex items-center gap-2 py-1.5">
                  <button type="button" className="font-mono text-sky-300 hover:underline" onClick={() => openOrder(s.order_id)}>#{s.order_id}</button>
                  <span className="min-w-0 flex-1 truncate text-slate-300">{qty(s.short)} × {s.material_name}</span>
                  <span className="text-[11px] text-slate-500">{fmtWhen(s.since)}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="At or below the reorder point">
          {ov.below_reorder.length === 0 ? <p className="text-sm text-slate-500">Everything is above its reorder point.</p> : (
            <ul className="divide-y divide-slate-800/70 text-sm">
              {ov.below_reorder.map((m) => (
                <li key={m.id} className="flex items-center gap-2 py-1.5">
                  <button type="button" className="font-mono text-sky-300 hover:underline" onClick={() => openMaterial(m.id)}>{m.code}</button>
                  <span className="min-w-0 flex-1 truncate text-slate-400">{m.name}</span>
                  <span className="text-xs text-slate-300">{qty(m.available)} free · {qty(m.on_order)} on order · reorder at {qty(m.reorder_point)}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="Requisitions to approve">
          {ov.to_approve.length === 0 ? <p className="text-sm text-slate-500">Nothing waits for approval.</p> : (
            <ul className="divide-y divide-slate-800/70 text-sm">
              {ov.to_approve.map((p) => (
                <li key={p.id} className="flex flex-wrap items-center gap-2 py-1.5">
                  <span className="font-mono text-slate-200">{p.number}</span>
                  <span className="min-w-0 flex-1 truncate text-slate-400">{p.lines.map((l) => `${qty(l.quantity)} ${l.material}`).join(", ")} · {p.reason}{p.order_id ? ` (order #${p.order_id})` : ""}</span>
                  {isAdmin && <button type="button" className={BTN_GO} onClick={() => run(matApi.decide(p.id, "approve"), `${p.number} approved`)}>Approve</button>}
                </li>
              ))}
            </ul>
          )}
        </Panel>
        <Panel title="Recent movements">
          <Movements rows={ov.recent} compact />
        </Panel>
      </div>
      {ov.problems.length > 0 && (
        <Panel title="Problems in the order journeys">
          <ul className="space-y-1 text-sm">
            {ov.problems.map((p, i) => (
              <li key={i} className="text-red-200">
                <button type="button" className="mr-2 font-mono text-sky-300 hover:underline" onClick={() => openOrder(p.order_id)}>#{p.order_id}</button>{p.message}
              </li>
            ))}
          </ul>
        </Panel>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------- materials */

function MaterialsTab({ meta, run, open }: { meta: MatMeta; run: Run; open: (id: number) => void }) {
  const [rows, setRows] = useState<Material[] | null>(null);
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [editing, setEditing] = useState<Partial<Material> | null>(null);
  useEffect(() => {
    const t = setTimeout(() => matApi.items(q, category).then(setRows).catch(() => setRows([])), 200);
    return () => clearTimeout(t);
  }, [q, category]);
  return (
    <Section title="Materials" count={rows?.length} action={<button type="button" className={BTN_PRIMARY} onClick={() => setEditing({ unit: "EA", category: "cpe" })}>+ New material</button>}>
      <div className="flex flex-wrap gap-2">
        <input className={`${INPUT} max-w-xs`} placeholder="Search code or name…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className={`${INPUT} max-w-[12rem]`} value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Category">
          <option value="">Every category</option>
          {meta.categories.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>
      {rows === null ? <p className="text-sm text-slate-500">Loading…</p> : rows.length === 0 ? <Empty>No materials yet.</Empty> : (
        <div className={`${CARD} thin-scroll overflow-x-auto`}>
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="text-[11px] uppercase tracking-wider text-slate-500">
              <tr className="border-b border-slate-800"><th className="px-3 py-2">Code</th><th>Name</th><th>Category</th><th className="text-right">On hand</th><th className="text-right">Reserved</th><th className="text-right">Free</th><th className="text-right">On order</th><th className="text-right">Reorder at</th><th className="px-3 text-right">Value</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {rows.map((m) => (
                <tr key={m.id} className={`cursor-pointer hover:bg-slate-800/40 ${m.active ? "" : "opacity-50"}`} onClick={() => open(m.id)}>
                  <td className="px-3 py-2 font-mono text-slate-200">{m.code}{m.serialised && <span className="ml-1 text-[10px] text-violet-300" title="Serialised">S/N</span>}</td>
                  <td className="text-slate-300">{m.name}{m.lifecycle !== "active" && <span className="ml-2"><Chip tone={LIFE_TONE[m.lifecycle]}>{LIFECYCLE_LABEL[m.lifecycle]}{m.successor ? ` → ${m.successor}` : ""}</Chip></span>}</td>
                  <td><Chip>{m.category}</Chip></td>
                  <td className="text-right text-slate-300">{qty(m.on_hand)} {m.unit}</td>
                  <td className="text-right text-slate-400">{qty(m.reserved)}</td>
                  <td className={`text-right font-semibold ${m.available <= 0 ? "text-red-300" : m.below_reorder ? "text-amber-300" : "text-emerald-300"}`}>{qty(m.available)}</td>
                  <td className="text-right text-slate-400">{m.on_order ? qty(m.on_order) : "—"}</td>
                  <td className="text-right text-slate-400">{m.reorder_point ? qty(m.reorder_point) : "—"}</td>
                  <td className="px-3 text-right text-slate-400">{money(m.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing && <MaterialForm meta={meta} value={editing} onClose={() => setEditing(null)} run={run} />}
    </Section>
  );
}

function MaterialForm({ meta, value, onClose, run }: { meta: MatMeta; value: Partial<Material>; onClose: () => void; run: Run }) {
  const [m, setM] = useState<Partial<Material>>(value);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  useEffect(() => { matApi.vendors().then(setVendors).catch(() => undefined); }, []);
  const set = (patch: Partial<Material>) => setM((x) => ({ ...x, ...patch }));
  const save = async () => {
    const body: Partial<Material> = { ...m };
    for (const key of ["on_hand", "reserved", "available", "blocked", "short", "on_order", "value", "below_reorder", "vendor", "id", "successor", "successor_id",
      "end_of_sale", "end_of_support"] as const) delete body[key];
    if (value.id) delete body.lifecycle;  // later steps of its life: the Lifecycle button
    for (const key of ["stock", "movements", "serials", "lists", "offers", "next_states"]) delete (body as Record<string, unknown>)[key];
    if (await run(matApi.saveItem(body, value.id), `${m.code ?? "Material"} saved`)) onClose();
  };
  return (
    <Modal onClose={onClose} title={value.id ? `Edit ${value.code}` : "New material"} size="md"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={!m.name || (!value.id && !m.code)} onClick={save}>Save</button></div>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Code"><input className={INPUT} value={m.code ?? ""} disabled={!!value.id} onChange={(e) => set({ code: e.target.value.toUpperCase() })} placeholder="ONT-GPON" /></Field>
        <Field label="Name"><input className={INPUT} value={m.name ?? ""} onChange={(e) => set({ name: e.target.value })} /></Field>
        <Field label="Category"><select className={INPUT} value={m.category ?? "other"} onChange={(e) => set({ category: e.target.value as Material["category"] })}>{meta.categories.map((c) => <option key={c}>{c}</option>)}</select></Field>
        <Field label="Unit"><select className={INPUT} value={m.unit ?? "EA"} onChange={(e) => set({ unit: e.target.value })}>{meta.units.map((u) => <option key={u}>{u}</option>)}</select></Field>
        <Field label="Standard cost"><input type="number" min={0} className={INPUT} value={m.standard_cost ?? ""} onChange={(e) => set({ standard_cost: Number(e.target.value) })} /></Field>
        <Field label="Vendor"><select className={INPUT} value={m.vendor_id ?? ""} onChange={(e) => set({ vendor_id: e.target.value ? Number(e.target.value) : null })}><option value="">—</option>{vendors.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></Field>
        <Field label="Reorder point" hint="Free stock at or below this raises a requisition"><input type="number" min={0} className={INPUT} value={m.reorder_point ?? ""} onChange={(e) => set({ reorder_point: Number(e.target.value) })} /></Field>
        <Field label="Reorder quantity"><input type="number" min={0} className={INPUT} value={m.reorder_qty ?? ""} onChange={(e) => set({ reorder_qty: Number(e.target.value) })} /></Field>
        <Field label="Lead time (days)"><input type="number" min={0} className={INPUT} value={m.lead_time_days ?? ""} onChange={(e) => set({ lead_time_days: Number(e.target.value) })} /></Field>
        <Field label="Network inventory type" hint="e.g. ont, fwa_cpe, sim - units held for an order there are issued first"><input className={INPUT} value={m.inventory_type ?? ""} onChange={(e) => set({ inventory_type: e.target.value })} /></Field>
        <Field label="Manufacturer"><input className={INPUT} value={m.manufacturer ?? ""} onChange={(e) => set({ manufacturer: e.target.value })} /></Field>
        <Field label="Manufacturer part no."><input className={INPUT} value={m.mfr_part_no ?? ""} onChange={(e) => set({ mfr_part_no: e.target.value })} /></Field>
        <Field label="HSN code" hint="For GST on purchase invoices"><input className={INPUT} value={m.hsn_code ?? ""} onChange={(e) => set({ hsn_code: e.target.value })} /></Field>
        <Field label="Warranty (months)" hint="Each unit's warranty runs from the day it is received"><input type="number" min={0} className={INPUT} value={m.warranty_months ?? 12} onChange={(e) => set({ warranty_months: Number(e.target.value) })} /></Field>
        {!value.id && (
          <Field label="Starts as">
            <div className="flex gap-1.5">
              {(["active", "draft"] as const).map((s) => (
                <button key={s} type="button" onClick={() => set({ lifecycle: s })}
                  className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${(m.lifecycle ?? "active") === s ? "border-sky-500 bg-sky-500/15 text-sky-100" : "border-slate-700 text-slate-300"}`}>
                  {LIFECYCLE_LABEL[s]}
                </button>
              ))}
            </div>
          </Field>
        )}
        <label className="flex items-center gap-2 text-sm text-slate-300"><input type="checkbox" checked={!!m.serialised} onChange={(e) => set({ serialised: e.target.checked })} /> Serialised (one serial number per unit)</label>
        {value.id && <label className="flex items-center gap-2 text-sm text-slate-300"><input type="checkbox" checked={m.active !== false} onChange={(e) => set({ active: e.target.checked })} /> Active</label>}
        <Field label="Description" className="sm:col-span-2"><textarea rows={2} className={INPUT} value={m.description ?? ""} onChange={(e) => set({ description: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}

function MaterialDrawer({ id, meta, onClose, run }: { id: number; meta: MatMeta; onClose: () => void; run: Run }) {
  const [m, setM] = useState<Awaited<ReturnType<typeof matApi.item>> | null>(null);
  const [edit, setEdit] = useState(false);
  const [life, setLife] = useState(false);
  const load = useCallback(() => { matApi.item(id).then(setM).catch(() => setM(null)); }, [id]);
  useEffect(load, [load]);
  if (!m) return null;
  return (
    <Drawer onClose={onClose} title={`${m.code} · ${m.name}`} subtitle={`${m.category} · ${m.unit}${m.serialised ? " · serialised" : ""}${m.manufacturer ? ` · ${m.manufacturer} ${m.mfr_part_no}` : ""}`} width="max-w-3xl"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={() => setLife(true)}>Lifecycle…</button><button type="button" className={BTN} onClick={() => setEdit(true)}>Edit</button></div>}>
      <div className="space-y-4">
        <div className="rounded-xl border border-slate-800 p-3">
          <LifecycleStepper state={m.lifecycle} />
          <p className="mt-2 text-xs text-slate-400">
            {m.successor ? `Successor: ${m.successor}. ` : ""}{m.end_of_sale ? `End of sale ${m.end_of_sale}. ` : ""}{m.end_of_support ? `End of support ${m.end_of_support}. ` : ""}
            Warranty {m.warranty_months} months per unit{m.hsn_code ? ` · HSN ${m.hsn_code}` : ""}.
          </p>
        </div>
        <div className="grid grid-cols-3 gap-2 sm:grid-cols-6">
          <Stat label="On hand" value={qty(m.on_hand)} /><Stat label="Reserved" value={qty(m.reserved)} /><Stat label="Free" value={qty(m.available)} />
          <Stat label="Blocked" value={qty(m.blocked)} /><Stat label="On order" value={qty(m.on_order)} /><Stat label="Short" value={qty(m.short)} tone={m.short ? "text-amber-300" : undefined} />
        </div>
        <Panel title="Where it is"><StockTable rows={m.stock} /></Panel>
        {m.lists.length > 0 && (
          <Panel title="Used by"><ul className="text-sm text-slate-300">{m.lists.map((l) => <li key={l.id}>{qty(l.quantity)} × for {l.product || `every ${l.service_type.replace("_", " ")} order`}{l.installation !== "any" ? ` (${l.installation} installation)` : ""}{l.segment ? ` · ${l.segment}` : ""}</li>)}</ul></Panel>
        )}
        {m.offers.length > 0 && (
          <Panel title="Bought from">
            <ul className="text-sm">
              {m.offers.map((o) => (
                <li key={o.id} className={`flex flex-wrap items-center gap-2 py-0.5 ${o.expired ? "opacity-50" : ""}`}>
                  <span className="text-slate-200">{o.vendor}</span>{o.preferred && <Chip tone="emerald">preferred</Chip>}
                  <span className="text-xs text-slate-500">{o.vendor_part_no}</span><span className="flex-1" />
                  <span className="text-xs text-slate-400">{o.lead_time_days} d · MOQ {o.moq}</span><span className="w-20 text-right font-semibold text-slate-100">{money(o.unit_price)}</span>
                </li>
              ))}
            </ul>
          </Panel>
        )}
        {m.serialised && (
          <Panel title={`Units (${m.serials.length})`}>
            <div className="thin-scroll max-h-48 overflow-y-auto text-xs">
              {m.serials.map((s) => (
                <div key={s.id} className="flex flex-wrap gap-2 py-0.5">
                  <span className="w-40 font-mono text-slate-200">{s.serial}</span>
                  <Chip tone={UNIT_TONE[s.status] ?? "slate"}>{s.status.replace("_", " ")}</Chip>
                  {s.condition !== "new" && <Chip>{s.condition}</Chip>}
                  <span className="text-slate-500">{s.location ?? (s.order_id ? `order #${s.order_id}` : "")}</span>
                  {s.warranty_until && <span className={s.warranty === "expired" ? "text-red-300" : s.warranty === "expiring" ? "text-amber-300" : "text-slate-500"}>warranty to {s.warranty_until}</span>}
                </div>
              ))}
            </div>
          </Panel>
        )}
        <Panel title="Movements"><Movements rows={m.movements} /></Panel>
      </div>
      {edit && <MaterialForm meta={meta} value={m} onClose={() => (setEdit(false), load())} run={run} />}
      {life && <LifecycleModal material={m} next={m.next_states} run={async (p, d) => { const ok = await run(p, d); if (ok) load(); return ok; }} onClose={() => setLife(false)} />}
    </Drawer>
  );
}

/* ---------------------------------------------------------------- stock */

function StockTable({ rows }: { rows: StockRow[] }) {
  if (!rows.length) return <p className="text-sm text-slate-500">No stock.</p>;
  return (
    <div className="thin-scroll overflow-x-auto">
      <table className="w-full min-w-[560px] text-left text-sm">
        <thead className="text-[11px] uppercase tracking-wider text-slate-500"><tr><th className="py-1">Material</th><th>Location</th><th className="text-right">On hand</th><th className="text-right">Reserved</th><th className="text-right">Free</th><th className="text-right">Blocked</th><th className="text-right">Value</th></tr></thead>
        <tbody className="divide-y divide-slate-800/70">
          {rows.map((r) => (
            <tr key={`${r.material_id}-${r.location_id}`}>
              <td className="py-1.5"><span className="font-mono text-slate-200">{r.material}</span> <span className="text-xs text-slate-500">{r.material_name}</span></td>
              <td className="text-slate-300">{r.location}</td>
              <td className="text-right text-slate-300">{qty(r.on_hand)} {r.unit}</td>
              <td className="text-right text-slate-400">{qty(r.reserved)}</td>
              <td className={`text-right font-semibold ${r.available > 0 ? "text-emerald-300" : "text-red-300"}`}>{qty(r.available)}</td>
              <td className="text-right text-slate-400">{r.blocked ? qty(r.blocked) : "—"}</td>
              <td className="text-right text-slate-400">{money(r.value)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Movements({ rows, compact = false }: { rows: Movement[]; compact?: boolean }) {
  if (!rows.length) return <p className="text-sm text-slate-500">No movements yet.</p>;
  return (
    <ul className="divide-y divide-slate-800/70 text-xs">
      {rows.map((mv) => (
        <li key={mv.id} className="flex flex-wrap items-center gap-2 py-1.5">
          <Chip tone={KIND_TONE[mv.kind] ?? "slate"}>{mv.kind_label}</Chip>
          <span className="text-slate-200">{qty(mv.quantity)} {mv.unit} <span className="font-mono">{mv.material}</span></span>
          <span className="text-slate-500">{mv.from ?? ""}{mv.from || mv.to ? " → " : ""}{mv.to ?? (mv.kind === "issue" ? "out" : "")}</span>
          {mv.order_id && <span className="text-slate-400">order #{mv.order_id}</span>}
          {mv.purchase_order && <span className="text-slate-400">{mv.purchase_order}</span>}
          {!compact && mv.note && <span className="text-slate-500">{mv.note}</span>}
          <span className="flex-1" />
          <span className="text-slate-500">{fmtWhen(mv.at)}</span>
        </li>
      ))}
    </ul>
  );
}

type MoveKind = "receive" | "transfer" | "adjust" | "scrap" | "release-blocked";
const MOVE_LABEL: Record<MoveKind, string> = { receive: "Receive goods", transfer: "Transfer", adjust: "Count", scrap: "Scrap", "release-blocked": "Back to good stock" };

function StockTab({ run }: { run: Run }) {
  const [rows, setRows] = useState<StockRow[] | null>(null);
  const [moves, setMoves] = useState<Movement[]>([]);
  const [locations, setLocations] = useState<MatLocation[]>([]);
  const [location, setLocation] = useState<number | "">("");
  const [kind, setKind] = useState("");
  const [form, setForm] = useState<MoveKind | null>(null);
  const load = useCallback(() => {
    matApi.stock(undefined, location || undefined).then(setRows).catch(() => setRows([]));
    matApi.movements({ location_id: location || undefined, kind: kind || undefined, limit: 100 }).then(setMoves).catch(() => setMoves([]));
  }, [location, kind]);
  useEffect(load, [load]);
  useEffect(() => { matApi.locations().then(setLocations).catch(() => undefined); }, []);
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <select className={`${INPUT} max-w-xs`} value={location} onChange={(e) => setLocation(e.target.value ? Number(e.target.value) : "")} aria-label="Location">
          <option value="">Every location</option>
          {locations.map((l) => <option key={l.id} value={l.id}>{l.code} · {l.name}</option>)}
        </select>
        <span className="flex-1" />
        {(Object.keys(MOVE_LABEL) as MoveKind[]).map((m) => (
          <button key={m} type="button" className={m === "receive" ? BTN_PRIMARY : BTN} onClick={() => setForm(m)}>{MOVE_LABEL[m]}</button>
        ))}
      </div>
      <Panel title="Stock">{rows === null ? <p className="text-sm text-slate-500">Loading…</p> : <StockTable rows={rows} />}</Panel>
      <Panel title="Movements" action={
        <select className={`${INPUT} max-w-[12rem] py-1 text-xs`} value={kind} onChange={(e) => setKind(e.target.value)} aria-label="Movement kind">
          <option value="">Every kind</option>
          {["receipt", "issue", "transfer", "adjust", "return", "scrap", "consume", "reserve", "release"].map((k) => <option key={k} value={k}>{k}</option>)}
        </select>}>
        <Movements rows={moves} />
      </Panel>
      {form && <MoveForm kind={form} locations={locations} onClose={() => setForm(null)} run={async (p, d) => { const ok = await run(p, d); if (ok) load(); return ok; }} />}
    </div>
  );
}

function MoveForm({ kind, locations, onClose, run }: { kind: MoveKind; locations: MatLocation[]; onClose: () => void; run: Run }) {
  const [materials, setMaterials] = useState<Material[]>([]);
  const [v, setV] = useState({ material: "", location: locations.find((l) => l.is_default)?.code ?? locations[0]?.code ?? "", to_location: "", quantity: "", serials: "", reason: "", reference: "" });
  useEffect(() => { matApi.items().then(setMaterials).catch(() => undefined); }, []);
  const m = materials.find((x) => x.code === v.material);
  const set = (patch: Partial<typeof v>) => setV((x) => ({ ...x, ...patch }));
  const save = async () => {
    const q = Number(v.quantity);
    const p = kind === "receive"
      ? matApi.receive({ material: v.material, location: v.location, quantity: q, serials: v.serials || undefined, reference: v.reference || undefined })
      : matApi.move(kind, { material: v.material, location: v.location, to_location: v.to_location || undefined, quantity: q, serials: v.serials || undefined, reason: v.reason || undefined });
    if (await run(p, `${MOVE_LABEL[kind]}: ${v.quantity} ${v.material}`)) onClose();
  };
  return (
    <Modal onClose={onClose} title={MOVE_LABEL[kind]} size="md"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={!v.material || !v.location || v.quantity === ""} onClick={save}>Post</button></div>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Material" className="sm:col-span-2">
          <select className={INPUT} value={v.material} onChange={(e) => set({ material: e.target.value })}>
            <option value="">Choose…</option>
            {materials.map((x) => <option key={x.id} value={x.code}>{x.code} · {x.name} ({qty(x.available)} free)</option>)}
          </select>
        </Field>
        <Field label={kind === "transfer" ? "From" : "Location"}>
          <select className={INPUT} value={v.location} onChange={(e) => set({ location: e.target.value })}>{locations.map((l) => <option key={l.id} value={l.code}>{l.code} · {l.name}</option>)}</select>
        </Field>
        {kind === "transfer" && (
          <Field label="To"><select className={INPUT} value={v.to_location} onChange={(e) => set({ to_location: e.target.value })}><option value="">Choose…</option>{locations.filter((l) => l.code !== v.location).map((l) => <option key={l.id} value={l.code}>{l.code} · {l.name}</option>)}</select></Field>
        )}
        <Field label={kind === "adjust" ? "Counted quantity" : "Quantity"}><input type="number" min={0} className={INPUT} value={v.quantity} onChange={(e) => set({ quantity: e.target.value })} /></Field>
        {(kind === "receive" || kind === "transfer") && m?.serialised && (
          <Field label="Serial numbers" className="sm:col-span-2" hint={kind === "receive" ? "One per unit - spaces, commas or lines" : "Blank: the oldest in stock"}>
            <textarea rows={3} className={INPUT} value={v.serials} onChange={(e) => set({ serials: e.target.value })} />
          </Field>
        )}
        {kind === "receive" ? (
          <Field label="Reference" className="sm:col-span-2"><input className={INPUT} value={v.reference} onChange={(e) => set({ reference: e.target.value })} placeholder="Delivery note" /></Field>
        ) : (
          <Field label="Reason" className="sm:col-span-2"><input className={INPUT} value={v.reason} onChange={(e) => set({ reason: e.target.value })} /></Field>
        )}
      </div>
    </Modal>
  );
}

/* ---------------------------------------------------------------- order materials */

function OrdersTab({ open }: { open: (id: number) => void }) {
  const [rows, setRows] = useState<ServedOrder[] | null>(null);
  const [status, setStatus] = useState("");
  useEffect(() => { matApi.orders(status).then(setRows).catch(() => setRows([])); }, [status]);
  return (
    <Section title="Order materials" count={rows?.length} action={
      <select className={`${INPUT} max-w-[12rem]`} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
        <option value="">Every status</option>
        {["short", "reserved", "issued", "installed", "released"].map((s) => <option key={s} value={s}>{MAT_STATUS[s].label}</option>)}
      </select>}>
      {rows === null ? <p className="text-sm text-slate-500">Loading…</p> : rows.length === 0 ? (
        <Empty>No order has materials yet. They are reserved when fulfilment starts on an order - or press Reserve on an order's Materials panel.</Empty>
      ) : (
        <div className={`${CARD} divide-y divide-slate-800/70`}>
          {rows.map((r) => (
            <button key={r.order_id} type="button" className="flex w-full flex-wrap items-center gap-2 px-4 py-2.5 text-left hover:bg-slate-800/40" onClick={() => open(r.order_id)}>
              <span className="font-mono text-sm text-sky-300">#{r.order_id}</span>
              <span className="text-sm text-slate-200">{r.customer ?? "—"}</span>
              <Chip tone={(MAT_STATUS[r.status] ?? MAT_STATUS.none).tone}>{(MAT_STATUS[r.status] ?? MAT_STATUS.none).label}</Chip>
              {r.short > 0 && <span className="text-xs text-amber-300">{qty(r.short)} short</span>}
              <span className="min-w-0 flex-1 truncate text-xs text-slate-500">{r.materials}</span>
              <span className="text-[11px] text-slate-500">{r.at ? fmtWhen(r.at) : ""}</span>
            </button>
          ))}
        </div>
      )}
    </Section>
  );
}

/* ---------------------------------------------------------------- purchasing */

function PurchasingTab({ run, isAdmin, openOrder }: { run: Run; isAdmin: boolean; openOrder: (id: number) => void }) {
  const [rows, setRows] = useState<PurchaseOrder[] | null>(null);
  const [status, setStatus] = useState("open");
  const [raising, setRaising] = useState(false);
  const [receiving, setReceiving] = useState<PurchaseOrder | null>(null);
  const load = useCallback(() => { matApi.pos(status).then(setRows).catch(() => setRows([])); }, [status]);
  useEffect(load, [load]);
  const go = async (p: Promise<unknown>, done: string) => { if (await run(p, done)) load(); };
  return (
    <Section title="Requisitions & purchase orders" count={rows?.length} action={
      <div className="flex flex-wrap gap-2">
        <select className={`${INPUT} max-w-[11rem] py-1 text-xs`} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status">
          <option value="open">Open</option><option value="">All</option>
          {["requested", "approved", "ordered", "partially_received", "received", "cancelled"].map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
        </select>
        <button type="button" className={BTN} onClick={() => go(matApi.replenish(), "Replenishment run - requisitions raised for what is at its reorder point")}>Run replenishment</button>
        <button type="button" className={BTN_PRIMARY} onClick={() => setRaising(true)}>+ Requisition</button>
      </div>}>
      {rows === null ? <p className="text-sm text-slate-500">Loading…</p> : rows.length === 0 ? <Empty>Nothing here.</Empty> : (
        <div className="space-y-2">
          {rows.map((p) => (
            <div key={p.id} className={`${CARD} p-3`}>
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-sm font-bold text-slate-100">{p.number}</span>
                <Chip tone={PO_TONE[p.status] ?? "slate"}>{p.status.replace("_", " ")}</Chip>
                <Chip>{p.reason === "shortage" ? "for an order" : p.reason === "reorder" ? "reorder point" : "raised by hand"}</Chip>
                {p.order_id && <button type="button" className="text-xs text-sky-300 hover:underline" onClick={() => openOrder(p.order_id!)}>order #{p.order_id}</button>}
                <span className="text-xs text-slate-400">{p.vendor ?? "no vendor"} → {p.location ?? "?"}{p.expected_date ? ` · expected ${p.expected_date}` : ""}</span>
                <span className="flex-1" />
                <span className="text-sm text-slate-300">{money(p.total)}</span>
                {p.status === "requested" && isAdmin && <button type="button" className={BTN_GO} onClick={() => go(matApi.decide(p.id, "approve"), `${p.number} approved`)}>Approve</button>}
                {(p.status === "approved" || (p.status === "requested" && isAdmin)) && <button type="button" className={BTN} onClick={() => go(matApi.decide(p.id, "order"), `${p.number} ordered`)}>Order</button>}
                {["approved", "ordered", "partially_received"].includes(p.status) && <button type="button" className={BTN_PRIMARY} onClick={() => setReceiving(p)}>Receive</button>}
                {["requested", "approved", "ordered"].includes(p.status) && <button type="button" className={BTN_DANGER} onClick={() => go(matApi.decide(p.id, "cancel"), `${p.number} cancelled`)}>Cancel</button>}
              </div>
              <p className="mt-1 text-xs text-slate-400">{p.lines.map((l) => `${qty(l.quantity)} ${l.unit} ${l.material}${l.received_qty ? ` (${qty(l.received_qty)} in)` : ""}`).join(" · ")}{p.note ? ` - ${p.note}` : ""}</p>
              <PoVendorSide po={p} run={async (pr, d) => { const ok = await run(pr, d); if (ok) load(); return ok; }} />
            </div>
          ))}
        </div>
      )}
      {raising && <RequisitionForm onClose={() => setRaising(false)} run={async (pr, d) => { const ok = await run(pr, d); if (ok) load(); return ok; }} />}
      {receiving && <ReceivePoForm po={receiving} onClose={() => setReceiving(null)} run={async (pr, d) => { const ok = await run(pr, d); if (ok) load(); return ok; }} />}
    </Section>
  );
}

function RequisitionForm({ onClose, run }: { onClose: () => void; run: Run }) {
  const [materials, setMaterials] = useState<Material[]>([]);
  const [v, setV] = useState({ material: "", quantity: "", note: "" });
  useEffect(() => { matApi.items().then(setMaterials).catch(() => undefined); }, []);
  const save = async () => { if (await run(matApi.raise({ material: v.material, quantity: Number(v.quantity), note: v.note || undefined }), "Requisition raised")) onClose(); };
  return (
    <Modal onClose={onClose} title="Raise a purchase requisition" size="sm"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={!v.material || !v.quantity} onClick={save}>Raise</button></div>}>
      <div className="space-y-3">
        <Field label="Material"><select className={INPUT} value={v.material} onChange={(e) => setV({ ...v, material: e.target.value })}><option value="">Choose…</option>{materials.map((m) => <option key={m.id} value={m.code}>{m.code} · {m.name} ({qty(m.available)} free)</option>)}</select></Field>
        <Field label="Quantity"><input type="number" min={1} className={INPUT} value={v.quantity} onChange={(e) => setV({ ...v, quantity: e.target.value })} /></Field>
        <Field label="Note"><input className={INPUT} value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} /></Field>
      </div>
    </Modal>
  );
}

function ReceivePoForm({ po, onClose, run }: { po: PurchaseOrder; onClose: () => void; run: Run }) {
  const open = po.lines.filter((l) => l.open_qty > 0);
  const [lines, setLines] = useState(open.map((l) => ({ line_id: l.id, quantity: String(l.open_qty), serials: "" })));
  const save = async () => {
    const body = lines.filter((l) => Number(l.quantity) > 0).map((l) => ({ line_id: l.line_id, quantity: Number(l.quantity), serials: l.serials || undefined }));
    if (await run(matApi.receivePo(po.id, body), `${po.number} received - orders waiting for it were filled`)) onClose();
  };
  return (
    <Modal onClose={onClose} title={`Receive ${po.number}`} size="md"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} onClick={save}>Receive</button></div>}>
      <div className="space-y-3">
        {open.map((l, i) => (
          <div key={l.id} className="grid gap-2 rounded-lg border border-slate-800 p-2 sm:grid-cols-[1fr_8rem]">
            <span className="self-center text-sm text-slate-200">{l.material} · {l.material_name} <span className="text-xs text-slate-500">({qty(l.open_qty)} open)</span></span>
            <input type="number" min={0} max={l.open_qty} className={INPUT} value={lines[i].quantity} aria-label={`Quantity of ${l.material}`}
              onChange={(e) => setLines((x) => x.map((y, j) => (j === i ? { ...y, quantity: e.target.value } : y)))} />
            {l.serialised && (
              <textarea rows={2} className={`${INPUT} sm:col-span-2`} placeholder="Serial numbers (one per unit) - blank to receive by quantity" value={lines[i].serials}
                onChange={(e) => setLines((x) => x.map((y, j) => (j === i ? { ...y, serials: e.target.value } : y)))} />
            )}
          </div>
        ))}
      </div>
    </Modal>
  );
}

/* ---------------------------------------------------------------- setup */

function SetupTab({ meta, run, isAdmin, settings }: { meta: MatMeta; run: Run; isAdmin: boolean; settings: MatSettings | null }) {
  const [locations, setLocations] = useState<MatLocation[]>([]);
  const [vendors, setVendors] = useState<Vendor[]>([]);
  const [lists, setLists] = useState<{ lines: ListLine[]; products: string[] }>({ lines: [], products: [] });
  const [materials, setMaterials] = useState<Material[]>([]);
  const [loc, setLoc] = useState<Partial<MatLocation> | null>(null);
  const [ven, setVen] = useState<Partial<Vendor> | null>(null);
  const [line, setLine] = useState({ product: "", service_type: "fixed", installation: "any", segment: "", material: "", quantity: "1" });
  const load = useCallback(() => {
    matApi.locations().then(setLocations).catch(() => undefined);
    matApi.vendors().then(setVendors).catch(() => undefined);
    matApi.lists().then(setLists).catch(() => undefined);
    matApi.items().then(setMaterials).catch(() => undefined);
  }, []);
  useEffect(load, [load]);
  const go = async (p: Promise<unknown>, done: string) => { const ok = await run(p, done); if (ok) load(); return ok; };
  const grouped = useMemo(() => {
    const out: Record<string, ListLine[]> = {};
    for (const l of lists.lines) (out[l.product || `Every ${l.service_type.replace("_", " ")} order${l.installation !== "any" ? ` - ${l.installation} installation` : ""}${l.segment ? ` (${l.segment})` : ""}`] ??= []).push(l);
    return Object.entries(out);
  }, [lists.lines]);

  return (
    <div className="space-y-4">
      {settings && (
        <Panel title="In the order journeys">
          <div className="grid gap-2 sm:grid-cols-2">
            {([
              ["auto_orders", "Take part in the order journeys", "Reserve when fulfilment starts, issue with the installation job, install when it closes, release on cancel - also without material steps in a plan"],
              ["issue_on_dispatch", "Issue with the installation job", "The pick list goes on the engineer's job sheet"],
              ["raise_requisitions", "Raise requisitions on their own", "For a shortage on an order, and at a material's reorder point"],
              ["approve_requisitions", "Requisitions need approval", "A manager approves before it is ordered"],
            ] as const).map(([key, label, hint]) => (
              <label key={key} className="flex items-start gap-2 rounded-lg border border-slate-800 p-2 text-sm text-slate-200">
                <input type="checkbox" className="mt-1" disabled={!isAdmin} checked={settings[key]} onChange={(e) => go(matApi.saveSettings({ [key]: e.target.checked }), "Saved")} />
                <span>{label}<span className="block text-[11px] text-slate-500">{hint}</span></span>
              </label>
            ))}
          </div>
          <p className="mt-2 text-[11px] text-slate-500">A fulfilment plan can also take the steps Reserve materials (optionally waiting for stock), Issue materials, Post installed materials and Release materials (Admin → Fulfillment).</p>
          {isAdmin && <button type="button" className={`${BTN} mt-3`} onClick={() => go(matApi.starter(true), "Starting catalog loaded (only what wasn't there)")}>Load a starting catalog</button>}
        </Panel>
      )}

      <Panel title="Locations" action={<button type="button" className={BTN_PRIMARY} onClick={() => setLoc({ kind: "warehouse" })}>+ Location</button>}>
        {locations.length === 0 ? <p className="text-sm text-slate-500">No locations yet - add a warehouse.</p> : (
          <ul className="divide-y divide-slate-800/70 text-sm">
            {locations.map((l) => (
              <li key={l.id} className={`flex flex-wrap items-center gap-2 py-1.5 ${l.active ? "" : "opacity-50"}`}>
                <span className="font-mono text-slate-200">{l.code}</span><span className="text-slate-300">{l.name}</span><Chip>{l.kind}</Chip>
                {l.is_default && <Chip tone="sky">default</Chip>}
                {l.region && <span className="text-xs text-slate-500">serves {l.region}</span>}
                <span className="flex-1" /><span className="text-xs text-slate-400">{l.materials} materials · {money(l.value)}</span>
                <button type="button" className={BTN} onClick={() => setLoc(l)}>Edit</button>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel title="What each product needs">
        <p className="mb-2 text-xs text-slate-500">A product's own list wins; a product without one takes its service type's list for how it is installed. A physical SIM is left out of eSIM orders.</p>
        {grouped.length === 0 ? <p className="text-sm text-slate-500">No material lists yet.</p> : (
          <div className="space-y-2">
            {grouped.map(([title, rows]) => (
              <div key={title} className="rounded-lg border border-slate-800 p-2">
                <p className="text-xs font-semibold text-slate-300">{title}</p>
                <ul className="mt-1 text-sm">
                  {rows.map((r) => (
                    <li key={r.id} className="flex items-center gap-2 py-0.5">
                      <span className="text-slate-200">{qty(r.quantity)} {r.unit}</span><span className="font-mono text-slate-300">{r.material}</span><span className="text-xs text-slate-500">{r.material_name}</span>
                      <span className="flex-1" />
                      <button type="button" className="text-xs text-red-300 hover:underline" onClick={() => go(matApi.deleteList(r.id), "Removed")}>Remove</button>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        )}
        <div className="mt-3 grid gap-2 rounded-lg border border-dashed border-slate-700 p-2 sm:grid-cols-3 lg:grid-cols-7">
          <select className={`${INPUT} lg:col-span-2`} value={line.product} onChange={(e) => setLine({ ...line, product: e.target.value })} aria-label="Product">
            <option value="">Any product of the service type</option>
            {lists.products.map((p) => <option key={p}>{p}</option>)}
          </select>
          <select className={INPUT} value={line.service_type} disabled={!!line.product} onChange={(e) => setLine({ ...line, service_type: e.target.value })} aria-label="Service type">
            {meta.service_types.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}
          </select>
          <select className={INPUT} value={line.installation} onChange={(e) => setLine({ ...line, installation: e.target.value })} aria-label="Installation">
            {meta.installations.map((s) => <option key={s} value={s}>{s === "any" ? "any installation" : `${s} installation`}</option>)}
          </select>
          <select className={INPUT} value={line.material} onChange={(e) => setLine({ ...line, material: e.target.value })} aria-label="Material">
            <option value="">Material…</option>
            {materials.map((m) => <option key={m.id} value={m.code}>{m.code}</option>)}
          </select>
          <input type="number" min={0} className={INPUT} value={line.quantity} onChange={(e) => setLine({ ...line, quantity: e.target.value })} aria-label="Quantity" />
          <button type="button" className={BTN_PRIMARY} disabled={!line.material} onClick={() => go(matApi.saveList({
            product: line.product, service_type: line.product ? "" : line.service_type, installation: line.installation, segment: line.segment,
            material: line.material, quantity: Number(line.quantity) || 1,
          }), "Added to the list")}>Add</button>
        </div>
      </Panel>

      <Panel title="Vendors" action={<button type="button" className={BTN_PRIMARY} onClick={() => setVen({ lead_time_days: 7, integration: "manual", payment_terms_days: 30, currency: "INR" })}>+ Vendor</button>}>
        {vendors.length === 0 ? <p className="text-sm text-slate-500">No vendors yet.</p> : (
          <ul className="divide-y divide-slate-800/70 text-sm">
            {vendors.map((v) => (
              <li key={v.id} className="flex flex-wrap items-center gap-2 py-1.5">
                <span className="text-slate-200">{v.name}</span>
                <Chip tone={HOW[v.integration]?.tone ?? "slate"}>{HOW[v.integration]?.icon} {HOW[v.integration]?.label ?? v.integration}</Chip>
                <span className="text-xs text-slate-500">{[v.email, v.phone, v.gstin].filter(Boolean).join(" · ")} · {v.lead_time_days} days</span>
                <span className="flex-1" /><button type="button" className={BTN} onClick={() => setVen(v)}>Edit</button>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 text-[11px] text-slate-500">Price lists, documents and each vendor's scorecard are on the Vendors tab.</p>
      </Panel>

      {loc && (
        <Modal onClose={() => setLoc(null)} title={loc.id ? `Edit ${loc.code}` : "New location"} size="md"
          footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={() => setLoc(null)}>Cancel</button>
            <button type="button" className={BTN_PRIMARY} disabled={!loc.name || (!loc.id && !loc.code)} onClick={async () => {
              const { id, materials: _m, value: _v, ...body } = loc as MatLocation;
              if (await go(matApi.saveLocation(body, id), "Location saved")) setLoc(null);
            }}>Save</button></div>}>
          <div className="grid gap-3 sm:grid-cols-2">
            <Field label="Code"><input className={INPUT} value={loc.code ?? ""} disabled={!!loc.id} onChange={(e) => setLoc({ ...loc, code: e.target.value.toUpperCase() })} placeholder="WH-BLR" /></Field>
            <Field label="Name"><input className={INPUT} value={loc.name ?? ""} onChange={(e) => setLoc({ ...loc, name: e.target.value })} /></Field>
            <Field label="Kind"><select className={INPUT} value={loc.kind ?? "warehouse"} onChange={(e) => setLoc({ ...loc, kind: e.target.value as MatLocation["kind"] })}>{meta.location_kinds.map((k) => <option key={k}>{k}</option>)}</select></Field>
            <Field label="Region it serves" hint="Words of the site address, comma-separated - e.g. Bengaluru, Mysuru"><input className={INPUT} value={loc.region ?? ""} onChange={(e) => setLoc({ ...loc, region: e.target.value })} /></Field>
            <Field label="Address" className="sm:col-span-2"><input className={INPUT} value={loc.address ?? ""} onChange={(e) => setLoc({ ...loc, address: e.target.value })} /></Field>
            <label className="flex items-center gap-2 text-sm text-slate-300"><input type="checkbox" checked={!!loc.is_default} onChange={(e) => setLoc({ ...loc, is_default: e.target.checked })} /> Default warehouse</label>
            {loc.id && <label className="flex items-center gap-2 text-sm text-slate-300"><input type="checkbox" checked={loc.active !== false} onChange={(e) => setLoc({ ...loc, active: e.target.checked })} /> Active</label>}
          </div>
        </Modal>
      )}
      {ven && <VendorForm value={ven} run={go} onClose={() => setVen(null)} />}
    </div>
  );
}
