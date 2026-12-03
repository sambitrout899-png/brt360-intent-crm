import { useState } from "react";
import { integrationAssist, integrationCreate, type FlowTriggerInfo, type IntegrationAdvice, type IntegrationMapping } from "../api/client";
import type { FlowFieldCatalog, FlowNode } from "../api/types";
import { FieldCombo } from "./FlowConfigFields";

const SURE: Record<string, string> = { high: "text-emerald-300", medium: "text-amber-300", low: "text-red-300" };
const SURE_WORD: Record<string, string> = { high: "sure", medium: "likely", low: "check" };

export interface IntegrationPatch {
  type: "call_api" | "call_api_wait";
  label: string;
  config: Record<string, unknown>;
}

/** Say what the step should do - the assistant picks the operation, maps the fields and says what comes back. */
export default function FlowIntegrationAssistant({ node, trigger, catalog, onApply }: {
  node: FlowNode; trigger: FlowTriggerInfo | null; catalog: FlowFieldCatalog | null; onApply: (patch: IntegrationPatch) => void;
}) {
  const configured = Boolean(node.config?.operation);
  const [open, setOpen] = useState(!configured);
  const [text, setText] = useState(/^(Call external API|Call API and wait for reply)$/.test(node.label ?? "") ? "" : String(node.label ?? ""));
  const [advice, setAdvice] = useState<IntegrationAdvice | null>(null);
  const [mapping, setMapping] = useState<IntegrationMapping[]>([]);
  const [operation, setOperation] = useState<string>("");
  const [waits, setWaits] = useState<boolean>(node.type === "call_api_wait");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");
  const [applied, setApplied] = useState(false);

  async function ask(chosen: string | null = null, wait: boolean | null = null) {
    if (text.trim().length < 3 || !trigger) return;
    setBusy(true);
    setProblem("");
    setApplied(false);
    try {
      const a = await integrationAssist(trigger, text.trim(), wait, chosen);
      setAdvice(a);
      setMapping(a.mapping);
      setOperation(a.operation ?? "");
      setWaits(a.waits);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "The assistant could not answer");
    } finally {
      setBusy(false);
    }
  }

  async function create() {
    if (!advice?.proposal) return;
    setBusy(true);
    setProblem("");
    try {
      const made = await integrationCreate(advice.proposal);
      await ask(made.code, made.pattern === "request_reply" ? waits : false);
    } catch (e) {
      setProblem(e instanceof Error ? e.message : "Could not create the operation");
      setBusy(false);
    }
  }

  function apply() {
    if (!advice) return;
    const payload = Object.fromEntries(mapping.filter((m) => m.include && m.path).map((m) => [m.key, `{{${m.path}}}`]));
    const type = waits ? "call_api_wait" : "call_api";
    const keep = Object.fromEntries(Object.entries(node.config ?? {}).filter(([k]) => (type === "call_api_wait" ? ["expire_minutes"] : ["retries"]).includes(k)));
    onApply({ type, label: advice.label, config: { ...keep, ...(type === "call_api" && !("retries" in keep) ? { retries: "2" } : {}), operation, payload } });
    setApplied(true);
  }

  const patchRow = (key: string, patch: Partial<IntegrationMapping>) => setMapping((rows) => rows.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const chosen = advice?.candidates.find((c) => c.code === operation);

  return (
    <div className="rounded-lg border border-violet-500/40 bg-violet-500/5 p-3">
      <button type="button" onClick={() => setOpen(!open)} className="flex w-full items-center gap-2 text-left">
        <span className="text-xs font-bold text-violet-300">✨ Set up this integration with AI</span>
        <span className="ml-auto text-[10px] text-slate-500">{open ? "▾" : "▸"}</span>
      </button>
      {open && (
        <div className="mt-2 space-y-2">
          <label className="block text-[11px] text-slate-400">
            In your words: what goes where, and do you expect an answer?
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2}
              placeholder="e.g. Register the prospect's id and number in billing and wait for the acknowledgement"
              className="mt-1 w-full resize-none rounded-md border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200" />
          </label>
          <button type="button" onClick={() => ask(null, null)} disabled={busy || text.trim().length < 3}
            className="rounded-md bg-violet-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-violet-500 disabled:opacity-50">
            {busy ? "Working…" : advice ? "Ask again" : "Set it up"}
          </button>
          {problem && <p className="text-[11px] text-red-300">{problem}</p>}

          {advice && (
            <div className="space-y-3 rounded-md border border-slate-700 bg-slate-950/60 p-2.5">
              <p className="text-[10px] uppercase tracking-wide text-slate-500">{advice.source === "ai" ? "Chosen by your AI model, checked against your setup" : "Worked out from your words and your setup"}</p>

              {/* which system and operation */}
              <div>
                <p className="text-[11px] font-semibold text-slate-300">1 · Where it goes</p>
                {advice.candidates.length > 0 ? (
                  <select value={operation} onChange={(e) => (setOperation(e.target.value), ask(e.target.value, waits))}
                    className="mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200">
                    <option value="">— none of these —</option>
                    {advice.candidates.map((c) => (
                      <option key={c.code} value={c.code} disabled={!c.fits_wait && waits}>
                        {c.system.split(" - ")[0]} · {c.name} ({c.code}){c.score > 0 ? "" : " - not a match"}{!c.fits_wait && waits ? " - sends nothing back" : ""}
                      </option>
                    ))}
                  </select>
                ) : (
                  <p className="text-[11px] text-slate-500">No outbound operation is set up yet.</p>
                )}
                {chosen && chosen.why.length > 0 && <p className="mt-0.5 text-[10px] text-slate-500">Why: {chosen.why.join(" · ")}</p>}
                {advice.operation_detail?.simulated && <p className="mt-0.5 text-[10px] text-sky-300">A simulated system - it answers like the real one; swap in the real connection later.</p>}
                {advice.proposal && !operation && (
                  <div className="mt-1.5 rounded border border-sky-500/30 bg-sky-500/5 p-2 text-[11px] text-slate-300">
                    Nothing does this yet. Create <b>{advice.proposal.name}</b> on <b>{advice.proposal.system}</b>
                    <span className="text-slate-500"> ({advice.proposal.pattern === "request_reply" ? "waits for its answer" : "send only"})</span>?
                    <button type="button" onClick={create} disabled={busy} className="ml-2 rounded bg-sky-600 px-2 py-0.5 font-semibold text-white hover:bg-sky-500 disabled:opacity-50">
                      Create it
                    </button>
                  </div>
                )}
              </div>

              {/* wait or not */}
              <div>
                <p className="text-[11px] font-semibold text-slate-300">2 · Does the flow wait for its answer?</p>
                <div className="mt-1 flex gap-1">
                  {[[true, "Wait for the reply"], [false, "Send and carry on"]].map(([v, l]) => (
                    <button key={String(v)} type="button" onClick={() => (setWaits(Boolean(v)), ask(operation || null, Boolean(v)))}
                      disabled={Boolean(v) && chosen !== undefined && !chosen.fits_wait && chosen.pattern !== "request_reply"}
                      className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${waits === v ? "bg-slate-100 text-slate-900" : "border border-slate-700 text-slate-400"} disabled:opacity-40`}>
                      {l as string}
                    </button>
                  ))}
                </div>
                {waits && <p className="mt-0.5 text-[10px] text-slate-500">The run pauses until the answer comes (a day at most, unless you change it), then goes on down replied, failed or expired.</p>}
              </div>

              {/* mapping */}
              <div>
                <p className="text-[11px] font-semibold text-slate-300">3 · What it sends</p>
                {mapping.length === 0 && <p className="text-[11px] text-slate-500">Nothing named yet - say what to send (“the prospect id and number”).</p>}
                <div className="mt-1 space-y-1.5">
                  {mapping.map((m) => (
                    <div key={m.key} className={`rounded border border-slate-800 p-1.5 ${m.include ? "" : "opacity-60"}`}>
                      <div className="flex items-center gap-2 text-[11px]">
                        <input type="checkbox" checked={m.include} disabled={m.required} onChange={(e) => patchRow(m.key, { include: e.target.checked })} className="accent-violet-500" />
                        <span className="font-mono text-slate-200">{m.key}</span>
                        {m.required && <span className="text-[9px] uppercase text-slate-500">needed</span>}
                        <span className={`ml-auto text-[10px] ${SURE[m.confidence]}`} title={m.why}>{SURE_WORD[m.confidence]} · {m.why}</span>
                      </div>
                      <FieldCombo value={m.path ?? ""} catalog={catalog} onChange={(path) => patchRow(m.key, { path, confidence: "high", why: "you chose it", include: true })} />
                    </div>
                  ))}
                </div>
              </div>

              {/* reply */}
              {waits && advice.reply.length > 0 && (
                <div>
                  <p className="text-[11px] font-semibold text-slate-300">4 · What comes back - use it in the steps after</p>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {advice.reply.map((r) => (
                      <button key={r.use} type="button" title={`${r.from} - click to copy`} onClick={() => navigator.clipboard?.writeText(r.use).catch(() => undefined)}
                        className="rounded border border-slate-700 px-1.5 py-0.5 font-mono text-[10px] text-cyan-300 hover:border-cyan-500">
                        {r.use}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {advice.notes.map((n) => <p key={n} className="text-[11px] text-amber-300">{n}</p>)}
              <div className="flex items-center gap-2 border-t border-slate-800 pt-2">
                <button type="button" onClick={apply} disabled={!operation}
                  className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-bold text-white hover:bg-emerald-500 disabled:opacity-40">
                  Use this for the step
                </button>
                {!operation && <span className="text-[10px] text-slate-500">Choose or create an operation first.</span>}
                {applied && <span className="text-[11px] text-emerald-300">✓ Applied - save the flow to keep it.</span>}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
