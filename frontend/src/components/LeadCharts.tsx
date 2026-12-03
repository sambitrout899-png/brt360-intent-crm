import { useRef, useState, type ReactNode } from "react";
import { money, type LeadReport, type Stats } from "../api/leadTracking";

/** The lead insights as pictures: how leads end (outcome mix and funnel), month by month (created vs won, and won value),
 * the current grouping (outcomes per group, win rate against the average), and the salespeople (wins and cost per win).
 * Hand-drawn SVG: one axis per chart, a legend for two or more series, a tooltip on every mark; clicking a group or a
 * salesperson narrows the report to it. Colours are by outcome - the same everywhere, whatever the order. */

export const OUTCOMES: { key: keyof Stats; label: string; color: string }[] = [
  { key: "won", label: "Won", color: "#1baf7a" },
  { key: "converted", label: "In progress", color: "#2a78d6" },
  { key: "open", label: "Open (new)", color: "#94a3b8" },
  { key: "lost", label: "Lost", color: "#e34948" },
  { key: "rejected", label: "Rejected", color: "#6250d6" },
];
const BLUE = "#2a78d6";
const AQUA = "#1baf7a";
const INK = "var(--color-slate-300)";
const MUTED = "var(--color-slate-500)";
const GRID = "var(--color-slate-800)";
const AXIS = "var(--color-slate-700)";
const SURFACE = "var(--color-slate-900)";

type Tip = { x: number; y: number; lines: string[] } | null;

/** A chart card with its own tooltip layer. */
function Card({ title, sub, legend, children, className = "" }: { title: string; sub?: string; legend?: { label: string; color: string }[]; children: (tip: (e: React.MouseEvent, lines: string[]) => void, clear: () => void) => ReactNode; className?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [tip, setTip] = useState<Tip>(null);
  const show = (e: React.MouseEvent, lines: string[]) => {
    const r = box.current?.getBoundingClientRect();
    if (r) setTip({ x: e.clientX - r.left, y: e.clientY - r.top, lines });
  };
  return (
    <div className={`min-w-0 rounded-xl border border-slate-800 bg-slate-900/60 p-3 ${className}`}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <p className="text-sm font-semibold text-slate-100">{title}</p>
        {sub && <p className="text-[11px] text-slate-500">{sub}</p>}
        {legend && legend.length > 1 && (
          <div className="ml-auto flex flex-wrap gap-x-3 gap-y-0.5 text-[11px] text-slate-400">
            {legend.map((l) => <span key={l.label} className="flex items-center gap-1"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: l.color }} />{l.label}</span>)}
          </div>
        )}
      </div>
      <div ref={box} className="relative mt-2" onMouseLeave={() => setTip(null)}>
        {children(show, () => setTip(null))}
        {tip && (
          <div className="pointer-events-none absolute z-10 max-w-[16rem] rounded-md border border-slate-700 bg-slate-950/95 px-2 py-1.5 text-[11px] text-slate-200 shadow-lg"
            style={{ left: Math.min(tip.x + 12, (box.current?.clientWidth ?? 400) - 180), top: tip.y + 12 }}>
            {tip.lines.map((l, i) => <p key={i} className={i === 0 ? "font-semibold text-slate-100" : "text-slate-400"}>{l}</p>)}
          </div>
        )}
      </div>
    </div>
  );
}

const nice = (max: number) => {
  if (max <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(max));
  return ([1, 2, 2.5, 5, 10].find((m) => m * p >= max) ?? 10) * p;
};
const short = (v: number) => (v >= 1e7 ? `${+(v / 1e7).toFixed(1)}Cr` : v >= 1e5 ? `${+(v / 1e5).toFixed(1)}L` : v >= 1e3 ? `${+(v / 1e3).toFixed(1)}k` : String(Math.round(v * 10) / 10));
const cut = (s: string, n = 18) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);
const monthLabel = (k: string) => {
  const [y, m] = k.split("-").map(Number);
  return y && m ? new Date(y, m - 1, 1).toLocaleString(undefined, { month: "short" }) + (m === 1 ? ` ${String(y).slice(2)}` : "") : k;
};

