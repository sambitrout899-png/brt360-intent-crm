import type { ReactNode } from "react";

/** The phone's look: big touch targets (48 px), one column, the app's theme colours. */

export const BIG = "flex min-h-12 w-full items-center justify-center gap-2 rounded-2xl px-4 text-base font-semibold transition active:scale-[0.99] disabled:opacity-40";
export const PRIMARY = `${BIG} bg-sky-600 text-white hover:bg-sky-500`;
export const GO = `${BIG} bg-emerald-600 text-white hover:bg-emerald-500`;
export const QUIET = `${BIG} border border-slate-700 bg-slate-900/60 text-slate-200 hover:border-sky-500`;
export const FIELD = "min-h-12 w-full min-w-0 rounded-xl border border-slate-700 bg-slate-950/60 px-3.5 text-base text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none";
export const CARD = "rounded-2xl border border-slate-800 bg-slate-900/60";

export function Label({ children, hint }: { children: ReactNode; hint?: string }) {
  return (
    <span className="mb-1.5 flex items-baseline gap-2 text-sm font-medium text-slate-300">
      {children}
      {hint && <span className="text-xs font-normal text-slate-500">{hint}</span>}
    </span>
  );
}

/** One-tap choices instead of a drop-down. */
export function Chips<T extends string | number>({ options, value, onChange, label }: {
  options: { value: T; label: string }[]; value: T | null; onChange: (v: T) => void; label?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="flex flex-wrap gap-2">
      {options.map((o) => (
        <button key={String(o.value)} type="button" role="radio" aria-checked={value === o.value} onClick={() => onChange(o.value)}
          className={`min-h-11 rounded-full border px-4 text-sm font-medium transition ${value === o.value
            ? "border-sky-500 bg-sky-500/15 text-sky-200" : "border-slate-700 bg-slate-900/50 text-slate-300"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Pill({ tone = "slate", children }: { tone?: "slate" | "sky" | "emerald" | "amber" | "red" | "violet"; children: ReactNode }) {
  const TONES = {
    slate: "bg-slate-800 text-slate-300", sky: "bg-sky-500/15 text-sky-300", emerald: "bg-emerald-500/15 text-emerald-300",
    amber: "bg-amber-500/15 text-amber-300", red: "bg-red-500/15 text-red-300", violet: "bg-violet-500/15 text-violet-300",
  };
  return <span className={`inline-flex shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONES[tone]}`}>{children}</span>;
}

export function Note({ tone = "sky", children, onClose }: { tone?: "sky" | "emerald" | "amber" | "red"; children: ReactNode; onClose?: () => void }) {
  const TONES = {
    sky: "border-sky-500/30 bg-sky-500/10 text-sky-200", emerald: "border-emerald-500/30 bg-emerald-500/10 text-emerald-200",
    amber: "border-amber-500/30 bg-amber-500/10 text-amber-200", red: "border-red-500/30 bg-red-500/10 text-red-200",
  };
  return (
    <div role={tone === "red" ? "alert" : "status"} className={`flex items-start gap-3 rounded-xl border px-3.5 py-2.5 text-sm ${TONES[tone]}`}>
      <div className="min-w-0 flex-1">{children}</div>
      {onClose && <button type="button" onClick={onClose} aria-label="Dismiss" className="-mr-1 px-1 text-lg leading-none opacity-70">×</button>}
    </div>
  );
}

/** Call / message / directions - each opens the phone's own app. */
export function Actions({ phone, lat, lon, address }: { phone?: string | null; lat?: number | null; lon?: number | null; address?: string | null }) {
  const digits = (phone ?? "").replace(/[^\d+]/g, "");
  const wa = digits.replace(/^\+/, "").length === 10 ? `91${digits}` : digits.replace(/^\+/, "");
  const dest = lat != null && lon != null ? `${lat},${lon}` : address ? encodeURIComponent(address) : "";
  const cls = "flex min-h-12 flex-1 flex-col items-center justify-center rounded-2xl border border-slate-700 bg-slate-900/60 text-xs font-medium text-slate-200";
  return (
    <div className="flex gap-2">
      {digits ? <a className={cls} href={`tel:${digits}`}><span className="text-lg">📞</span>Call</a> : null}
      {digits ? <a className={cls} href={`https://wa.me/${wa}`} target="_blank" rel="noreferrer"><span className="text-lg">💬</span>WhatsApp</a> : null}
      {dest ? <a className={cls} href={`https://www.google.com/maps/dir/?api=1&destination=${dest}`} target="_blank" rel="noreferrer"><span className="text-lg">🧭</span>Directions</a> : null}
    </div>
  );
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`).getTime();
  const min = Math.round((Date.now() - t) / 60000);
  if (min < 1) return "just now";
  if (min < 60) return `${min} min ago`;
  const h = Math.round(min / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  return d === 1 ? "yesterday" : `${d} days ago`;
}

export function clock(iso: string | null | undefined): string {
  if (!iso) return "--:--";
  return new Date(`${iso.replace(/Z$/, "")}Z`).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function dayLabel(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(`${iso.replace(/Z$/, "")}Z`).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" });
}
