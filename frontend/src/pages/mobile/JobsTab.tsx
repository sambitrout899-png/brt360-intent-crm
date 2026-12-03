import { useCallback, useEffect, useState } from "react";
import { Drawer } from "../../components/ui/Overlay";
import NetworkAttributes from "../fieldservice/NetworkAttributes";
import { here, mApi, recall, reason, remember, submit } from "./api";
import type { JobCard, JobDay, JobDetail } from "./api";
import { Actions, CARD, Chips, clock, dayLabel, FIELD, GO, Label, Note, Pill, PRIMARY, QUIET } from "./ui";

type Notify = (text: string, tone?: "emerald" | "amber" | "red") => void;
type Stage = JobCard["stage"];

const STAGE: Record<Stage, { label: string; tone: "slate" | "sky" | "amber" | "emerald" }> = {
  planned: { label: "To do", tone: "slate" }, on_the_way: { label: "On the way", tone: "sky" }, on_site: { label: "On site", tone: "amber" },
  done: { label: "Done", tone: "emerald" },
};
const RESOLUTIONS = ["Fixed", "Device replaced", "Configured", "Installed", "Customer not available", "Needs another visit"];
const EXPENSES = [{ value: "travel", label: "Fuel / travel" }, { value: "parking", label: "Parking" }, { value: "toll", label: "Toll" }, { value: "meal", label: "Meal" }, { value: "other", label: "Other" }];

/** A field delivery agent's day: today's jobs in order (anything overdue first), what's next, what's done. */
export default function JobsTab({ notify }: { notify: Notify }) {
  const [day, setDay] = useState<JobDay | null>(() => recall<JobDay>("jobs"));
  const [open, setOpen] = useState<JobCard | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(() => {
    mApi.jobs()
      .then((d) => {
        setDay(d);
        remember("jobs", d);
        setProblem(null);
      })
      .catch((e) => setProblem(navigator.onLine ? reason(e) : null));
  }, []);
  useEffect(load, [load]);

  const now = day?.today.find((j) => j.stage === "on_the_way" || j.stage === "on_site");
  const rest = (day?.today ?? []).filter((j) => j !== now);
  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between px-1">
        <p className="text-sm text-slate-400">{day ? `${day.today.length} job${day.today.length === 1 ? "" : "s"} today · ${day.done.length} done` : "Loading…"}</p>
        <button type="button" className="min-h-10 rounded-full border border-slate-700 px-3 text-xs font-semibold text-slate-300" onClick={load}>↻ Refresh</button>
      </div>
      {problem && <Note tone="red" onClose={() => setProblem(null)}>{problem}</Note>}

      {now && (
        <button type="button" onClick={() => setOpen(now)} className="w-full rounded-2xl border border-amber-500/40 bg-amber-500/10 p-4 text-left">
          <p className="text-xs font-semibold uppercase tracking-wider text-amber-300">Now · {STAGE[now.stage].label}</p>
          <p className="mt-1 text-lg font-bold text-slate-100">{now.subject}</p>
          <p className="text-sm text-slate-300">{[now.party_name, now.address].filter(Boolean).join(" · ")}</p>
        </button>
      )}

      <section className="space-y-2" aria-label="Today">
        {rest.length === 0 && !now ? (
          <p className="rounded-2xl border border-dashed border-slate-800 px-4 py-10 text-center text-sm text-slate-500">{day ? "No jobs today." : ""}</p>
        ) : rest.map((j) => <JobRow key={j.id} job={j} onOpen={() => setOpen(j)} />)}
      </section>

      {(day?.upcoming.length ?? 0) > 0 && (
        <section className="space-y-2" aria-label="Coming up">
          <p className="px-1 text-xs font-semibold uppercase tracking-wider text-slate-500">Coming up</p>
          {day!.upcoming.map((j) => <JobRow key={j.id} job={j} onOpen={() => setOpen(j)} upcoming />)}
        </section>
      )}
      {(day?.done.length ?? 0) > 0 && (
        <section className="space-y-2" aria-label="Done today">
          <p className="px-1 text-xs font-semibold uppercase tracking-wider text-slate-500">Done today</p>
          {day!.done.map((j) => <JobRow key={j.id} job={j} onOpen={() => setOpen(j)} />)}
        </section>
      )}

      {open && <JobSheet card={open} onClose={() => { setOpen(null); load(); }} notify={notify} />}
    </div>
  );
}

