/** Lead effort, cost and geography (backend experience/routes_lead_tracking.py, part of Telecom CRM): who works a lead and
 * for how long, what it costs (time, travel, expenses), where it is, and the report by geography and salesperson. */
import { downloadFile, request } from "./client";

export { errText } from "./materials";

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });

export interface LeadGeoInfo { country: string; state: string; district: string; city: string; locality: string; postal_code: string; address: string; lat: number | null; lon: number | null; source: string }
export interface WorkEntry {
  id: number; lead_id: number; user_id: number; user_name: string; kind: string; kind_label: string; worked_at: string | null; minutes: number; hours: number;
  travel_mode: string; travel_km: number; distance_source: string; labour_cost: number; travel_cost: number; other_cost: number; total_cost: number;
  currency: string; notes: string; measured?: string; warning?: string;
}
export interface LeadPerson {
  user_id: number; name: string; owned_days: number; owned_from: string | null; owned_to: string | null; entries: number; hours: number; km: number;
  labour_cost: number; travel_cost: number; other_cost: number; cost: number; is_owner: boolean;
}
export interface LeadRow {
  lead_id: number; customer: string; source: string; territory: string; created_at: string; month: string; status: string; stage: string | null;
  opportunity_id: number | null; closed_at: string | null; cycle_days: number | null; age_days: number; owner_id: number | null; owner: string;
  country: string; state: string; district: string; city: string; locality: string; postal_code: string; lat: number | null; lon: number | null;
  pipeline: number; won_mrc: number; hours: number; km: number; labour_cost: number; travel_cost: number; other_cost: number; cost: number; people: number[];
}
export interface LeadSummary {
  lead: LeadRow; currency: string; geo: LeadGeoInfo; people: LeadPerson[]; tenures: { user_id: number | null; name: string; from: string; to: string; days: number }[];
  work: WorkEntry[]; totals: { hours: number; km: number; labour_cost: number; travel_cost: number; other_cost: number; cost: number; people: number; cost_per_won_mrc: number | null };
  kinds: Record<string, string>; travel_modes: Record<string, string>;
}
export interface Stats {
  leads: number; open: number; converted: number; won: number; lost: number; rejected: number; conversion_pct: number | null; win_pct: number | null;
  pipeline: number; won_mrc: number; hours: number; km: number; labour_cost: number; travel_cost: number; other_cost: number; cost: number;
  cost_per_lead: number | null; cost_per_win: number | null; cost_of_sale_pct: number | null; avg_cycle_days: number | null;
}
export interface Salesperson {
  user_id: number; name: string; leads_owned: number; worked_on: number; open: number; converted: number; won: number; lost: number; rejected: number;
  win_pct: number | null; won_mrc: number; pipeline: number; owned_days: number; hours: number; km: number; labour_cost: number; travel_cost: number;
  other_cost: number; cost: number; cost_per_win: number | null; cost_of_sale_pct: number | null; avg_cycle_days: number | null;
}
export interface LeadReport {
  as_of: string; group_by: string; group_label: string; drill_to: string | null; dimensions: Record<string, string>; filters: Record<string, string>;
  currency: string; totals: Stats; groups: (Stats & { key: string })[]; salespeople: Salesperson[]; leads: LeadRow[]; lead_count: number; not_located: number;
  /** month by month (when created), the last 12 months with leads */
  trend?: (Stats & { key: string })[];
}
export interface CostRate {
  id: number | null; user_id: number | null; user_name: string | null; hourly_cost: number; per_km: number; currency: string; base_label: string; base_lat: number | null; base_lon: number | null; set: boolean;
  /** for people (not the default): who they are in the org chart */
  email?: string; role?: string; positions?: string[]; departments?: string[];
}
export interface RatesBulk {
  user_ids?: number[]; hourly_cost?: number | null; per_km?: number | null; base_label?: string; base_address?: string; reset?: boolean;
  items?: Record<string, string | number>[];
}
/** leads found from plain words (backend sales_analyst.search) */
export interface LeadSearch {
  query: string; understood: { kind: string; text: string }[]; count: number; stats: Stats; leads: FactRow[]; sorted_by: string | null;
  did_you_mean: string | null; unmatched: string[]; as_of: string; currency: string; examples: string[];
}
export interface ReportQuery { group_by: string; as_of?: string; created_from?: string; created_to?: string; [filter: string]: string | undefined }

const B = "/api/lead-tracking";
const qs = (q: ReportQuery) => new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined && v !== "") as [string, string][]).toString();

