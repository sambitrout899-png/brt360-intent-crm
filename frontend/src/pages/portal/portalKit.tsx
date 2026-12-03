import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { API_BASE } from "../../api/client";

/** The customer portal's API, types, formatting and small UI pieces (portal.css). */

export type Field = { key: string; label: string; type: string; values: string[]; help: string };
export type Operator = { name: string; slug: string; signup_fields: Field[]; phone_required: boolean; brand_color: string | null; logo: string | null };
export type Account = { email: string; name: string; kind: "b2c" | "b2b"; must_change_password: boolean; last_login_at?: string | null;
  customer: { id: number; name: string; segment: string | null; status: string | null } | null };
export type Busy = { order_id: number; action: string; status: string } | null;
export type Service = { id: number; product: string; identifier: string; kind: "mobile" | "fixed"; status: string; monthly: number; address: string;
  msisdn: string | null; in_progress: Busy; promotion: string | null; commitment_end: string | null; can: string[] };
export type ServiceDetail = Service & { options: { name: string; unit: string; current: unknown; values: { value: string; extra: number | null }[] }[];
  plans: { name: string; price: number }[]; details: { name: string; value: unknown }[]; chosen: { name: string; value: unknown }[];
  history: { order_id: number; action: string; status: string }[]; line?: Line };
export type Allowance = Record<string, number>;
export type Line = { msisdn: string; plan: string; payment_type: string; status: string; barrings: string[]; roaming: boolean; balance: number;
  valid_until: string | null; credit_limit: number; cycle_spend: number; remaining: Allowance; sim_type: string; asset_id: number | null;
  packs: { name: string; kind: string; valid_to: string; remaining: Allowance; auto_renew: boolean; price: number }[];
  recent: { action: string; summary: string; at: string }[];
  plans: { name: string; price: number; validity_days: number; allowance: Allowance }[];
  packs_on_sale: { name: string; kind: string; price: number; validity_days: number; allowance: Allowance }[] };
export type LineBrief = { msisdn: string; plan: string; payment_type: string; status: string; balance: number; valid_until: string | null; asset_id: number | null };
export type Invoice = { invoice_number: string; period_start: string; period_end: string; issue_date: string; due_date: string; total: number; paid: number;
  balance_due: number; status: string; recurring: number; one_time: number; usage: number; taxes: number };
export type Bills = { balance: number; overdue: number; invoices: Invoice[]; due_date: string | null;
  payments: { number: string; amount: number; method: string; status: string; at: string; bills: string[] }[];
  usage: { month: string; amount: number; data: number; voice: number; sms: number }[];
  allowances: { name: string; event_type: string; unit: string; granted: number; used: number; remaining: number }[];
  next_bill: { period_start: string; period_end: string; next_invoice_date: string; recurring: number; non_recurring: number; usage: number; surcharges: number; total: number } | null;
  card_on_file: string | null; bill_media: string | null };
export type OrderRow = { id: number; number: string; kind: string; asset_id: number | null; products: string[]; status: string; monthly: number;
  created_at: string | null; open: boolean; on_hold: boolean };
export type Step = { key: string; label: string; status: "done" | "current" | "upcoming" | "stopped" | string };
export type OrderDetail = OrderRow & { om_status: string; hold_reason: string | null; installation_address: string | null; channel: string | null;
  totals: { recurring: number; one_time: number; due_now: number }; lines: { product: string; quantity: number; action: string; price: number; price_type: string; status: string }[];
  milestones: { label: string; at: string }[]; shipments: { carrier: string; tracking_number: string; status: string }[]; progress: Step[]; can_cancel: boolean };
export type Ticket = { id: number; status: string; category: string; priority: string; description: string; created_at: string; updated_at: string };
export type Home = { account: Account; profile?: { name: string; email: string; phone: string; brt_id: string | null }; services?: Service[];
  lines?: LineBrief[]; orders?: OrderRow[]; tickets?: Ticket[]; bills?: Bills; topics?: { key: string; label: string }[]; can_shop?: boolean };
export type Product = { name: string; kind: "home" | "mobile"; price: number; features: { title: string; detail: string }[]; image_id: number | null;
  payment_type?: string; validity_days?: number; allowance?: Allowance };

// ---------------------------------------------------------------- the API

const KEY = "brt360.portal.session";
export function readSession(): string | null {
  try { return sessionStorage.getItem(KEY); } catch { return null; }
}
export function keepSession(token: string | null) {
  try { if (token) sessionStorage.setItem(KEY, token); else sessionStorage.removeItem(KEY); } catch { /* private window */ }
}

export class PortalApiError extends Error { status = 0; }

