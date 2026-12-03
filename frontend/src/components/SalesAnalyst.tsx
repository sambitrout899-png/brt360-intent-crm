import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  errText, leadApi, money, STATUS_LABEL,
  type AnalystAnswer, type AnalystExplain, type AnalystFacts, type AnalystInsight, type FactRow, type PivotFilter, type PivotSpec,
} from "../api/leadTracking";

/** The sales analyst (backend crm_core/sales_analyst.py) on the Sales Pipeline and Lead insights pages: ask in plain words,
 * see what stands out across every combination of the fields, and explore any two of them against any measure - each
 * cell drills to the leads behind it. The numbers are worked out here from one row of facts per lead, so every change is
 * instant; questions and findings come from the server. */

const NOT_SET = "Not set";
const BTN = "rounded-md border border-slate-700 px-2.5 py-1 text-xs font-semibold text-slate-300 transition hover:border-sky-500 hover:text-sky-300 disabled:opacity-50";
const BTN_PRIMARY = "rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:opacity-50";
const SELECT = "rounded-lg border border-slate-700 bg-slate-900/60 px-2 py-1.5 text-xs text-slate-200 focus:border-sky-500 focus:outline-none";
// lower is better for these - the heat-map shades them the other way
const LOWER_BETTER = new Set(["cost_per_win", "cost_per_lead", "cost_of_sale_pct", "avg_cycle_days", "avg_age_days", "lost", "rejected", "cost", "hours", "km"]);
const TONE: Record<string, string> = {
  good: "border-emerald-500/40 bg-emerald-500/5", bad: "border-red-500/40 bg-red-500/5", warn: "border-amber-500/40 bg-amber-500/5", info: "border-slate-700 bg-slate-900/50",
};
const TONE_ICON: Record<string, string> = { good: "▲", bad: "▼", warn: "⚠", info: "ℹ" };
const SEP = "␟";

type Stats = Record<string, number | null>;

/** Every measure for a set of leads - the same sums as the server (lead_tracking_service._stats). */
function stats(rows: FactRow[]): Stats {
  const n = rows.length;
  const count = (s: string) => rows.filter((r) => r.status === s).length;
  const won = count("won"), lost = count("lost"), rejected = count("rejected"), converted = count("converted"), open = count("open");
  const closed = won + lost + rejected;
  const sum = (k: keyof FactRow, only?: (r: FactRow) => boolean) => rows.reduce((a, r) => a + (only && !only(r) ? 0 : Number(r[k] ?? 0)), 0);
  const cost = sum("cost");
  const wonMrc = sum("won_mrc");
  const cycles = rows.filter((r) => r.status === "won" && r.cycle_days !== null).map((r) => Number(r.cycle_days));
  const ages = rows.filter((r) => (r.status === "open" || r.status === "converted") && r.age_days !== null).map((r) => Number(r.age_days));
  const r1 = (v: number) => Math.round(v * 10) / 10;
  return {
    leads: n, open, converted, won, lost, rejected, closed,
    conversion_pct: n ? r1((100 * (converted + won + lost)) / n) : null,
    win_pct: closed ? r1((100 * won) / closed) : null,
    pipeline: sum("pipeline", (r) => r.status === "open" || r.status === "converted"), won_mrc: wonMrc,
    hours: r1(sum("hours")), km: r1(sum("km")), cost,
    cost_per_lead: n ? cost / n : null, cost_per_win: won ? cost / won : null,
    cost_of_sale_pct: wonMrc ? Math.round((10000 * cost) / (wonMrc * 12)) / 100 : null,
    avg_cycle_days: cycles.length ? r1(cycles.reduce((a, b) => a + b, 0) / cycles.length) : null,
    avg_age_days: ages.length ? r1(ages.reduce((a, b) => a + b, 0) / ages.length) : null,
  };
}

function matches(r: FactRow, f: PivotFilter): boolean {
  if (f.field === "created") {
    const d = String(r.created_at).slice(0, 10);
    return (!f.from || d >= f.from) && (!f.to || d <= f.to);
  }
  const vals = new Set((f.values ?? []).map((v) => v.toLowerCase()));
  const hit = vals.has(String(r[f.field] ?? NOT_SET).toLowerCase());
  return f.op === "not_in" ? !hit : hit;
}

