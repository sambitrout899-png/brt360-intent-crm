import { useCallback, useEffect, useMemo, useState } from "react";
import { errText, leadApi, money, STATUS_LABEL, type LeadReport, type ReportQuery } from "../api/leadTracking";
import { Field, INPUT } from "../pages/fieldservice/ui";
import LeadCharts from "./LeadCharts";
import LeadSearch from "./LeadSearch";
import SalesAnalyst from "./SalesAnalyst";
import GeoMap, { type MapMarker } from "./map/GeoMap";

// the same colour per outcome as the charts (LeadCharts.OUTCOMES)
const OUTCOME_COLOR: Record<string, string> = { open: "#94a3b8", converted: "#2a78d6", won: "#1baf7a", lost: "#e34948", rejected: "#6250d6" };

function LeadMap({ data, onOpenLead }: { data: LeadReport; onOpenLead?: (leadId: number) => void }) {
  const cur = data.currency;
  const placed = data.leads.filter((r) => r.lat != null && r.lon != null);
  const markers: MapMarker[] = placed.map((r) => ({
    id: r.lead_id, lat: r.lat!, lon: r.lon!, color: OUTCOME_COLOR[r.status] ?? "#94a3b8", shape: "dot", size: 13,
    label: `#${r.lead_id} ${r.customer} - ${STATUS_LABEL[r.status]?.label ?? r.status}`,
    popup: [`Lead #${r.lead_id} · ${r.customer}`, `${STATUS_LABEL[r.status]?.label ?? r.status} · ${r.owner}`, [r.locality, r.city, r.state].filter(Boolean).join(", "),
      `${r.won_mrc ? `Won ${money(r.won_mrc, cur)}/month` : r.pipeline ? `Quoted ${money(r.pipeline, cur)}/month` : "No quote yet"} · cost ${money(r.cost, cur)}`],
    onClick: onOpenLead ? () => onOpenLead(r.lead_id) : undefined,
  }));
  return (
    <div className="space-y-2">
      <GeoMap height={520} fitKey={`${data.as_of}-${placed.length}`} data={{ markers }} />
      <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
        {Object.entries(OUTCOME_COLOR).map(([k, c]) => (
          <span key={k} className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-full" style={{ background: c }} />{STATUS_LABEL[k]?.label ?? k}</span>
        ))}
        <span className="flex-1" />
        <span>{placed.length} of {data.leads.length} leads shown are on the map{data.lead_count > data.leads.length ? ` (the newest ${data.leads.length} of ${data.lead_count} - narrow the filters for the rest)` : ""} · click one to open it</span>
      </div>
    </div>
  );
}

const BTN = "rounded-md border border-slate-700 px-2.5 py-1 text-xs font-semibold text-slate-300 transition hover:border-sky-500 hover:text-sky-300 disabled:opacity-50";
const TH = "px-2.5 py-2 font-semibold whitespace-nowrap";
const TD = "px-2.5 py-2 whitespace-nowrap";
const pct = (v: number | null) => (v === null ? "—" : `${v}%`);
const num = (v: number | null) => (v === null ? "—" : String(v));
const today = () => new Date().toISOString().slice(0, 10);

/** Every lead as it stood on a date: by country / state / district / city / locality (drill down), territory, source,
 * salesperson or month - with conversion, win rate, value, time, travel and cost - and per salesperson. */
type View = "charts" | "groups" | "people" | "leads" | "analyst" | "map";
const VIEW_KEY = "brt360.leadinsights.view";

