/** Material Management (backend: experience/routes_materials.py) - a module of its own, licence "material_management". */
import { request } from "./client";

export type MatCategory = "cpe" | "sim" | "cable" | "accessory" | "consumable" | "network" | "other";

export interface Material {
  id: number; code: string; name: string; description: string; category: MatCategory; unit: string; serialised: boolean;
  standard_cost: number; reorder_point: number; reorder_qty: number; lead_time_days: number; vendor_id: number | null; vendor: string | null;
  inventory_type: string; active: boolean;
  on_hand: number; reserved: number; available: number; blocked: number; short: number; on_order: number; value: number; below_reorder: boolean;
  lifecycle: Lifecycle; successor_id: number | null; successor: string | null; manufacturer: string; mfr_part_no: string; hsn_code: string;
  warranty_months: number; end_of_sale: string | null; end_of_support: string | null;
}
export type Lifecycle = "draft" | "active" | "phase_out" | "end_of_life" | "obsolete";
export const LIFECYCLE_LABEL: Record<Lifecycle, string> = { draft: "Draft", active: "Active", phase_out: "Phase out", end_of_life: "End of life", obsolete: "Obsolete" };
export interface Unit {
  id: number; serial: string; material_id: number; material: string; material_name: string; status: string; condition: string; location: string | null;
  order_id: number | null; work_order_id: number | null; vendor: string | null; purchase_order_id: number | null; received_at: string | null;
  installed_at: string | null; warranty_until: string | null; warranty: "none" | "active" | "expiring" | "expired"; refurbished_count: number;
  rma_id: number | null; updated_at: string;
}
export interface UnitHistory extends Unit { history: { at: string; kind: "movement" | "event"; event: string; label: string; detail: string; reference: string }[] }
export interface VendorItem {
  id: number; vendor_id: number; vendor: string; material_id: number; material: string; material_name: string; unit: string; vendor_part_no: string;
  unit_price: number; moq: number; lead_time_days: number; preferred: boolean; valid_to: string | null; expired: boolean;
}
export interface VendorDoc {
  id: number; kind: "po" | "ack" | "asn" | "invoice" | "rma" | "rma_ack" | "credit_note"; direction: "in" | "out"; number: string; status: string;
  channel: string; amount: number; lines?: { line?: number; materialCode?: string; quantity?: number; serials?: string[]; unitPrice?: number }[];
  note: string; at: string; vendor?: string | null; purchase_order?: string | null; purchase_order_id?: number | null; rma?: string | null;
}
export interface Rma {
  id: number; number: string; status: string; reason: string; material_id: number; material: string; material_name: string; unit: string; quantity: number;
  serials: string[]; vendor_id: number | null; vendor: string | null; vendor_integration: string | null; location: string | null; vendor_rma: string;
  replacement_serials: string[]; credit_amount: number; note: string; created_at: string; closed_at: string | null; value: number;
}
export interface Scorecard {
  vendor_id: number; vendor: string; integration: string; active: boolean; orders: number; open_orders: number; spend: number; on_time_pct: number | null;
  avg_lead_days: number | null; fill_rate_pct: number | null; units_supplied: number; returned: number; return_rate_pct: number | null;
  invoice_match_pct: number | null; rating: number | null;
}
export interface LifecycleOverview {
  materials: Record<Lifecycle, number>; units: Record<string, number>; conditions: Record<string, number>; warranty_expiring: number;
  faulty_in_warranty: number; rmas: Record<string, number>; rmas_open: number; blocked_value: number;
  ending: { id: number; code: string; name: string; lifecycle: Lifecycle; end_of_sale: string | null; end_of_support: string | null; successor: string | null; on_hand: number }[];
}
export interface MatLocation {
  id: number; code: string; name: string; kind: "warehouse" | "store" | "van" | "returns"; region: string; address: string;
  technician_id: number | null; is_default: boolean; active: boolean; materials: number; value: number;
}
export interface Vendor {
  id: number; name: string; email: string; phone: string; lead_time_days: number; active: boolean;
  code: string; gstin: string; contact_name: string; address: string; integration: "manual" | "email" | "api"; hub_prefix: string;
  payment_terms_days: number; currency: string; notes: string;
}
export interface StockRow {
  material_id: number; material: string; material_name: string; unit: string; location_id: number; location: string; location_name: string;
  on_hand: number; reserved: number; available: number; blocked: number; value: number;
}
export interface Movement {
  id: number; number: string; kind: string; kind_label: string; material_id: number; material: string; material_name: string; unit: string;
  quantity: number; from: string | null; to: string | null; order_id: number | null; work_order_id: number | null; purchase_order: string | null;
  serials: string[]; reference: string; note: string; value: number; at: string;
}
export interface Serial { id: number; serial: string; material: string; material_name: string; status: string; location: string | null; order_id: number | null; work_order_id: number | null; updated_at: string }
export interface ListLine {
  id: number; product: string; service_type: string; installation: string; segment: string; material_id: number; material: string;
  material_name: string; unit: string; quantity: number; note: string;
}
export interface PoLine { id: number; material_id: number; material: string; material_name: string; unit: string; serialised: boolean; quantity: number; received_qty: number; open_qty: number; unit_cost: number }
export interface PurchaseOrder {
  id: number; number: string; status: string; vendor_id: number | null; vendor: string | null; location_id: number | null; location: string | null;
  reason: "manual" | "shortage" | "reorder"; order_id: number | null; expected_date: string | null; note: string; created_at: string;
  ordered_at: string | null; received_at: string | null; lines: PoLine[]; total: number; kind: "requisition" | "order";
  channel: string; sent_at: string | null; vendor_ref: string; acknowledged_at: string | null; promised_date: string | null;
  invoice_status: "none" | "matched" | "mismatch" | "posted"; erp_ref: string; vendor_integration: string | null; documents: VendorDoc[];
}
export interface OrderMaterialLine {
  id: number; material_id: number; material: string; material_name: string; unit: string; quantity: number; reserved_qty: number; issued_qty: number;
  consumed_qty: number; short_qty: number; status: "reserved" | "short" | "issued" | "consumed" | "released"; location: string | null;
  source: string; issued_to: string; work_order_id: number | null; serials: string[];
}
export interface OrderMaterials {
  order_id: number; enabled: boolean; auto: boolean; status: "none" | "reserved" | "short" | "issued" | "installed" | "released";
  lines: OrderMaterialLine[]; events: { event: string; status: string; message: string; source: string; at: string }[];
  purchase_orders: PurchaseOrder[]; movements: Movement[];
  needs?: { material: string; material_name: string; unit: string; quantity: number; sources: string[] }[];
  facts?: { service_type: string; installation: string; segment: string; sim_type: string; address: string; products: string[] };
}
export interface MatSettings { auto_orders: boolean; issue_on_dispatch: boolean; raise_requisitions: boolean; approve_requisitions: boolean; default_location_id: number | null }
export interface MatOverview {
  kpis: { materials: number; stock_value: number; out_of_stock: number; below_reorder: number; orders_waiting: number; orders_served: number;
    requisitions: number; purchase_orders: number; movements_today: number; locations: number };
  below_reorder: { id: number; code: string; name: string; available: number; on_order: number; reorder_point: number }[];
  shortages: { order_id: number; material: string; material_name: string; short: number; since: string }[];
  to_approve: PurchaseOrder[]; problems: { order_id: number; event: string; message: string; at: string }[]; recent: Movement[];
  set_up: boolean; settings: MatSettings;
}
export interface MatMeta {
  categories: MatCategory[]; units: string[]; location_kinds: string[]; movement_kinds: { key: string; label: string }[];
  service_types: { key: string; label: string }[]; installations: string[];
}
export interface ServedOrder { order_id: number; customer: string | null; order_status: string | null; status: string; lines: number; short: number; materials: string; last: string; at: string | null }