function fmt(v: number | null | undefined, kind: string, cur: string): string {
  if (v === null || v === undefined) return "—";
  if (kind === "pct") return `${v.toFixed(v % 1 ? 1 : 0)}%`;
  if (kind === "days") return `${Math.round(v)} d`;
  if (kind === "money") return money(v, cur);
  return Number.isInteger(v) ? v.toLocaleString("en-IN") : v.toFixed(1);
}

function Explanation({ x }: { x: AnalystExplain }) {
  return (
    <div className="space-y-2 rounded-xl border border-violet-500/30 bg-violet-500/5 p-4 text-sm">
      <p className="font-semibold text-slate-100">{x.headline}</p>
      {x.insights.length > 0 && <ul className="list-disc space-y-1 pl-5 text-xs text-slate-300">{x.insights.map((s, i) => <li key={i}>{s}</li>)}</ul>}
      {x.actions.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-violet-300">What to do</p>
          <ol className="mt-1 list-decimal space-y-1 pl-5 text-xs text-slate-200">{x.actions.map((s, i) => <li key={i}>{s}</li>)}</ol>
        </div>
      )}
      {x.risks.length > 0 && <p className="text-xs text-amber-300">Watch: {x.risks.join(" · ")}</p>}
      <p className="text-[10px] text-slate-500">{x.by === "rules" ? x.note ?? "Built-in rules" : `Explained by ${x.by}`}</p>
    </div>
  );
}

