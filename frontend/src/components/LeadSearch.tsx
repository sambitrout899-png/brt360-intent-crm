import { useEffect, useRef, useState } from "react";
import { errText, leadApi, money, STATUS_LABEL, type LeadSearch as Result } from "../api/leadTracking";

const CHIP: Record<string, string> = {
  status: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300", value: "border-sky-500/40 bg-sky-500/10 text-sky-300",
  exclude: "border-red-500/40 bg-red-500/10 text-red-300", number: "border-amber-500/40 bg-amber-500/10 text-amber-300",
  period: "border-violet-500/40 bg-violet-500/10 text-violet-300", flag: "border-orange-500/40 bg-orange-500/10 text-orange-300",
  text: "border-slate-600 bg-slate-800 text-slate-300", id: "border-sky-500/40 bg-sky-500/10 text-sky-300", all: "border-slate-600 bg-slate-800 text-slate-300",
};
const TH = "px-2.5 py-2 font-semibold whitespace-nowrap";
const TD = "px-2.5 py-2 whitespace-nowrap";
const RECENT = "brt360.leadsearch.recent";

function recent(): string[] {
  try {
    return JSON.parse(localStorage.getItem(RECENT) || "[]").slice(0, 6);
  } catch {
    return [];
  }
}

/** Find leads in plain words - "won leads in Karnataka over 50k this year", "Sahil's stale leads", "#1042", "yash tech" -
 * read on the server (sales_analyst.search) over every lead the user may see, as of the page's date. What was understood
 * is shown as chips; a near spelling is tried; the results open the lead. */
