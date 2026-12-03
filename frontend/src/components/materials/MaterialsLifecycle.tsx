import { useCallback, useEffect, useState } from "react";
import {
  LIFECYCLE_LABEL, matApi, type Lifecycle, type LifecycleOverview, type MatLocation, type Material, type Rma, type Unit, type UnitHistory,
} from "../../api/materials";
import { Drawer, Modal } from "../ui/Overlay";
import { BTN, BTN_DANGER, BTN_GO, BTN_PRIMARY, BTN_WARN, CARD, Chip, Empty, Field, INPUT, Panel, Section, Stat } from "../../pages/fieldservice/ui";
import { fmtWhen } from "../../pages/fieldservice/style";
import type { Run } from "./MaterialsVendors";

/** Material Management - the complete lifecycle: each material in the catalog (draft -> active -> phase out -> end of life ->
 * obsolete, with its successor) and each unit (received -> in stock -> issued -> installed -> returned -> refurbished / back
 * to the vendor (RMA) / disposed of), with warranty, and the returns to vendors. */

const STEPS: Lifecycle[] = ["draft", "active", "phase_out", "end_of_life", "obsolete"];
const STEP_TONE: Record<Lifecycle, string> = {
  draft: "bg-slate-500", active: "bg-emerald-500", phase_out: "bg-amber-500", end_of_life: "bg-orange-500", obsolete: "bg-slate-600",
};
export const UNIT_TONE: Record<string, "slate" | "sky" | "emerald" | "amber" | "red" | "violet"> = {
  in_stock: "emerald", reserved: "sky", issued: "violet", installed: "slate", returned: "amber", blocked: "amber", rma: "violet", scrapped: "red",
};
const WARRANTY_TONE: Record<string, "slate" | "emerald" | "amber" | "red"> = { active: "emerald", expiring: "amber", expired: "red", none: "slate" };
const RMA_TONE: Record<string, "slate" | "sky" | "emerald" | "amber" | "red" | "violet"> = {
  requested: "amber", authorised: "sky", shipped: "violet", replaced: "emerald", credited: "emerald", rejected: "red", cancelled: "slate",
};
const nice = (s: string) => s.replace(/_/g, " ");

/** Where a material is in its life - the five stages, the current one marked. */
export function LifecycleStepper({ state }: { state: Lifecycle }) {
  const at = STEPS.indexOf(state);
  return (
    <ol className="flex items-center gap-1" aria-label={`Lifecycle: ${LIFECYCLE_LABEL[state]}`}>
      {STEPS.map((s, i) => (
        <li key={s} className="flex min-w-0 flex-1 flex-col items-center gap-1">
          <span className={`h-1.5 w-full rounded-full ${i <= at ? STEP_TONE[state] : "bg-slate-800"}`} aria-hidden />
          <span className={`truncate text-[10px] ${i === at ? "font-bold text-slate-100" : "text-slate-500"}`}>{LIFECYCLE_LABEL[s]}</span>
        </li>
      ))}
    </ol>
  );
}

