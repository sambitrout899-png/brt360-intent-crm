/** The Page Designer studio's API (backend: experience/routes_pages.py, crm_core/page_versions.py, page_er.py). */
import { request, type DesignedPage, type PageLayout } from "../../api/client";

export interface PageVersionInfo {
  number: number; status: "published" | "retired"; name: string; description: string; is_active: boolean; note: string;
  source: string; based_on: number | null; created_at: string; published_at: string | null; fields: number; sections: number;
}
export interface DraftPage extends DesignedPage { based_on: number | null; updated_at: string }
export interface StudioState {
  page: DesignedPage; draft: DraftPage | null; live_version: number | null; has_draft: boolean; versions: PageVersionInfo[];
  lock?: { workspace_id: number | null; user: string | null; user_id: number | null } | null;
}
export interface DiffLine { kind: "added" | "removed" | "changed" | "moved" | "section" | "page"; text: string }

export interface ErField { key: string; label: string; data_type: string }
export interface ErNode { entity_type: string; label: string; custom: boolean; level: number; focal: boolean; fields: ErField[]; parents: string[]; children: string[] }
export interface ErEdge { id: string; from: string; to: string; kind: string; field: string | null; label: string; cardinality: "N:1" | "N:N"; relationship?: string }
export interface Relation {
  key: string; kind: "children" | "lookup" | "column" | "link"; label: string; entity_type: string; entity_label: string;
  field: string | null; field_label: string | null; cardinality: "1:N" | "N:N"; relationship?: string; fields: ErField[];
}
export interface JoinPathInfo {
  via: string[]; targets: string[]; target: string; target_label: string; path_label: string; level: number; level_word: string;
  fields: { key: string; label: string; data_type: string; values: string[]; section: string }[];
}
export interface ErModel { entity_type: string; label: string; depth: number; nodes: ErNode[]; edges: ErEdge[]; joins: JoinPathInfo[]; relations: Relation[] }

export interface AssistPlan {
  ops: Record<string, unknown>[]; engine: "ai" | "rules"; reply: string; preview: string[];
  problems?: string[]; not_understood?: string[];
}

const P = "/api/admin/pages";
const k = (key: string) => encodeURIComponent(key);
const body = (method: string, b: unknown, headers?: Record<string, string>): RequestInit => ({ method, body: JSON.stringify(b), headers });

export const studio = {
  state: (key: string) => request<StudioState>(`${P}/${k(key)}/draft`),
  saveDraft: (key: string, b: { layout: PageLayout; name?: string; description?: string; is_active?: boolean }) =>
    request<StudioState>(`${P}/${k(key)}/draft`, body("PUT", b)),
  discard: (key: string) => request<StudioState>(`${P}/${k(key)}/draft`, { method: "DELETE" }),
  publish: (key: string, note: string, workspaceId?: number | null) =>
    request<{ target: "live" | "workspace"; version?: PageVersionInfo; state: StudioState; warning?: string | null; workspace_id?: number }>(
      `${P}/${k(key)}/publish`, body("POST", { note }, workspaceId ? { "X-BRT-Workspace": String(workspaceId) } : undefined)),
  versions: (key: string) => request<PageVersionInfo[]>(`${P}/${k(key)}/versions`),
  version: (key: string, n: number) => request<PageVersionInfo & { layout: PageLayout }>(`${P}/${k(key)}/versions/${n}`),
  restore: (key: string, n: number) => request<StudioState>(`${P}/${k(key)}/versions/${n}/restore`, { method: "POST" }),
  diff: (key: string, before: string, after: string) =>
    request<{ before: string; after: string; changes: DiffLine[] }>(`${P}/${k(key)}/diff?before=${before}&after=${after}`),
  er: (entity: string, depth = 2) => request<ErModel>(`${P}/er?entity_type=${k(entity)}&depth=${depth}`),
  relations: (entity: string) => request<Relation[]>(`${P}/relations?entity_type=${k(entity)}`),
  plan: (key: string, message: string, conversation: { role: string; text: string }[], layout?: PageLayout) =>
    request<AssistPlan>(`${P}/${k(key)}/assist/plan`, body("POST", { message, conversation, layout })),
  apply: (key: string, ops: Record<string, unknown>[], message: string) =>
    request<{ result: unknown; state: StudioState }>(`${P}/${k(key)}/assist/apply`, body("POST", { ops, message })),
};

/** The change-control workspaces the user can save a page into (Admin -> Change control). */
export function myWorkspaces(): Promise<{ id: number; name: string; status: string; owner_id: number }[]> {
  return request<{ id: number; name: string; status: string; owner_id: number }[]>("/api/admin/change/workspaces").catch(() => []);
}