/** Outcome mix of every lead - one 100% bar. */
function OutcomeMix({ t }: { t: Stats }) {
  const total = Math.max(1, t.leads);
  let x = 0;
  return (
    <Card title="How the leads stand" sub={`${t.leads} leads`} legend={OUTCOMES}>
      {(tip, clear) => (
        <>
          <svg viewBox="0 0 600 44" className="w-full" role="img" aria-label="Outcome mix">
            {OUTCOMES.map((o) => {
              const v = Number(t[o.key]) || 0;
              const w = (v / total) * 600;
              const seg = w > 0 && (
                <rect key={o.key} x={x + (x > 0 ? 1 : 0)} y={4} width={Math.max(0, w - (x > 0 ? 2 : 0))} height={30} rx={4} fill={o.color}
                  onMouseMove={(e) => tip(e, [o.label, `${v} leads · ${Math.round((v / total) * 1000) / 10}%`])} onMouseLeave={clear} />
              );
              x += w;
              return seg;
            })}
          </svg>
          <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-slate-400">
            {OUTCOMES.map((o) => <span key={o.key}><b className="text-slate-200">{Number(t[o.key]) || 0}</b> {o.label.toLowerCase()}</span>)}
          </div>
        </>
      )}
    </Card>
  );
}

/** Leads -> taken forward -> won. */
function Funnel({ t }: { t: Stats }) {
  const forward = t.converted + t.won + t.lost;
  const steps = [
    { label: "Leads", v: t.leads, color: "#86b6ef" },
    { label: "Taken forward (opportunity)", v: forward, color: "#3987e5" },
    { label: "Won", v: t.won, color: "#1c5cab" },
  ];
  const max = Math.max(1, t.leads);
  return (
    <Card title="Funnel" sub={`conversion ${t.conversion_pct ?? "—"}% · win rate ${t.win_pct ?? "—"}%`}>
      {(tip, clear) => (
        <svg viewBox="0 0 600 120" className="w-full" role="img" aria-label="Lead funnel">
          {steps.map((s, i) => {
            const w = Math.max(4, (s.v / max) * 420);
            return (
              <g key={s.label} onMouseMove={(e) => tip(e, [s.label, `${s.v} leads`, i ? `${Math.round((s.v / max) * 1000) / 10}% of all leads` : ""])} onMouseLeave={clear}>
                <text x={0} y={i * 38 + 22} fontSize={12} fill={INK}>{s.label.split(" (")[0]}</text>
                <rect x={150} y={i * 38 + 6} width={w} height={26} rx={4} fill={s.color} />
                <text x={150 + w + 6} y={i * 38 + 23} fontSize={12} fill={INK} fontWeight={600}>{s.v}{i ? ` · ${Math.round((s.v / max) * 100)}%` : ""}</text>
              </g>
            );
          })}
        </svg>
      )}
    </Card>
  );
}

/** Created vs won, month by month (counts - one axis). */
function MonthlyCounts({ trend }: { trend: (Stats & { key: string })[] }) {
  const W = 600, H = 200, L = 34, B = 22, T = 8;
  const max = nice(Math.max(1, ...trend.map((m) => m.leads)));
  const band = (W - L) / Math.max(1, trend.length);
  const bw = Math.min(18, band / 2 - 3);
  const y = (v: number) => T + (H - B - T) * (1 - v / max);
  return (
    <Card title="Leads created and won, by month" sub="by the month the lead was created" legend={[{ label: "Created", color: BLUE }, { label: "Won", color: AQUA }]}>
      {(tip, clear) => (
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Leads created and won by month">
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line x1={L} x2={W} y1={y(max * f)} y2={y(max * f)} stroke={f ? GRID : AXIS} strokeWidth={1} />
              <text x={L - 6} y={y(max * f) + 4} fontSize={10} fill={MUTED} textAnchor="end">{short(max * f)}</text>
            </g>
          ))}
          {trend.map((m, i) => {
            const cx = L + band * i + band / 2;
            const lines = [monthLabel(m.key) + ` (${m.key})`, `${m.leads} created · ${m.won} won`, `win rate ${m.win_pct ?? "—"}% · conversion ${m.conversion_pct ?? "—"}%`];
            return (
              <g key={m.key} onMouseMove={(e) => tip(e, lines)} onMouseLeave={clear}>
                <rect x={L + band * i} y={T} width={band} height={H - B - T} fill="transparent" />
                <rect x={cx - bw - 1} y={y(m.leads)} width={bw} height={Math.max(0, H - B - y(m.leads))} rx={3} fill={BLUE} />
                <rect x={cx + 1} y={y(m.won)} width={bw} height={Math.max(0, H - B - y(m.won))} rx={3} fill={AQUA} />
                <text x={cx} y={H - 6} fontSize={10} fill={MUTED} textAnchor="middle">{monthLabel(m.key)}</text>
              </g>
            );
          })}
        </svg>
      )}
    </Card>
  );
}