export async function call<T>(slug: string, path: string, init?: RequestInit, token?: string | null): Promise<T> {
  const res = await fetch(`${API_BASE}/api/portal/${encodeURIComponent(slug)}${path}`, {
    ...init, headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = new PortalApiError(typeof body.detail === "string" ? body.detail : "Something went wrong - please try again");
    err.status = res.status;
    throw err;
  }
  return body as T;
}

export async function blob(slug: string, path: string, token: string): Promise<Blob> {
  const res = await fetch(`${API_BASE}/api/portal/${encodeURIComponent(slug)}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  if (!res.ok) throw new PortalApiError("Couldn't download it - try again");
  return res.blob();
}

type Ctx = { slug: string; token: string; op: Operator; home: Home; reload: () => void; go: (page: Page, focus?: string) => void;
  toast: (text: string) => void; api: <T>(path: string, body?: unknown, method?: string) => Promise<T> };
export const PortalCtx = createContext<Ctx | null>(null);
export function usePortal(): Ctx {
  const c = useContext(PortalCtx);
  if (!c) throw new Error("PortalCtx missing");
  return c;
}
export type Page = "home" | "services" | "bills" | "orders" | "support" | "shop" | "profile";

// ---------------------------------------------------------------- formatting

const INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2, minimumFractionDigits: 0 });
export const money = (v: unknown) => INR.format(Number(v || 0));
export function date(v: unknown, withYear = true): string {
  if (!v) return "";
  const d = new Date(String(v).length <= 10 ? `${v}T00:00:00` : String(v));
  if (Number.isNaN(d.getTime())) return String(v);
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", ...(withYear ? { year: "numeric" } : {}) });
}
export const words = (v: unknown) => String(v ?? "").replace(/_/g, " ");
export const cap = (v: unknown) => { const s = words(v); return s.charAt(0).toUpperCase() + s.slice(1); };
export const UNITS: Record<string, string> = { data: "GB", voice: "min", sms: "SMS" };
/** A mobile allowance - data in MB (as the mobile engine counts it), shown in GB from 1 GB up. */
export function amount(kind: string, v: number): string {
  if (v >= 1_000_000) return "Unlimited";
  if (kind === "data") return v >= 1024 ? `${+(v / 1024).toFixed(1)} GB` : `${Math.round(v)} MB`;
  return `${Math.round(v).toLocaleString("en-IN")} ${UNITS[kind] ?? kind}`;
}
export function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

type Tone = "good" | "warn" | "bad" | "info" | "plain";
const TONES: Record<string, Tone> = {
  active: "good", completed: "good", paid: "good", resolved: "good", closed: "plain", posted: "good",
  suspended: "warn", partially_paid: "warn", open: "info", pending: "info", activating: "info", created: "info", diagnosing: "info",
  pending_cancellation: "warn", pending_approval: "warn", on_hold: "warn", overdue: "bad", cancelled: "plain", rejected: "bad", terminated: "plain",
  barred: "bad", failed: "bad",
};
const LABELS: Record<string, string> = { created: "Received", activating: "In progress", open: "Open", completed: "Completed", active: "Active",
  pending_cancellation: "Cancellation pending", partially_paid: "Part paid" };
export function Status({ value, label }: { value: string; label?: string }) {
  const tone = TONES[value] ?? "plain";
  return <span className={`pc-chip ${tone === "plain" ? "" : `pc-chip-${tone}`}`}>{tone === "good" ? "●" : tone === "bad" ? "▲" : tone === "warn" ? "◆" : "○"} {label ?? LABELS[value] ?? cap(value)}</span>;
}

// ---------------------------------------------------------------- small pieces

export function Empty({ icon, children }: { icon: string; children: ReactNode }) {
  return <div className="pc-empty"><div className="pc-empty-ico">{icon}</div>{children}</div>;
}

export function Alert({ tone = "info", children }: { tone?: "info" | "warn" | "bad" | "good"; children: ReactNode }) {
  const icon = { info: "ℹ️", warn: "⏳", bad: "⚠️", good: "✅" }[tone];
  return <div className={`pc-alert pc-alert-${tone}`} role={tone === "bad" ? "alert" : undefined}><span>{icon}</span><div>{children}</div></div>;
}

export function Steps({ steps }: { steps: Step[] }) {
  return (
    <div className="pc-steps" aria-label="Progress">
      {steps.map((s) => <div key={s.key} className={`pc-step pc-step-${s.status}`}><span>{s.label}</span></div>)}
    </div>
  );
}

export function Meter({ used, total }: { used: number; total: number }) {
  const pct = total > 0 ? Math.max(2, Math.min(100, (used / total) * 100)) : 0;
  return <div className="pc-meter" role="meter" aria-valuenow={Math.round(pct)} aria-valuemin={0} aria-valuemax={100}><i style={{ width: `${pct}%` }} /></div>;
}

export function Success({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="pc-success">
      <div className="pc-success-ico">✓</div>
      <h3 style={{ fontSize: 19, fontWeight: 700 }}>{title}</h3>
      {children && <div className="pc-muted pc-small" style={{ marginTop: 6, lineHeight: 1.5 }}>{children}</div>}
    </div>
  );
}

export function Choice<T extends string>({ value, onChange, options }: { value: T | null; onChange: (v: T) => void;
  options: { value: T; title: ReactNode; sub?: ReactNode; icon?: ReactNode; end?: ReactNode }[] }) {
  return (
    <div className="pc-choice">
      {options.map((o) => (
        <button key={o.value} type="button" className="pc-option" aria-pressed={value === o.value} onClick={() => onChange(o.value)}>
          {o.icon && <span className="pc-option-ico">{o.icon}</span>}
          <span style={{ flex: 1, minWidth: 0 }}><b style={{ display: "block", fontSize: 14 }}>{o.title}</b>{o.sub && <span className="pc-muted pc-tiny">{o.sub}</span>}</span>
          {o.end}
        </button>
      ))}
    </div>
  );
}

/** A product picture, fetched with the portal session (an <img> can't send it). */
export function Picture({ name, id, alt }: { name: string; id: number; alt: string }) {
  const { slug, token } = usePortal();
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    let made: string | null = null;
    blob(slug, `/shop/${encodeURIComponent(name)}/picture/${id}`, token).then((b) => { made = URL.createObjectURL(b); setUrl(made); }).catch(() => setUrl(null));
    return () => { if (made) URL.revokeObjectURL(made); };
  }, [slug, token, name, id]);
  return url ? <img src={url} alt={alt} /> : null;
}

export function allowanceText(a: Allowance | undefined): string {
  return Object.entries(a ?? {}).filter(([k]) => k in UNITS).map(([k, v]) => amount(k, v)).join(" · ");
}
