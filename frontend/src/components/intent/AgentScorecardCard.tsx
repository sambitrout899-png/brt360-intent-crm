import { useEffect, useState } from "react";
import { agentScorecard, downloadFile, type AgentScorecard } from "../../api/client";
import { intentLabel } from "../../intentLabels";

/** Admin -> AI: how the command bar does on what people really ask - understood, finished, stopped, the requests it
 * didn't understand (the to-do list), and a replay of finished requests with today's planner. */
export default function AgentScorecardCard() {
  const [card, setCard] = useState<AgentScorecard | null>(null);
  const [busy, setBusy] = useState<"" | "load" | "replay">("load");
  const [error, setError] = useState("");

  const load = async (replay: boolean) => {
    setBusy(replay ? "replay" : "load");
    setError("");
    try {
      setCard(await agentScorecard(replay));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not read the scorecard");
    } finally {
      setBusy("");
    }
  };
  useEffect(() => { void load(false); }, []);

  const download = () => {
    if (!card) return;
    const blob = new Blob([JSON.stringify({ exported: new Date().toISOString(), ...card }, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "agent-scorecard.json";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const pct = (v: number | null | undefined) => (v === null || v === undefined ? "-" : `${v}%`);
  const chain = (codes: string[]) => (codes.length ? codes.map((c) => intentLabel(c) || c).join(" → ") : "nothing");

  return (
    <div className="rounded-2xl border border-sky-500/25 bg-slate-900/60 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-base font-bold text-slate-100">📊 Command bar scorecard - real requests</h3>
        <div className="ml-auto flex gap-2">
          <button type="button" onClick={() => load(true)} disabled={busy !== ""}
            className="rounded-lg border border-sky-500/50 px-3 py-1.5 text-xs font-bold text-sky-300 hover:bg-sky-500/10 disabled:opacity-40"
            title="Plan the requests that finished before again with today's agent (no AI model calls) and compare">
            {busy === "replay" ? "Replaying…" : "↻ Replay finished requests"}
          </button>
          <button type="button" onClick={download} disabled={!card}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-bold text-slate-300 hover:border-slate-500 disabled:opacity-40">
            ⬇ Download
          </button>
          {(["pdf", "xlsx"] as const).map((f) => (
            <button key={f} type="button" disabled={busy !== ""}
              onClick={() => {
                setBusy("load");
                downloadFile(`/api/assistant/catalog?format=${f}`, `BRT360_Command_Bar_Catalog.${f}`)
                  .catch((e) => setError(e instanceof Error ? e.message : "Could not build the catalog"))
                  .finally(() => setBusy(""));
              }}
              className="rounded-lg border border-emerald-500/50 px-3 py-1.5 text-xs font-bold text-emerald-300 hover:bg-emerald-500/10 disabled:opacity-40"
              title="Every action, every way to say it, the agent's plans by customer situation, questions, tasks, set-up and safety - built from the live system">
              📘 Command catalog {f === "pdf" ? "PDF" : "Excel"}
            </button>
          ))}
        </div>
      </div>
      <p className="mt-1 text-xs text-slate-400">From the request journal - the last {card?.total ?? "…"} requests of everyone in your organization.</p>
      {error && <p className="mt-2 text-xs text-red-400">{error}</p>}
      {busy === "load" && !card && <p className="mt-3 text-xs text-slate-500">Reading the journal…</p>}
      {card && (
        <>
          <div className="mt-3 grid gap-2 sm:grid-cols-4">
            {[
              ["Understood", pct(card.understood_pct), `${card.total - (card.routes.unknown ?? 0)} of ${card.total}`],
              ["Finished", pct(card.finished_pct), `${card.finished} ran to the end`],
              ["Stopped part-way", String(card.stopped), "paused, blocked or failed"],
              ["Same plan today", pct(card.replay?.same_pct), card.replay ? `${card.replay.same} of ${card.replay.checked} replayed` : "press Replay"],
            ].map(([label, value, sub]) => (
              <div key={label} className="rounded-xl border border-slate-800 bg-slate-950/50 p-3">
                <p className="text-[11px] uppercase tracking-wide text-slate-500">{label}</p>
                <p className="text-xl font-bold text-slate-100">{value}</p>
                <p className="text-[11px] text-slate-500">{sub}</p>
              </div>
            ))}
          </div>
          {card.not_understood.length > 0 && (
            <details className="mt-3" open>
              <summary className="cursor-pointer text-xs font-semibold text-amber-300">Not understood - {card.not_understood.length} to work on</summary>
              <ul className="mt-1 max-h-48 space-y-0.5 overflow-y-auto text-xs text-slate-300">
                {card.not_understood.map((r) => <li key={`${r.at}-${r.request}`} className="truncate" title={r.request}>• {r.request}</li>)}
              </ul>
            </details>
          )}
          {card.stopped_requests.length > 0 && (
            <details className="mt-2">
              <summary className="cursor-pointer text-xs font-semibold text-rose-300">Stopped part-way - {card.stopped_requests.length}</summary>
              <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto text-xs text-slate-300">
                {card.stopped_requests.map((r) => (
                  <li key={`${r.at}-${r.request}`}>• {r.request}<span className="block pl-3 text-[11px] text-slate-500">{chain(r.steps)} - {r.summary || r.outcome}</span></li>
                ))}
              </ul>
            </details>
          )}
          {card.replay && card.replay.changed.length > 0 && (
            <details className="mt-2" open>
              <summary className="cursor-pointer text-xs font-semibold text-sky-300">Planned differently today - {card.replay.changed.length}</summary>
              <ul className="mt-1 max-h-56 space-y-1 overflow-y-auto text-xs text-slate-300">
                {card.replay.changed.map((r) => (
                  <li key={r.request}>• {r.request}
                    <span className="block pl-3 text-[11px] text-slate-500">then: {chain(r.then)}</span>
                    <span className="block pl-3 text-[11px] text-sky-200/80">now: {chain(r.now)}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {card.total === 0 && <p className="mt-3 text-xs text-slate-500">No requests yet - the scorecard fills as people use the command bar.</p>}
        </>
      )}
    </div>
  );
}
