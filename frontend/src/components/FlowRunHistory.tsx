import { useCallback, useEffect, useState } from "react";
import { flowRunEntry, flowRunLog, type FlowRunItem, type FlowRunLog, type FlowRunStatus, type FlowRunStory } from "../api/client";
import { Drawer } from "./ui/Overlay";

/** How a run ended - the same colours everywhere a flow run shows (Flow Studio, the audit trail). */
export const RUN_STATUS: Record<FlowRunStatus | string, { label: string; chip: string; dot: string; icon: string }> = {
  done: { label: "Completed", chip: "bg-emerald-500/15 text-emerald-300", dot: "bg-emerald-400", icon: "✓" },
  failed: { label: "Failed", chip: "bg-red-500/15 text-red-300", dot: "bg-red-500", icon: "✕" },
  waiting: { label: "Waiting", chip: "bg-sky-500/15 text-sky-300", dot: "bg-sky-400", icon: "⏳" },
  skipped: { label: "Did not apply", chip: "bg-slate-700/60 text-slate-300", dot: "bg-slate-500", icon: "–" },
  undone: { label: "Undone", chip: "bg-amber-500/15 text-amber-300", dot: "bg-amber-400", icon: "↶" },
};
const STEP_DOT: Record<string, string> = { ok: "bg-emerald-500", waiting: "bg-sky-500", caught: "bg-amber-500", skipped: "bg-slate-500", failed: "bg-red-500", rejected: "bg-red-500" };
const PERIODS: [number, string][] = [[1, "24 hours"], [7, "7 days"], [30, "30 days"], [90, "90 days"], [0, "All time"]];

