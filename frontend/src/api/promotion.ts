import { request } from "./client";

/** Where this server sits in the release path (backend app/governance.py). */
export interface EnvironmentStatus {
  environment: "development" | "staging" | "production";
  customizable: boolean;
  can_promote: boolean;
  receives_promotions: boolean;
  staging_url: string | null;
  production_url: string | null;
  /** why the signed-in user may not commit customizations here - null when they may */
  refusal: string | null;
}

export interface PromotionVersion {
  id: number;
  label: string;
  name: string;
  status: string;
  approved_by: string | null;
  approved_at: string | null;
  promoted_by: string | null;
  promoted_at: string | null;
  production_version: string | null;
}

export interface PromotionOverview extends Omit<EnvironmentStatus, "refusal"> {
  versions: PromotionVersion[];
  pending: { id: number; label: string; name: string } | null;
  contents: { processes: number; flows: number; fields: number; pages: number; rules: number; intents: number };
  history: { version: string; name: string; at: string; by: string; result: string; production_version: string | null }[];
}

/** What production did (or, checked, would do) with the package. */
export interface PromotionResult {
  dry_run: boolean;
  headline: string;
  version: string | null;
  created: string[];
  updated: string[];
  kept: string[];
  skipped: string[];
  plan: { changes: string[]; problems: string[] } | null;
}

let cached: Promise<EnvironmentStatus> | null = null;
export function environmentStatus(fresh = false): Promise<EnvironmentStatus> {
  if (!cached || fresh) cached = request<EnvironmentStatus>("/api/environment").catch((e) => {
    cached = null;
    throw e;
  });
  return cached;
}

export const promotionOverview = () => request<PromotionOverview>("/api/admin/promotion");
export const approveForProduction = (versionId: number, approve = true) =>
  request<PromotionOverview>(`/api/admin/promotion/approve/${versionId}`, { method: approve ? "POST" : "DELETE" });
export const checkPromotion = () => request<PromotionResult>("/api/admin/promotion/check", { method: "POST" });
export const deployPromotion = () => request<PromotionResult & { overview: PromotionOverview }>("/api/admin/promotion/deploy", { method: "POST" });
