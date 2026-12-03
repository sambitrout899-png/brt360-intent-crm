// Admin -> Master data (backend: crm_core/master_data.py, /api/admin/master-data): an administrator corrects any
// value of a prospect / customer, contact, billing profile, address or premises. Transactions are not here.
import { request } from "./client";

export type MasterKind = "party" | "contact" | "billing_profile" | "address" | "premise";

export interface MasterField {
  key: string;
  label: string;
  type: "text" | "textarea" | "email" | "phone" | "integer" | "number" | "boolean" | "picklist" | "party" | "date";
  required: boolean;
  readonly: boolean;
  help: string;
  options: { value: string; label: string }[] | null;
  value: string | number | boolean | null;
  display: string;
}

export interface MasterRow {
  entity_type: MasterKind;
  entity_label?: string;
  id: number;
  brt_id?: string | null;
  title: string;
  subtitle: string;
}

export interface MasterChange {
  id: number;
  at: string;
  by: string;
  reason: string;
  changes: Record<string, { label: string; from: string; to: string }>;
}

export interface MasterRecord {
  entity_type: MasterKind;
  entity_label: string;
  id: number;
  brt_id: string | null;
  title: string;
  subtitle: string;
  state?: string;
  sections: { title: string; fields: MasterField[] }[];
  related: MasterRow[];
  history: MasterChange[];
}

const BASE = "/api/admin/master-data";

export function masterKinds(): Promise<{ key: MasterKind; label: string }[]> {
  return request(BASE);
}

export function searchMasterData(kind: MasterKind, q: string): Promise<MasterRow[]> {
  return request(`${BASE}/${kind}?q=${encodeURIComponent(q)}`);
}

export function getMasterRecord(kind: MasterKind, id: number): Promise<MasterRecord> {
  return request(`${BASE}/${kind}/${id}`);
}

export function saveMasterRecord(kind: MasterKind, id: number, fields: Record<string, unknown>, reason: string):
  Promise<{ changed: MasterChange["changes"]; record: MasterRecord }> {
  return request(`${BASE}/${kind}/${id}`, { method: "PUT", body: JSON.stringify({ fields, reason }) });
}
