import { useEffect, useState } from "react";
import {
  planUseCaseRestore,
  planUseCaseSwitch,
  restoreUseCase,
  switchOffUseCase,
  type RestorePlan,
  type SwitchConflict,
  type SwitchDone,
  type SwitchMode,
  type SwitchPlan,
  type UseCase,
} from "../../api/useCases";
import { Modal } from "../ui/Overlay";

const SEVERITY: Record<SwitchConflict["severity"], { label: string; tone: string }> = {
  blocker: { label: "Blocks it", tone: "border-red-500/40 bg-red-500/10 text-red-200" },
  decision: { label: "Your call", tone: "border-amber-500/40 bg-amber-500/[0.07] text-amber-100" },
  info: { label: "Good to know", tone: "border-slate-700 bg-slate-900/60 text-slate-300" },
};

/** Switch off / roll back one use case - or switch it back on: what goes, what stays because other
 * use cases share it, the conflicts with the fix proposed for each, and the regression check on every
 * other use case - then a map version (activated at once, or left as a draft). */
export default function UseCaseSwitchModal({ setId, useCase, action, onClose, onDone }: {
  setId: number;
  useCase: UseCase;
  action: SwitchMode | "restore";
  onClose: () => void;
  onDone: (out: SwitchDone) => void;
}) {
  const [plan, setPlan] = useState<SwitchPlan | null>(null);
  const [restore, setRestore] = useState<RestorePlan | null>(null);
  const [resolutions, setResolutions] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<"" | "plan" | "go">("plan");
  const [error, setError] = useState("");

  useEffect(() => {
    let live = true;
    setBusy("plan");
    setError("");
    const load = action === "restore"
      ? planUseCaseRestore(setId, useCase.id).then((p) => live && setRestore(p))
      : planUseCaseSwitch(setId, useCase.id, action, resolutions).then((p) => live && setPlan(p));
    load.catch((e) => live && setError(e instanceof Error ? e.message : "Couldn't work it out")).finally(() => live && setBusy(""));
    return () => { live = false; };
  }, [setId, useCase.id, action, resolutions]);

  async function go(activate: boolean) {
    setBusy("go");
    setError("");
    try {
      const out = action === "restore"
        ? await restoreUseCase(setId, useCase.id, activate)
        : await switchOffUseCase(setId, useCase.id, action, resolutions, activate);
      onDone(out);
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't go through");
    } finally {
      setBusy("");
    }
  }

  const verb = action === "restore" ? "Switch on again" : action === "rollback" ? "Roll back" : "Switch off";
  const version = plan?.version ?? restore?.version;
  const inPlace = plan?.in_place ?? restore?.in_place ?? false;
  const ready = action === "restore" ? Boolean(restore?.ready) : Boolean(plan?.ready);
  const conflicts = plan?.conflicts ?? restore?.conflicts ?? [];
  const h = "text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500";

  return (
    <Modal
      onClose={onClose}
      busy={busy === "go"}
      size="lg"
      icon={action === "restore" ? "↺" : "⏻"}
      title={`${verb} ${useCase.id} “${useCase.title}”`}
      subtitle={action === "rollback"
        ? "Takes it out of the set's design and off the map - restorable at any time"
        : action === "restore" ? "Puts back exactly what switching it off took away" : "Off until you switch it on again - nothing is deleted"}
      footer={
        <div className="flex flex-wrap items-center justify-end gap-2">
          <span className="mr-auto text-xs text-slate-500">
            {version && (inPlace
              ? `Changes draft map version ${version.label} in place - nothing is live yet`
              : `A new map version from ${version.label} (running) - activate it now, or later from Admin → Functional Map`)}
          </span>
          <button onClick={onClose} disabled={busy === "go"} className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:border-slate-500">Cancel</button>
          {inPlace ? (
            <button onClick={() => go(false)} disabled={!ready || busy !== ""}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-bold text-white hover:bg-emerald-500 disabled:opacity-40">
              {busy === "go" ? "Working…" : `${verb} in the draft`}
            </button>
          ) : (
            <>
              <button onClick={() => go(false)} disabled={!ready || busy !== ""}
                className="rounded-lg border border-slate-600 px-4 py-2 text-sm font-semibold text-slate-200 hover:border-slate-400 disabled:opacity-40"
                title="Into a draft map version - simulate and activate it from Admin → Functional Map">
                As a draft version
              </button>
              <button onClick={() => go(true)} disabled={!ready || busy !== ""}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-bold text-white hover:bg-emerald-500 disabled:opacity-40"
                title="The organization's root administrator, outside a workspace - one transaction with the engines">
                {busy === "go" ? "Working…" : `${verb} and activate now`}
              </button>
            </>
          )}
        </div>
      }
    >
      <div className="space-y-4 text-sm">
        {error && <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-red-300">{error}</p>}
        {busy === "plan" && !plan && !restore && <p className="text-slate-400">Working out its footprint and what it would disturb…</p>}

        {plan && (
          <>
            <section className="grid gap-3 sm:grid-cols-3">
              <Stat label="Goes" value={plan.removes.length} tone="text-sky-300" />
              <Stat label="Kept - shared" value={plan.keeps.length} tone="text-emerald-300" />
              <Stat label={plan.regression.broken.length ? "Would break" : "Use cases checked"}
                value={plan.regression.broken.length || plan.regression.use_cases}
                tone={plan.regression.broken.length ? "text-red-300" : "text-emerald-300"} />
            </section>

            {conflicts.length > 0 && (
              <section className="space-y-2">
                <p className={h}>Conflicts and how they are fixed{plan.decisions ? ` - ${plan.decisions} for you to confirm` : ""}</p>
                {conflicts.map((c) => (
                  <div key={c.id} className={`rounded-xl border p-3 ${SEVERITY[c.severity].tone}`}>
                    <p><span className="mr-2 rounded bg-black/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider">{SEVERITY[c.severity].label}</span>{c.text}</p>
                    {c.options.length > 0 && (
                      <div className="mt-2 space-y-1">
                        {c.options.map((o) => (
                          <label key={o.value} className="flex cursor-pointer items-start gap-2 text-[13px] text-slate-200">
                            <input type="radio" name={c.id} checked={(resolutions[c.id] ?? c.chosen) === o.value} disabled={busy !== ""}
                              onChange={() => setResolutions((r) => ({ ...r, [c.id]: o.value }))} className="mt-0.5 accent-emerald-500" />
                            <span>{o.label}{o.value === c.default && <span className="ml-1 text-[11px] text-emerald-300">(recommended)</span>}</span>
                          </label>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </section>
            )}

            <List title="What goes" empty="Nothing of it is on its own on the map." items={plan.removes.map((r) => `${r.text}`)} />
            {plan.keeps.length > 0 && (
              <section>
                <p className={h}>Kept - other use cases or BRT rely on it</p>
                <ul className="mt-1 space-y-1 text-[13px] text-slate-300">
                  {plan.keeps.map((k, i) => <li key={i}>✓ {k.text} <span className="text-slate-500">- {k.why}</span></li>)}
                </ul>
              </section>
            )}

            <section className={`rounded-xl border p-3 text-[13px] ${plan.regression.broken.length ? "border-red-500/40 bg-red-500/10 text-red-200" : "border-emerald-500/30 bg-emerald-500/[0.06] text-emerald-100"}`}>
              <p className="font-semibold">Regression check</p>
              {plan.regression.broken.length
                ? <ul className="mt-1 list-disc pl-5">{plan.regression.broken.map((b) => <li key={b}>{b}</li>)}</ul>
                : <p className="mt-0.5">{plan.regression.use_cases} other use case{plan.regression.use_cases === 1 ? "" : "s"} that are on keep every hand-off, step and piece they rely on.</p>}
            </section>

            {plan.map && (plan.map.changes.length > 0 || plan.map.problems.length > 0) && (
              <List title="What the engines do when it goes live" items={[...plan.map.changes.map((c) => `${c.engine}: ${c.text}`), ...plan.map.problems.map((p) => `⚠ ${p.text}`)]} />
            )}
          </>
        )}

        {restore && (
          <>
            <List title="What comes back" empty="Nothing to put back on the map." items={restore.puts.map((p) => p.text)} />
            {conflicts.map((c) => (
              <p key={c.id} className={`rounded-xl border p-3 text-[13px] ${SEVERITY[c.severity].tone}`}>{c.text}</p>
            ))}
          </>
        )}
      </div>
    </Modal>
  );
}

function Stat({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-950/40 px-3 py-2">
      <p className={`text-xl font-bold ${tone}`}>{value}</p>
      <p className="text-[11px] uppercase tracking-wider text-slate-500">{label}</p>
    </div>
  );
}

function List({ title, items, empty }: { title: string; items: string[]; empty?: string }) {
  return (
    <section>
      <p className="text-[11px] font-semibold uppercase tracking-[0.1em] text-slate-500">{title}</p>
      {items.length
        ? <ul className="mt-1 list-disc space-y-0.5 pl-5 text-[13px] text-slate-300">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
        : <p className="mt-1 text-[13px] text-slate-500">{empty}</p>}
    </section>
  );
}