const when = (s: string) => {
  const d = new Date(s.endsWith("Z") || s.includes("+") ? s : `${s}Z`);
  return `${d.toLocaleDateString(undefined, { day: "numeric", month: "short" })} ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
};
const took = (n: number | null) => (n === null ? "—" : n < 1000 ? `${n} ms` : `${(n / 1000).toFixed(1)} s`);

function Raw({ value }: { value: unknown }) {
  if (value === undefined || value === null || (typeof value === "object" && !Object.keys(value as object).length)) return null;
  return <pre className="mt-1 max-h-40 overflow-auto rounded bg-slate-950 p-2 text-[10px] text-slate-400">{JSON.stringify(value, null, 2)}</pre>;
}

/** One run, step by step, in plain words - with the calls it made to outside systems. */
export function FlowRunStoryView({ s, onOpenRun, onOpenFlow }: { s: FlowRunStory; onOpenRun?: (id: number) => void; onOpenFlow?: (flowId: number) => void }) {
  const st = RUN_STATUS[s.status] ?? RUN_STATUS.done;
  const [raw, setRaw] = useState<number | null>(null);
  return (
    <div className="space-y-5 text-sm">
      <header className="space-y-2">
        <div className="flex items-start gap-3">
          <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-slate-800 text-lg">🔀</span>
          <div className="min-w-0 flex-1">
            <h3 className="text-lg font-semibold text-slate-100">{s.flow_name}</h3>
            <p className="text-xs text-slate-500">{s.trigger}{s.flow_version ? ` · version ${s.flow_version}` : ""}{s.source === "history" ? " · read back from older records" : ""}</p>
          </div>
          <span className={`shrink-0 rounded-full px-2.5 py-1 text-xs font-semibold ${st.chip}`}>{s.undone ? "Undone" : s.outcome_label}</span>
        </div>
        <p className={`rounded-lg px-3 py-2 text-xs ${s.status === "failed" ? "bg-red-500/10 text-red-200" : s.status === "undone" ? "bg-amber-500/10 text-amber-200" : "bg-slate-950/60 text-slate-300"}`}>{s.summary}</p>
        <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
          {[
            ["Started by", s.user?.name ?? "System"],
            ["When", when(s.at)],
            ["Took", took(s.duration_ms)],
            ["Record", s.record?.label ?? "—"],
          ].map(([k, v]) => (
            <div key={k} className="rounded-lg bg-slate-950/60 px-3 py-2">
              <p className="text-[10px] uppercase tracking-wide text-slate-500">{k}</p>
              <p className="truncate text-slate-200">{v}</p>
            </div>
          ))}
        </div>
        {s.error && (
          <p className="text-xs text-red-300">
            <span className="font-mono">{s.error.code}</span> {s.error.message}
          </p>
        )}
        {onOpenFlow && s.flow_exists && (
          <button type="button" onClick={() => onOpenFlow(s.flow_id)} className="rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:border-sky-500 hover:text-sky-300">
            Open the flow{s.flow_active ? "" : " (inactive)"}
          </button>
        )}
      </header>

      <section>
        <h4 className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">What it did · {s.steps_detail.length} step{s.steps_detail.length === 1 ? "" : "s"}</h4>
        {s.steps_detail.length === 0 ? (
          <p className="text-xs text-slate-500">No step detail was kept for this run.</p>
        ) : (
          <ol className="relative space-y-2.5 border-l border-slate-800 pl-5">
            {s.steps_detail.map((step) => (
              <li key={step.n} className="relative">
                <span className={`absolute -left-[25px] top-1 h-3 w-3 rounded-full ring-2 ring-slate-900 ${STEP_DOT[step.status] ?? "bg-slate-500"}`} />
                <button type="button" onClick={() => setRaw(raw === step.n ? null : step.n)} className="text-left">
                  <span className="text-xs font-medium text-slate-200">{step.text}</span>
                  {step.attempts && step.attempts > 1 && <span className="ml-2 text-[10px] text-amber-300">{step.attempts} attempts</span>}
                  <span className="ml-2 text-[10px] text-slate-600">{step.label !== step.text ? step.label : ""}</span>
                </button>
                {step.error && step.status !== "failed" && <p className="text-[11px] text-amber-300">{step.error}</p>}
                {raw === step.n && (
                  <div className="grid gap-1 sm:grid-cols-2">
                    <div><p className="text-[10px] uppercase text-slate-500">In</p><Raw value={step.input} /></div>
                    <div><p className="text-[10px] uppercase text-slate-500">Out</p><Raw value={step.output} /></div>
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
      </section>

      {s.calls_detail.length > 0 && (
        <section>
          <h4 className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">Calls to outside systems</h4>
          <ul className="space-y-1.5">
            {s.calls_detail.map((c) => (
              <li key={c.id} className="rounded-lg border border-slate-800 px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-slate-200">{c.system || c.operation}</span>
                  <span className="font-mono text-[10px] text-slate-500">{c.operation}</span>
                  <span className={`rounded px-1.5 text-[10px] font-semibold ${["failed", "dead", "timed_out"].includes(c.status) ? "bg-red-500/15 text-red-300" : "bg-emerald-500/15 text-emerald-300"}`}>
                    {c.status.replace(/_/g, " ")}
                  </span>
                  {c.http_status && <span className="text-slate-500">HTTP {c.http_status}</span>}
                  {c.latency_ms !== null && <span className="text-slate-500">{c.latency_ms} ms</span>}
                  {c.attempts > 1 && <span className="text-amber-300">{c.attempts} attempts</span>}
                </div>
                {c.error && <p className="mt-0.5 text-red-300">{c.error}</p>}
                {c.reply !== null && c.reply !== undefined && <Raw value={c.reply} />}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-[11px] text-slate-500">The full exchange is under Admin → Integration Hub → Messages.</p>
        </section>
      )}

      {s.related.length > 0 && (
        <section>
          <h4 className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-500">The same run, before or after it waited</h4>
          <ul className="space-y-1">
            {s.related.map((r) => (
              <li key={r.id}>
                <button type="button" disabled={!onOpenRun} onClick={() => onOpenRun?.(r.id)} className="flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-xs hover:bg-slate-800">
                  <span className={`h-2 w-2 rounded-full ${RUN_STATUS[r.status]?.dot ?? "bg-slate-500"}`} />
                  <span className="text-slate-400">{when(r.at)}</span>
                  <span className="text-slate-300">{r.trigger}</span>
                  <span className="truncate text-slate-500">{r.summary}</span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <p className="font-mono text-[10px] text-slate-600">
        run #{s.id}{s.execution_id ? ` · audit entry #${s.execution_id}` : ""}{s.run_id ? ` · paused run #${s.run_id}` : ""}
      </p>
    </div>
  );
}

