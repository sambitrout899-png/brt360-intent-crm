/** KYC from the provider (backend: experience/routes_kyc.py) - Add a prospect / Add a consumer filled from a lookup. */
import { request } from "./client";

export type KycIdType = { key: string; label: string; hint: string };
export interface KycStatus { connected: boolean; provider: string | null; simulated: boolean; id_types: { B2B: KycIdType[]; B2C: KycIdType[] } }
export interface KycLookup {
  values: Record<string, string>;
  details: Record<string, string>;
  verified: { provider: string; source: string; status: string; reference: string; id_type: string; id_masked: string; match_score: number | null;
    verified_at: string; segment: "B2B" | "B2C"; fields: number };
  token: string;
}

export const kycApi = {
  status: () => request<KycStatus>("/api/kyc/status"),
  lookup: (body: { id_type: string; id_number: string; segment?: string | null; consent: boolean }) =>
    request<KycLookup>("/api/kyc/lookup", { method: "POST", body: JSON.stringify(body) }),
  connectSimulated: () => request<KycStatus>("/api/kyc/connect-simulated", { method: "POST" }),
};