/** Cost rates are an administrator's set-up job: Administration → Sales cost rates (AdminSalesCostRates). */
export default function LeadInsights({ onOpenLead }: { isAdmin?: boolean; onOpenLead?: (leadId: number) => void }) {
  const [q, setQ] = useState<ReportQuery>({ group_by: "country", as_of: today() });
  const [data, setData] = useState<LeadReport | null>(null);
  const [problem, setProblem] = useState("");
  const [loading, setLoading] = useState(false);
  const [view, setViewState] = useState<View>(() => {
    try {
      const v = localStorage.getItem(VIEW_KEY) as View | null;
      return v && ["charts", "groups", "people", "leads", "analyst", "map"].includes(v) ? v : "charts";
    } catch {
      return "charts";
    }
  });
  const setView = (v: View) => {
    setViewState(v);
    try { localStorage.setItem(VIEW_KEY, v); } catch { /* private window */ }
  };

  const load = useCallback(() => {
    setLoading(true);
    setProblem("");
    leadApi.report(q).then(setData).catch((e) => setProblem(errText(e))).finally(() => setLoading(false));
  }, [q]);
  useEffect(load, [load]);

  const filters = useMemo(() => Object.entries(q).filter(([k, v]) => v && !["group_by", "as_of", "created_from", "created_to"].includes(k)) as [string, string][], [q]);
  const drill = (key: string) => {
    if (!data) return;
    setQ({ ...q, [data.group_by]: key, group_by: data.drill_to ?? data.group_by });
  };
  const unfilter = (k: string) => {
    const next = { ...q };
    delete next[k];
    setQ(next);
  };
  const cur = data?.currency ?? "INR";
  const t = data?.totals;

  return (
    <div className="space-y-4">
      {/* find any lead in plain words */}
      <LeadSearch asOf={q.as_of} onOpenLead={onOpenLead} />
      {/* what to look at */}
      <div className="grid gap-2 sm:grid-cols-4">
        <Field label="As of" hint="every lead as it stood that day"><input type="date" className={INPUT} value={q.as_of ?? ""} max={today()} onChange={(e) => setQ({ ...q, as_of: e.target.value })} /></Field>
        <Field label="Created from"><input type="date" className={INPUT} value={q.created_from ?? ""} onChange={(e) => setQ({ ...q, created_from: e.target.value })} /></Field>
        <Field label="Created to"><input type="date" className={INPUT} value={q.created_to ?? ""} onChange={(e) => setQ({ ...q, created_to: e.target.value })} /></Field>
        <Field label="Group by">
          <select className={INPUT} value={q.group_by} onChange={(e) => setQ({ ...q, group_by: e.target.value })}>
            {Object.entries(data?.dimensions ?? { country: "Country", state: "State", district: "District", city: "City" }).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </Field>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {filters.map(([k, v]) => (
          <button key={k} type="button" onClick={() => unfilter(k)} className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-[11px] text-sky-300 hover:bg-sky-500/20" title="Remove this filter">
            {data?.dimensions[k] ?? k}: {v} ✕
          </button>
        ))}
        {filters.length > 0 && <button type="button" className="text-[11px] text-slate-500 hover:text-slate-300" onClick={() => setQ({ group_by: "country", as_of: q.as_of })}>Clear all</button>}
        <span className="flex-1" />
        <button type="button" className={BTN} onClick={load}>{loading ? "Loading…" : "↻ Refresh"}</button>
        <button type="button" className={BTN} onClick={() => leadApi.reportXlsx(q).catch((e) => setProblem(errText(e)))}>⬇ Excel</button>
      </div>
      {problem && <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">{problem}</p>}

      {/* the totals */}
      {t && (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
          {[
            ["Leads", String(t.leads), `${t.open} open · ${t.converted} in progress`],
            ["Won", String(t.won), `win rate ${pct(t.win_pct)} · ${t.lost} lost · ${t.rejected} rejected`],
            ["Won MRC", money(t.won_mrc, cur), `pipeline ${money(t.pipeline, cur)}`],
            ["Cost", money(t.cost, cur), `${t.hours} h · ${t.km} km`],
            ["Cost per win", money(t.cost_per_win, cur), `per lead ${money(t.cost_per_lead, cur)}`],
            ["Cost of sale", pct(t.cost_of_sale_pct), `of 1st-year revenue · ${t.avg_cycle_days ?? "—"} days to win`],
          ].map(([label, value, sub]) => (
            <div key={label} className="min-w-0 rounded-xl border border-slate-800 bg-slate-900/60 px-3 py-2.5">
              <p className="truncate text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</p>
              <p className="mt-1 truncate text-lg font-bold text-slate-100">{value}</p>
              <p className="truncate text-[11px] text-slate-500" title={sub}>{sub}</p>
            </div>
          ))}
        </div>
      )}
      {data && data.not_located > 0 && (
        <p className="text-[11px] text-amber-300">{data.not_located} lead{data.not_located === 1 ? " has" : "s have"} no state or city yet - they show as “Not set” (add the customer's address, or set the location on the lead).</p>
      )}

      <div className="flex flex-wrap rounded-lg border border-slate-700 bg-slate-900/60 p-0.5 sm:w-max">
        {([["charts", "📊 Charts"], ["groups", `By ${data?.group_label ?? "area"}`], ["people", "Salespeople"], ["leads", "Leads"], ["map", "🗺 Map"], ["analyst", "✨ AI analyst"]] as const).map(([k, l]) => (
          <button key={k} type="button" onClick={() => setView(k)} className={`rounded-md px-2.5 py-1 text-xs font-semibold ${view === k ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"}`}>{l}</button>
        ))}
      </div>

      {data && view === "charts" && (
        <LeadCharts data={data} onPickGroup={(key) => (data.drill_to || !q[data.group_by] ? drill(key) : undefined)} onPickPerson={(name) => setQ({ ...q, owner: name })} />
      )}

      {data && view === "groups" && (
        <div className="thin-scroll overflow-x-auto rounded-xl border border-slate-800">
          <table className="w-full text-xs">
            <thead className="bg-slate-900/80 text-left text-[11px] uppercase tracking-wider text-slate-500">
              <tr>{[data.group_label, "Leads", "Open", "In progress", "Won", "Lost", "Rejected", "Conversion", "Win rate", "Pipeline", "Won MRC", "Hours", "Km", "Cost", "Cost / win", "Cost of sale", "Days to win"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {data.groups.map((g) => (
                <tr key={g.key} className="border-t border-slate-800 text-slate-300">
                  <td className={`${TD} font-medium text-slate-100`}>
                    {data.drill_to || !q[data.group_by] ? (
                      <button type="button" className="hover:text-sky-300" onClick={() => drill(g.key)} title={data.drill_to ? `Show the ${data.dimensions[data.drill_to]?.toLowerCase()}s in ${g.key}` : `Only ${g.key}`}>
                        {g.key} {data.drill_to && <span className="text-slate-500">›</span>}
                      </button>
                    ) : g.key}
                  </td>
                  <td className={TD}>{g.leads}</td><td className={TD}>{g.open}</td><td className={TD}>{g.converted}</td>
                  <td className={`${TD} text-emerald-300`}>{g.won}</td><td className={TD}>{g.lost}</td><td className={TD}>{g.rejected}</td>
                  <td className={TD}>{pct(g.conversion_pct)}</td><td className={TD}>{pct(g.win_pct)}</td>
                  <td className={TD}>{money(g.pipeline, cur)}</td><td className={TD}>{money(g.won_mrc, cur)}</td>
                  <td className={TD}>{g.hours}</td><td className={TD}>{g.km}</td><td className={`${TD} font-semibold text-slate-100`}>{money(g.cost, cur)}</td>
                  <td className={TD}>{money(g.cost_per_win, cur)}</td><td className={TD}>{pct(g.cost_of_sale_pct)}</td><td className={TD}>{num(g.avg_cycle_days)}</td>
                </tr>
              ))}
              {data.groups.length === 0 && <tr><td colSpan={17} className="px-3 py-6 text-center text-slate-500">No leads match.</td></tr>}
            </tbody>
          </table>
        </div>
      )}

      {data && view === "people" && (
        <div className="thin-scroll overflow-x-auto rounded-xl border border-slate-800">
          <table className="w-full text-xs">
            <thead className="bg-slate-900/80 text-left text-[11px] uppercase tracking-wider text-slate-500">
              <tr>{["Salesperson", "Owned", "Worked on", "Won", "Lost", "Rejected", "Win rate", "Won MRC", "Days owning", "Hours", "Km", "Time", "Travel", "Other", "Total cost", "Cost / win", "Cost of sale", "Days to win"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {data.salespeople.map((s) => (
                <tr key={s.user_id} className="border-t border-slate-800 text-slate-300">
                  <td className={`${TD} font-medium text-slate-100`}>
                    <button type="button" className="hover:text-sky-300" onClick={() => setQ({ ...q, owner: s.name })} title={`Only ${s.name}'s leads`}>{s.name}</button>
                  </td>
                  <td className={TD}>{s.leads_owned}</td><td className={TD}>{s.worked_on}</td><td className={`${TD} text-emerald-300`}>{s.won}</td><td className={TD}>{s.lost}</td>
                  <td className={TD}>{s.rejected}</td><td className={TD}>{pct(s.win_pct)}</td><td className={TD}>{money(s.won_mrc, cur)}</td><td className={TD}>{s.owned_days}</td>
                  <td className={TD}>{s.hours}</td><td className={TD}>{s.km}</td><td className={TD}>{money(s.labour_cost, cur)}</td><td className={TD}>{money(s.travel_cost, cur)}</td>
                  <td className={TD}>{money(s.other_cost, cur)}</td><td className={`${TD} font-semibold text-slate-100`}>{money(s.cost, cur)}</td>
                  <td className={TD}>{money(s.cost_per_win, cur)}</td><td className={TD}>{pct(s.cost_of_sale_pct)}</td><td className={TD}>{num(s.avg_cycle_days)}</td>
                </tr>
              ))}
              {data.salespeople.length === 0 && <tr><td colSpan={18} className="px-3 py-6 text-center text-slate-500">Nobody owns or has worked on these leads yet.</td></tr>}
            </tbody>
          </table>
          <p className="border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">
            “Owned” and win figures count the leads a person owned when they closed (or on the as-of date); cost is each person's own logged work. These feed the
            Performance Index's lead KPIs - conversion, cost per win, cost of sale and cycle time.
          </p>
        </div>
      )}

      {data && view === "leads" && (
        <div className="thin-scroll overflow-x-auto rounded-xl border border-slate-800">
          <table className="w-full text-xs">
            <thead className="bg-slate-900/80 text-left text-[11px] uppercase tracking-wider text-slate-500">
              <tr>{["Lead", "Customer", "Status", "Owner", "State", "District", "City", "Created", "Days", "Won MRC", "Hours", "Km", "Cost"].map((h) => <th key={h} className={TH}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {data.leads.slice(0, 200).map((r) => {
                const st = STATUS_LABEL[r.status] ?? STATUS_LABEL.open;
                return (
                  <tr key={r.lead_id} className="border-t border-slate-800 text-slate-300">
                    <td className={TD}><button type="button" className="font-medium text-slate-100 hover:text-sky-300" onClick={() => onOpenLead?.(r.lead_id)}>#{r.lead_id}</button></td>
                    <td className={`${TD} max-w-[12rem] truncate`}>{r.customer}</td>
                    <td className={TD}><span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${st.cls}`}>{st.label}</span></td>
                    <td className={TD}>{r.owner}</td><td className={TD}>{r.state || "—"}</td><td className={TD}>{r.district || "—"}</td><td className={TD}>{r.city || "—"}</td>
                    <td className={TD}>{r.created_at.slice(0, 10)}</td><td className={TD}>{r.cycle_days ?? r.age_days}</td><td className={TD}>{money(r.won_mrc, cur)}</td>
                    <td className={TD}>{r.hours}</td><td className={TD}>{r.km}</td><td className={`${TD} font-semibold text-slate-100`}>{money(r.cost, cur)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {data.lead_count > 200 && <p className="border-t border-slate-800 px-3 py-2 text-[11px] text-slate-500">Showing 200 of {data.lead_count} - the Excel has them all.</p>}
        </div>
      )}

      {/* every located lead on the map, coloured by how it stands - the same filters and date */}
      {data && view === "map" && <LeadMap data={data} onOpenLead={onOpenLead} />}
      {/* every combination of the fields, findings and questions - as of the same date */}
      {view === "analyst" && <SalesAnalyst asOf={q.as_of} onOpenLead={onOpenLead} />}
    </div>
  );
}

