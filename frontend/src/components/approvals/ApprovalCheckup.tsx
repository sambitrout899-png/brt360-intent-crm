import { useEffect, useState } from "react";
import { request } from "../../api/client";

/* Admin -> Approvals: the check-up (what a B2B and a B2C deal really go through, and what is wrong) and the standard
   B2B / B2C approval setup - reviewed (limits and positions) before it is applied. Backend: crm_core/approval_setup.py. */

type Level = "error" | "warning" | "info";
interface Checkup {
  journeys: Record<string, { label: string; steps: { what: string; flow: string[] }[] }>;
  findings: { level: Level; journey: string; text: string }[];
  counts: Record<Level, number>;
  standard_applied: boolean;
}
interface Role { role: string; position_id: number | null; position: string; holders: number; exists: boolean }
interface Plan {
  limits: Record<string, number>;
  roles: Record<string, Role>;
  rules: { journey: string; name: string; what: string; step_names: string[]; band_text?: string }[];
  switch_off: { id: number; text: string }[];
  keep: { id: number; text: string }[];
  policy: { text: string };
  empty_positions: string[];
}

const A = "/api/admin/approvals";
const TONE: Record<Level, string> = {
  error: "border-red-500/40 bg-red-500/10 text-red-200",
  warning: "border-amber-500/40 bg-amber-500/10 text-amber-200",
  info: "border-slate-700 bg-slate-800/40 text-slate-300",
};
const JOURNEY: Record<string, string> = { b2b: "B2B", b2c: "B2C", both: "B2B & B2C" };
const LIMITS: { key: string; label: string }[] = [
  { key: "b2b_auto", label: "B2B: automatic up to" }, { key: "b2b_manager", label: "B2B: Sales Manager up to" },
  { key: "b2b_director", label: "B2B: Sales Director up to (CFO above)" },
  { key: "b2c_auto", label: "B2C: automatic up to" }, { key: "b2c_manager", label: "B2C: Retail Sales Manager up to (Sales Director above)" },
];
const msg = (e: unknown) => String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1");