/** Won monthly value, month by month (a line). */
function MonthlyValue({ trend, cur }: { trend: (Stats & { key: string })[]; cur: string }) {
  const W = 600, H = 200, L = 44, B = 22, T = 10;
  const max = nice(Math.max(1, ...trend.map((m) => m.won_mrc)));
  const step = (W - L - 12) / Math.max(1, trend.length - 1);
  const pt = (i: number, v: number) => [L + 6 + (trend.length === 1 ? (W - L - 12) / 2 : step * i), T + (H - B - T) * (1 - v / max)] as const;
  const path = trend.map((m, i) => `${i ? "L" : "M"}${pt(i, m.won_mrc).join(",")}`).join(" ");
  const total = trend.reduce((s, m) => s + m.won_mrc, 0);
  return (
    <Card title="Won monthly value, by month" sub={`${money(total, cur)} won in these months`}>
      {(tip, clear) => (
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Won monthly value by month">
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line x1={L} x2={W} y1={pt(0, max * f)[1]} y2={pt(0, max * f)[1]} stroke={f ? GRID : AXIS} strokeWidth={1} />
              <text x={L - 6} y={pt(0, max * f)[1] + 4} fontSize={10} fill={MUTED} textAnchor="end">{short(max * f)}</text>
            </g>
          ))}
          <path d={path} fill="none" stroke={AQUA} strokeWidth={2} strokeLinejoin="round" />
          {trend.map((m, i) => {
            const [x, yy] = pt(i, m.won_mrc);
            return (
              <g key={m.key} onMouseMove={(e) => tip(e, [`${monthLabel(m.key)} (${m.key})`, `${money(m.won_mrc, cur)} won a month`, `${m.won} won · pipeline ${money(m.pipeline, cur)}`])} onMouseLeave={clear}>
                <rect x={x - step / 2} y={T} width={Math.max(step, 20)} height={H - B - T} fill="transparent" />
                <circle cx={x} cy={yy} r={4.5} fill={AQUA} stroke={SURFACE} strokeWidth={2} />
                <text x={x} y={H - 6} fontSize={10} fill={MUTED} textAnchor="middle">{monthLabel(m.key)}</text>
              </g>
            );
          })}
        </svg>
      )}
    </Card>
  );
}

/** Each group's leads split by outcome - stacked horizontal bars, biggest first. */
function GroupOutcomes({ groups, label, onPick }: { groups: (Stats & { key: string })[]; label: string; onPick?: (key: string) => void }) {
  const rows = groups.slice(0, 10);
  const W = 600, L = 130, R = 40, ROW = 26;
  const max = Math.max(1, ...rows.map((g) => g.leads));
  return (
    <Card title={`Outcomes by ${label.toLowerCase()}`} sub={groups.length > 10 ? `the 10 biggest of ${groups.length}` : onPick ? "click a bar to look inside it" : undefined} legend={OUTCOMES}>
      {(tip, clear) => (
        <svg viewBox={`0 0 ${W} ${rows.length * ROW + 6}`} className="w-full" role="img" aria-label={`Outcomes by ${label}`}>
          {rows.map((g, i) => {
            let x = L;
            return (
              <g key={g.key} className={onPick ? "cursor-pointer" : ""} onClick={() => onPick?.(g.key)}>
                <text x={L - 8} y={i * ROW + 17} fontSize={11} fill={INK} textAnchor="end">{cut(g.key)}</text>
                {OUTCOMES.map((o) => {
                  const v = Number(g[o.key]) || 0;
                  const w = (v / max) * (W - L - R);
                  const el = w > 0 && (
                    <rect key={o.key} x={x + (x > L ? 1 : 0)} y={i * ROW + 4} width={Math.max(1, w - (x > L ? 2 : 0))} height={18} rx={3} fill={o.color}
                      onMouseMove={(e) => tip(e, [g.key, `${o.label}: ${v} of ${g.leads}`, `win rate ${g.win_pct ?? "—"}% · conversion ${g.conversion_pct ?? "—"}%`])} onMouseLeave={clear} />
                  );
                  x += w;
                  return el;
                })}
                <text x={x + 6} y={i * ROW + 17} fontSize={11} fill={MUTED}>{g.leads}</text>
              </g>
            );
          })}
        </svg>
      )}
    </Card>
  );
}

