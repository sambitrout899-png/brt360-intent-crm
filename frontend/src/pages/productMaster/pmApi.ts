import { request } from "../../api/client";

/** The Product Master API (backend experience/routes_product_master.py). Every change runs as its intent (INT-166..172). */

export type Target = "crm" | "billing" | "provisioning";
export const TARGETS: Target[] = ["crm", "billing", "provisioning"];
export const TARGET_LABEL: Record<Target, string> = { crm: "CRM", billing: "Billing", provisioning: "Provisioning" };
export const TARGET_HINT: Record<Target, string> = {
  crm: "Sales catalog · TMF620 product offerings",
  billing: "Charge offers · GL, tax and revenue",
  provisioning: "Service catalog · TMF633 decomposition",
};
export type Lifecycle = "concept" | "design" | "review" | "approved" | "launched" | "retired";
export const LIFECYCLE: Lifecycle[] = ["concept", "design", "review", "approved", "launched", "retired"];
export const LIFECYCLE_LABEL: Record<Lifecycle, string> = {
  concept: "Concept", design: "Design", review: "In review", approved: "Approved", launched: "Launched", retired: "Retired",
};

export interface Check { key: string; label: string; ok: boolean; severity: "blocker" | "warning"; fix: string }
export interface Readiness { ready: boolean; blockers: string[]; warnings: string[]; passed: number; total: number }
export interface SyncState { state: "never" | "in_sync" | "changed"; version: number | null; published_at: string | null }
export interface SpecNode {
  id: number; layer: "cfs" | "rfs" | "resource"; layer_label: string; name: string; code: string; description: string; technology: string;
  system: string; lifecycle: string; characteristics: { name: string; value_type: string; values: string[]; required: boolean }[];
  link_id?: number; min_qty?: number; max_qty?: number; role?: string; condition?: string; children?: SpecNode[];
  realised_by?: string[]; used_by?: string[];
}
export interface MasterItem {
  id: number; brt_id: string; name: string; code: string; sid_type: string; sid_label: string; product_line: string; family: string;
  category: string; lifecycle: Lifecycle; lifecycle_label: string; short_description: string; long_description: string; marketing_copy: string;
  tags: string[]; channels: string[]; brand: string; owner_name: string; billing: Record<string, string>; provisioning: Record<string, string | number>;
  launch_date: string | null; end_of_sale: string | null;
  offering: { id: number; status: string; version: number; price: number; segment: string; composition: string[] } | null;
  readiness: Record<Target, Readiness>; quality: number; sync: Record<Target, SyncState>; services: string[]; updated_at: string;
  actions: { action: string; label: string }[];
  // detail only
  checks?: Record<Target, Check[]>; tree?: SpecNode[]; payloads?: Record<Target, unknown>;
  history?: { at: string; from: string | null; to: string; action: string; by: string; note: string }[];
  provenance?: Record<string, { by: string; at: string; reason?: string; model?: string; who?: string }>; ai_fields?: string[];
  suggested_services?: string[]; publications?: Publication[]; xrefs?: Xref[];
}
export interface Publication {
  id: number; number: string; version: number; status: "published" | "partial" | "failed"; items: string[]; targets: Target[];
  results: Record<string, { status: string; published: string[]; blocked: Record<string, string[]>; reference: string; message: string }>;
  notes: string; published_by: string; created_at: string; payloads?: Record<string, { catalogVersion: number; items: unknown[] }>;
  synced?: SyncRun[];
}
export interface Overview {
  kpis: { products: number; launched: number; in_review: number; in_design: number; quality: number; out_of_sync: number;
    ready: Record<Target, number>; services: Record<string, number>; catalog_version: number };
  lifecycle: { key: Lifecycle; label: string; count: number }[];
  items: MasterItem[]; publications: Publication[]; targets: { key: Target; label: string }[];
  options: { sid_types: { key: string; label: string }[]; channels: string[]; revenue_types: string[]; frequencies: string[];
    layers: { key: string; label: string }[] };
}
export interface Proposal { field: string; label: string; current: string; proposed: string; reason: string; fills_gap: boolean }
export interface ServiceProposal { cfs: string; reason: string; exists: boolean; mapped: boolean; rfs: { name: string; resources: string[]; exists: boolean }[] }
export interface Enrichment {
  catalog_item: string; source: "ai" | "rules"; model: string; note: string; aspects: string[]; summary: string;
  proposals: Proposal[]; services: ServiceProposal[]; findings: { severity: "high" | "medium" | "low"; text: string; fix: string }[];
}
export interface PreviewRow { name: string; code: string; lifecycle: Lifecycle; targets: Record<Target, { ready: boolean; blockers: string[]; state: string }> }

