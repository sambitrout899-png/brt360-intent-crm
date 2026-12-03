import { request } from "../../api/client";
import type { CurrentUser } from "../../api/types";

/** The mobile app's reads (backend experience/routes_field_app.py) and its outbox: every change is an entry with the
 * phone's own reference, sent at once when there is signal and kept on the phone until it is - the server makes each
 * entry once, however often it is sent. */

const M = "/api/field-app";

export type Me = { user_id: number; name: string; can_change: boolean; sales: boolean; field: boolean; field_page?: boolean; technician_id: number | null; field_note: string | null };

export type LeadCard = {
  id: number; customer: string; phone: string | null; product: string | null; status: string; stage: string | null; place: string | null;
  lat: number | null; lon: number | null; created_at: string | null; last_touch: string | null; touches: number;
};
export type LeadList = { leads: LeadCard[]; total: number; today: { touches: number; minutes: number; new: number; open: number } };
export type LeadDetail = LeadCard & { email: string | null; work: { kind: string; minutes: number; km: number; notes: string; at: string | null; by: string }[] };
export type ExtraField = { key: string; label: string; data_type: string; options: string[] };
export type LeadForm = { segment: string | null; products: string[]; sources: string[]; default_source: string; party_fields: ExtraField[]; lead_fields: ExtraField[] };

export type JobCard = {
  id: number; work_order_id: number; kind: string; subject: string; category: string; priority: number; priority_label: string; party_name: string | null;
  address: string; planned_start: string | null; planned_end: string | null; status: string; steps_done: number; steps_total: number; late: boolean;
  asset_label: string | null; order_id: number | null; phone: string | null; stage: "planned" | "on_the_way" | "on_site" | "done"; closes_order: boolean;
};
export type JobDay = { technician: { id: number; name: string } | null; today: JobCard[]; upcoming: JobCard[]; done: JobCard[] };
export type JobDetail = Omit<JobCard, "steps_done" | "steps_total" | "closes_order" | "priority"> & {
  steps: { text: string; done: boolean }[]; items: { product: string; quantity: number; tool?: boolean }[]; instructions: string; description: string;
  parts: { id: number; product_name: string; quantity: number; direction: string; serial_number: string | null }[];
  expenses: { id: number; kind: string; amount: number }[]; resolution_code: string | null; signature: string; notes: string | null; due_at: string | null;
  site: { lat: number; lon: number } | null; closes: "INT-26" | "INT-27" | "INT-28" | null; trunk: { product_name: string; available: number }[];
};