/** Win rate per group against the overall rate (groups with at least 3 closed deals). */
function WinRate({ groups, label, overall, onPick }: { groups: (Stats & { key: string })[]; label: string; overall: number | null; onPick?: (key: string) => void }) {
  const rows = groups.filter((g) => g.win_pct !== null && g.won + g.lost >= 3).sort((a, b) => (b.win_pct ?? 0) - (a.win_pct ?? 0)).slice(0, 10);
  const W = 600, L = 130, R = 50, ROW = 24;
  const x = (v: number) => L + (v / 100) * (W - L - R);
  if (!rows.length) {
    return <Card title={`Win rate by ${label.toLowerCase()}`}>{() => <p className="py-6 text-center text-xs text-slate-500">No {label.toLowerCase()} has 3 closed deals yet.</p>}</Card>;
  }
  return (
    <Card title={`Win rate by ${label.toLowerCase()}`} sub={`won ÷ (won + lost) · the line is the overall ${overall ?? "—"}%`}>
      {(tip, clear) => (
        <svg viewBox={`0 0 ${W} ${rows.length * ROW + 22}`} className="w-full" role="img" aria-label={`Win rate by ${label}`}>
          {[0, 50, 100].map((v) => <text key={v} x={x(v)} y={rows.length * ROW + 16} fontSize={10} fill={MUTED} textAnchor="middle">{v}%</text>)}
          {rows.map((g, i) => {
            const above = overall !== null && (g.win_pct ?? 0) >= overall;
            return (
              <g key={g.key} className={onPick ? "cursor-pointer" : ""} onClick={() => onPick?.(g.key)}
                onMouseMove={(e) => tip(e, [g.key, `win rate ${g.win_pct}%`, `${g.won} won · ${g.lost} lost`, overall !== null ? `${above ? "above" : "below"} the overall ${overall}%` : ""])} onMouseLeave={clear}>
                <text x={L - 8} y={i * ROW + 16} fontSize={11} fill={INK} textAnchor="end">{cut(g.key)}</text>
                <rect x={L} y={i * ROW + 4} width={Math.max(2, x(g.win_pct ?? 0) - L)} height={16} rx={3} fill={above ? AQUA : "#e34948"} opacity={0.9} />
                <text x={x(g.win_pct ?? 0) + 6} y={i * ROW + 16} fontSize={11} fill={INK}>{g.win_pct}%</text>
              </g>
            );
          })}
          {overall !== null && <line x1={x(overall)} x2={x(overall)} y1={0} y2={rows.length * ROW + 4} stroke={INK} strokeWidth={1.5} strokeDasharray="4 3" />}
        </svg>
      )}
    </Card>
  );
}