export default function ApprovalCheckup({ positions, onApplied }: { positions: { id: number; name: string; holders: number }[]; onApplied: () => void }) {
  const [check, setCheck] = useState<Checkup | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [limits, setLimits] = useState<Record<string, number>>({});
  const [picked, setPicked] = useState<Record<string, number | null>>({});
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [busy, setBusy] = useState(false);

  const load = () => request<Checkup>(`${A}/checkup`).then(setCheck).catch((e) => setError(msg(e)));
  useEffect(() => {
    load();
  }, []);

  const preview = (l = limits, p = picked) =>
    request<Plan>(`${A}/standard/plan`, { method: "POST", body: JSON.stringify({ limits: l, positions: p }) })
      .then((out) => (setPlan(out), setLimits(out.limits), setError("")))
      .catch((e) => setError(msg(e)));

  const apply = () => {
    setBusy(true);
    request<{ created: number; switched_off: number; kept: number; empty_positions: string[]; check: Checkup }>(`${A}/standard/apply`, {
      method: "POST", body: JSON.stringify({ limits, positions: picked }),
    })
      .then((out) => {
        setCheck(out.check);
        setPlan(null);
        setDone(`Standard approvals set up: ${out.created} rules created, ${out.switched_off} switched off (kept, not deleted), ${out.kept} of your own kept.` +
          (out.empty_positions.length ? ` Put people in: ${out.empty_positions.join(", ")} - until then those steps go to administrators.` : ""));
        onApplied();
      })
      .catch((e) => setError(msg(e)))
      .finally(() => setBusy(false));
  };

  if (!check) return <p className="text-xs text-slate-500">{error || "Checking your approvals…"}</p>;
  return (
    <section className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/40 p-4" aria-label="Approvals check-up">
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 text-sm font-semibold text-slate-100">
          Check-up {check.standard_applied && <span className="ml-1 rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] text-emerald-300">standard setup in use</span>}
        </p>
        {check.counts.error > 0 && <span className="rounded-full bg-red-500/15 px-2 py-0.5 text-xs font-semibold text-red-300">{check.counts.error} broken</span>}
        {check.counts.warning > 0 && <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-xs font-semibold text-amber-300">{check.counts.warning} to look at</span>}
        <button type="button" onClick={() => (setDone(""), load())} className="rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-300">Check again</button>
        <button type="button" onClick={() => preview()} className="rounded-md bg-sky-600 px-3 py-1 text-xs font-semibold text-white">Set up the standard approvals…</button>
      </div>
      {error && <p className="text-xs text-red-400">{error}</p>}
      {done && <p className="text-xs text-emerald-400">{done}</p>}

      <div className="grid gap-3 lg:grid-cols-2">
        {Object.entries(check.journeys).map(([key, j]) => (
          <div key={key} className="rounded-lg border border-slate-800 p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{j.label} - as it works today</p>
            {j.steps.map((s) => (
              <div key={s.what} className="mt-2">
                <p className="text-sm text-slate-200">{s.what}</p>
                <ul className="ml-3 list-disc text-xs text-slate-400">
                  {s.flow.map((f) => <li key={f} className={f.includes("NO RULE") ? "text-red-300" : ""}>{f}</li>)}
                </ul>
              </div>
            ))}
          </div>
        ))}
      </div>

      {check.findings.length > 0 ? (
        <div className="space-y-1.5">
          {check.findings.map((f, i) => (
            <p key={i} className={`rounded-lg border px-2.5 py-1.5 text-xs ${TONE[f.level]}`}>
              <b className="mr-1">{JOURNEY[f.journey] ?? f.journey}:</b>{f.text}
            </p>
          ))}
        </div>
      ) : <p className="text-xs text-emerald-400">Nothing wrong found.</p>}

      {plan && (
        <div className="space-y-3 rounded-lg border border-sky-700/50 p-3">
          <p className="text-sm font-semibold text-slate-100">The standard approval setup - review, then apply</p>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {LIMITS.map((l) => (
              <label key={l.key} className="flex items-center justify-between gap-2 text-xs text-slate-300">
                <span>{l.label}</span>
                <span className="flex items-center gap-1">
                  <input type="number" min={0} max={99} value={limits[l.key] ?? ""} onChange={(e) => setLimits({ ...limits, [l.key]: Number(e.target.value) })}
                    onBlur={() => preview()} className="w-16 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-right text-slate-200" />%
                </span>
              </label>
            ))}
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {Object.entries(plan.roles).map(([key, r]) => (
              <label key={key} className="flex items-center justify-between gap-2 text-xs text-slate-300">
                <span className="min-w-0 truncate">{r.role}</span>
                <select value={picked[key] ?? r.position_id ?? 0}
                  onChange={(e) => { const next = { ...picked, [key]: Number(e.target.value) || null }; setPicked(next); preview(limits, next); }}
                  className="w-52 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-slate-200">
                  <option value={0}>{r.exists ? r.position : `${r.role} (created, empty)`}</option>
                  {positions.filter((p) => p.id !== r.position_id).map((p) => <option key={p.id} value={p.id}>{p.name} ({p.holders})</option>)}
                </select>
              </label>
            ))}
          </div>
          {(["b2b", "b2c", "both"] as const).map((j) => (
            <div key={j}>
              <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{JOURNEY[j]}</p>
              <table className="w-full text-xs">
                <tbody>
                  {plan.rules.filter((r) => r.journey === j).map((r) => (
                    <tr key={r.name} className="border-t border-slate-800/70">
                      <td className="py-1 pr-2 text-slate-200">{r.name}</td>
                      <td className="py-1 pr-2 text-slate-300">{r.step_names.join(" → ")}</td>
                      <td className="hidden py-1 text-slate-500 sm:table-cell">{r.what}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
          <p className="text-xs text-slate-400">Who decides: {plan.policy.text}.</p>
          {plan.switch_off.length > 0 && (
            <details className="text-xs text-slate-400">
              <summary className="cursor-pointer">Switched off (kept, never deleted): {plan.switch_off.length} rule(s)</summary>
              <ul className="ml-4 list-disc">{plan.switch_off.map((r) => <li key={r.id}>{r.text}</li>)}</ul>
            </details>
          )}
          {plan.keep.length > 0 && (
            <details className="text-xs text-slate-400">
              <summary className="cursor-pointer">Your own stage approvals - kept as they are: {plan.keep.length}</summary>
              <ul className="ml-4 list-disc">{plan.keep.map((r) => <li key={r.id}>{r.text}</li>)}</ul>
            </details>
          )}
          {plan.empty_positions.length > 0 && (
            <p className="text-xs text-amber-300">Nobody holds {plan.empty_positions.join(", ")} yet - those steps go to administrators until you put people in them (Org Structure).</p>
          )}
          <p className="text-xs text-slate-500">Approvals already under way finish under the rule they started with.</p>
          <div className="flex gap-2">
            <button type="button" disabled={busy} onClick={apply} className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-40">
              {busy ? "Applying…" : "Apply the standard setup"}
            </button>
            <button type="button" onClick={() => setPlan(null)} className="text-xs text-slate-400">Cancel</button>
          </div>
        </div>
      )}
    </section>
  );
}