export const mApi = {
  me: () => request<Me>(`${M}/me`),
  leads: (q = "") => request<LeadList>(`${M}/leads${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  lead: (id: number) => request<LeadDetail>(`${M}/leads/${id}`),
  leadForm: (segment: string) => request<LeadForm>(`${M}/lead-form?segment=${segment}`),
  jobs: () => request<JobDay>(`${M}/jobs`),
  job: (id: number) => request<JobDetail>(`${M}/jobs/${id}`),
};

/** The message the server gave ("400 Bad Request: {"detail": "..."}" -> the detail). */
export function reason(e: unknown): string {
  const text = e instanceof Error ? e.message : String(e);
  const body = text.replace(/^\d{3}[^:]*:\s*/, "");
  try {
    const detail = (JSON.parse(body) as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return detail.map((d) => (d as { msg?: string }).msg ?? "").filter(Boolean).join("; ");
  } catch {
    /* not JSON */
  }
  return body || "Something went wrong";
}

/* ------------------------------------------------------------------ where the phone is */

export type Position = { lat: number; lon: number; accuracy: number };

/** The phone's position, or null (no permission, no fix in time) - a change is never held up waiting for it. */
export function here(timeoutMs = 8000): Promise<Position | null> {
  return new Promise((resolve) => {
    if (!("geolocation" in navigator)) return resolve(null);
    navigator.geolocation.getCurrentPosition(
      (p) => resolve({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy: Math.round(p.coords.accuracy) }),
      () => resolve(null),
      { enableHighAccuracy: true, timeout: timeoutMs, maximumAge: 60000 },
    );
  });
}

/* ------------------------------------------------------------------ the outbox */

export type Entry = { ref: string; kind: string; data: Record<string, unknown>; label: string; at: string; state: "waiting" | "sending" | "failed"; error?: string; tries: number };
type Result = Record<string, unknown> & { message?: string; warning?: string; already?: boolean };

const KEY = "brt360.m.outbox";
let userKey = "";
let entries: Entry[] = [];
const listeners = new Set<(list: Entry[]) => void>();

function save(): void {
  try {
    window.localStorage.setItem(`${KEY}.${userKey}`, JSON.stringify(entries));
  } catch {
    /* kept in memory for this session only */
  }
  listeners.forEach((fn) => fn([...entries]));
}

/** Load this user's outbox (each user on a shared phone has their own). */
export function openOutbox(userId: number): void {
  userKey = String(userId);
  try {
    entries = (JSON.parse(window.localStorage.getItem(`${KEY}.${userKey}`) ?? "[]") as Entry[]).map((e) => (e.state === "sending" ? { ...e, state: "waiting" } : e));
  } catch {
    entries = [];
  }
  save();
}

export function onOutbox(fn: (list: Entry[]) => void): () => void {
  listeners.add(fn);
  fn([...entries]);
  return () => listeners.delete(fn);
}

function newRef(): string {
  try {
    return crypto.randomUUID();
  } catch {
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  }
}

/** "no signal" (try again later) vs. the server said no (the user has to fix it). */
function offline(e: unknown): boolean {
  if (e instanceof TypeError) return true; // fetch couldn't reach the server
  const status = Number((e instanceof Error ? e.message : "").slice(0, 3));
  return !status || status >= 500 || status === 408 || status === 429;
}

async function send(entry: Entry): Promise<Result> {
  return request<Result>(`${M}/sync`, { method: "POST", body: JSON.stringify({ client_ref: entry.ref, kind: entry.kind, data: entry.data }) });
}

/** Make a change: sent now when there is signal - the server's answer comes back; with no signal it waits on the phone
 * (resolves { queued: true }). A refusal (a rule, a missing field) throws with the reason and nothing is kept. */
export async function submit(kind: string, data: Record<string, unknown>, label: string): Promise<Result & { queued?: boolean }> {
  const entry: Entry = { ref: newRef(), kind, data, label, at: new Date().toISOString(), state: "sending", tries: 1 };
  entries.push(entry);
  save();
  try {
    const out = await send(entry);
    entries = entries.filter((e) => e.ref !== entry.ref);
    save();
    return out;
  } catch (e) {
    if (offline(e)) {
      entries = entries.map((x) => (x.ref === entry.ref ? { ...x, state: "waiting" } : x));
      save();
      return { queued: true, message: "Saved on the phone - it is sent when there's signal" };
    }
    entries = entries.filter((x) => x.ref !== entry.ref);
    save();
    throw new Error(reason(e));
  }
}

let flushing = false;

/** Send what is waiting, oldest first; stops at the first one that still can't get through. */
export async function flush(): Promise<number> {
  if (flushing || !userKey) return 0;
  flushing = true;
  let sent = 0;
  try {
    for (const entry of [...entries].filter((e) => e.state === "waiting")) {
      entries = entries.map((x) => (x.ref === entry.ref ? { ...x, state: "sending", tries: x.tries + 1 } : x));
      save();
      try {
        await send(entry);
        entries = entries.filter((x) => x.ref !== entry.ref);
        sent += 1;
      } catch (e) {
        if (offline(e)) {
          entries = entries.map((x) => (x.ref === entry.ref ? { ...x, state: "waiting" } : x));
          save();
          break;
        }
        entries = entries.map((x) => (x.ref === entry.ref ? { ...x, state: "failed", error: reason(e) } : x));
      }
      save();
    }
  } finally {
    flushing = false;
  }
  return sent;
}

export function dropEntry(ref: string): void {
  entries = entries.filter((e) => e.ref !== ref);
  save();
}

export function retryEntry(ref: string): void {
  entries = entries.map((e) => (e.ref === ref ? { ...e, state: "waiting", error: undefined } : e));
  save();
  void flush();
}

/* ------------------------------------------------------------------ the last lists, for no signal */

/** The last answer to a read, kept per user so the lists open with no signal. Cleared on sign-out. */
export function remember<T>(name: string, value: T): void {
  try {
    window.localStorage.setItem(`brt360.m.${userKey}.${name}`, JSON.stringify(value));
  } catch {
    /* only a convenience */
  }
}

export function recall<T>(name: string): T | null {
  try {
    const raw = window.localStorage.getItem(`brt360.m.${userKey}.${name}`);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export function forgetPhone(): void {
  try {
    Object.keys(window.localStorage).filter((k) => k.startsWith(`brt360.m.${userKey}.`) || k === USER_KEY).forEach((k) => window.localStorage.removeItem(k));
  } catch {
    /* nothing kept */
  }
}

/* ------------------------------------------------------------------ who signed in on this phone (for no signal) */

const USER_KEY = "brt360.m.user";

export function keepMobileUser(user: CurrentUser): void {
  try {
    window.localStorage.setItem(USER_KEY, JSON.stringify(user));
  } catch {
    /* opens online only */
  }
}

export function keptMobileUser(): CurrentUser | null {
  try {
    const raw = window.localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as CurrentUser) : null;
  } catch {
    return null;
  }
}