export function LifecycleModal({ material, next, run, onClose }: { material: Material; next: Lifecycle[]; run: Run; onClose: () => void }) {
  const [materials, setMaterials] = useState<Material[]>([]);
  const [v, setV] = useState({ state: next[0] ?? material.lifecycle, successor: material.successor ?? "", end_of_sale: material.end_of_sale ?? "",
    end_of_support: material.end_of_support ?? "", note: "" });
  useEffect(() => { matApi.items().then((m) => setMaterials(m.filter((x) => x.id !== material.id && ["active", "draft"].includes(x.lifecycle) && x.unit === material.unit))).catch(() => undefined); }, [material]);
  const needsSuccessor = v.state === "end_of_life";
  const save = async () => {
    if (await run(matApi.setLifecycle(material.id, { state: v.state as Lifecycle, successor: v.successor || undefined, end_of_sale: v.end_of_sale || undefined,
      end_of_support: v.end_of_support || undefined, note: v.note || undefined }), `${material.code} is now ${LIFECYCLE_LABEL[v.state as Lifecycle]}`)) onClose();
  };
  const WHAT: Record<Lifecycle, string> = {
    draft: "Set up, not used yet.", active: "Bought and used.",
    phase_out: "No longer bought. Orders use up its stock first, then its successor.",
    end_of_life: "No longer bought or used - orders get the successor instead.",
    obsolete: "Retired. Only when none is left in good stock or held for an order.",
  };
  return (
    <Modal onClose={onClose} title={`Lifecycle of ${material.code}`} size="md"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={!next.length || (needsSuccessor && !v.successor)} onClick={save}>Save</button></div>}>
      <div className="space-y-4">
        <LifecycleStepper state={material.lifecycle} />
        {next.length === 0 ? <p className="text-sm text-slate-400">{material.code} is retired - nothing follows.</p> : (
          <div className="grid gap-2">
            {next.map((s) => (
              <button key={s} type="button" onClick={() => setV({ ...v, state: s })}
                className={`rounded-xl border p-3 text-left ${v.state === s ? "border-sky-500 bg-sky-500/10" : "border-slate-700 hover:border-slate-500"}`}>
                <p className="flex items-center gap-2 text-sm font-semibold text-slate-100"><span className={`h-2.5 w-2.5 rounded-full ${STEP_TONE[s]}`} aria-hidden />{LIFECYCLE_LABEL[s]}</p>
                <p className="mt-0.5 text-xs text-slate-400">{WHAT[s]}</p>
              </button>
            ))}
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={`Successor${needsSuccessor ? " (needed)" : ""}`} className="sm:col-span-2" hint="What orders get instead - counted the same way">
            <select className={INPUT} value={v.successor} onChange={(e) => setV({ ...v, successor: e.target.value })}>
              <option value="">—</option>
              {materials.map((m) => <option key={m.id} value={m.code}>{m.code} · {m.name}</option>)}
            </select>
          </Field>
          <Field label="End of sale"><input type="date" className={INPUT} value={v.end_of_sale} onChange={(e) => setV({ ...v, end_of_sale: e.target.value })} /></Field>
          <Field label="End of support"><input type="date" className={INPUT} value={v.end_of_support} onChange={(e) => setV({ ...v, end_of_support: e.target.value })} /></Field>
          <Field label="Why" className="sm:col-span-2"><input className={INPUT} value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} placeholder="e.g. Vendor end-of-sale notice EOS-2027-04" /></Field>
        </div>
      </div>
    </Modal>
  );
}

/** Units by state - one bar, a segment per state (its share), a legend under it. */
function UnitsBar({ counts }: { counts: Record<string, number> }) {
  const order = ["in_stock", "reserved", "issued", "installed", "returned", "blocked", "rma", "scrapped"];
  const total = order.reduce((s, k) => s + (counts[k] ?? 0), 0);
  if (!total) return <p className="text-sm text-slate-500">No serialised units yet.</p>;
  const tone: Record<string, string> = { in_stock: "bg-emerald-500", reserved: "bg-sky-500", issued: "bg-violet-500", installed: "bg-slate-400",
    returned: "bg-amber-500", blocked: "bg-orange-500", rma: "bg-fuchsia-500", scrapped: "bg-red-500" };
  const shown = order.filter((k) => counts[k]);
  return (
    <div className="space-y-2">
      <div className="flex h-3 w-full gap-0.5 overflow-hidden rounded-full">
        {shown.map((k) => <span key={k} className={tone[k]} style={{ width: `${(100 * counts[k]) / total}%` }} title={`${nice(k)}: ${counts[k]}`} />)}
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {shown.map((k) => <span key={k} className="flex items-center gap-1.5 text-slate-300"><span className={`h-2 w-2 rounded-sm ${tone[k]}`} aria-hidden />{nice(k)} <span className="text-slate-500">{counts[k]}</span></span>)}
      </div>
    </div>
  );
}