const M = "/api/materials";
const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });
const qs = (params: Record<string, unknown>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};

export const matApi = {
  overview: () => request<MatOverview>(`${M}/overview`),
  meta: () => request<MatMeta>(`${M}/meta`),
  items: (q = "", category = "") => request<Material[]>(`${M}/items${qs({ q, category })}`),
  item: (id: number) => request<Material & { stock: StockRow[]; movements: Movement[]; serials: Unit[]; lists: ListLine[]; offers: VendorItem[]; next_states: Lifecycle[] }>(`${M}/items/${id}`),
  // lifecycle & units
  lifecycle: () => request<LifecycleOverview>(`${M}/lifecycle`),
  setLifecycle: (id: number, body: { state: Lifecycle; successor?: string; end_of_sale?: string; end_of_support?: string; note?: string }) =>
    request<Material>(`${M}/items/${id}/lifecycle`, json("POST", body)),
  units: (params: { q?: string; status?: string; warranty?: string; material_id?: number } = {}) => request<Unit[]>(`${M}/units${qs(params)}`),
  unit: (serial: string) => request<UnitHistory>(`${M}/units/${encodeURIComponent(serial)}`),
  unitAction: (serial: string, action: "refurbish" | "faulty" | "dispose", body: { note?: string; certificate?: string } = {}) =>
    request<Unit>(`${M}/units/${encodeURIComponent(serial)}/${action}`, json("POST", body)),
  // vendors as trading partners
  vendor: (id: number) => request<Vendor & { items: VendorItem[]; documents: VendorDoc[]; purchase_orders: PurchaseOrder[]; rmas: Rma[]; scorecard: Scorecard | null }>(`${M}/vendors/${id}`),
  scorecard: () => request<Scorecard[]>(`${M}/vendor-scorecard`),
  vendorItems: (params: { vendor_id?: number; material_id?: number } = {}) => request<VendorItem[]>(`${M}/vendor-items${qs(params)}`),
  saveVendorItem: (body: Partial<VendorItem> & { vendor?: string; material?: string }, id?: number) =>
    request<VendorItem>(id ? `${M}/vendor-items/${id}` : `${M}/vendor-items`, json(id ? "PATCH" : "POST", body)),
  deleteVendorItem: (id: number) => request<void>(`${M}/vendor-items/${id}`, { method: "DELETE" }),
  poVendor: (id: number, action: "send" | "acknowledge" | "sync", body?: { vendor_ref: string; promised_date?: string; note?: string }) =>
    request<PurchaseOrder | { purchase_order: PurchaseOrder; new_documents: VendorDoc[]; vendor_status: string }>(`${M}/purchase-orders/${id}/${action}`, body ? json("POST", body) : { method: "POST" }),
  vendorDocs: (params: { vendor_id?: number; po_id?: number; kind?: string; status?: string } = {}) => request<VendorDoc[]>(`${M}/vendor-docs${qs(params)}`),
  addVendorDoc: (body: { kind: string; purchase_order?: string; vendor?: string; number: string; amount?: number; promised_date?: string; lines?: unknown[]; note?: string }) =>
    request<VendorDoc>(`${M}/vendor-docs`, json("POST", body)),
  docAction: (id: number, action: "receive" | "match" | "post") => request<unknown>(`${M}/vendor-docs/${id}/${action}`, { method: "POST" }),
  rmas: (status = "") => request<Rma[]>(`${M}/rmas${qs({ status })}`),
  createRma: (body: { material: string; location: string; serials?: string; quantity?: number; reason: string; vendor?: string; note?: string }) =>
    request<Rma>(`${M}/rmas`, json("POST", body)),
  rmaAction: (id: number, action: "authorise" | "ship" | "replace" | "credit" | "reject" | "cancel",
              body: { vendor_rma?: string; serials?: string; amount?: number; number?: string; awb?: string; reason?: string } = {}) =>
    request<Rma>(`${M}/rmas/${id}/${action}`, json("POST", body)),
  integration: () => request<{ vendor_operations: Record<string, boolean>; erp_operation: boolean }>(`${M}/integration`),
  connectVendorSim: () => request<{ connection: string; operations: string[]; added: string[]; prefix: string }>(`${M}/setup/connect-vendor-simulator`, { method: "POST" }),
  saveItem: (body: Partial<Material>, id?: number) => request<Material>(id ? `${M}/items/${id}` : `${M}/items`, json(id ? "PATCH" : "POST", body)),
  locations: () => request<MatLocation[]>(`${M}/locations`),
  saveLocation: (body: Partial<MatLocation>, id?: number) => request<MatLocation>(id ? `${M}/locations/${id}` : `${M}/locations`, json(id ? "PATCH" : "POST", body)),
  vendors: () => request<Vendor[]>(`${M}/vendors`),
  saveVendor: (body: Partial<Vendor>, id?: number) => request<Vendor>(id ? `${M}/vendors/${id}` : `${M}/vendors`, json(id ? "PATCH" : "POST", body)),
  stock: (materialId?: number, locationId?: number) => request<StockRow[]>(`${M}/stock${qs({ material_id: materialId, location_id: locationId })}`),
  movements: (params: { material_id?: number; location_id?: number; order_id?: number; kind?: string; limit?: number } = {}) =>
    request<Movement[]>(`${M}/movements${qs(params)}`),
  serials: (params: { material_id?: number; order_id?: number; q?: string } = {}) => request<Serial[]>(`${M}/serials${qs(params)}`),
  receive: (body: { material: string; location?: string; quantity: number; serials?: string; unit_cost?: number; reference?: string }) =>
    request<unknown>(`${M}/stock/receive`, json("POST", body)),
  move: (action: "transfer" | "adjust" | "scrap" | "release-blocked",
         body: { material: string; location?: string; to_location?: string; quantity: number; serials?: string; reason?: string; from_blocked?: boolean }) =>
    request<unknown>(`${M}/stock/${action}`, json("POST", body)),
  lists: () => request<{ lines: ListLine[]; products: string[] }>(`${M}/product-materials`),
  saveList: (body: Partial<ListLine> & { material?: string }, id?: number) =>
    request<ListLine>(id ? `${M}/product-materials/${id}` : `${M}/product-materials`, json(id ? "PATCH" : "POST", body)),
  deleteList: (id: number) => request<void>(`${M}/product-materials/${id}`, { method: "DELETE" }),
  pos: (status = "", orderId?: number) => request<PurchaseOrder[]>(`${M}/purchase-orders${qs({ status, order_id: orderId })}`),
  po: (id: number) => request<PurchaseOrder>(`${M}/purchase-orders/${id}`),
  raise: (body: { material: string; quantity: number; location?: string; vendor?: string; note?: string }) => request<unknown>(`${M}/purchase-orders`, json("POST", body)),
  decide: (id: number, action: "approve" | "order" | "cancel", vendor?: string) => request<PurchaseOrder>(`${M}/purchase-orders/${id}/decide`, json("POST", { action, vendor })),
  receivePo: (id: number, lines: { line_id: number; quantity?: number; serials?: string }[] = []) => request<unknown>(`${M}/purchase-orders/${id}/receive`, json("POST", { lines })),
  replenish: () => request<unknown>(`${M}/replenish`, { method: "POST" }),
  orders: (status = "") => request<ServedOrder[]>(`${M}/orders${qs({ status })}`),
  order: (orderId: number) => request<OrderMaterials>(`${M}/orders/${orderId}`),
  orderAction: (orderId: number, action: "reserve" | "issue" | "release", body: { to?: "engineer" | "customer"; reason?: string } = {}) =>
    request<OrderMaterials>(`${M}/orders/${orderId}/${action}`, json("POST", body)),
  settings: () => request<MatSettings>(`${M}/settings`),
  saveSettings: (body: Partial<MatSettings>) => request<MatSettings>(`${M}/settings`, json("PUT", body)),
  starter: (withStock: boolean) => request<Record<string, number>>(`${M}/setup/starter`, json("POST", { with_stock: withStock })),
};

export function errText(e: unknown, fallback = "Something went wrong"): string {
  if (!(e instanceof Error)) return fallback;
  const m = e.message.match(/^\d{3} [^:]*: (.*)$/s);
  if (m) {
    try {
      const detail = JSON.parse(m[1]).detail;
      if (typeof detail === "string") return detail;
    } catch {
      /* not JSON */
    }
  }
  return e.message || fallback;
}
