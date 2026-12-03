import { useCallback, useEffect, useState } from "react";
import { errText, matApi, type Material, type PurchaseOrder, type Scorecard, type Vendor, type VendorDoc } from "../../api/materials";
import { Drawer, Modal } from "../ui/Overlay";
import { BTN, BTN_GO, BTN_PRIMARY, CARD, Chip, Empty, Field, INPUT, Panel, Section, Stat } from "../../pages/fieldservice/ui";
import { fmtWhen } from "../../pages/fieldservice/style";

/** Material Management - vendors as trading partners: how each performs (scorecard), its price list, the documents exchanged
 * with it (PO, acknowledgement, shipment notice, invoice, RMA, credit note) and - on a purchase order - the vendor's side. */

export type Run = (what: Promise<unknown>, done?: string) => Promise<boolean>;
const money = (n: number) => n.toLocaleString(undefined, { maximumFractionDigits: 0 });
const pct = (n: number | null) => (n == null ? "—" : `${n.toFixed(n % 1 ? 1 : 0)}%`);

export const HOW: Record<string, { label: string; icon: string; tone: "sky" | "violet" | "slate" }> = {
  api: { label: "System to system", icon: "🔗", tone: "sky" }, email: { label: "E-mail", icon: "✉️", tone: "violet" }, manual: { label: "By hand", icon: "✍️", tone: "slate" },
};
export const DOC_LOOK: Record<string, { label: string; icon: string }> = {
  po: { label: "Purchase order", icon: "🧾" }, ack: { label: "Acknowledgement", icon: "✅" }, asn: { label: "Shipment notice", icon: "🚚" },
  invoice: { label: "Invoice", icon: "💰" }, rma: { label: "Return request", icon: "↩️" }, rma_ack: { label: "RMA authorisation", icon: "🔖" },
  credit_note: { label: "Credit note", icon: "💳" },
};
const DOC_TONE: Record<string, "slate" | "sky" | "emerald" | "amber" | "red" | "violet"> = {
  sent: "sky", recorded: "slate", received: "violet", open: "amber", applied: "emerald", matched: "emerald", posted: "emerald", mismatch: "red",
  rejected: "red", failed: "red",
};

/** A 0-5 rating as five pips - the number beside them is what a screen reader hears. */
function Rating({ value }: { value: number | null }) {
  if (value == null) return <span className="text-xs text-slate-500">not rated yet</span>;
  return (
    <span className="inline-flex items-center gap-1" title={`${value} of 5`}>
      {[1, 2, 3, 4, 5].map((i) => (
        <span key={i} className={`h-2 w-4 rounded-sm ${value >= i - 0.25 ? "bg-emerald-400" : value >= i - 0.75 ? "bg-emerald-400/50" : "bg-slate-700"}`} aria-hidden />
      ))}
      <span className="ml-1 text-xs font-semibold text-slate-200">{value.toFixed(1)}</span>
    </span>
  );
}

/** A thin bar for a percentage (100 = full). */
function Meter({ value, good = 90, warn = 75 }: { value: number | null; good?: number; warn?: number }) {
  if (value == null) return <span className="text-xs text-slate-500">—</span>;
  const tone = value >= good ? "bg-emerald-400" : value >= warn ? "bg-amber-400" : "bg-red-400";
  return (
    <span className="inline-flex min-w-[5.5rem] items-center gap-2" title={pct(value)}>
      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-800"><span className={`block h-full rounded-full ${tone}`} style={{ width: `${Math.min(100, value)}%` }} /></span>
      <span className="w-10 text-right text-xs text-slate-300">{pct(value)}</span>
    </span>
  );
}