/** Salespeople: won and lost (counts) - and what each win cost them. Two charts, two scales. */
function People({ data, onPick }: { data: LeadReport; onPick?: (name: string) => void }) {
  const cur = data.currency;
  const people = [...data.salespeople].filter((s) => s.leads_owned > 0).sort((a, b) => b.won - a.won || b.leads_owned - a.leads_owned).slice(0, 10);
  const costly = data.salespeople.filter((s) => s.cost_per_win !== null).sort((a, b) => (a.cost_per_win ?? 0) - (b.cost_per_win ?? 0)).slice(0, 10);
  const W = 600, L = 130, R = 60, ROW = 24;
  const max = Math.max(1, ...people.map((s) => s.won + s.lost));
  const maxCost = Math.max(1, ...costly.map((s) => s.cost_per_win ?? 0));
  return (
    <>
      <Card title="Salespeople - won and lost" sub={onPick ? "click a name for their leads only" : undefined} legend={[{ label: "Won", color: AQUA }, { label: "Lost", color: "#e34948" }]}>
        {(tip, clear) => people.length ? (
          <svg viewBox={`0 0 ${W} ${people.length * ROW + 4}`} className="w-full" role="img" aria-label="Won and lost by salesperson">
            {people.map((s, i) => {
              const ww = (s.won / max) * (W - L - R), lw = (s.lost / max) * (W - L - R);
              return (
                <g key={s.user_id} className={onPick ? "cursor-pointer" : ""} onClick={() => onPick?.(s.name)}
                  onMouseMove={(e) => tip(e, [s.name, `${s.won} won · ${s.lost} lost · ${s.leads_owned} owned`, `win rate ${s.win_pct ?? "—"}% · won ${money(s.won_mrc, cur)}/month`])} onMouseLeave={clear}>
                  <text x={L - 8} y={i * ROW + 16} fontSize={11} fill={INK} textAnchor="end">{cut(s.name)}</text>
                  {ww > 0 && <rect x={L} y={i * ROW + 4} width={ww} height={16} rx={3} fill={AQUA} />}
                  {lw > 0 && <rect x={L + ww + (ww > 0 ? 2 : 0)} y={i * ROW + 4} width={Math.max(1, lw - (ww > 0 ? 2 : 0))} height={16} rx={3} fill="#e34948" />}
                  <text x={L + ww + lw + 6} y={i * ROW + 16} fontSize={11} fill={MUTED}>{s.win_pct !== null ? `${s.win_pct}%` : "—"}</text>
                </g>
              );
            })}
          </svg>
        ) : <p className="py-6 text-center text-xs text-slate-500">Nobody owns these leads yet.</p>}
      </Card>
      <Card title="Cost per win, by salesperson" sub="time + travel + expenses ÷ wins · cheapest first">
        {(tip, clear) => costly.length ? (
          <svg viewBox={`0 0 ${W} ${costly.length * ROW + 4}`} className="w-full" role="img" aria-label="Cost per win by salesperson">
            {costly.map((s, i) => {
              const w = Math.max(2, ((s.cost_per_win ?? 0) / maxCost) * (W - L - R));
              return (
                <g key={s.user_id} onMouseMove={(e) => tip(e, [s.name, `${money(s.cost_per_win ?? 0, cur)} per win`, `${money(s.cost, cur)} spent · ${s.hours} h · ${s.km} km`, `cost of sale ${s.cost_of_sale_pct ?? "—"}%`])} onMouseLeave={clear}>
                  <text x={L - 8} y={i * ROW + 16} fontSize={11} fill={INK} textAnchor="end">{cut(s.name)}</text>
                  <rect x={L} y={i * ROW + 4} width={w} height={16} rx={3} fill={BLUE} />
                  <text x={L + w + 6} y={i * ROW + 16} fontSize={11} fill={INK}>{money(s.cost_per_win ?? 0, cur)}</text>
                </g>
              );
            })}
          </svg>
        ) : <p className="py-6 text-center text-xs text-slate-500">No wins with logged cost yet - log calls and visits on the leads to see it.</p>}
      </Card>
    </>
  );
}

export default function LeadCharts({ data, onPickGroup, onPickPerson }: { data: LeadReport; onPickGroup?: (key: string) => void; onPickPerson?: (name: string) => void }) {
  const trend = data.trend ?? [];
  return (
    <div className="grid gap-3 lg:grid-cols-2">
      <OutcomeMix t={data.totals} />
      <Funnel t={data.totals} />
      {trend.length > 0 && <MonthlyCounts trend={trend} />}
      {trend.length > 0 && <MonthlyValue trend={trend} cur={data.currency} />}
      <GroupOutcomes groups={data.groups} label={data.group_label} onPick={onPickGroup} />
      <WinRate groups={data.groups} label={data.group_label} overall={data.totals.win_pct} onPick={onPickGroup} />
      <People data={data} onPick={onPickPerson} />
    </div>
  );
}