export const leadApi = {
  summary: (leadId: number) => request<LeadSummary>(`${B}/leads/${leadId}`),
  logWork: (leadId: number, body: Record<string, unknown>) => request<WorkEntry>(`${B}/leads/${leadId}/work`, json("POST", body)),
  removeWork: (id: number) => request<void>(`${B}/work/${id}`, { method: "DELETE" }),
  setGeo: (leadId: number, body: Partial<LeadGeoInfo>) => request<LeadGeoInfo>(`${B}/leads/${leadId}/geo`, json("PUT", body)),
  refreshGeo: (leadId: number) => request<LeadGeoInfo>(`${B}/leads/${leadId}/geo/refresh`, { method: "POST" }),
  report: (q: ReportQuery) => request<LeadReport>(`${B}/report?${qs(q)}`),
  reportXlsx: (q: ReportQuery) => downloadFile(`${B}/report.xlsx?${qs(q)}`, `lead-report-${q.as_of || new Date().toISOString().slice(0, 10)}.xlsx`),
  rates: () => request<{ default: CostRate; people: CostRate[] }>(`${B}/rates`),
  saveRate: (body: Partial<CostRate> & { base_address?: string }) => request<CostRate>(`${B}/rates`, json("PUT", body)),
  ratesBulk: (body: RatesBulk) => request<{ changed: number; default: CostRate; people: CostRate[] }>(`${B}/rates/bulk`, json("PUT", body)),
  search: (text: string, asOf?: string) => request<LeadSearch>(`${B}/search`, json("POST", { text, as_of: asOf || null })),
  // the sales analyst (crm_core/sales_analyst.py)
  facts: (asOf?: string) => request<AnalystFacts>(`${B}/analyst/facts${asOf ? `?as_of=${asOf}` : ""}`),
  insights: (asOf?: string) => request<{ as_of: string; leads: number; insights: AnalystInsight[]; suggested: string[] }>(`${B}/analyst/insights${asOf ? `?as_of=${asOf}` : ""}`),
  ask: (text: string, asOf?: string) => request<AnalystAnswer>(`${B}/analyst/ask`, json("POST", { text, as_of: asOf || null })),
  explain: (title: string, facts: string[]) => request<AnalystExplain>(`${B}/analyst/explain`, json("POST", { title, facts })),
};

/** One lead as a row of facts - what the analyst slices. */
export interface FactRow {
  lead_id: number; customer: string; created_at: string; closed_at: string | null; status: string; stage: string; opportunity_id: number | null;
  cycle_days: number | null; age_days: number | null; pipeline: number; won_mrc: number; hours: number; km: number; cost: number;
  labour_cost: number; travel_cost: number; other_cost: number; [dimension: string]: string | number | null;
}
export interface AnalystFacts { as_of: string; currency: string; rows: FactRow[]; truncated: boolean; dimensions: Record<string, string>; measures: Record<string, { label: string; fmt: string }> }
export interface PivotFilter { field: string; op?: "in" | "not_in"; values?: string[]; from?: string | null; to?: string | null }
export interface PivotSpec { rows: string | null; cols: string | null; measure: string; filters: PivotFilter[]; top?: number | null; order?: "asc" | "desc" }
export interface AnalystInsight { kind: string; tone: "good" | "bad" | "warn" | "info"; title: string; text: string; score: number; pivot: PivotSpec }
export interface AnalystAnswer { question: string; spec: PivotSpec; understood: string[]; by: string; answer: string[] }
export interface AnalystExplain { headline: string; insights: string[]; actions: string[]; risks: string[]; by: string; note?: string }

export const money = (n: number | null | undefined, cur = "INR") => {
  if (n === null || n === undefined) return "—";
  const sym = cur === "INR" ? "₹" : `${cur} `;
  return Math.abs(n) >= 1e7 ? `${sym}${(n / 1e7).toFixed(2)} Cr` : Math.abs(n) >= 1e5 ? `${sym}${(n / 1e5).toFixed(2)} L` : `${sym}${Math.round(n).toLocaleString("en-IN")}`;
};
export const STATUS_LABEL: Record<string, { label: string; cls: string }> = {
  open: { label: "Open", cls: "bg-slate-500/15 text-slate-300" },
  converted: { label: "Opportunity", cls: "bg-sky-500/15 text-sky-300" },
  won: { label: "Won", cls: "bg-emerald-500/15 text-emerald-300" },
  lost: { label: "Lost", cls: "bg-red-500/15 text-red-300" },
  rejected: { label: "Rejected", cls: "bg-amber-500/15 text-amber-300" },
};
