import { useCallback, useEffect, useState } from "react";
import { omApi } from "../../api/client";
import { useIntentRefresh } from "../../workspace";
import { BTN_PRIMARY, Chip } from "../../pages/fieldservice/ui";
import { money } from "../../pages/fieldservice/style";

/* Number feasibility for a B2C mobile order (backend b2c_journey.number_choices): free vanity numbers by tier, each
   with its one-time charge, and standard numbers (free). Search by digits, select one, then reserve it - the
   reservation (INT-162) opens with the number filled in. */

export interface NumberChoice {
  value: string;
  tier: "platinum" | "gold" | "silver" | "standard";
  pattern: string;
  price: number;
}
interface Choices {
  vanity: NumberChoice[];
  standard: NumberChoice[];
}

const TONE: Record<NumberChoice["tier"], "violet" | "amber" | "slate" | "emerald"> = {
  platinum: "violet",
  gold: "amber",
  silver: "slate",
  standard: "emerald",
};
const tierName = (t: NumberChoice["tier"]) => (t === "standard" ? "Standard" : `${t[0].toUpperCase()}${t.slice(1)} vanity`);

export default function NumberChoices({ orderId, onReserve, blockedReason, initial }: {
  orderId: number;
  /** reserve the selected number (opens / runs the number reservation) */
  onReserve: (msisdn: string) => void;
  /** why reserving isn't possible yet (e.g. number feasibility not run) - selecting still works */
  blockedReason?: string;
  /** numbers already listed (number feasibility's answer) - shown before the first load */
  initial?: Choices;
}) {
  const [search, setSearch] = useState("");
  const [asked, setAsked] = useState("");
  const [data, setData] = useState<Choices | null>(initial ?? null);
  const [picked, setPicked] = useState<NumberChoice | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    setBusy(true);
    omApi<Choices>(`/orders/${orderId}/numbers${asked ? `?search=${encodeURIComponent(asked)}` : ""}`)
      .then((d) => {
        setData(d);
        setError(null);
        setPicked((p) => (p && [...d.vanity, ...d.standard].some((n) => n.value === p.value) ? p : null));
      })
      .catch((e) => setError(e instanceof Error ? e.message : "Could not list the free numbers"))
      .finally(() => setBusy(false));
  }, [orderId, asked]);
  useEffect(load, [load]);
  useIntentRefresh(load);

  const row = (n: NumberChoice) => {
    const on = picked?.value === n.value;
    return (
      <li key={n.value}>
        <label className={`flex cursor-pointer flex-wrap items-center gap-2 rounded px-2 py-1.5 ${on ? "bg-sky-500/15 ring-1 ring-sky-500/50" : "hover:bg-slate-800/60"}`}>
          <input type="radio" name={`msisdn-${orderId}`} checked={on} onChange={() => setPicked(n)} className="accent-sky-500" />
          <span className="font-mono text-sm text-slate-100">{n.value}</span>
          <Chip tone={TONE[n.tier]}>{n.tier === "standard" ? "Standard" : `${n.tier[0].toUpperCase()}${n.tier.slice(1)}`}</Chip>
          {n.pattern && <span className="text-[11px] text-slate-500">{n.pattern}</span>}
          <span className="ml-auto text-xs text-slate-300">{n.price > 0 ? `${money(n.price)} one-time` : "Free"}</span>
        </label>
      </li>
    );
  };

  return (
    <div className="rounded-lg border border-slate-800 p-3">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <p className="flex-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Choose a number</p>
        <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); setAsked(search.replace(/\D/g, "")); }}>
          <input value={search} onChange={(e) => setSearch(e.target.value)} inputMode="numeric" placeholder="Digits, e.g. 786"
                 aria-label="Search numbers by digits"
                 className="w-32 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-200" />
          <button type="submit" className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-200 hover:border-sky-500" disabled={busy}>Search</button>
        </form>
      </div>
      {error && <p className="text-xs text-rose-300">{error}</p>}
      {busy && !data && <p className="text-xs text-slate-500">Finding free numbers…</p>}
      {data && (
        <div className="grid gap-3 md:grid-cols-2">
          <section>
            <p className="mb-1 text-xs font-semibold text-slate-300">Vanity <span className="font-normal text-slate-500">· one-time charge by tier</span></p>
            {data.vanity.length ? <ul className="max-h-64 space-y-0.5 overflow-y-auto">{data.vanity.map(row)}</ul>
              : <p className="text-xs text-slate-500">No free vanity number{asked ? ` with ${asked}` : ""}</p>}
          </section>
          <section>
            <p className="mb-1 text-xs font-semibold text-slate-300">Standard <span className="font-normal text-slate-500">· free</span></p>
            {data.standard.length ? <ul className="max-h-64 space-y-0.5 overflow-y-auto">{data.standard.map(row)}</ul>
              : <p className="text-xs text-slate-500">No free standard number{asked ? ` with ${asked}` : ""}</p>}
          </section>
        </div>
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-3">
        <p className="min-w-0 flex-1 text-xs text-slate-400">
          {picked
            ? <>Selected <span className="font-mono text-slate-100">{picked.value}</span> · {tierName(picked.tier)}{picked.price > 0 ? ` · ${money(picked.price)} one-time` : " · free"}</>
            : "Select a number above"}
        </p>
        {blockedReason && <p className="w-full text-[11px] text-amber-300 sm:w-auto">{blockedReason}</p>}
        <button type="button" className={BTN_PRIMARY} disabled={!picked || Boolean(blockedReason)} onClick={() => picked && onReserve(picked.value)}>
          Reserve this number →
        </button>
      </div>
    </div>
  );
}
