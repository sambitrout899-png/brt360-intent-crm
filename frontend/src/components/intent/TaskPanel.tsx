import { useEffect, useRef, useState } from "react";
import { autopilotRun } from "../../api/client";
import type { AutopilotRun, AutopilotTask } from "../../api/types";
import { notifyIntentExecuted } from "../../workspace";

export const AUTONOMOUS_KEY = "brt360.assistant.autonomous";

/** Autonomous mode (on unless the user switched it off in Ask anything) - remembered per browser. */
export function savedAutonomous(): boolean {
  try {
    return localStorage.getItem(AUTONOMOUS_KEY) !== "off";
  } catch {
    return true;
  }
}

const STATUS: Record<string, { icon: string; tone: string }> = {
  done: { icon: "✓", tone: "text-emerald-400" },
  rehearsed: { icon: "✓", tone: "text-emerald-400" },
  paused: { icon: "⏸", tone: "text-amber-400" },
  failed: { icon: "✕", tone: "text-red-400" },
};

/** A business question and what to do about each record it found (backend orchestration/autopilot.py).
 * Safe plans on a few records run by themselves in autonomous mode; anything that costs money, ends something,
 * decides or reaches outside waits for one click - after a rehearsal on the first records shows what it would do. */
export default function TaskPanel({
  task,
  journalId,
  autonomous,
  onRun,
}: {
  task: AutopilotTask;
  journalId: number;
  autonomous: boolean;
  onRun?: (run: AutopilotRun) => void;
}) {
  const [run, setRun] = useState<AutopilotRun | null>(null);
  const [busy, setBusy] = useState<"" | "rehearse" | "execute">("");
  const [error, setError] = useState("");
  const started = useRef(false);
  const n = task.targets.length;
  const confirm = task.risk.level === "confirm";

  async function go(mode: "rehearse" | "execute", confirmed = false) {
    setBusy(mode);
    setError("");
    try {
      const out = await autopilotRun(task, mode, confirmed, journalId);
      setRun(out);
      if (mode === "execute" && out.done > 0) notifyIntentExecuted();
      onRun?.(out);
    } catch (e) {
      setError(e instanceof Error ? e.message : "It didn't run");
    } finally {
      setBusy("");
    }
  }

  useEffect(() => {
    if (started.current || !task.runnable || n === 0) return;
    started.current = true;
    // autonomous: a safe plan simply runs; one that waits for a click is rehearsed first, so the click is informed
    if (autonomous && task.auto) void go("execute");
    else if (autonomous) void go("rehearse");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const executed = run?.mode === "execute" && run.status !== "needs_confirmation";

  return (
    <section className="space-y-4 rounded-2xl border border-violet-500/30 bg-violet-500/[0.04] p-4">
      <div className="flex flex-wrap items-center gap-2 text-sm text-slate-200">
        <span className="text-lg leading-none">🎯</span>
        <span className="font-semibold">
          For each of {n} record{n === 1 ? "" : "s"}
          {task.capped ? ` (the first ${task.max_run} of ${task.total})` : ""}:
        </span>
        {task.steps.map((s) => (
          <span key={s.n} title={s.risk_reason}
            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${s.risk === "auto" ? "bg-emerald-500/15 text-emerald-300" : "bg-amber-500/15 text-amber-300"}`}>
            {s.icon} {s.label} {s.risk === "auto" ? "· runs alone" : "· needs your OK"}
          </span>
        ))}
        {task.read_by !== "rules" && <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] text-slate-400">read by {task.read_by}</span>}
      </div>

      {n > 0 && (
        <p className="text-xs text-slate-400">
          {task.targets.slice(0, 12).map((t) => t.title).join(", ")}
          {n > 12 ? ` and ${n - 12} more` : ""}
        </p>
      )}

      {confirm && !executed && n > 0 && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-100">
          <p className="font-semibold">Waiting for your OK</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-amber-200/90">
            {task.risk.reasons.map((r) => <li key={r}>{r}</li>)}
          </ul>
        </div>
      )}

      {task.runnable && n > 0 && !executed && (
        <div className="flex flex-wrap gap-2">
          <button type="button" disabled={busy !== ""} onClick={() => go("rehearse")}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-violet-400 disabled:opacity-40">
            {busy === "rehearse" ? "Rehearsing…" : `Rehearse on the first ${Math.min(3, n)} (nothing kept)`}
          </button>
          <button type="button" disabled={busy !== ""} onClick={() => go("execute", confirm)}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-40 ${confirm ? "bg-amber-600 hover:bg-amber-500" : "bg-violet-600 hover:bg-violet-500"}`}>
            {busy === "execute" ? "Running…" : confirm ? `OK - run it for all ${n}` : `Run it for all ${n}`}
          </button>
        </div>
      )}

      {error && <p className="text-xs text-red-400">{error}</p>}

      {run && (
        <div className="space-y-2">
          <p className={`text-sm font-semibold ${run.failed ? "text-amber-300" : "text-emerald-300"}`}>{run.message}</p>
          {run.results.length > 0 && (
            <ul className="max-h-72 divide-y divide-slate-800 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950/40">
              {run.results.map((r) => {
                const s = STATUS[r.status] ?? STATUS.failed;
                return (
                  <li key={`${r.target.type}-${r.target.id}`} className="flex gap-2 px-3 py-2 text-xs">
                    <span className={`font-bold ${s.tone}`}>{s.icon}</span>
                    <span className="min-w-0 flex-1">
                      <span className="font-semibold text-slate-200">{r.target.title}</span>
                      <span className="block text-slate-400">{r.headline || r.message}</span>
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