export function LifecycleTab({ run, openMaterial }: { run: Run; openMaterial: (id: number) => void }) {
  const [ov, setOv] = useState<LifecycleOverview | null>(null);
  const [units, setUnits] = useState<Unit[] | null>(null);
  const [rmas, setRmas] = useState<Rma[]>([]);
  const [filter, setFilter] = useState({ q: "", status: "", warranty: "" });
  const [unit, setUnit] = useState<string | null>(null);
  const [returning, setReturning] = useState<Partial<{ material: string; location: string; serials: string }> | null>(null);
  const [acting, setActing] = useState<{ rma: Rma; action: "authorise" | "replace" | "credit" | "reject" } | null>(null);
  const load = useCallback(() => {
    matApi.lifecycle().then(setOv).catch(() => setOv(null));
    matApi.rmas("").then(setRmas).catch(() => setRmas([]));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    const t = setTimeout(() => matApi.units(filter).then(setUnits).catch(() => setUnits([])), 200);
    return () => clearTimeout(t);
  }, [filter]);
  const go: Run = async (p, d) => { const ok = await run(p, d); if (ok) { load(); matApi.units(filter).then(setUnits).catch(() => undefined); } return ok; };
  return (
    <div className="space-y-4">
      {ov && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-6">
          <Stat label="Active materials" value={ov.materials.active ?? 0} sub={`${ov.materials.draft ?? 0} draft`} />
          <Stat label="Phasing out" value={(ov.materials.phase_out ?? 0) + (ov.materials.end_of_life ?? 0)} sub={`${ov.materials.end_of_life ?? 0} end of life`} tone={(ov.materials.phase_out ?? 0) + (ov.materials.end_of_life ?? 0) ? "text-amber-300" : undefined} />
          <Stat label="Warranty ending" value={ov.warranty_expiring} sub="within 60 days" tone={ov.warranty_expiring ? "text-amber-300" : undefined} onClick={() => setFilter({ ...filter, warranty: "expiring" })} />
          <Stat label="Faulty in warranty" value={ov.faulty_in_warranty} sub="claim from the vendor" tone={ov.faulty_in_warranty ? "text-amber-300" : undefined} onClick={() => setFilter({ ...filter, status: "blocked" })} />
          <Stat label="Returns open" value={ov.rmas_open} sub="with vendors" />
          <Stat label="Blocked stock" value={ov.blocked_value.toLocaleString(undefined, { maximumFractionDigits: 0 })} sub="value waiting a decision" />
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <Panel title="Units by state">{ov ? <UnitsBar counts={ov.units} /> : null}</Panel>
        <Panel title="Ending soon / being replaced">
          {!ov || ov.ending.length === 0 ? <p className="text-sm text-slate-500">No material is phasing out or near its end of sale / support.</p> : (
            <ul className="divide-y divide-slate-800/70 text-sm">
              {ov.ending.map((m) => (
                <li key={m.id} className="flex flex-wrap items-center gap-2 py-1.5">
                  <button type="button" className="font-mono text-sky-300 hover:underline" onClick={() => openMaterial(m.id)}>{m.code}</button>
                  <Chip tone={m.lifecycle === "active" ? "emerald" : "amber"}>{LIFECYCLE_LABEL[m.lifecycle]}</Chip>
                  <span className="min-w-0 flex-1 truncate text-xs text-slate-400">{m.successor ? `→ ${m.successor}` : "no successor"}</span>
                  <span className="text-xs text-slate-400">{m.end_of_sale ? `EoS ${m.end_of_sale}` : ""}{m.end_of_support ? ` · EoSup ${m.end_of_support}` : ""} · {m.on_hand} left</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>

      <Section title="Units" count={units?.length} action={<button type="button" className={BTN_WARN} onClick={() => setReturning({})}>↩ Return to vendor</button>}>
        <div className="flex flex-wrap gap-2">
          <input className={`${INPUT} max-w-xs`} placeholder="Serial number…" value={filter.q} onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
          <select className={`${INPUT} max-w-[11rem]`} value={filter.status} onChange={(e) => setFilter({ ...filter, status: e.target.value })} aria-label="State">
            <option value="">Every state</option>
            {Object.keys(UNIT_TONE).map((s) => <option key={s} value={s}>{nice(s)}</option>)}
          </select>
          <select className={`${INPUT} max-w-[11rem]`} value={filter.warranty} onChange={(e) => setFilter({ ...filter, warranty: e.target.value })} aria-label="Warranty">
            <option value="">Any warranty</option><option value="expiring">Ending in 60 days</option><option value="expired">Expired</option>
          </select>
        </div>
        {units === null ? <p className="text-sm text-slate-500">Loading…</p> : units.length === 0 ? <Empty>No units match.</Empty> : (
          <div className={`${CARD} thin-scroll max-h-[28rem] overflow-auto`}>
            <table className="w-full min-w-[760px] text-left text-sm">
              <thead className="sticky top-0 bg-slate-900 text-[11px] uppercase tracking-wider text-slate-500">
                <tr><th className="px-3 py-2">Serial</th><th>Material</th><th>State</th><th>Condition</th><th>Where</th><th>Warranty</th><th className="px-3">Vendor</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {units.map((u) => (
                  <tr key={u.id} className="cursor-pointer hover:bg-slate-800/40" onClick={() => setUnit(u.serial)}>
                    <td className="px-3 py-1.5 font-mono text-slate-100">{u.serial}</td>
                    <td className="text-slate-300">{u.material}</td>
                    <td><Chip tone={UNIT_TONE[u.status] ?? "slate"}>{nice(u.status)}</Chip></td>
                    <td className="text-xs text-slate-400">{u.condition}{u.refurbished_count ? ` ×${u.refurbished_count}` : ""}</td>
                    <td className="text-xs text-slate-400">{u.location ?? (u.order_id ? `order #${u.order_id}` : "—")}</td>
                    <td><Chip tone={WARRANTY_TONE[u.warranty]}>{u.warranty_until ? `${u.warranty} · ${u.warranty_until}` : "none"}</Chip></td>
                    <td className="px-3 text-xs text-slate-400">{u.vendor ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Section title="Returns to vendors (RMA)" count={rmas.length}>
        {rmas.length === 0 ? <Empty>No returns yet. Mark a unit faulty, then return it to its vendor.</Empty> : (
          <div className="space-y-2">
            {rmas.map((r) => (
              <div key={r.id} className={`${CARD} flex flex-wrap items-center gap-2 p-3`}>
                <span className="font-mono text-sm font-bold text-slate-100">{r.number}</span>
                <Chip tone={RMA_TONE[r.status] ?? "slate"}>{r.status}</Chip>
                <span className="text-xs text-slate-300">{r.quantity} × {r.material} · {nice(r.reason)}</span>
                <span className="text-xs text-slate-500">{r.vendor}{r.vendor_rma ? ` · ${r.vendor_rma}` : ""}{r.serials.length ? ` · ${r.serials.join(", ")}` : ""}</span>
                {r.replacement_serials.length > 0 && <span className="text-xs text-emerald-300">replaced by {r.replacement_serials.join(", ")}</span>}
                {r.credit_amount > 0 && <span className="text-xs text-emerald-300">credited {r.credit_amount.toLocaleString()}</span>}
                <span className="flex-1" />
                {r.status === "requested" && <button type="button" className={BTN} onClick={() => setActing({ rma: r, action: "authorise" })}>Record authorisation</button>}
                {["requested", "authorised"].includes(r.status) && <button type="button" className={BTN_PRIMARY} onClick={() => go(matApi.rmaAction(r.id, "ship"), `${r.number} shipped to the vendor`)}>Ship to vendor</button>}
                {r.status === "shipped" && <button type="button" className={BTN_GO} onClick={() => setActing({ rma: r, action: "replace" })}>Replaced</button>}
                {r.status === "shipped" && <button type="button" className={BTN_GO} onClick={() => setActing({ rma: r, action: "credit" })}>Credited</button>}
                {["requested", "authorised", "shipped"].includes(r.status) && <button type="button" className={BTN_DANGER} onClick={() => setActing({ rma: r, action: "reject" })}>Rejected</button>}
              </div>
            ))}
          </div>
        )}
      </Section>

      {unit && <UnitDrawer serial={unit} run={go} onClose={() => setUnit(null)} onReturn={(u) => { setUnit(null); setReturning({ material: u.material, location: u.location ?? "", serials: u.serial }); }} />}
      {returning && <RmaForm value={returning} run={go} onClose={() => setReturning(null)} />}
      {acting && <RmaActionForm {...acting} run={go} onClose={() => setActing(null)} />}
    </div>
  );
}

function UnitDrawer({ serial, run, onClose, onReturn }: { serial: string; run: Run; onClose: () => void; onReturn: (u: Unit) => void }) {
  const [u, setU] = useState<UnitHistory | null>(null);
  const [cert, setCert] = useState("");
  const load = useCallback(() => { matApi.unit(serial).then(setU).catch(() => setU(null)); }, [serial]);
  useEffect(load, [load]);
  const go = async (p: Promise<unknown>, d: string) => { if (await run(p, d)) load(); };
  if (!u) return null;
  const faultyLike = ["blocked", "returned"].includes(u.status);
  return (
    <Drawer onClose={onClose} title={`Unit ${u.serial}`} subtitle={`${u.material} · ${u.material_name}`} width="max-w-2xl">
      <div className="space-y-4">
        <div className="flex flex-wrap gap-2">
          <Chip tone={UNIT_TONE[u.status] ?? "slate"}>{nice(u.status)}</Chip>
          <Chip>{u.condition}{u.refurbished_count ? ` · refurbished ×${u.refurbished_count}` : ""}</Chip>
          <Chip tone={WARRANTY_TONE[u.warranty]}>{u.warranty_until ? `warranty ${u.warranty} · ${u.warranty_until}` : "no warranty"}</Chip>
          {u.vendor && <Chip tone="sky">{u.vendor}</Chip>}
        </div>
        <div className="flex flex-wrap gap-2">
          {u.status === "in_stock" && <button type="button" className={BTN_WARN} onClick={() => go(matApi.unitAction(u.serial, "faulty"), `${u.serial} marked faulty - blocked`)}>Mark faulty</button>}
          {faultyLike && <button type="button" className={BTN_GO} onClick={() => go(matApi.unitAction(u.serial, "refurbish", { note: "Tested and refurbished" }), `${u.serial} refurbished - back in stock`)}>Refurbished - back to stock</button>}
          {faultyLike && !u.rma_id && <button type="button" className={BTN_PRIMARY} onClick={() => onReturn(u)}>Return to vendor</button>}
          {faultyLike && (
            <span className="flex items-center gap-1">
              <input className={`${INPUT} w-40 py-1 text-xs`} placeholder="E-waste certificate" value={cert} onChange={(e) => setCert(e.target.value)} />
              <button type="button" className={BTN_DANGER} onClick={() => go(matApi.unitAction(u.serial, "dispose", { certificate: cert }), `${u.serial} disposed of`)}>Dispose</button>
            </span>
          )}
        </div>
        <Panel title="Its life">
          <ol className="relative space-y-3 border-l border-slate-800 pl-4">
            {u.history.map((h, i) => (
              <li key={i} className="relative">
                <span className={`absolute -left-[1.3rem] top-1 h-2.5 w-2.5 rounded-full ring-2 ring-slate-900 ${h.kind === "event" ? "bg-violet-400" : "bg-sky-400"}`} aria-hidden />
                <p className="text-xs font-semibold text-slate-200">{h.label} <span className="font-normal text-slate-500">· {fmtWhen(h.at)}</span></p>
                {h.detail && <p className="text-[11px] text-slate-400">{h.detail}</p>}
                {h.reference && <p className="text-[10px] text-slate-500">{h.reference}</p>}
              </li>
            ))}
          </ol>
        </Panel>
      </div>
    </Drawer>
  );
}

function RmaForm({ value, run, onClose }: { value: Partial<{ material: string; location: string; serials: string }>; run: Run; onClose: () => void }) {
  const [materials, setMaterials] = useState<Material[]>([]);
  const [locations, setLocations] = useState<MatLocation[]>([]);
  const [v, setV] = useState({ material: value.material ?? "", location: value.location ?? "", serials: value.serials ?? "", quantity: "1", reason: "faulty", note: "" });
  useEffect(() => {
    matApi.items().then(setMaterials).catch(() => undefined);
    matApi.locations().then((l) => { setLocations(l); setV((x) => ({ ...x, location: x.location || l.find((y) => y.kind === "returns")?.code || l[0]?.code || "" })); }).catch(() => undefined);
  }, []);
  const m = materials.find((x) => x.code === v.material);
  const save = async () => {
    if (await run(matApi.createRma({ material: v.material, location: v.location, serials: v.serials || undefined, quantity: m?.serialised ? undefined : Number(v.quantity) || 1,
      reason: v.reason, note: v.note || undefined }), "Return raised with the vendor")) onClose();
  };
  return (
    <Modal onClose={onClose} title="Return to vendor (RMA)" size="md"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={!v.material || !v.location} onClick={save}>Raise the return</button></div>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Material"><select className={INPUT} value={v.material} onChange={(e) => setV({ ...v, material: e.target.value })}><option value="">Choose…</option>{materials.map((x) => <option key={x.id} value={x.code}>{x.code} · {x.name} ({x.blocked} blocked)</option>)}</select></Field>
        <Field label="From (where they are blocked)"><select className={INPUT} value={v.location} onChange={(e) => setV({ ...v, location: e.target.value })}>{locations.map((l) => <option key={l.id} value={l.code}>{l.code} · {l.name}</option>)}</select></Field>
        {m?.serialised !== false
          ? <Field label="Serial numbers" className="sm:col-span-2" hint="Each must be blocked (faulty) at that location"><textarea rows={2} className={INPUT} value={v.serials} onChange={(e) => setV({ ...v, serials: e.target.value })} /></Field>
          : <Field label="Quantity"><input type="number" min={1} className={INPUT} value={v.quantity} onChange={(e) => setV({ ...v, quantity: e.target.value })} /></Field>}
        <Field label="Why" className="sm:col-span-2">
          <div className="flex flex-wrap gap-1.5">
            {["dead_on_arrival", "faulty", "warranty", "wrong_item", "damaged"].map((r) => (
              <button key={r} type="button" onClick={() => setV({ ...v, reason: r })}
                className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${v.reason === r ? "border-sky-500 bg-sky-500/15 text-sky-100" : "border-slate-700 text-slate-300"}`}>{nice(r)}</button>
            ))}
          </div>
        </Field>
        <Field label="Note" className="sm:col-span-2"><input className={INPUT} value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} placeholder="e.g. no PON light after power-up" /></Field>
      </div>
      <p className="mt-3 text-[11px] text-slate-500">A vendor connected system to system authorises it at once; otherwise record its RMA number when it comes.</p>
    </Modal>
  );
}

function RmaActionForm({ rma, action, run, onClose }: { rma: Rma; action: "authorise" | "replace" | "credit" | "reject"; run: Run; onClose: () => void }) {
  const [v, setV] = useState({ vendor_rma: "", serials: "", amount: String(rma.value || ""), number: "", reason: "" });
  const title = { authorise: "Vendor's RMA authorisation", replace: "Replacement units received", credit: "Credit note received", reject: "Rejected by the vendor" }[action];
  const save = async () => {
    const body = action === "authorise" ? { vendor_rma: v.vendor_rma } : action === "replace" ? { serials: v.serials } :
      action === "credit" ? { amount: Number(v.amount) || 0, number: v.number || undefined } : { reason: v.reason || undefined };
    if (await run(matApi.rmaAction(rma.id, action, body), `${rma.number}: ${title.toLowerCase()}`)) onClose();
  };
  return (
    <Modal onClose={onClose} title={`${rma.number} - ${title}`} size="sm"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} onClick={save}>Save</button></div>}>
      <div className="space-y-3">
        {action === "authorise" && <Field label="RMA number"><input className={INPUT} value={v.vendor_rma} onChange={(e) => setV({ ...v, vendor_rma: e.target.value })} /></Field>}
        {action === "replace" && <Field label={`New serial numbers (${rma.quantity})`} hint="They come into the store the units left from"><textarea rows={3} className={INPUT} value={v.serials} onChange={(e) => setV({ ...v, serials: e.target.value })} /></Field>}
        {action === "credit" && <>
          <Field label="Credit amount"><input type="number" min={0} className={INPUT} value={v.amount} onChange={(e) => setV({ ...v, amount: e.target.value })} /></Field>
          <Field label="Credit note number"><input className={INPUT} value={v.number} onChange={(e) => setV({ ...v, number: e.target.value })} /></Field>
        </>}
        {action === "reject" && <Field label="Why" hint={rma.status === "shipped" ? "The units come back to the store, blocked" : undefined}><input className={INPUT} value={v.reason} onChange={(e) => setV({ ...v, reason: e.target.value })} /></Field>}
      </div>
    </Modal>
  );
}