export default function LeadSearch({ asOf, onOpenLead }: { asOf?: string; onOpenLead?: (leadId: number) => void }) {
  const [text, setText] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [examples, setExamples] = useState<string[]>([]);
  const [focus, setFocus] = useState(false);
  const [past, setPast] = useState<string[]>(recent);
  const asked = useRef("");

  const run = async (q: string) => {
    const query = q.trim();
    if (!query) {
      setResult(null);
      return;
    }
    asked.current = query;
    setBusy(true);
    setProblem("");
    try {
      const out = await leadApi.search(query, asOf);
      if (asked.current !== query) return;  // a newer search is on its way
      setResult(out);
      setExamples(out.examples);
      const kept = [query, ...past.filter((p) => p.toLowerCase() !== query.toLowerCase())].slice(0, 6);
      setPast(kept);
      try { localStorage.setItem(RECENT, JSON.stringify(kept)); } catch { /* private window */ }
    } catch (e) {
      setProblem(errText(e));
    } finally {
      setBusy(false);
    }
  };
  // the same search again when the as-of date changes
  useEffect(() => {
    if (asked.current) void run(asked.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asOf]);

  const suggestions = [...past, ...(examples.length ? examples : [
    "won leads in Karnataka over 50k this year", "open leads with no activity older than 30 days", "stale leads excluding referral",
    "biggest open deals in Bangalore", "leads with no location",
  ])].filter((s, i, all) => all.indexOf(s) === i).slice(0, 8);
  const cur = result?.currency ?? "INR";
  const s = result?.stats;

  return (
    <div className="rounded-xl border border-sky-500/30 bg-sky-500/5 p-3">
      <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); void run(text); }}>
        <div className="relative min-w-0 flex-1">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500">🔎</span>
          <input
            className="w-full rounded-lg border border-slate-700 bg-slate-950/70 py-2 pl-9 pr-3 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
            value={text} onChange={(e) => setText(e.target.value)} onFocus={() => setFocus(true)} onBlur={() => setTimeout(() => setFocus(false), 150)}
            placeholder="Find leads - e.g. won leads in Karnataka over 50k this year · Sahil's open leads with no activity · #1042"
            aria-label="Find leads in plain words"
          />
          {focus && !text && suggestions.length > 0 && (
            <div className="absolute left-0 right-0 top-full z-20 mt-1 rounded-lg border border-slate-700 bg-slate-950 p-1 shadow-xl">
              {suggestions.map((q) => (
                <button key={q} type="button" className="block w-full truncate rounded px-2.5 py-1.5 text-left text-xs text-slate-300 hover:bg-slate-800"
                  onMouseDown={(e) => e.preventDefault()} onClick={() => { setText(q); void run(q); }}>
                  {past.includes(q) ? "↺ " : "✨ "}{q}
                </button>
              ))}
            </div>
          )}
        </div>
        <button type="submit" disabled={busy || !text.trim()} className="rounded-lg bg-sky-600 px-4 text-sm font-semibold text-white hover:bg-sky-500 disabled:opacity-50">
          {busy ? "Finding…" : "Find"}
        </button>
        {result && <button type="button" className="rounded-lg border border-slate-700 px-3 text-xs text-slate-300 hover:border-slate-500" onClick={() => { setResult(null); setText(""); asked.current = ""; }}>Clear</button>}
      </form>
      {!result && !problem && (
        <p className="mt-1.5 text-[11px] text-slate-500">
          Say it the way you'd ask a colleague: places, people, products, sources, outcomes (won, lost, open, in progress, rejected), amounts (over 50k, between 1L and
          5L), age (older than 30 days), periods (last quarter, since March), “excluding …”, “no activity”, “stale”, “no location”, “biggest / oldest first”.
        </p>
      )}
      {problem && <p className="mt-2 text-xs text-red-300">{problem}</p>}

      {result && s && (
        <div className="mt-3 space-y-2">
          <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
            <span className="text-slate-500">Understood:</span>
            {result.understood.map((u, i) => <span key={i} className={`rounded-full border px-2 py-0.5 ${CHIP[u.kind] ?? CHIP.text}`}>{u.text}</span>)}
            {result.sorted_by && <span className="rounded-full border border-slate-600 px-2 py-0.5 text-slate-400">↕ {result.sorted_by}</span>}
          </div>
          {result.did_you_mean && <p className="text-[11px] text-amber-300">Nothing matched the words as typed - showing “{result.did_you_mean}”.</p>}
          {result.unmatched.length > 0 && <p className="text-[11px] text-amber-300">No lead has “{result.unmatched.join(" ")}” - check the spelling, or search by customer, place, owner or product.</p>}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {[
              ["Found", String(result.count), `${s.open} open · ${s.converted} in progress`],
              ["Won", String(s.won), `win rate ${s.win_pct ?? "—"}%`],
              ["Won value", money(s.won_mrc, cur), "a month"],
              ["Pipeline", money(s.pipeline, cur), "quoted, open"],
              ["Cost", money(s.cost, cur), `${s.hours} h · ${s.km} km`],
            ].map(([l, v, sub]) => (
              <div key={l} className="min-w-0 rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">{l}</p>
                <p className="truncate text-base font-bold text-slate-100">{v}</p>
                <p className="truncate text-[11px] text-slate-500">{sub}</p>
              </div>
            ))}
          </div>
          {result.leads.length > 0 && (
            <div className="thin-scroll max-h-[26rem] overflow-auto rounded-xl border border-slate-800">
              <table className="w-full text-xs">
                <thead className="sticky top-0 bg-slate-900 text-left text-[11px] uppercase tracking-wider text-slate-500">
                  <tr>{["Lead", "Customer", "Status", "Owner", "Product", "Source", "Place", "Created", "Days", "Value / month", "Cost"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr>
                </thead>
                <tbody>
                  {result.leads.map((r) => {
                    const st = STATUS_LABEL[r.status] ?? STATUS_LABEL.open;
                    const place = [r.city, r.state].filter((p) => p && p !== "Not set").join(", ");
                    return (
                      <tr key={r.lead_id} className="cursor-pointer border-t border-slate-800 text-slate-300 hover:bg-slate-800/50" onClick={() => onOpenLead?.(r.lead_id)}>
                        <td className={`${TD} font-medium text-sky-300`}>#{r.lead_id}</td>
                        <td className={`${TD} max-w-[14rem] truncate text-slate-100`}>{r.customer}</td>
                        <td className={TD}><span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${st.cls}`}>{st.label}</span></td>
                        <td className={TD}>{String(r.owner ?? "—")}</td>
                        <td className={`${TD} max-w-[10rem] truncate`}>{String(r.product ?? "—")}</td>
                        <td className={TD}>{String(r.source ?? "—")}</td>
                        <td className={`${TD} max-w-[12rem] truncate`}>{place || "—"}</td>
                        <td className={TD}>{r.created_at.slice(0, 10)}</td>
                        <td className={TD}>{r.cycle_days ?? r.age_days ?? "—"}</td>
                        <td className={TD}>{money(r.won_mrc || r.pipeline, cur)}</td>
                        <td className={TD}>{money(r.cost, cur)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {result.count > result.leads.length && <p className="border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">Showing {result.leads.length} of {result.count} - add a place, a person or a period to narrow it.</p>}
            </div>
          )}
          {result.count === 0 && !result.unmatched.length && <p className="text-xs text-slate-500">No lead matches all of that - remove a part and try again.</p>}
        </div>
      )}
    </div>
  );
}
