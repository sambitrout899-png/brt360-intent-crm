/** GIS & geo-fencing (backend experience/routes_gis.py, part of Telecom CRM) and Performance & Incentives
 * (experience/routes_performance.py, a module of its own - licence "performance_incentives"). */
import { downloadFile, request } from "./client";

export { errText } from "./materials";

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

/* ------------------------------------------------------------------ GIS */

export type LonLat = [number, number];
export interface GeoZone { id: number; name: string; kind: string; kind_label: string; reason: string; partner_name: string; polygon: LonLat[]; source: string; external_id: string; active: boolean }
export interface GeoPoint { id: number; kind: string; kind_label: string; code: string; name: string; lat: number; lon: number; inventory_ref: string; source: string; active: boolean }
export interface GeoRoute { id: number; name: string; kind: string; kind_label: string; points: LonLat[]; length_m: number; source: string; active: boolean }
export interface GeoSite { id: number; address: string; lat: number; lon: number; party_id: number | null; located_by: string; located_at: string | null }
export interface GeoSettings {
  fence_radius_m: number; build_cost_per_m: number; currency: string; max_own_build_m: number; max_rf_km: number; gis_url: string; last_sync_at: string | null; sync_note: string;
  /** the base map under the layers (backend gis_service.BASEMAPS) */
  basemap: string; basemap_key: string; basemap_url: string; basemap_attribution: string; basemaps: Record<string, string>;
}
export interface GeoLayers {
  zones: GeoZone[]; points: GeoPoint[]; routes: GeoRoute[]; sites: GeoSite[]; settings: GeoSettings;
  zone_kinds: Record<string, string>; point_kinds: Record<string, string>; route_kinds: Record<string, string>;
}
export interface GeoCheck {
  located: boolean; address?: string; lat?: number; lon?: number; zone?: GeoZone | null; feasible: boolean | null; method?: string; method_label?: string;
  build_m?: number | null; build_cost?: number | null; currency?: string; detail: string;
  nearest?: { point: GeoPoint; drop_m: number; along_m: number; total_m: number; straight_m: number; path: LonLat[]; measured: string } | null;
}
export interface GeoStamp { id: number; event: string; lat: number; lon: number; accuracy_m: number; distance_m: number | null; inside: boolean | null; fence_m: number; at: string | null; verdict: string }

const G = "/api/gis";
export const gisApi = {
  layers: () => request<GeoLayers>(`${G}/layers`),
  saveZone: (body: Partial<GeoZone>, id?: number) => request<GeoZone>(id ? `${G}/zones/${id}` : `${G}/zones`, json(id ? "PATCH" : "POST", body)),
  savePoint: (body: Partial<GeoPoint>, id?: number) => request<GeoPoint>(id ? `${G}/points/${id}` : `${G}/points`, json(id ? "PATCH" : "POST", body)),
  saveRoute: (body: Partial<GeoRoute>, id?: number) => request<GeoRoute>(id ? `${G}/routes/${id}` : `${G}/routes`, json(id ? "PATCH" : "POST", body)),
  remove: (kind: "zones" | "points" | "routes" | "sites", id: number) => request<void>(`${G}/${kind}/${id}`, { method: "DELETE" }),
  importGeojson: (fc: unknown) => request<Record<string, number>>(`${G}/import`, json("POST", fc)),
  sync: () => request<Record<string, number>>(`${G}/sync`, { method: "POST" }),
  connectSimulated: () => request<{ connection: string; operations: string[]; added: string[]; base_url: string }>(`${G}/connect-simulated`, { method: "POST" }),
  sample: () => request<{ points: number; routes: number; zones: number; sites: number; try: string[] }>(`${G}/sample`, { method: "POST" }),
  saveSettings: (body: Partial<GeoSettings>) => request<GeoSettings>(`${G}/settings`, json("PUT", body)),
  placeSite: (body: { address: string; lat: number; lon: number; party_id?: number }) => request<GeoSite>(`${G}/sites`, json("POST", body)),
  check: (body: { address?: string; lat?: number; lon?: number }) => request<GeoCheck>(`${G}/check`, json("POST", body)),
  stamp: (activityId: number, body: { event: "en_route" | "arrived" | "departed"; lat: number; lon: number; accuracy_m?: number }) =>
    request<GeoStamp>(`${G}/activities/${activityId}/stamp`, json("POST", body)),
  stamps: (activityId: number) => request<GeoStamp[]>(`${G}/activities/${activityId}/stamps`),
  activitySite: (activityId: number) =>
    request<{ located: boolean; lat?: number; lon?: number; address?: string; fence_m: number }>(`${G}/activities/${activityId}/site`),
};

/** The phone's position (the browser asks the user once). */
export function phonePosition(): Promise<{ lat: number; lon: number; accuracy: number }> {
  return new Promise((resolve, reject) => {
    if (!("geolocation" in navigator)) return reject(new Error("This browser can't tell where it is"));
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: p.coords.accuracy }),
      (e) => reject(new Error(e.code === 1 ? "Location permission was refused - allow it for this site to stamp arrival" : "The position couldn't be read")),
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 30000 },
    );
  });
}

/* ------------------------------------------------------------------ Performance & Incentives */

