import type { ReactNode } from "react";
import { LIFECYCLE, LIFECYCLE_LABEL, TARGET_LABEL, TARGETS, type Lifecycle, type MasterItem, type Target } from "./pmApi";

/** Small building blocks of the Product Master page - theme classes only (the tenant theme recolours them). */

export const LIFECYCLE_TONE: Record<Lifecycle, string> = {
  concept: "bg-slate-500/15 text-slate-300 ring-slate-500/30",
  design: "bg-sky-500/15 text-sky-300 ring-sky-500/30",
  review: "bg-amber-500/15 text-amber-300 ring-amber-500/30",
  approved: "bg-indigo-500/15 text-indigo-300 ring-indigo-500/30",
  launched: "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30",
  retired: "bg-red-500/10 text-red-300 ring-red-500/25",
};
export const LIFECYCLE_DOT: Record<Lifecycle, string> = {
  concept: "bg-slate-400", design: "bg-sky-400", review: "bg-amber-400", approved: "bg-indigo-400", launched: "bg-emerald-400", retired: "bg-red-400",
};

export function LifecycleChip({ state }: { state: Lifecycle }) {
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ring-inset ${LIFECYCLE_TONE[state]}`}>
      <span className={`h-1.5 w-1.5 rounded-full ${LIFECYCLE_DOT[state]}`} aria-hidden />
      {LIFECYCLE_LABEL[state]}
    </span>
  );
}

export function qualityTone(q: number): string {
  return q >= 85 ? "text-emerald-400" : q >= 60 ? "text-amber-400" : "text-red-400";
}

/** Data quality 0-100 as a ring, with the number in it. */
export function QualityRing({ value, size = 40, label = true }: { value: number; size?: number; label?: boolean }) {
  const r = (size - 6) / 2;
  const c = 2 * Math.PI * r;
  return (
    <span className="relative inline-flex shrink-0 items-center justify-center" style={{ width: size, height: size }} title={`Data quality ${value}%`}>
      <svg width={size} height={size} className="-rotate-90" aria-hidden>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={4} className="stroke-slate-800" />
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={4} strokeLinecap="round" stroke="currentColor"
          strokeDasharray={c} strokeDashoffset={c * (1 - Math.max(0, Math.min(100, value)) / 100)} className={`${qualityTone(value)} transition-[stroke-dashoffset] duration-700`} />
      </svg>
      {label && <span className={`absolute text-[10px] font-bold tabular-nums ${size >= 56 ? "text-sm" : ""} text-slate-100`}>{value}</span>}
    </span>
  );
}

const SYNC_TONE = {
  in_sync: "bg-emerald-400",
  changed: "bg-amber-400",
  never: "bg-slate-600",
  blocked: "bg-red-400/80",
};

/** One dot per layer: published and in step, changed since, ready but never published, or blocked. */
export function SyncDots({ item }: { item: MasterItem }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      {TARGETS.map((t) => {
        const s = item.sync[t].state;
        const tone = s === "never" && !item.readiness[t].ready ? "blocked" : s;
        const title = `${TARGET_LABEL[t]}: ${
          s === "in_sync" ? `published v${item.sync[t].version}, in step` : s === "changed" ? `changed since v${item.sync[t].version}`
            : item.readiness[t].ready ? "ready, never published" : `needs ${item.readiness[t].blockers.join(", ")}`}`;
        return (
          <span key={t} title={title} className="inline-flex items-center gap-1 text-[10px] font-medium uppercase tracking-wide text-slate-500">
            <span className={`h-2 w-2 rounded-full ${SYNC_TONE[tone as keyof typeof SYNC_TONE]}`} aria-hidden />
            <span className="hidden xl:inline">{t === "provisioning" ? "Prov" : TARGET_LABEL[t]}</span>
          </span>
        );
      })}
    </span>
  );
}

/** The lifecycle as a stepper, the current step highlighted. */
export function LifecycleStepper({ state }: { state: Lifecycle }) {
  const steps = LIFECYCLE.filter((s) => s !== "retired");
  const at = state === "retired" ? steps.length : steps.indexOf(state);
  return (
    <ol className="flex items-center gap-1" aria-label="Lifecycle">
      {steps.map((s, i) => (
        <li key={s} className="flex flex-1 items-center gap-1">
          <div className={`flex min-w-0 flex-1 flex-col items-center gap-1 ${i <= at ? "" : "opacity-50"}`}>
            <span className={`flex h-6 w-6 items-center justify-center rounded-full text-[10px] font-bold ring-2 ${
              i < at ? "bg-emerald-500/20 text-emerald-300 ring-emerald-500/40" : i === at ? "bg-sky-500 text-white ring-sky-400/50" : "bg-slate-800 text-slate-500 ring-slate-700"}`}>
              {i < at ? "✓" : i + 1}
            </span>
            <span className={`truncate text-[10px] ${i === at ? "font-semibold text-slate-100" : "text-slate-500"}`}>{LIFECYCLE_LABEL[s]}</span>
          </div>
          {i < steps.length - 1 && <span className={`mb-4 h-0.5 flex-1 rounded ${i < at ? "bg-emerald-500/40" : "bg-slate-800"}`} aria-hidden />}
        </li>
      ))}
    </ol>
  );
}

export function Stat({ label, value, hint, tone = "text-slate-100", icon }: { label: string; value: ReactNode; hint?: ReactNode; tone?: string; icon?: ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/50 px-4 py-3">
      <div className="flex items-center justify-between gap-2 text-[11px] font-medium uppercase tracking-wide text-slate-500">
        <span>{label}</span>
        {icon && <span aria-hidden className="text-base">{icon}</span>}
      </div>
      <div className={`mt-1 text-2xl font-bold tabular-nums ${tone}`}>{value}</div>
      {hint && <div className="mt-0.5 truncate text-xs text-slate-500">{hint}</div>}
    </div>
  );
}

export function Card({ title, action, children, className = "" }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-800 bg-slate-900/40 ${className}`}>
      {(title || action) && (
        <div className="flex items-center gap-2 border-b border-slate-800/70 px-4 py-2.5">
          {title && <h3 className="flex-1 text-sm font-semibold text-slate-100">{title}</h3>}
          {action}
        </div>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Tabs<T extends string>({ value, onChange, tabs }: { value: T; onChange: (v: T) => void; tabs: { id: T; label: ReactNode }[] }) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-slate-800">
      {tabs.map((t) => (
        <button key={t.id} type="button" role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-xs font-semibold transition-colors ${
            value === t.id ? "border-sky-400 text-sky-300" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Field({ label, children, hint, wide = false }: { label: string; children: ReactNode; hint?: ReactNode; wide?: boolean }) {
  return (
    <label className={`block ${wide ? "sm:col-span-2" : ""}`}>
      <span className="mb-1 block text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] text-slate-500">{hint}</span>}
    </label>
  );
}

export const inputCls = "w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:border-sky-500 focus:outline-none";
export const btn = {
  primary: "rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50",
  ghost: "rounded-lg border border-slate-700 px-3 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 disabled:opacity-50",
  ai: "rounded-lg bg-gradient-to-r from-violet-600 to-sky-600 px-3 py-2 text-xs font-semibold text-white shadow-sm hover:from-violet-500 hover:to-sky-500 disabled:opacity-50",
  danger: "rounded-lg border border-red-500/40 px-3 py-2 text-xs font-semibold text-red-300 hover:bg-red-500/10 disabled:opacity-50",
};

export function Notice({ tone = "info", children }: { tone?: "info" | "error" | "ok" | "warn"; children: ReactNode }) {
  const cls = { info: "border-sky-500/30 bg-sky-500/10 text-sky-200", error: "border-red-500/30 bg-red-500/10 text-red-300",
    ok: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200", warn: "border-amber-500/30 bg-amber-500/10 text-amber-200" }[tone];
  return <div className={`rounded-lg border px-3 py-2 text-xs leading-relaxed ${cls}`}>{children}</div>;
}

export function ReadinessBar({ item, target }: { item: MasterItem; target: Target }) {
  const r = item.readiness[target];
  const pct = r.total ? Math.round((100 * r.passed) / r.total) : 0;
  return (
    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800" title={`${r.passed} of ${r.total} checks`}>
      <div className={`h-full rounded-full ${r.ready ? "bg-emerald-400" : "bg-amber-400"}`} style={{ width: `${pct}%` }} />
    </div>
  );
}