export function VendorsTab({ run, isAdmin }: { run: Run; isAdmin: boolean }) {
  const [rows, setRows] = useState<Scorecard[] | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const [editing, setEditing] = useState<Partial<Vendor> | null>(null);
  const [ops, setOps] = useState<Record<string, boolean> | null>(null);
  const load = useCallback(() => {
    matApi.scorecard().then(setRows).catch(() => setRows([]));
    matApi.integration().then((i) => setOps(i.vendor_operations)).catch(() => setOps({}));
  }, []);
  useEffect(load, [load]);
  const go: Run = async (p, d) => { const ok = await run(p, d); if (ok) load(); return ok; };
  const connected = ops && Object.values(ops).some(Boolean);
  return (
    <div className="space-y-4">
      {ops && !connected && (
        <Panel>
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-2xl" aria-hidden>🔗</span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-slate-100">Trade with vendors system to system</p>
              <p className="text-xs text-slate-400">Purchase orders, acknowledgements, shipment notices with serial numbers, invoices and returns go through the Integration Hub. Until a vendor's system is connected, they are recorded by hand or e-mail.</p>
            </div>
            {isAdmin && <button type="button" className={BTN_PRIMARY} onClick={() => go(matApi.connectVendorSim(), "The simulated vendor system is connected - set a vendor to “System to system”")}>Connect the simulated vendor (demo)</button>}
          </div>
        </Panel>
      )}
      <Section title="Vendors" count={rows?.length} action={<button type="button" className={BTN_PRIMARY} onClick={() => setEditing({ lead_time_days: 7, integration: "manual", payment_terms_days: 30, currency: "INR" })}>+ Vendor</button>}>
        {rows === null ? <p className="text-sm text-slate-500">Loading…</p> : rows.length === 0 ? <Empty>No vendors yet.</Empty> : (
          <div className={`${CARD} thin-scroll overflow-x-auto`}>
            <table className="w-full min-w-[900px] text-left text-sm">
              <thead className="text-[11px] uppercase tracking-wider text-slate-500">
                <tr className="border-b border-slate-800">
                  <th className="px-3 py-2">Vendor</th><th>How</th><th>Rating</th><th>On time</th><th>Fill rate</th><th className="text-right">Lead time</th>
                  <th className="text-right">Returns</th><th>Invoices matched</th><th className="px-3 text-right">Spend</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {rows.map((s) => (
                  <tr key={s.vendor_id} className={`cursor-pointer hover:bg-slate-800/40 ${s.active ? "" : "opacity-50"}`} onClick={() => setOpen(s.vendor_id)}>
                    <td className="px-3 py-2"><span className="font-semibold text-slate-100">{s.vendor}</span><span className="block text-[11px] text-slate-500">{s.orders} orders · {s.open_orders} open</span></td>
                    <td><Chip tone={HOW[s.integration]?.tone ?? "slate"}>{HOW[s.integration]?.icon} {HOW[s.integration]?.label ?? s.integration}</Chip></td>
                    <td><Rating value={s.rating} /></td>
                    <td><Meter value={s.on_time_pct} /></td>
                    <td><Meter value={s.fill_rate_pct} /></td>
                    <td className="text-right text-slate-300">{s.avg_lead_days == null ? "—" : `${s.avg_lead_days} d`}</td>
                    <td className={`text-right ${s.return_rate_pct && s.return_rate_pct > 3 ? "text-amber-300" : "text-slate-300"}`}>{pct(s.return_rate_pct)}</td>
                    <td><Meter value={s.invoice_match_pct} /></td>
                    <td className="px-3 text-right text-slate-300">{money(s.spend)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="text-[11px] text-slate-500">Rating (0–5): on-time delivery 40%, fill rate 25%, quality (returns) 25%, invoices matching 10% - over what is known so far.</p>
      </Section>
      {open !== null && <VendorDrawer id={open} run={go} onClose={() => { setOpen(null); load(); }} onEdit={(v) => setEditing(v)} />}
      {editing && <VendorForm value={editing} run={go} onClose={() => setEditing(null)} />}
    </div>
  );
}

export function VendorForm({ value, run, onClose }: { value: Partial<Vendor>; run: Run; onClose: () => void }) {
  const [v, setV] = useState<Partial<Vendor>>(value);
  const set = (p: Partial<Vendor>) => setV((x) => ({ ...x, ...p }));
  const save = async () => {
    const { id, ...body } = v;
    if (await run(matApi.saveVendor(body, id), `${v.name} saved`)) onClose();
  };
  return (
    <Modal onClose={onClose} title={value.id ? `Edit ${value.name}` : "New vendor"} size="md"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={!v.name} onClick={save}>Save</button></div>}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Name"><input className={INPUT} value={v.name ?? ""} onChange={(e) => set({ name: e.target.value })} /></Field>
        <Field label="Vendor code"><input className={INPUT} value={v.code ?? ""} onChange={(e) => set({ code: e.target.value.toUpperCase() })} placeholder="V-OPTI" /></Field>
        <Field label="GSTIN"><input className={`${INPUT} font-mono`} value={v.gstin ?? ""} onChange={(e) => set({ gstin: e.target.value.toUpperCase() })} /></Field>
        <Field label="Contact person"><input className={INPUT} value={v.contact_name ?? ""} onChange={(e) => set({ contact_name: e.target.value })} /></Field>
        <Field label="E-mail"><input className={INPUT} value={v.email ?? ""} onChange={(e) => set({ email: e.target.value })} /></Field>
        <Field label="Phone"><input className={INPUT} value={v.phone ?? ""} onChange={(e) => set({ phone: e.target.value })} /></Field>
        <Field label="Address" className="sm:col-span-2"><input className={INPUT} value={v.address ?? ""} onChange={(e) => set({ address: e.target.value })} /></Field>
        <Field label="Documents go" className="sm:col-span-2" hint={v.integration === "api" ? `Through the Integration Hub operations ${v.hub_prefix || "VENDOR"}_PO_SEND / _STATUS / _RMA_SEND` : "Recorded here; send them yourself and record what the vendor sends back"}>
          <div className="flex flex-wrap gap-1.5">
            {(["api", "email", "manual"] as const).map((k) => (
              <button key={k} type="button" onClick={() => set({ integration: k })}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${v.integration === k ? "border-sky-500 bg-sky-500/15 text-sky-100" : "border-slate-700 text-slate-300 hover:border-slate-500"}`}>
                {HOW[k].icon} {HOW[k].label}
              </button>
            ))}
          </div>
        </Field>
        {v.integration === "api" && <Field label="Integration Hub prefix"><input className={`${INPUT} font-mono`} value={v.hub_prefix ?? "VENDOR"} onChange={(e) => set({ hub_prefix: e.target.value.toUpperCase() })} /></Field>}
        <Field label="Lead time (days)"><input type="number" min={0} className={INPUT} value={v.lead_time_days ?? 7} onChange={(e) => set({ lead_time_days: Number(e.target.value) })} /></Field>
        <Field label="Payment terms (days)"><input type="number" min={0} className={INPUT} value={v.payment_terms_days ?? 30} onChange={(e) => set({ payment_terms_days: Number(e.target.value) })} /></Field>
        <Field label="Currency"><input className={INPUT} value={v.currency ?? "INR"} maxLength={3} onChange={(e) => set({ currency: e.target.value.toUpperCase() })} /></Field>
        {value.id && <label className="flex items-center gap-2 text-sm text-slate-300"><input type="checkbox" checked={v.active !== false} onChange={(e) => set({ active: e.target.checked })} /> Active</label>}
      </div>
    </Modal>
  );
}

function VendorDrawer({ id, run, onClose, onEdit }: { id: number; run: Run; onClose: () => void; onEdit: (v: Vendor) => void }) {
  const [v, setV] = useState<Awaited<ReturnType<typeof matApi.vendor>> | null>(null);
  const [materials, setMaterials] = useState<Material[]>([]);
  const [line, setLine] = useState({ material: "", vendor_part_no: "", unit_price: "", lead_time_days: "", preferred: true });
  const load = useCallback(() => { matApi.vendor(id).then(setV).catch(() => setV(null)); }, [id]);
  useEffect(load, [load]);
  useEffect(() => { matApi.items().then(setMaterials).catch(() => undefined); }, []);
  const go = async (p: Promise<unknown>, d: string) => { if (await run(p, d)) load(); };
  if (!v) return null;
  const s = v.scorecard;
  return (
    <Drawer onClose={onClose} title={v.name} subtitle={[v.code, v.gstin, HOW[v.integration]?.label].filter(Boolean).join(" · ")} width="max-w-3xl"
      footer={<div className="flex justify-end"><button type="button" className={BTN} onClick={() => onEdit(v)}>Edit vendor</button></div>}>
      <div className="space-y-4">
        {s && (
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="Rating" value={s.rating == null ? "—" : `${s.rating} / 5`} />
            <Stat label="On time" value={pct(s.on_time_pct)} sub={s.avg_lead_days == null ? undefined : `${s.avg_lead_days} days on average`} />
            <Stat label="Returns" value={pct(s.return_rate_pct)} sub={`${s.returned} of ${s.units_supplied} units`} />
            <Stat label="Spend" value={money(s.spend)} sub={`${s.orders} orders`} />
          </div>
        )}
        <Panel title="Price list">
          {v.items.length === 0 ? <p className="text-sm text-slate-500">No prices yet - add what you buy from them.</p> : (
            <ul className="divide-y divide-slate-800/70 text-sm">
              {v.items.map((o) => (
                <li key={o.id} className={`flex flex-wrap items-center gap-2 py-1.5 ${o.expired ? "opacity-50" : ""}`}>
                  <span className="font-mono text-slate-200">{o.material}</span>
                  <span className="text-xs text-slate-500">{o.vendor_part_no || o.material_name}</span>
                  {o.preferred && <Chip tone="emerald">preferred</Chip>}
                  {o.expired && <Chip tone="amber">expired</Chip>}
                  <span className="flex-1" />
                  <span className="text-xs text-slate-400">MOQ {o.moq} · {o.lead_time_days} d</span>
                  <span className="w-20 text-right font-semibold text-slate-100">{money(o.unit_price)}</span>
                  {!o.preferred && <button type="button" className="text-xs text-sky-300 hover:underline" onClick={() => go(matApi.saveVendorItem({ preferred: true }, o.id), `${v.name} is preferred for ${o.material}`)}>Make preferred</button>}
                  <button type="button" className="text-xs text-red-300 hover:underline" onClick={() => go(matApi.deleteVendorItem(o.id), "Removed")}>Remove</button>
                </li>
              ))}
            </ul>
          )}
          <div className="mt-3 grid gap-2 rounded-lg border border-dashed border-slate-700 p-2 sm:grid-cols-6">
            <select className={`${INPUT} sm:col-span-2`} value={line.material} onChange={(e) => setLine({ ...line, material: e.target.value })} aria-label="Material">
              <option value="">Material…</option>
              {materials.filter((m) => !v.items.some((o) => o.material_id === m.id)).map((m) => <option key={m.id} value={m.code}>{m.code} · {m.name}</option>)}
            </select>
            <input className={INPUT} placeholder="Their part no." value={line.vendor_part_no} onChange={(e) => setLine({ ...line, vendor_part_no: e.target.value })} />
            <input className={INPUT} type="number" min={0} placeholder="Price" value={line.unit_price} onChange={(e) => setLine({ ...line, unit_price: e.target.value })} />
            <input className={INPUT} type="number" min={0} placeholder="Lead days" value={line.lead_time_days} onChange={(e) => setLine({ ...line, lead_time_days: e.target.value })} />
            <button type="button" className={BTN_PRIMARY} disabled={!line.material || line.unit_price === ""} onClick={() => go(matApi.saveVendorItem({
              vendor: String(v.id), material: line.material, vendor_part_no: line.vendor_part_no, unit_price: Number(line.unit_price),
              lead_time_days: line.lead_time_days ? Number(line.lead_time_days) : undefined, preferred: line.preferred,
            }), "Price added").then(() => setLine({ material: "", vendor_part_no: "", unit_price: "", lead_time_days: "", preferred: true }))}>Add</button>
          </div>
        </Panel>
        <Panel title="Documents">
          <DocList docs={v.documents} />
        </Panel>
        {v.rmas.length > 0 && (
          <Panel title="Returns">
            <ul className="text-sm">{v.rmas.map((r) => <li key={r.id} className="flex gap-2 py-0.5"><span className="font-mono text-slate-200">{r.number}</span><Chip>{r.status}</Chip><span className="text-xs text-slate-400">{r.quantity} × {r.material} · {r.reason.replace(/_/g, " ")}</span></li>)}</ul>
          </Panel>
        )}
      </div>
    </Drawer>
  );
}

export function DocList({ docs, onAction }: { docs: VendorDoc[]; onAction?: (d: VendorDoc, action: "receive" | "match" | "post") => void }) {
  if (!docs.length) return <p className="text-sm text-slate-500">Nothing exchanged yet.</p>;
  return (
    <ol className="relative space-y-2 border-l border-slate-800 pl-4">
      {docs.map((d) => (
        <li key={d.id} className="relative">
          <span className="absolute -left-[1.45rem] flex h-5 w-5 items-center justify-center rounded-full bg-slate-900 text-[11px] ring-2 ring-slate-800" aria-hidden>{DOC_LOOK[d.kind]?.icon ?? "•"}</span>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold text-slate-200">{d.direction === "out" ? "→" : "←"} {DOC_LOOK[d.kind]?.label ?? d.kind}</span>
            <span className="font-mono text-slate-400">{d.number}</span>
            <Chip tone={DOC_TONE[d.status] ?? "slate"}>{d.status}</Chip>
            {d.channel === "api" && <span className="text-[10px] text-sky-300">via Integration Hub</span>}
            {d.amount > 0 && <span className="text-slate-300">{money(d.amount)}</span>}
            {d.purchase_order && <span className="text-slate-500">{d.purchase_order}</span>}
            <span className="flex-1" />
            {onAction && d.kind === "asn" && d.status === "open" && <button type="button" className={BTN_GO} onClick={() => onAction(d, "receive")}>Receive this shipment</button>}
            {onAction && d.kind === "invoice" && (d.status === "received" || d.status === "mismatch") && <button type="button" className={BTN} onClick={() => onAction(d, "match")}>Match again</button>}
            {onAction && d.kind === "invoice" && d.status === "matched" && <button type="button" className={BTN_GO} onClick={() => onAction(d, "post")}>Post to ERP</button>}
            <span className="text-slate-500">{fmtWhen(d.at)}</span>
          </div>
          {(d.note || (d.lines ?? []).some((l) => l.serials?.length)) && (
            <p className="mt-0.5 text-[11px] text-slate-500">
              {d.note}{(d.lines ?? []).filter((l) => l.serials?.length).map((l) => ` · ${l.materialCode}: ${l.serials!.slice(0, 4).join(", ")}${l.serials!.length > 4 ? ` +${l.serials!.length - 4}` : ""}`).join("")}
            </p>
          )}
        </li>
      ))}
    </ol>
  );
}

/** On a purchase order: the vendor's side - sent how, the vendor's order number and promised date, the documents, and what
 * to do next (ask the vendor's system, record what came by e-mail, receive a shipment, post the invoice). */
export function PoVendorSide({ po, run }: { po: PurchaseOrder; run: Run }) {
  const [record, setRecord] = useState<null | "ack" | "asn" | "invoice">(null);
  if (po.kind === "requisition" || po.status === "cancelled") return null;
  const api = po.vendor_integration === "api";
  const invoiceTone = po.invoice_status === "posted" ? "emerald" : po.invoice_status === "mismatch" ? "red" : po.invoice_status === "matched" ? "sky" : "slate";
  return (
    <div className="mt-2 space-y-2 rounded-xl bg-slate-950/40 p-2">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {po.channel && <Chip tone={HOW[po.channel]?.tone ?? "slate"}>{HOW[po.channel]?.icon} {po.sent_at ? "sent" : "to send"} · {HOW[po.channel]?.label ?? po.channel}</Chip>}
        {po.vendor_ref ? <span className="text-slate-300">Vendor order <span className="font-mono">{po.vendor_ref}</span></span> : <span className="text-amber-300">Not acknowledged yet</span>}
        {po.promised_date && <span className="text-slate-400">promised {po.promised_date}</span>}
        {po.invoice_status !== "none" && <Chip tone={invoiceTone}>invoice {po.invoice_status}{po.erp_ref ? ` · ERP ${po.erp_ref}` : ""}</Chip>}
        <span className="flex-1" />
        {api && ["ordered", "partially_received", "received"].includes(po.status) && (
          <button type="button" className={BTN} onClick={() => run(matApi.poVendor(po.id, "sync"), "Asked the vendor's system - new documents are below")}>⟳ Ask the vendor</button>
        )}
        {!po.vendor_ref && ["ordered", "partially_received"].includes(po.status) && <button type="button" className={BTN} onClick={() => setRecord("ack")}>Record acknowledgement</button>}
        {!api && ["ordered", "partially_received"].includes(po.status) && <button type="button" className={BTN} onClick={() => setRecord("asn")}>Record shipment</button>}
        {!api && ["partially_received", "received"].includes(po.status) && po.invoice_status !== "posted" && <button type="button" className={BTN} onClick={() => setRecord("invoice")}>Record invoice</button>}
      </div>
      {po.documents.length > 0 && <DocList docs={po.documents} onAction={(d, a) => run(matApi.docAction(d.id, a), a === "receive" ? `Shipment ${d.number} received - serials booked in` : a === "post" ? "Posted to the ERP" : "Matched")} />}
      {record && <RecordDoc po={po} kind={record} run={run} onClose={() => setRecord(null)} />}
    </div>
  );
}

function RecordDoc({ po, kind, run, onClose }: { po: PurchaseOrder; kind: "ack" | "asn" | "invoice"; run: Run; onClose: () => void }) {
  const open = po.lines.filter((l) => l.open_qty > 0);
  const [v, setV] = useState({ number: "", promised_date: "", amount: String(po.total || ""), note: "" });
  const [lines, setLines] = useState(() => (kind === "asn" ? open : po.lines).map((l, i) => ({
    line: (po.lines.indexOf(l) + 1) * 10 || (i + 1) * 10, materialCode: l.material, quantity: String(kind === "asn" ? l.open_qty : l.quantity),
    unitPrice: String(l.unit_cost), serials: "", serialised: l.serialised,
  })));
  const save = async () => {
    const body = kind === "ack"
      ? matApi.poVendor(po.id, "acknowledge", { vendor_ref: v.number, promised_date: v.promised_date || undefined, note: v.note || undefined })
      : matApi.addVendorDoc({
        kind, purchase_order: po.number, number: v.number, amount: kind === "invoice" ? Number(v.amount) || 0 : undefined, note: v.note || undefined,
        lines: lines.map((l) => ({ line: l.line, materialCode: l.materialCode, quantity: Number(l.quantity) || 0,
          ...(kind === "invoice" ? { unitPrice: Number(l.unitPrice) || 0 } : { serials: l.serials.split(/[\s,;]+/).filter(Boolean) }) })),
      });
    if (await run(body, `${DOC_LOOK[kind].label} recorded`)) onClose();
  };
  return (
    <Modal onClose={onClose} title={`${DOC_LOOK[kind].label} for ${po.number}`} size="md"
      footer={<div className="flex justify-end gap-2"><button type="button" className={BTN} onClick={onClose}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={!v.number} onClick={save}>Record</button></div>}>
      <div className="space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={kind === "ack" ? "Vendor's order number" : kind === "asn" ? "Shipment / ASN number" : "Invoice number"}><input className={INPUT} value={v.number} onChange={(e) => setV({ ...v, number: e.target.value })} /></Field>
          {kind === "ack" && <Field label="Promised delivery"><input type="date" className={INPUT} value={v.promised_date} onChange={(e) => setV({ ...v, promised_date: e.target.value })} /></Field>}
          {kind === "invoice" && <Field label="Invoice amount (before tax)"><input type="number" min={0} className={INPUT} value={v.amount} onChange={(e) => setV({ ...v, amount: e.target.value })} /></Field>}
        </div>
        {kind !== "ack" && lines.map((l, i) => (
          <div key={i} className="grid gap-2 rounded-lg border border-slate-800 p-2 sm:grid-cols-[1fr_7rem_7rem]">
            <span className="self-center text-sm text-slate-200">{l.materialCode}</span>
            <input type="number" min={0} className={INPUT} aria-label={`Quantity of ${l.materialCode}`} value={l.quantity} onChange={(e) => setLines((x) => x.map((y, j) => (j === i ? { ...y, quantity: e.target.value } : y)))} />
            {kind === "invoice"
              ? <input type="number" min={0} className={INPUT} aria-label={`Price of ${l.materialCode}`} value={l.unitPrice} onChange={(e) => setLines((x) => x.map((y, j) => (j === i ? { ...y, unitPrice: e.target.value } : y)))} />
              : <span />}
            {kind === "asn" && l.serialised && (
              <textarea rows={2} className={`${INPUT} sm:col-span-3`} placeholder="Serial numbers on the shipment (one per unit)" value={l.serials}
                onChange={(e) => setLines((x) => x.map((y, j) => (j === i ? { ...y, serials: e.target.value } : y)))} />
            )}
          </div>
        ))}
        <Field label="Note"><input className={INPUT} value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} /></Field>
        {kind === "invoice" && <p className="text-[11px] text-slate-500">It is matched against what was ordered and received (quantity and price, 1% tolerance); a match is posted to the ERP.</p>}
      </div>
    </Modal>
  );
}