export interface KpiMeta { key: string; label: string; family: string; unit: string; better: "high" | "low"; target: number; computed: boolean; help: string }
export interface PiMeta {
  kpis: KpiMeta[]; families: Record<string, string>; payee_kinds: Record<string, string>; periods: string[];
  default_slabs: Slab[]; default_kpis: Record<string, { key: string; weight: number }[]>;
}
export interface Slab { from: number; to: number | null; mode: "none" | "pro_rata" | "multiplier"; multiplier?: number }
export interface Kicker { name: string; keywords: string; amount?: number; pct_of_mrc?: number }
export interface Payee { id: number; kind: string; kind_label: string; user_id: number | null; name: string; role_label: string; circle: string; tier: string; vendor_id: number | null; employee_code: string; gstin: string; pan: string; active: boolean }
export interface SchemeKpi { key: string; label?: string; weight: number; target: number; unit?: string; better?: string; computed?: boolean; params?: Record<string, unknown> }
export interface Scheme {
  id: number; name: string; family: string; family_label: string; payee_kind: string; period: string; kpis: SchemeKpi[]; achievement_kpi: string;
  index_floor: number; plan_amount: number; currency: string; slabs: Slab[]; cap_multiplier: number; kickers: Kicker[];
  clawback_lock_in_days: number; clawback_mrc_multiple: number; clawback_unpaid_days: number; clawback_unpaid_pct: number;
  sla_offset_per_breach: number; cost_of_sale_pct: number; approval_chain: string[]; dispute_days: number; gst_pct: number; tds_pct: number; active: boolean;
  members: { id: number; payee_id: number; targets: Record<string, number>; plan_amount: number | null; active: boolean }[];
}
export interface Period { id: number; scheme_id: number; start: string; end: string; status: string; label: string; computed_at: string | null; dispute_until: string | null; closed_at: string | null; paid_at: string | null }
export interface Evidence { entity_type: string; entity_id: number; label: string }
export interface KpiScore {
  key: string; label: string; unit: string; better: string; weight: number; target: number; value: number | null; score: number | null;
  source: string; forecast: number | null; rag: "green" | "amber" | "red" | null; evidence: Evidence[]; evidence_count: number;
}
export interface Statement {
  id: number; number: string; period_id: number; period: string; scheme: string; currency: string; payee: Payee | null; index: number;
  achievement_pct: number; earned: number; adjustments: { kind: string; label: string; amount: number }[]; payable: number; explain: string;
  status: string; approvals: { step: number; position: string; decision: string; by_name: string; at: string; note: string }[];
  approval_chain: string[]; dispute_note: string; payout_ref: string; paid_at: string | null; document: string;
}
export interface Scorecard {
  payee: Payee; index: number; achievement_pct: number; forecast: number | null; rank: number | null; rag: string; kpis: KpiScore[];
  trend: { period: string; index: number }[]; statement: Statement | null; computed_at: string | null;
}

const P = "/api/performance";
export const piApi = {
  meta: () => request<PiMeta>(`${P}/meta`),
  starter: () => request<{ schemes: string[]; staff: number; field_engineers: number }>(`${P}/setup/starter`, { method: "POST" }),
  payees: () => request<Payee[]>(`${P}/payees`),
  savePayee: (body: Partial<Payee>, id?: number) => request<Payee>(id ? `${P}/payees/${id}` : `${P}/payees`, json(id ? "PATCH" : "POST", body)),
  schemes: () => request<Scheme[]>(`${P}/schemes`),
  saveScheme: (body: Partial<Scheme>, id?: number) => request<Scheme>(id ? `${P}/schemes/${id}` : `${P}/schemes`, json(id ? "PATCH" : "POST", body)),
  setMembers: (id: number, members: { payee_id: number; targets?: Record<string, number>; plan_amount?: number | null }[]) =>
    request<Scheme>(`${P}/schemes/${id}/members`, json("PUT", { members })),
  periods: (schemeId: number, current = false) => request<Period[]>(`${P}/schemes/${schemeId}/periods${current ? "?current=true" : ""}`),
  scorecards: (periodId: number) => request<{ scheme: Scheme; period: Period; scorecards: Scorecard[] }>(`${P}/periods/${periodId}/scorecards`),
  my: () => request<{ payees: Payee[]; scores: { period: Period; index: number; achievement_pct: number; rank: number | null; forecast: number | null; kpis: KpiScore[] }[]; statements: Statement[] }>(`${P}/my`),
  measure: (body: { period_id: number; payee_id: number; kpi: string; value: number; note?: string }) => request<unknown>(`${P}/measures`, json("POST", body)),
  compute: (periodId: number) => request<unknown>(`${P}/periods/${periodId}/compute`, { method: "POST" }),
  close: (periodId: number) => request<unknown>(`${P}/periods/${periodId}/close`, { method: "POST" }),
  pay: (periodId: number) => request<unknown>(`${P}/periods/${periodId}/pay`, { method: "POST" }),
  dispute: (statementId: number, reason: string) => request<unknown>(`${P}/statements/${statementId}/dispute`, json("POST", { reason })),
  decide: (statementId: number, decision: "approve" | "reject", note = "") => request<unknown>(`${P}/statements/${statementId}/decide`, json("POST", { decision, note })),
  resolve: (statementId: number, note: string) => request<Statement>(`${P}/statements/${statementId}/resolve`, json("POST", { note })),
  report: (periodId: number) => request<Statement[]>(`${P}/periods/${periodId}/report`),
  reportPdf: (periodId: number) => downloadFile(`${P}/periods/${periodId}/report.pdf`, `incentive-report-${periodId}.pdf`),
  payoutXlsx: (periodId: number) => downloadFile(`${P}/periods/${periodId}/payout.xlsx`, `incentive-payout-${periodId}.xlsx`),
};
