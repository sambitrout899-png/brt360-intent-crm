import { useState } from "react";
import { agentRun, submitStructuredIntent } from "../../api/client";
import type { AgentRun, IntentResponse, JourneyCheck } from "../../api/types";
import { humanizeCodes } from "../../intentLabels";

/** The end-to-end check of an action run on its own (backend orchestration/journey_check.py).
 *
 * Out of place: why it didn't run, the journey it belongs to, what running it alone would skip, a button to run the
 * whole journey (rehearsed first, then run), and - for a business administrator - running it on its own anyway, with
 * a reason and consent (recorded in the audit trail). In place: what it does and what comes next. */
export default function JourneyCheckCard({ response, onDone }: { response: IntentResponse; onDone?: (r: IntentResponse) => void }) {
  const j = response.journey as JourneyCheck;
  const [busy, setBusy] = useState<"" | "rehearse" | "run" | "override">("");
  const [error, setError] = useState("");
  const [run, setRun] = useState<AgentRun | null>(null);
  const [overriding, setOverriding] = useState(false);
  const [reason, setReason] = useState("");
  const [consent, setConsent] = useState(false);
  const [after, setAfter] = useState<IntentResponse | null>(null);
  // held back, or refused on its own while out of its journey: the journey and (admins) the override either way
  const held = response.status === "journey_check" || (response.status === "failed" && !j.in_journey && !j.overridden);

  const journey = async (mode: "rehearse" | "execute") => {
    setBusy(mode === "rehearse" ? "rehearse" : "run");
    setError("");
    try {
      setRun(await agentRun(`${j.action} - ${j.record.label}, end to end`, j.steps.map((s) => ({
        intent_type: s.intent_type, entities: s.entities ?? {}, text: s.text, added: !!s.added, why: s.why ?? "",
      })), mode));
    } catch (e) {
      setError(e instanceof Error ? e.message : "The journey could not run");
    } finally {
      setBusy("");
    }
  };

  const override = async () => {
    if (!response.intent_type) return;
    setBusy("override");
    setError("");
    try {
      const out = await submitStructuredIntent(`${response.intent_label ?? response.intent_type} (run on its own - override)`, response.intent_type,
        response.entities, { consent: true, reason: reason.trim() });
      setAfter(out);
      onDone?.(out);
    } catch (e) {
      setError(e instanceof Error ? e.message : "It did not run");
    } finally {
      setBusy("");
    }
  };

  if (!held) {
    // in its place: guidance only
    if (!j.effects.length && !j.after.length && !j.overridden && !j.advice) return null;
    return (
      <div className="rounded-xl border border-slate-700 bg-slate-900/60 p-3 text-xs text-slate-300">
        <p className="font-bold uppercase tracking-wide text-slate-500">End to end · {j.record.label}</p>
        {j.advice && (
          <p className="mt-1 text-amber-200">
            🧭 {j.issues.map(humanizeCodes).join(" ")} It ran because it leaves the record's stage as it was - end to end it usually goes: {j.journey.join(" → ")}.
          </p>
        )}
        {j.overridden && (
          <p className="mt-1 text-amber-300">⚠ Run on its own by a business administrator's override - {j.override_reason}. Skipped: {j.before.map((b) => b.text).join(", ") || "nothing"}.</p>
        )}
        {j.effects.length > 0 && <ul className="mt-1 list-disc pl-4">{j.effects.map((e) => <li key={e}>{e}</li>)}</ul>}
        {j.after.length > 0 && <p className="mt-1 text-slate-400">Next in the journey: {j.after.join(" · ")}</p>}
      </div>
    );
  }

  const stepCls = (i: number) => (i < j.before.length ? "border-amber-500/40 text-amber-200" : i === j.before.length ? "border-sky-500/60 text-sky-200 font-bold" : "border-slate-700 text-slate-400");
  return (
    <div className="space-y-3 rounded-2xl border border-amber-500/40 bg-amber-500/5 p-4 text-sm">
      <div>
        <p className="text-xs font-bold uppercase tracking-wide text-amber-300">🧭 End-to-end check · {j.record.label} is {j.record.stage_label}</p>
        <ul className="mt-1 space-y-0.5 text-slate-200">{j.issues.map((i) => <li key={i}>{humanizeCodes(i)}</li>)}</ul>
      </div>

      <div>
        <p className="mb-1 text-[11px] uppercase tracking-wide text-slate-500">The journey</p>
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {j.journey.map((s, i) => (
            <span key={`${s}-${i}`} className="flex items-center gap-1.5">
              {i > 0 && <span className="text-slate-600">→</span>}
              <span className={`rounded-lg border px-2 py-1 ${stepCls(i)}`}>{s}</span>
            </span>
          ))}
        </div>
        {j.before.length > 0 && (
          <ul className="mt-2 space-y-0.5 text-xs text-slate-400">{j.before.map((b) => <li key={b.text}>• {b.text}: {b.why}</li>)}</ul>
        )}
      </div>

      {j.effects.length > 0 && (
        <div>
          <p className="mb-1 text-[11px] uppercase tracking-wide text-slate-500">What “{j.action}” does</p>
          <ul className="list-disc pl-4 text-xs text-slate-300">{j.effects.map((e) => <li key={e}>{e}</li>)}</ul>
        </div>
      )}

      {error && <p className="text-xs text-red-400">{error}</p>}

      {!after && (
        <div className="flex flex-wrap gap-2">
          {j.steps.length > 0 && (
            <button type="button" disabled={busy !== ""} onClick={() => journey("rehearse")}
              className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-40">
              {busy === "rehearse" ? "Rehearsing…" : "▶ Run the whole journey (rehearse first)"}
            </button>
          )}
          {j.can_override && !overriding && (
            <button type="button" disabled={busy !== ""} onClick={() => setOverriding(true)}
              className="rounded-lg border border-amber-500/60 px-3 py-1.5 text-xs font-bold text-amber-300 hover:bg-amber-500/10 disabled:opacity-40">
              ⚠ Run it on its own (business admin override)
            </button>
          )}
          {!j.can_override && <p className="self-center text-xs text-slate-500">Only a business administrator can run it on its own.</p>}
        </div>
      )}

      {run && (
        <div className="rounded-xl border border-slate-700 bg-slate-900/70 p-3 text-xs">
          <p className="font-semibold text-slate-200">{run.message}</p>
          <ol className="mt-1 list-decimal space-y-0.5 pl-4 text-slate-300">
            {run.steps.map((s) => <li key={s.n}><span className="text-slate-400">{s.label ?? s.intent_type}</span> - {s.summary} <span className="text-slate-500">({s.status})</span></li>)}
          </ol>
          {run.mode === "rehearse" && run.status === "rehearsed" && (
            <button type="button" disabled={busy !== ""} onClick={() => journey("execute")}
              className="mt-2 rounded-lg bg-emerald-600 px-3 py-1.5 font-bold text-white hover:bg-emerald-500 disabled:opacity-40">
              {busy === "run" ? "Running…" : "✓ Looks right - run it"}
            </button>
          )}
        </div>
      )}

      {overriding && !after && (
        <div className="space-y-2 rounded-xl border border-amber-500/40 bg-slate-900/70 p-3 text-xs">
          <p className="text-amber-200">
            “{j.action}” will run on {j.record.label} on its own
            {j.place_at_label ? `: it is set to ${j.place_at_label} directly` : ""}
            {j.before.length ? `, skipping ${j.before.map((b) => b.text).join(", ")}` : ""}. Its own checks still apply. Who, when and why are kept in the audit trail.
          </p>
          <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={500} placeholder="Why it must run on its own (required)"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 p-2 text-slate-100" />
          <label className="flex items-center gap-2 text-slate-300">
            <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            I am a business administrator and I consent to running it outside its journey
          </label>
          <div className="flex gap-2">
            <button type="button" disabled={busy !== "" || !consent || reason.trim().length < 3} onClick={override}
              className="rounded-lg bg-amber-600 px-3 py-1.5 font-bold text-white hover:bg-amber-500 disabled:opacity-40">
              {busy === "override" ? "Running…" : "Run it on its own"}
            </button>
            <button type="button" onClick={() => setOverriding(false)} className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300">Cancel</button>
          </div>
        </div>
      )}

      {after && (
        <p className={`text-xs font-semibold ${after.status === "executed" ? "text-emerald-300" : "text-red-300"}`}>
          {after.status === "executed" ? "✓ " : "✕ "}{humanizeCodes(after.summary || after.rationale)}
        </p>
      )}
    </div>
  );
}