export default function SalesAnalyst({ asOf, onOpenLead }: { asOf?: string; onOpenLead?: (leadId: number) => void }) {
  const [facts, setFacts] = useState<AnalystFacts | null>(null);
  const [found, setFound] = useState<AnalystInsight[] | null>(null);
  const [suggested, setSuggested] = useState<string[]>([]);
  const [problem, setProblem] = useState("");
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<AnalystAnswer | null>(null);
  const [spec, setSpec] = useState<PivotSpec>({ rows: "state", cols: "status", measure: "leads", filters: [] });
  const [cell, setCell] = useState<{ r: string; c: string } | null>(null);
  const [explained, setExplained] = useState<{ about: string; x: AnalystExplain } | null>(null);
  const [explaining, setExplaining] = useState("");
  const [rowCap, setRowCap] = useState(25);
  const [addField, setAddField] = useState("");
  const explorer = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    setProblem("");
    setFacts(null);
    setFound(null);
    leadApi.facts(asOf).then(setFacts).catch((e) => setProblem(errText(e)));
    leadApi.insights(asOf).then((d) => { setFound(d.insights); setSuggested(d.suggested); }).catch((e) => setProblem(errText(e)));
  }, [asOf]);
  useEffect(load, [load]);

  const cur = facts?.currency ?? "INR";
  const dims = facts?.dimensions ?? {};
  const measures = facts?.measures ?? {};
  const mKind = measures[spec.measure]?.fmt ?? "num";

  // ---------------- the pivot, worked out from the facts
  const filtered = useMemo(() => (facts?.rows ?? []).filter((r) => spec.filters.every((f) => matches(r, f))), [facts, spec.filters]);
  const pivot = useMemo(() => {
    const key = (r: FactRow, d: string | null) => (d ? String(r[d] ?? NOT_SET) || NOT_SET : "All");
    const byRow = new Map<string, FactRow[]>(), byCol = new Map<string, FactRow[]>(), cells = new Map<string, FactRow[]>();
    for (const r of filtered) {
      const rk = key(r, spec.rows), ck = key(r, spec.cols);
      byRow.set(rk, [...(byRow.get(rk) ?? []), r]);
      byCol.set(ck, [...(byCol.get(ck) ?? []), r]);
      cells.set(rk + SEP + ck, [...(cells.get(rk + SEP + ck) ?? []), r]);
    }
    const rowStats = new Map([...byRow].map(([k, v]) => [k, stats(v)]));
    const desc = (spec.order ?? "desc") === "desc";
    let rowKeys = [...byRow.keys()].sort((a, b) => {
      if (spec.rows === "month" || spec.rows === "quarter") return a.localeCompare(b);
      const va = rowStats.get(a)![spec.measure], vb = rowStats.get(b)![spec.measure];
      if (va === null && vb !== null) return 1;
      if (vb === null && va !== null) return -1;
      return (desc ? Number(vb) - Number(va) : Number(va) - Number(vb)) || a.localeCompare(b);
    });
    if (spec.top) rowKeys = rowKeys.slice(0, spec.top);
    const colKeys = spec.cols ? [...byCol.keys()].sort((a, b) => (a === NOT_SET ? 1 : b === NOT_SET ? -1 : (byCol.get(b)!.length - byCol.get(a)!.length) || a.localeCompare(b))).slice(0, 14) : ["All"];
    const cellStats = new Map([...cells].map(([k, v]) => [k, stats(v)]));
    const vals = [...cellStats.values()].map((s) => s[spec.measure]).filter((v): v is number => v !== null);
    return { rowKeys, colKeys, rowStats, colStats: new Map([...byCol].map(([k, v]) => [k, stats(v)])), cellStats, cells,
      lo: Math.min(...vals, 0), hi: Math.max(...vals, 0), total: stats(filtered) };
  }, [filtered, spec.rows, spec.cols, spec.measure, spec.order, spec.top]);

  const shade = (v: number | null | undefined) => {
    if (v === null || v === undefined || pivot.hi === pivot.lo) return undefined;
    let t = (v - pivot.lo) / (pivot.hi - pivot.lo);
    if (LOWER_BETTER.has(spec.measure)) t = 1 - t;
    return { background: `rgba(${LOWER_BETTER.has(spec.measure) || spec.measure.endsWith("pct") ? "16,185,129" : "56,189,248"}, ${(0.06 + t * 0.42).toFixed(2)})` };
  };

  const show = (p: PivotSpec) => {
    setSpec({ rows: p.rows, cols: p.cols, measure: p.measure || "leads", filters: p.filters ?? [], top: p.top ?? null, order: p.order ?? "desc" });
    setCell(null);
    setRowCap(25);
    setTimeout(() => explorer.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  };

  const ask = (text: string) => {
    const t = text.trim();
    if (t.length < 3) return;
    setQuestion(t);
    setAsking(true);
    setProblem("");
    leadApi.ask(t, asOf).then((a) => { setAnswer(a); show(a.spec); }).catch((e) => setProblem(errText(e))).finally(() => setAsking(false));
  };

  const describe = (f: PivotFilter) =>
    f.field === "created" ? `Created ${f.from ?? "…"} → ${f.to ?? "now"}` : `${dims[f.field] ?? f.field} ${f.op === "not_in" ? "≠" : "="} ${(f.values ?? []).join(" or ")}`;
  const dropFilter = (i: number) => setSpec({ ...spec, filters: spec.filters.filter((_, j) => j !== i) });
  const addValue = (field: string, value: string, op: "in" | "not_in" = "in") => {
    const rest = spec.filters.filter((f) => !(f.field === field && f.op === op));
    const was = spec.filters.find((f) => f.field === field && f.op === op);
    setSpec({ ...spec, filters: [...rest, { field, op, values: [...new Set([...(was?.values ?? []), value])] }] });
  };
  const valuesOf = (field: string) => [...new Set((facts?.rows ?? []).map((r) => String(r[field] ?? NOT_SET)))].sort();

  const pivotFacts = (): string[] => {
    const m = measures[spec.measure]?.label ?? spec.measure;
    const out = [`${filtered.length} leads${spec.filters.length ? ` (${spec.filters.map(describe).join("; ")})` : ""}; ${m} overall ${fmt(pivot.total[spec.measure], mKind, cur)}`];
    for (const rk of pivot.rowKeys.slice(0, 15)) {
      const s = pivot.rowStats.get(rk)!;
      out.push(`${dims[spec.rows ?? ""] ?? "All"} ${rk}: ${m} ${fmt(s[spec.measure], mKind, cur)}, ${s.leads} leads, ${s.won} won, ${s.lost} lost, win rate ${fmt(s.win_pct, "pct", cur)}, cost ${fmt(s.cost, "money", cur)}`);
    }
    return out;
  };
  const explain = (about: string, title: string, list: string[]) => {
    setExplaining(about);
    leadApi.explain(title, list).then((x) => setExplained({ about, x })).catch((e) => setProblem(errText(e))).finally(() => setExplaining(""));
  };

  const csv = () => {
    const m = measures[spec.measure]?.label ?? spec.measure;
    const head = [dims[spec.rows ?? ""] ?? "All", ...pivot.colKeys.map((c) => (spec.cols ? c : m)), ...(spec.cols ? ["Total"] : [])];
    const lines = [head, ...pivot.rowKeys.map((rk) => [rk, ...pivot.colKeys.map((ck) => String(pivot.cellStats.get(rk + SEP + ck)?.[spec.measure] ?? "")),
      ...(spec.cols ? [String(pivot.rowStats.get(rk)?.[spec.measure] ?? "")] : [])])];
    const text = lines.map((l) => l.map((x) => `"${String(x).replace(/"/g, '""')}"`).join(",")).join("\n");
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
    a.download = `pipeline-${spec.rows ?? "all"}${spec.cols ? `-by-${spec.cols}` : ""}-${spec.measure}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  const drilled = cell ? (pivot.cells.get(cell.r + SEP + cell.c) ?? (cell.c === "*" ? filtered.filter((r) => String(r[spec.rows ?? ""] ?? NOT_SET) === cell.r) : [])) : [];
  const dimOptions = Object.entries(dims);

  return (
    <div className="space-y-5">
      {/* ---------------- ask */}
      <div className="rounded-2xl border border-violet-500/30 bg-gradient-to-br from-violet-500/10 to-transparent p-4">
        <p className="text-[11px] font-semibold uppercase tracking-[0.12em] text-violet-300">✨ Ask the sales analyst</p>
        <form className="mt-2 flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); ask(question); }}>
          <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. win rate by state and source this year excluding Not set"
            className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-slate-900/70 px-3 py-2.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-violet-500 focus:outline-none" />
          <button type="submit" className={BTN_PRIMARY} disabled={asking || question.trim().length < 3}>{asking ? "Thinking…" : "Ask"}</button>
        </form>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {suggested.map((s) => (
            <button key={s} type="button" onClick={() => ask(s)} className="rounded-full border border-slate-700 bg-slate-900/50 px-2.5 py-0.5 text-[11px] text-slate-300 hover:border-violet-500 hover:text-violet-200">{s}</button>
          ))}
        </div>
        {answer && (
          <div className="mt-3 space-y-1.5 border-t border-slate-800 pt-3">
            {answer.answer.map((s, i) => <p key={i} className={i ? "text-sm text-slate-300" : "text-[15px] font-semibold text-slate-100"}>{s}</p>)}
            <div className="flex flex-wrap items-center gap-1.5 pt-1">
              {answer.understood.map((u) => <span key={u} className="rounded-md bg-slate-800/80 px-1.5 py-0.5 text-[10px] text-slate-400">{u}</span>)}
              <span className="text-[10px] text-slate-500">· read by {answer.by === "rules" ? "the built-in rules" : answer.by} · shown in the explorer below</span>
            </div>
          </div>
        )}
      </div>
      {problem && <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">{problem}</p>}

      {/* ---------------- what stands out */}
      <section className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-slate-100">What stands out</h3>
          <span className="text-[11px] text-slate-500">every field and every pair of fields compared - only differences too big to be chance</span>
          <span className="flex-1" />
          {found && found.length > 0 && (
            <button type="button" className={BTN} disabled={!!explaining} onClick={() => explain("insights", "What stands out in the sales pipeline", found.map((f) => `${f.title}: ${f.text}`))}>
              {explaining === "insights" ? "Explaining…" : "✨ Explain & what to do"}
            </button>
          )}
          <button type="button" className={BTN} onClick={load}>↻</button>
        </div>
        {explained?.about === "insights" && <Explanation x={explained.x} />}
        {found === null ? <p className="py-6 text-center text-xs text-slate-500">Looking across every combination…</p>
          : found.length === 0 ? <p className="rounded-xl border border-dashed border-slate-800 py-6 text-center text-xs text-slate-500">Nothing stands out yet - more closed leads make the comparisons meaningful.</p>
          : (
            <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
              {found.map((f, i) => (
                <button key={i} type="button" onClick={() => show(f.pivot)} className={`group rounded-xl border p-3 text-left transition hover:border-sky-500/60 ${TONE[f.tone] ?? TONE.info}`}>
                  <p className="flex items-start gap-1.5 text-xs font-semibold text-slate-100">
                    <span className={f.tone === "good" ? "text-emerald-400" : f.tone === "bad" ? "text-red-400" : f.tone === "warn" ? "text-amber-400" : "text-slate-400"}>{TONE_ICON[f.tone]}</span>
                    {f.title}
                  </p>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-400">{f.text}</p>
                  <p className="mt-1.5 text-[10px] font-semibold text-sky-400 opacity-70 group-hover:opacity-100">See it in the explorer →</p>
                </button>
              ))}
            </div>
          )}
      </section>

      {/* ---------------- explore */}
      <section ref={explorer} className="space-y-3 scroll-mt-4">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="text-sm font-semibold text-slate-100">Explore every combination</h3>
          <span className="flex-1" />
          <button type="button" className={BTN} disabled={!!explaining || !facts} onClick={() => explain("pivot", `${measures[spec.measure]?.label ?? spec.measure} by ${dims[spec.rows ?? ""] ?? "all"}${spec.cols ? ` and ${dims[spec.cols]}` : ""}`, pivotFacts())}>
            {explaining === "pivot" ? "Explaining…" : "✨ Explain this"}
          </button>
          <button type="button" className={BTN} disabled={!facts} onClick={csv}>⬇ CSV</button>
        </div>
        <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-800 bg-slate-900/40 p-2.5">
          <label className="flex items-center gap-1.5 text-[11px] text-slate-500">Rows
            <select className={SELECT} value={spec.rows ?? ""} onChange={(e) => setSpec({ ...spec, rows: e.target.value || null, top: null })}>
              <option value="">— none —</option>
              {dimOptions.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </label>
          <button type="button" className="text-xs text-slate-500 hover:text-sky-300" title="Swap rows and columns" onClick={() => setSpec({ ...spec, rows: spec.cols, cols: spec.rows })}>⇄</button>
          <label className="flex items-center gap-1.5 text-[11px] text-slate-500">Columns
            <select className={SELECT} value={spec.cols ?? ""} onChange={(e) => setSpec({ ...spec, cols: e.target.value || null })}>
              <option value="">— none —</option>
              {dimOptions.filter(([k]) => k !== spec.rows).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-[11px] text-slate-500">Show
            <select className={SELECT} value={spec.measure} onChange={(e) => setSpec({ ...spec, measure: e.target.value })}>
              {Object.entries(measures).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-[11px] text-slate-500">Order
            <select className={SELECT} value={spec.order ?? "desc"} onChange={(e) => setSpec({ ...spec, order: e.target.value as "asc" | "desc" })}>
              <option value="desc">Highest first</option>
              <option value="asc">Lowest first</option>
            </select>
          </label>
          <span className="mx-1 h-5 w-px bg-slate-800" />
          {spec.filters.map((f, i) => (
            <button key={i} type="button" onClick={() => dropFilter(i)} title="Remove this filter"
              className={`rounded-full border px-2.5 py-0.5 text-[11px] ${f.op === "not_in" ? "border-red-500/40 bg-red-500/10 text-red-300" : "border-sky-500/40 bg-sky-500/10 text-sky-300"}`}>
              {describe(f)} ✕
            </button>
          ))}
          <select className={SELECT} value={addField} onChange={(e) => setAddField(e.target.value)} aria-label="Filter by">
            <option value="">+ Filter…</option>
            {dimOptions.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
          {addField && (
            <select className={SELECT} value="" onChange={(e) => { if (e.target.value) { const [op, v] = e.target.value.split("|"); addValue(addField, v, op as "in" | "not_in"); setAddField(""); } }} aria-label="Value">
              <option value="">{dims[addField]} is…</option>
              {valuesOf(addField).map((v) => <option key={`in-${v}`} value={`in|${v}`}>= {v}</option>)}
              {valuesOf(addField).map((v) => <option key={`not-${v}`} value={`not_in|${v}`}>≠ {v}</option>)}
            </select>
          )}
          {spec.filters.length > 0 && <button type="button" className="text-[11px] text-slate-500 hover:text-slate-300" onClick={() => setSpec({ ...spec, filters: [] })}>Clear</button>}
        </div>
        {explained?.about === "pivot" && <Explanation x={explained.x} />}

        {!facts ? <p className="py-8 text-center text-xs text-slate-500">Reading every lead…</p> : (
          <div className="overflow-hidden rounded-xl border border-slate-800">
            <div className="thin-scroll max-h-[560px] overflow-auto">
              <table className="w-full text-xs">
                <thead className="sticky top-0 z-[1] bg-slate-900 text-[11px] text-slate-500">
                  <tr>
                    <th className="whitespace-nowrap px-3 py-2 text-left font-semibold uppercase tracking-wide">
                      {spec.rows ? dims[spec.rows] : "All leads"}{spec.cols ? ` × ${dims[spec.cols]}` : ""}
                    </th>
                    {pivot.colKeys.map((ck) => <th key={ck} className="whitespace-nowrap px-3 py-2 text-right font-semibold">{spec.cols ? (spec.cols === "status" ? STATUS_LABEL[ck]?.label ?? ck : ck) : measures[spec.measure]?.label}</th>)}
                    {spec.cols && <th className="whitespace-nowrap px-3 py-2 text-right font-semibold text-slate-300">Total</th>}
                    <th className="whitespace-nowrap px-3 py-2 text-right font-semibold">Leads</th>
                  </tr>
                </thead>
                <tbody>
                  {pivot.rowKeys.slice(0, rowCap).map((rk) => (
                    <tr key={rk} className="border-t border-slate-800/80">
                      <td className="max-w-[16rem] truncate px-3 py-1.5 font-medium text-slate-200" title={rk}>{spec.rows === "status" ? STATUS_LABEL[rk]?.label ?? rk : rk}</td>
                      {pivot.colKeys.map((ck) => {
                        const s = pivot.cellStats.get(rk + SEP + ck);
                        const v = s?.[spec.measure];
                        const on = cell?.r === rk && cell?.c === ck;
                        return (
                          <td key={ck} className="p-0.5 text-right">
                            {s ? (
                              <button type="button" onClick={() => setCell(on ? null : { r: rk, c: ck })} style={shade(v)} title={`${s.leads} leads - click to see them`}
                                className={`w-full rounded px-2.5 py-1 text-right tabular-nums text-slate-100 hover:ring-1 hover:ring-sky-400 ${on ? "ring-2 ring-sky-400" : ""}`}>
                                {fmt(v, mKind, cur)}
                              </button>
                            ) : <span className="px-2.5 text-slate-700">·</span>}
                          </td>
                        );
                      })}
                      {spec.cols && <td className="px-3 py-1.5 text-right font-semibold tabular-nums text-slate-100">{fmt(pivot.rowStats.get(rk)?.[spec.measure], mKind, cur)}</td>}
                      <td className="px-3 py-1.5 text-right tabular-nums text-slate-500">
                        <button type="button" className="hover:text-sky-300" onClick={() => setCell({ r: rk, c: "*" })}>{pivot.rowStats.get(rk)?.leads}</button>
                      </td>
                    </tr>
                  ))}
                  {pivot.rowKeys.length === 0 && <tr><td colSpan={20} className="py-8 text-center text-slate-500">No leads match.</td></tr>}
                </tbody>
                <tfoot className="sticky bottom-0 bg-slate-900 text-slate-200">
                  <tr className="border-t border-slate-700">
                    <td className="px-3 py-2 font-semibold">Total</td>
                    {pivot.colKeys.map((ck) => <td key={ck} className="px-3 py-2 text-right font-semibold tabular-nums">{fmt(spec.cols ? pivot.colStats.get(ck)?.[spec.measure] : pivot.total[spec.measure], mKind, cur)}</td>)}
                    {spec.cols && <td className="px-3 py-2 text-right font-bold tabular-nums">{fmt(pivot.total[spec.measure], mKind, cur)}</td>}
                    <td className="px-3 py-2 text-right tabular-nums text-slate-400">{filtered.length}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
            {pivot.rowKeys.length > rowCap && (
              <button type="button" onClick={() => setRowCap(rowCap + 50)} className="w-full border-t border-slate-800 py-2 text-xs font-semibold text-sky-300 hover:bg-slate-800/40">
                Show more ({pivot.rowKeys.length - rowCap} more rows)
              </button>
            )}
          </div>
        )}
        {facts?.truncated && <p className="text-[11px] text-amber-300">Only the newest 20,000 leads are included.</p>}

        {/* ---------------- the leads behind a cell */}
        {cell && (
          <div className="rounded-xl border border-sky-500/30 bg-sky-500/5 p-3">
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <p className="text-xs font-semibold text-slate-100">
                {drilled.length} lead{drilled.length === 1 ? "" : "s"} · {dims[spec.rows ?? ""] ?? "All"} {cell.r}{spec.cols && cell.c !== "*" ? ` × ${dims[spec.cols]} ${cell.c}` : ""}
              </p>
              <span className="flex-1" />
              {spec.rows && <button type="button" className={BTN} onClick={() => { addValue(spec.rows!, cell.r); setCell(null); }}>Keep only this {dims[spec.rows].toLowerCase()}</button>}
              {spec.rows && <button type="button" className={BTN} onClick={() => { addValue(spec.rows!, cell.r, "not_in"); setCell(null); }}>Leave it out</button>}
              <button type="button" className="text-xs text-slate-500 hover:text-slate-300" onClick={() => setCell(null)}>✕</button>
            </div>
            <div className="thin-scroll max-h-72 overflow-auto">
              <table className="w-full text-xs">
                <thead className="text-[10px] uppercase tracking-wide text-slate-500">
                  <tr>{["Lead", "Customer", "Outcome", "Owner", "Source", "City", "Product", "Value", "Cost"].map((h) => <th key={h} className="px-2 py-1 text-left font-semibold">{h}</th>)}</tr>
                </thead>
                <tbody>
                  {drilled.slice(0, 300).map((r) => {
                    const st = STATUS_LABEL[r.status] ?? STATUS_LABEL.open;
                    return (
                      <tr key={r.lead_id} className="cursor-pointer border-t border-slate-800/60 hover:bg-sky-500/10" onClick={() => onOpenLead?.(r.lead_id)} title="Open the lead">
                        <td className="px-2 py-1 font-semibold text-sky-300">#{r.lead_id}</td>
                        <td className="max-w-[12rem] truncate px-2 py-1 text-slate-200">{r.customer}</td>
                        <td className="px-2 py-1"><span className={`rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${st.cls}`}>{st.label}</span></td>
                        <td className="px-2 py-1 text-slate-300">{String(r.owner)}</td>
                        <td className="px-2 py-1 text-slate-300">{String(r.source)}</td>
                        <td className="px-2 py-1 text-slate-300">{String(r.city)}</td>
                        <td className="max-w-[10rem] truncate px-2 py-1 text-slate-300">{String(r.product)}</td>
                        <td className="px-2 py-1 text-right tabular-nums text-slate-200">{money(r.won_mrc || r.pipeline, cur)}</td>
                        <td className="px-2 py-1 text-right tabular-nums text-slate-400">{money(r.cost, cur)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {drilled.length > 300 && <p className="py-1 text-center text-[11px] text-slate-500">Showing the first 300 - add a filter to narrow it.</p>}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