function JobRow({ job, onOpen, upcoming }: { job: JobCard; onOpen: () => void; upcoming?: boolean }) {
  const s = STAGE[job.stage];
  return (
    <button type="button" onClick={onOpen} className={`${CARD} flex w-full items-center gap-3 px-4 py-3 text-left active:bg-slate-800/60`}>
      <div className="w-14 shrink-0 text-center">
        <p className="text-base font-bold tabular-nums text-slate-100">{clock(job.planned_start)}</p>
        <p className="text-[11px] text-slate-500">{upcoming ? dayLabel(job.planned_start) : job.late ? "late" : ""}</p>
      </div>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[15px] font-semibold text-slate-100">{job.subject}</p>
        <p className="truncate text-xs text-slate-400">{[job.party_name, job.address].filter(Boolean).join(" · ") || "—"}</p>
        {job.steps_total > 0 && <p className="text-[11px] text-slate-500">{job.steps_done}/{job.steps_total} steps</p>}
      </div>
      <Pill tone={job.late && job.stage !== "done" ? "red" : s.tone}>{s.label}</Pill>
    </button>
  );
}

/* ------------------------------------------------------------------ one job */

function JobSheet({ card, onClose, notify }: { card: JobCard; onClose: () => void; notify: Notify }) {
  const [job, setJob] = useState<JobDetail | null>(null);
  const [stage, setStage] = useState<Stage>(card.stage);
  const [steps, setSteps] = useState<{ text: string; done: boolean }[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [finishing, setFinishing] = useState(false);

  const load = useCallback(() => {
    mApi.job(card.id).then((j) => {
      setJob(j);
      setStage(j.stage);
      setSteps(j.steps ?? []);
      remember(`job-${card.id}`, j);
    }).catch((e) => {
      const kept = recall<JobDetail>(`job-${card.id}`);
      if (kept) {
        setJob(kept);
        setSteps(kept.steps ?? []);
      } else setProblem(reason(e));
    });
  }, [card.id]);
  useEffect(load, [load]);

  /** Every change: the phone's position added where it matters, sent (or queued), then the job read again. */
  const run = async (what: string, kind: string, data: Record<string, unknown>, label: string, located = false): Promise<boolean> => {
    setBusy(what);
    setProblem(null);
    try {
      const pos = located ? await here() : null;
      const out = await submit(kind, { activity_id: card.id, ...data, ...(pos ?? {}) }, `${label} · ${card.subject}`);
      if (out.queued) notify(String(out.message), "amber");
      else if (out.warning) notify(String(out.warning), "amber");
      else if (out.message) notify(String(out.message));
      if (!out.queued) load();
      return true;
    } catch (e) {
      setProblem(reason(e));
      return false;
    } finally {
      setBusy(null);
    }
  };

  const move = async (to: "en_route" | "on_site") => {
    if (await run(to, "job.status", { status: to }, to === "en_route" ? "On my way" : "Arrived", true)) setStage(to === "en_route" ? "on_the_way" : "on_site");
  };
  const tick = (i: number) => {
    const next = steps.map((s, j) => (j === i ? { ...s, done: !s.done } : s));
    setSteps(next);
    void run(`step-${i}`, "job.step", { text: steps[i].text, done: next[i].done }, `Step ${next[i].done ? "done" : "undone"}`);
  };

  const done = stage === "done";
  const s = STAGE[stage];
  return (
    <Drawer onClose={onClose} busy={!!busy} title={card.subject} width="max-w-xl"
      subtitle={<span className="flex flex-wrap items-center gap-2"><Pill tone={s.tone}>{s.label}</Pill>{clock(card.planned_start)} · {card.priority_label}</span>}
      footer={done ? undefined : stage === "planned" ? (
        <button type="button" className={PRIMARY} disabled={!!busy} onClick={() => move("en_route")}>{busy === "en_route" ? "Saving…" : "🚐 On my way"}</button>
      ) : stage === "on_the_way" ? (
        <button type="button" className={GO} disabled={!!busy} onClick={() => move("on_site")}>{busy === "on_site" ? "Finding where you are…" : "📍 I've arrived"}</button>
      ) : (
        <button type="button" className={GO} disabled={!!busy} onClick={() => setFinishing(true)}>✓ Finish the job</button>
      )}>
      <div className="space-y-5">
        <div className="space-y-1">
          <p className="text-[15px] font-semibold text-slate-100">{card.party_name ?? "—"}</p>
          {card.address && <p className="text-sm text-slate-400">📍 {card.address}</p>}
          {card.asset_label && <p className="text-sm text-slate-400">🔧 {card.asset_label}</p>}
        </div>
        <Actions phone={job?.phone ?? card.phone} lat={job?.site?.lat} lon={job?.site?.lon} address={card.address} />
        {problem && <Note tone="red" onClose={() => setProblem(null)}>{problem}</Note>}
        {(job?.description || job?.instructions) && (
          <div className="rounded-2xl bg-slate-900/70 px-4 py-3 text-sm text-slate-300">
            {job?.description && <p>{job.description}</p>}
            {job?.instructions && <p className="mt-1 text-xs text-slate-400">{job.instructions}</p>}
          </div>
        )}

        {steps.length > 0 && (
          <section aria-label="Steps">
            <p className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Steps · {steps.filter((x) => x.done).length}/{steps.length}</p>
            <ul className="space-y-1.5">
              {steps.map((st, i) => (
                <li key={i}>
                  <label className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/40 px-3.5">
                    <input type="checkbox" className="h-6 w-6 shrink-0 accent-emerald-500" checked={st.done} disabled={done} onChange={() => tick(i)} />
                    <span className={`text-sm ${st.done ? "text-slate-500 line-through" : "text-slate-200"}`}>{st.text}</span>
                  </label>
                </li>
              ))}
            </ul>
          </section>
        )}

        {job && job.kind === "installation" && job.order_id && !done && (
          <NetworkAttributes workOrderId={job.work_order_id} editable={stage === "on_site"} onSaved={load} />
        )}

        {job && !job.closes && stage === "on_site" && <PartsAndCosts job={job} run={run} busy={busy} />}

        {done && job && (
          <Note tone="emerald">
            Closed{job.resolution_code ? ` · ${job.resolution_code}` : ""}{job.signature ? ` · signed by ${job.signature}` : ""}
          </Note>
        )}
        {job && (job.parts.length > 0 || job.expenses.length > 0) && (
          <div className="text-xs text-slate-400">
            {job.parts.map((p) => <p key={`p${p.id}`}>{p.direction === "install" ? "＋" : "－"} {p.quantity} × {p.product_name}</p>)}
            {job.expenses.map((x) => <p key={`x${x.id}`}>₹ {x.amount} · {x.kind}</p>)}
          </div>
        )}
      </div>
      {finishing && job && <Finish job={job} steps={steps} onClose={() => setFinishing(false)} onDone={(ok) => { setFinishing(false); if (ok) { setStage("done"); onClose(); } }} run={run} />}
    </Drawer>
  );
}

type Run = (what: string, kind: string, data: Record<string, unknown>, label: string, located?: boolean) => Promise<boolean>;

function PartsAndCosts({ job, run, busy }: { job: JobDetail; run: Run; busy: string | null }) {
  const [part, setPart] = useState("");
  const [qty, setQty] = useState(1);
  const [serial, setSerial] = useState("");
  const [kind, setKind] = useState("travel");
  const [amount, setAmount] = useState("");
  const planned = (job.items ?? []).filter((i) => !i.tool).map((i) => i.product);
  const suggestions = [...new Set([...planned, ...job.trunk.map((t) => t.product_name)])];

  return (
    <section className="space-y-4 rounded-2xl border border-slate-800 bg-slate-950/30 p-4" aria-label="Parts and expenses">
      <div className="space-y-2">
        <p className="text-sm font-semibold text-slate-200">Part used</p>
        {planned.length > 0 && <Chips label="Planned parts" options={planned.map((p) => ({ value: p, label: p }))} value={part || null} onChange={setPart} />}
        <input className={FIELD} list={`m-trunk-${job.id}`} value={part} onChange={(e) => setPart(e.target.value)} placeholder="From your trunk…" />
        <datalist id={`m-trunk-${job.id}`}>{suggestions.map((p) => <option key={p} value={p} />)}</datalist>
        <div className="grid grid-cols-[6rem_1fr] gap-2">
          <input className={FIELD} type="number" inputMode="numeric" min={1} value={qty} onChange={(e) => setQty(Math.max(1, Number(e.target.value) || 1))} aria-label="Quantity" />
          <input className={FIELD} value={serial} onChange={(e) => setSerial(e.target.value)} placeholder="Serial no. (optional)" aria-label="Serial number" />
        </div>
        <button type="button" className={QUIET} disabled={!part.trim() || !!busy}
          onClick={async () => { if (await run("part", "job.part", { product_name: part.trim(), quantity: qty, serial_number: serial.trim() }, `Part ${part.trim()}`)) { setPart(""); setSerial(""); setQty(1); } }}>
          {busy === "part" ? "Saving…" : "＋ Add part"}
        </button>
      </div>
      <div className="space-y-2 border-t border-slate-800 pt-4">
        <p className="text-sm font-semibold text-slate-200">Expense</p>
        <Chips label="Expense type" options={EXPENSES} value={kind} onChange={setKind} />
        <div className="grid grid-cols-[1fr_auto] gap-2">
          <input className={FIELD} type="number" inputMode="decimal" min={0} value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="Amount ₹" aria-label="Amount" />
          <button type="button" className="min-h-12 rounded-xl border border-slate-700 px-5 text-sm font-semibold text-slate-200 disabled:opacity-40" disabled={!Number(amount) || !!busy}
            onClick={async () => { if (await run("expense", "job.expense", { kind, amount: Number(amount) }, `Expense ₹${amount}`)) setAmount(""); }}>
            {busy === "expense" ? "…" : "Add"}
          </button>
        </div>
      </div>
    </section>
  );
}

function Finish({ job, steps, onClose, onDone, run }: { job: JobDetail; steps: { done: boolean }[]; onClose: () => void; onDone: (ok: boolean) => void; run: Run }) {
  const [resolution, setResolution] = useState("");
  const [notes, setNotes] = useState("");
  const [signature, setSignature] = useState("");
  const [docRef, setDocRef] = useState("");
  const [busy, setBusy] = useState(false);
  const open = steps.filter((s) => !s.done).length;
  const need = job.closes === "INT-27" ? !signature.trim() : !job.closes ? !resolution : false;

  const finish = async () => {
    setBusy(true);
    const ok = await run("finish", "job.finish", { resolution_code: resolution, notes, signature, document_ref: docRef }, "Job finished", true);
    setBusy(false);
    onDone(ok);
  };
  return (
    <Drawer onClose={onClose} busy={busy} stacked title="Finish the job" subtitle={job.subject} width="max-w-xl"
      footer={<button type="button" className={GO} disabled={busy || need} onClick={finish}>{busy ? "Closing…" : "✓ Close the job"}</button>}>
      <div className="space-y-4">
        {open > 0 && <Note tone="amber">{open} step{open === 1 ? " is" : "s are"} not ticked.</Note>}
        {job.closes === "INT-26" && (
          <>
            <Note>Closing the installation activates the service and raises the connectivity test. The network attributes must be saved first.</Note>
            <label className="block">
              <Label hint="optional">Technical details</Label>
              <textarea className={`${FIELD} min-h-24 py-2.5`} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="e.g. ONT serial, port, light level" />
            </label>
          </>
        )}
        {job.closes === "INT-27" && (
          <label className="block">
            <Label>Customer who accepted the tested service</Label>
            <input className={FIELD} value={signature} onChange={(e) => setSignature(e.target.value)} placeholder="Full name" autoComplete="off" />
          </label>
        )}
        {job.closes === "INT-28" && (
          <label className="block">
            <Label hint="optional">Acceptance letter reference</Label>
            <input className={FIELD} value={docRef} onChange={(e) => setDocRef(e.target.value)} placeholder="e.g. AL-2026-0143" />
          </label>
        )}
        {!job.closes && (
          <>
            <div>
              <Label>Outcome</Label>
              <Chips label="Outcome" options={RESOLUTIONS.map((r) => ({ value: r, label: r }))} value={resolution || null} onChange={setResolution} />
            </div>
            <label className="block">
              <Label hint="optional">Notes</Label>
              <textarea className={`${FIELD} min-h-20 py-2.5`} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </label>
            <label className="block">
              <Label hint="optional">Signed by</Label>
              <input className={FIELD} value={signature} onChange={(e) => setSignature(e.target.value)} placeholder="Customer's name" autoComplete="off" />
            </label>
          </>
        )}
      </div>
    </Drawer>
  );
}