// ---------------------------------------------------------------- catalog sync (INT-173..175)
export type SyncKind = "billing" | "provisioning" | "orchestration" | "inventory";
export type Delivery = "simulated" | "hub" | "builtin_inventory";
export type EntityKind = "product" | "service" | "resource";
export interface MapRule { target: string; source?: string; value?: string | number | boolean; transform?: string; map?: Record<string, string>; default?: string; required?: boolean }
export type Mapping = Partial<Record<EntityKind, MapRule[]>>;
export interface SyncRunRow { kind: EntityKind | ""; name: string; code: string; action?: string; outcome?: string; state?: string; external_id: string;
  external_code?: string; external_name?: string; error?: string; note?: string }
export interface SyncRun {
  id: number; number: string; kind: "push" | "reconcile"; trigger: string; status: "completed" | "partial" | "failed" | "nothing";
  counts: Record<string, number>; message: string; started_by: string; created_at: string; publication_id: number | null;
  system?: string; system_name?: string; results?: SyncRunRow[];
}
export interface SyncSystem {
  id: number; code: string; name: string; kind: SyncKind; kind_label: string; delivery: Delivery; delivery_label: string; entities: EntityKind[];
  trigger: "manual" | "on_publish"; trigger_label: string; filters: { product_lines?: string[]; sid_types?: string[]; technologies?: string[]; only_used?: boolean };
  mapping: Mapping; keep_unmapped: boolean; hub: Record<string, string>; is_active: boolean; description: string; xrefs: Record<string, number>;
  last_run: SyncRun | null; pending?: { create: number; update: number; retire: number }; blocked?: number; in_step?: number;
}
export interface SyncTemplate { key: string; code: string; name: string; kind: SyncKind; entities: EntityKind[]; delivery: Delivery; description: string;
  mapping?: Mapping; filters?: SyncSystem["filters"] }
export interface SyncOverview {
  systems: SyncSystem[]; templates: SyncTemplate[]; runs: SyncRun[];
  kpis: { systems: number; active: number; xrefs: number; pending: number; failed: number };
  options: { kinds: { key: SyncKind; label: string }[]; deliveries: { key: Delivery; label: string }[]; entities: { key: EntityKind; label: string }[];
    triggers: { key: string; label: string }[]; transforms: string[]; sid_types: string[] };
}
export interface SyncPreviewRow { kind: EntityKind; entity_id: number; name: string; code: string; external_id: string; xref_status: string; layer: string;
  action: "create" | "update" | "retire" | "none" | "blocked"; blockers: string[]; document?: Record<string, unknown> }
export interface SyncPreview { system: string; rows: SyncPreviewRow[]; total: number; counts: Record<string, number>;
  fields: Partial<Record<EntityKind, string[]>>; samples: Partial<Record<EntityKind, Record<string, unknown>>> }
export interface Xref {
  id: number; system: string; system_name: string; system_kind: SyncKind; kind: EntityKind; entity_id: number; name: string; code: string;
  external_id: string; external_code: string; external_version: string; status: "linked" | "sent" | "manual" | "failed" | "retired";
  last_action: string; last_error: string; linked_by: string; synced_at: string | null; code_changed: boolean;
}
export interface SystemBody {
  template?: string; code?: string; name?: string; kind?: SyncKind; delivery?: Delivery; entities?: EntityKind[]; trigger?: string;
  filters?: SyncSystem["filters"]; mapping?: Mapping; keep_unmapped?: boolean; hub?: Record<string, string>; is_active?: boolean; description?: string;
}
type IntentOut<T> = T & { status?: string };