/** Every run of the flows (or of one flow): what started it, how it ended, what it did. */
export default function FlowRunHistory({ flowId, flowName, onOpenFlow, compact = false }: { flowId?: number; flowName?: string; onOpenFlow?: (flowId: number) => void; compact?: boolean }) {
  const [status, setStatus] = useState("");
  const [days, setDays] = useState(30);
  const [q, setQ] = useState("");
  const [activeOnly, setActiveOnly] = useState(false);
  const [log, setLog] = useState<FlowRunLog | null>(null);
  const [items, setItems] = useState<FlowRunItem[]>([]);
  const [open, setOpen] = useState<number | null>(null);
  const [story, setStory] = useState<FlowRunStory | null>(null);
  const [loading, setLoading] = useState(true);
  const [problem, setProblem] = useState("");

  const filters = { flow_id: flowId, status: status || undefined, days: days || 0, q: q.trim() || undefined, active_only: activeOnly || undefined };
  const key = JSON.stringify(filters);
  const load = useCallback(() => {
    setLoading(true);
    setProblem("");
    flowRunLog({ ...JSON.parse(key), limit: compact ? 15 : 40 })
      .then((l) => (setLog(l), setItems(l.items)))
      .catch((e) => setProblem(e instanceof Error ? e.message : "Could not load the runs"))
      .finally(() => setLoading(false));
  }, [key, compact]);
  useEffect(() => {
    const t = setTimeout(load, q ? 300 : 0);
    return () => clearTimeout(t);
  }, [load, q]);
  useEffect(() => {
    if (open === null) return setStory(null);
    flowRunEntry(open).then(setStory).catch(() => setStory(null));
  }, [open]);

  const more = () => flowRunLog({ ...filters, limit: 40, offset: items.length }).then((l) => setItems((cur) => [...cur, ...l.items]));
  const s = log?.stats;
  const chip = (on: boolean) => `rounded-full px-2.5 py-1 text-xs font-semibold ${on ? "bg-slate-100 text-slate-900" : "text-slate-400 hover:bg-slate-800"}`;

  return (
    <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/40 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-100">{flowId ? `Runs of ${flowName ? `“${flowName}”` : "this flow"}` : "Run history - every flow"}</h3>
        <span className="text-xs text-slate-500">every run, however it ended - also in the Audit trail</span>
        <button type="button" onClick={load} className="ml-auto rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:border-slate-500">↻ Refresh</button>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        {([["", "All", s?.total], ["done", "Completed", s?.done], ["failed", "Failed", s?.failed], ["waiting", "Waiting", s?.waiting],
           ["undone", "Undone", s?.undone], ["skipped", "Did not apply", s?.skipped]] as [string, string, number | undefined][]).map(([k, l, n]) => (
          <button key={k || "all"} type="button" onClick={() => setStatus(k)} className={chip(status === k)}>
            {l} <span className="text-slate-500">{n ?? 0}</span>
          </button>
        ))}
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="ml-auto h-7 rounded-md border border-slate-700 bg-slate-950 px-2 text-xs text-slate-200">
          {PERIODS.map(([n, l]) => <option key={n} value={n}>{l}</option>)}
        </select>
        {!flowId && (
          <label className="flex items-center gap-1 text-xs text-slate-400">
            <input type="checkbox" checked={activeOnly} onChange={(e) => setActiveOnly(e.target.checked)} className="accent-sky-500" /> Active flows only
          </label>
        )}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search runs - flow, what happened, an error, #id…" className="h-7 min-w-[200px] flex-1 rounded-md border border-slate-700 bg-slate-950 px-2 text-xs text-slate-100" />
      </div>
      {s && s.avg_ms !== null && !compact && <p className="text-[11px] text-slate-500">Average run {took(s.avg_ms)}</p>}
      {problem && <p className="text-xs text-red-300">{problem}</p>}
      {loading && !items.length && <div className="h-24 animate-pulse rounded-lg bg-slate-900/60" />}
      {!loading && !items.length && !problem && (
        <p className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
          {flowId ? "This flow hasn't run in this period." : "No flow has run in this period."}
        </p>
      )}
      <ul className="divide-y divide-slate-800/80 overflow-hidden rounded-lg border border-slate-800">
        {items.map((r) => {
          const st = RUN_STATUS[r.status] ?? RUN_STATUS.done;
          return (
            <li key={r.id}>
              <button type="button" onClick={() => setOpen(r.id)} className="flex w-full items-start gap-3 px-3 py-2 text-left hover:bg-slate-900/70">
                <span className={`mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full ${st.dot}`} />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    {!flowId && <span className="text-sm font-semibold text-slate-100">{r.flow_name}</span>}
                    <span className={`rounded px-1.5 text-[10px] font-semibold ${st.chip}`}>{r.undone ? "Undone" : r.outcome_label}</span>
                    <span className="text-[11px] text-slate-500">{r.trigger}</span>
                    {r.calls > 0 && <span className="text-[10px] text-cyan-300">🔗 {r.calls} call{r.calls > 1 ? "s" : ""}</span>}
                    <span className="ml-auto shrink-0 text-[11px] text-slate-500">{when(r.at)}</span>
                  </span>
                  <span className="block truncate text-xs text-slate-400">{r.summary}</span>
                  <span className="block text-[10px] text-slate-600">
                    {r.user?.name ?? "System"}{r.record ? ` · ${r.record.label}` : ""}{r.duration_ms !== null ? ` · ${took(r.duration_ms)}` : ""}
                    {r.source === "history" ? " · from older records" : ""}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {log && items.length < log.total && (
        <button type="button" onClick={more} className="w-full rounded-lg border border-slate-800 py-1.5 text-xs text-slate-400 hover:border-slate-600">
          Show more ({log.total - items.length} older)
        </button>
      )}
      {open !== null && (
        <Drawer onClose={() => setOpen(null)} title="Flow run" subtitle={story ? story.flow_name : "Loading…"} resizeKey="flow-run" width="max-w-2xl">
          {story ? <FlowRunStoryView s={story} onOpenRun={setOpen} onOpenFlow={onOpenFlow ? (id) => (setOpen(null), onOpenFlow(id)) : undefined} />
            : <div className="h-40 animate-pulse rounded-lg bg-slate-900/60" />}
        </Drawer>
      )}
    </section>
  );
}