export const sync = {
  overview: () => request<SyncOverview>("/api/product-master/sync"),
  connect: (body: SystemBody) => request<IntentOut<{ system_code: string; created: boolean; changed: string[] }>>("/api/product-master/sync/systems", json("POST", body)),
  change: (code: string, body: SystemBody) =>
    request<IntentOut<{ system_code: string; changed: string[] }>>(`/api/product-master/sync/systems/${enc(code)}`, json("PATCH", body)),
  preview: (code: string, mapping?: Mapping, keep_unmapped?: boolean) =>
    request<SyncPreview>(`/api/product-master/sync/systems/${enc(code)}/preview`, json("POST", { mapping, keep_unmapped })),
  run: (code: string, products: string[] = [], force = false) =>
    request<IntentOut<{ number: string; message: string; runs: SyncRun[]; created: number; updated: number; failed: number }>>(
      `/api/product-master/sync/systems/${enc(code)}/run`, json("POST", { products, force })),
  reconcile: (code: string, auto_link = true) =>
    request<IntentOut<{ number: string; message: string; linked_now: number; counts: Record<string, number> }>>(
      `/api/product-master/sync/systems/${enc(code)}/reconcile`, json("POST", { auto_link })),
  xrefs: (params: { system?: string; kind?: string; status?: string; q?: string } = {}) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]).toString();
    return request<Xref[]>(`/api/product-master/sync/xrefs${qs ? `?${qs}` : ""}`);
  },
  link: (body: { system: string; name: string; kind?: string; external_id: string; external_code?: string }) =>
    request<Record<string, unknown>>("/api/product-master/sync/xrefs", json("POST", { action: "link", ...body })),
  unlink: (system: string, name: string, kind?: string) =>
    request<Record<string, unknown>>("/api/product-master/sync/xrefs", json("POST", { action: "unlink", system, name, kind })),
  runs: (system?: string) => request<SyncRun[]>(`/api/product-master/sync/runs${system ? `?system=${enc(system)}` : ""}`),
  runDetail: (ref: string | number) => request<SyncRun>(`/api/product-master/sync/runs/${enc(String(ref))}`),
};

const enc = encodeURIComponent;
const json = (method: string, body: unknown): RequestInit => ({ method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const pm = {
  overview: () => request<Overview>("/api/product-master"),
  item: (name: string) => request<MasterItem>(`/api/product-master/items/${enc(name)}`),
  create: (name: string, values: Record<string, unknown>) => request<Record<string, unknown>>("/api/product-master/items", json("POST", { name, values })),
  update: (name: string, values: Record<string, unknown>) => request<Record<string, unknown>>(`/api/product-master/items/${enc(name)}`, json("PATCH", { values })),
  enrich: (name: string, aspects: string[]) => request<Enrichment>(`/api/product-master/items/${enc(name)}/enrich`, json("POST", { aspects })),
  apply: (name: string, body: { values: Record<string, string>; services: ServiceProposal[]; reasons: Record<string, string>; source: string; model: string }) =>
    request<{ changed: string[]; services_mapped: string[] }>(`/api/product-master/items/${enc(name)}/enrich/apply`, json("POST", body)),
  lifecycle: (name: string, action: string, note = "", replacement?: string) =>
    request<{ lifecycle: Lifecycle }>(`/api/product-master/items/${enc(name)}/lifecycle`, json("POST", { action, note, replacement })),
  mapService: (name: string, service: string, opts: { min_qty?: number; max_qty?: number; role?: string; condition?: string; unmap?: boolean } = {}) =>
    request<Record<string, unknown>>(`/api/product-master/items/${enc(name)}/services`, json("POST", { service, ...opts })),
  services: () => request<{ specs: SpecNode[]; counts: Record<string, number> }>("/api/product-master/services"),
  defineSpec: (body: { layer: string; name: string; code?: string; description?: string; technology?: string; system?: string; characteristics?: string; realised_by?: string }) =>
    request<Record<string, unknown>>("/api/product-master/services", json("POST", body)),
  starter: () => request<{ starter_library: Record<string, number> }>("/api/product-master/services/starter", { method: "POST" }),
  linkBelow: (name: string, service: string, unmap = false) =>
    request<Record<string, unknown>>(`/api/product-master/services/${enc(name)}/links`, json("POST", { service, unmap })),
  preview: (products: string[], targets: Target[]) =>
    request<{ items: PreviewRow[]; targets: Target[] }>("/api/product-master/publish/preview", json("POST", { products, targets })),
  publish: (products: string[], targets: Target[], notes: string) => request<Publication>("/api/product-master/publish", json("POST", { products, targets, notes })),
  publications: () => request<Publication[]>("/api/product-master/publications"),
  publication: (ref: string | number) => request<Publication>(`/api/product-master/publications/${enc(String(ref))}`),
};

export function errorText(e: unknown, fallback = "Something went wrong"): string {
  return e instanceof Error ? e.message : fallback;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function money(n: number | null | undefined): string {
  return n == null ? "-" : n.toLocaleString(undefined, { maximumFractionDigits: 2 });
}
