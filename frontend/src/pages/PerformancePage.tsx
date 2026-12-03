import { useCallback, useEffect, useMemo, useState } from "react";
import { errText, piApi, type Payee, type Period, type PiMeta, type Scheme, type SchemeKpi, type Scorecard, type Slab, type Statement } from "../api/gisPerformance";
import { listAssignees } from "../api/client";
import { Drawer } from "../components/ui/Overlay";
import { useIntentRefresh } from "../workspace";
import { BTN, BTN_DANGER, BTN_GO, BTN_PRIMARY, BTN_WARN, Chip, Empty, Field, INPUT, Notice, Panel, Section, Stat, Tabs } from "./fieldservice/ui";

/** Performance Index & Incentives - one index per seller, engineer, partner and vendor, built from the work the platform
 * records (never self-reported), and pay on it: slabs, gates, kickers, clawbacks; a dispute window; maker-checker approval;
 * payroll, GST invoices with TDS and vendor notes. A module of its own (licence "performance_incentives"). */

type Tab = "scorecards" | "statements" | "mine" | "schemes" | "payees";
const RAG: Record<string, "emerald" | "amber" | "red" | "slate"> = { green: "emerald", amber: "amber", red: "red" };
const ST_TONE: Record<string, "slate" | "sky" | "emerald" | "amber" | "red" | "violet"> = {
  draft: "slate", disputed: "amber", in_approval: "sky", approved: "emerald", rejected: "red", paid: "violet",
};
const money = (n: number, cur = "INR") => `${cur === "INR" ? "₹" : cur + " "}${Math.round(n).toLocaleString("en-IN")}`;
const fmt = (v: number | null, unit: string, cur = "INR") =>
  v === null || v === undefined ? "-" : unit === "money" ? money(v, cur) : unit === "pct" ? `${v}%` : unit === "hours" ? `${v} h` : unit === "days" ? `${v} d` : String(v);

export default function PerformancePage({ isAdmin = false }: { isAdmin?: boolean }) {
  const [tab, setTab] = useState<Tab>("scorecards");
  const [meta, setMeta] = useState<PiMeta | null>(null);
  const [schemes, setSchemes] = useState<Scheme[]>([]);
  const [payees, setPayees] = useState<Payee[]>([]);
  const [schemeId, setSchemeId] = useState<number | null>(null);
  const [periods, setPeriods] = useState<Period[]>([]);
  const [periodId, setPeriodId] = useState<number | null>(null);
  const [cards, setCards] = useState<Scorecard[]>([]);
  const [report, setReport] = useState<Statement[]>([]);
  const [open, setOpen] = useState<Scorecard | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const loadBase = useCallback(async () => {
    try {
      const [m, s, p] = await Promise.all([piApi.meta(), piApi.schemes(), piApi.payees()]);
      setMeta(m); setSchemes(s); setPayees(p);
      setSchemeId((cur) => cur ?? s.find((x) => x.active)?.id ?? null);
    } catch (e) {
      setProblem(errText(e));
    }
  }, []);
  const loadPeriod = useCallback(async () => {
    if (!schemeId) return;
    try {
      const ps = await piApi.periods(schemeId, true);
      setPeriods(ps);
      const pid = periodId && ps.some((p) => p.id === periodId) ? periodId : ps[0]?.id ?? null;
      setPeriodId(pid);
      if (pid) {
        const [sc, rep] = await Promise.all([piApi.scorecards(pid), piApi.report(pid)]);
        setCards(sc.scorecards); setReport(rep);
      }
    } catch (e) {
      setProblem(errText(e));
    }
  }, [schemeId, periodId]);
  useEffect(() => { void loadBase(); }, [loadBase]);
  useEffect(() => { void loadPeriod(); }, [loadPeriod]);
  useIntentRefresh(() => { void loadPeriod(); });

  const run = async (what: () => Promise<unknown>, done?: string) => {
    setProblem(null);
    try {
      await what();
      if (done) setNote(done);
      await loadBase();
      await loadPeriod();
      return true;
    } catch (e) {
      setProblem(errText(e));
      return false;
    }
  };

  const scheme = schemes.find((s) => s.id === schemeId) ?? null;
  const period = periods.find((p) => p.id === periodId) ?? null;
  const payable = report.reduce((s, r) => s + r.payable, 0);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-slate-100">🏆 Performance & Incentives</h1>
        <p className="text-sm text-slate-400">One index per seller, engineer, partner and vendor - captured from the transaction, not self-reported - and pay on it.</p>
      </div>
      <Tabs value={tab} onChange={setTab} items={[
        { id: "scorecards", label: "Scorecards", count: cards.length }, { id: "statements", label: "Statements & payout", count: report.length },
        { id: "mine", label: "My performance" },
        ...(isAdmin ? [{ id: "schemes" as Tab, label: "Schemes", count: schemes.length }, { id: "payees" as Tab, label: "Payees", count: payees.length }] : []),
      ]} />
      <Notice text={problem} onClose={() => setProblem(null)} />
      <Notice text={note} tone="emerald" onClose={() => setNote(null)} />
      {meta && !schemes.length && isAdmin && (
        <Panel title="Getting started">
          <p className="text-sm text-slate-300">A scheme says who is measured, on which KPIs, and how they are paid. Start from the deck's set-up and edit it:</p>
          <button type="button" className={`${BTN_PRIMARY} mt-3`} onClick={() => run(async () => {
            const s = await piApi.starter();
            setNote(`Set up: ${s.schemes.join(", ")} - ${s.staff} staff, ${s.field_engineers} field engineer(s), a sample LCO and vendor. Now press “Compute index”.`);
          })}>Quick start</button>
          <p className="mt-2 text-[11px] text-slate-500">Every user becomes a payee (field engineers in the field scheme); sales, service desk and field schemes with the example KPI weights; a sample LCO and installation vendor with this month's report figures - placeholder amounts in INR.</p>
        </Panel>
      )}

      {(tab === "scorecards" || tab === "statements") && (
        <Panel>
          <div className="flex flex-wrap items-end gap-3">
            <Field label="Scheme">
              <select className={INPUT} value={schemeId ?? ""} onChange={(e) => { setSchemeId(Number(e.target.value) || null); setPeriodId(null); }}>
                {!schemes.length && <option value="">No schemes yet</option>}
                {schemes.map((s) => <option key={s.id} value={s.id}>{s.name} · {s.family_label}</option>)}
              </select>
            </Field>
            <Field label="Period">
              <select className={INPUT} value={periodId ?? ""} onChange={(e) => setPeriodId(Number(e.target.value) || null)}>
                {periods.map((p) => <option key={p.id} value={p.id}>{p.label} · {p.status}</option>)}
              </select>
            </Field>
            {period && (
              <div className="flex flex-wrap gap-2">
                {period.status !== "closed" && period.status !== "paid" && (
                  <button type="button" className={BTN_PRIMARY} onClick={() => run(() => piApi.compute(period.id), "Scorecards computed")}>⟳ Compute index</button>
                )}
                {isAdmin && period.status === "computed" && (
                  <button type="button" className={BTN_WARN} onClick={() => run(() => piApi.close(period.id), "Period closed - statements sent to approval")}>🔒 Close period</button>
                )}
                {isAdmin && period.status === "closed" && (
                  <button type="button" className={BTN_GO} onClick={() => run(() => piApi.pay(period.id), "Paid out")}>💸 Pay out</button>
                )}
                {isAdmin && <button type="button" className={BTN} onClick={() => piApi.reportPdf(period.id).catch((e) => setProblem(errText(e)))}>⬇ Report PDF</button>}
                {isAdmin && <button type="button" className={BTN} onClick={() => piApi.payoutXlsx(period.id).catch((e) => setProblem(errText(e)))}>⬇ Payout files</button>}
              </div>
            )}
          </div>
          {period && (
            <p className="mt-2 text-[11px] text-slate-500">
              {period.computed_at ? `Computed ${new Date(period.computed_at).toLocaleString()}` : "Not computed yet"}
              {period.dispute_until && period.status === "computed" ? ` · disputes until ${period.dispute_until}` : ""}
              {scheme ? ` · index floor ${scheme.index_floor} · on-target ${money(scheme.plan_amount, scheme.currency)}` : ""}
            </p>
          )}
        </Panel>
      )}

      {tab === "scorecards" && (
        <>
          <div className="grid gap-3 sm:grid-cols-4">
            <Stat label="Payees" value={cards.length} />
            <Stat label="Average index" value={cards.length ? Math.round(cards.reduce((s, c) => s + c.index, 0) / cards.length) : "-"} />
            <Stat label="Below the floor" value={cards.filter((c) => c.rag === "red").length} tone={cards.some((c) => c.rag === "red") ? "text-red-300" : undefined} />
            <Stat label="Payable" value={money(payable, scheme?.currency)} />
          </div>
          <Section title="Ranking">
            {!cards.length ? <Empty>{schemes.length ? "Compute the index for this period." : isAdmin ? "Set up a scheme and its payees under Schemes." : "No scheme measures you yet."}</Empty> : (
              <table className="w-full text-sm">
                <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
                  <tr><th className="py-1">#</th><th>Payee</th><th>Index</th><th>Achievement</th><th>Forecast</th><th>Trend</th><th className="text-right">Payable</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {cards.map((c) => (
                    <tr key={c.payee.id} className="cursor-pointer border-t border-slate-800 hover:bg-slate-800/40" onClick={() => setOpen(c)}>
                      <td className="py-2 text-slate-500">{c.rank}</td>
                      <td><p className="font-semibold text-slate-100">{c.payee.name}</p><p className="text-[11px] text-slate-500">{c.payee.role_label || c.payee.kind_label}{c.payee.circle ? ` · ${c.payee.circle}` : ""}</p></td>
                      <td><Chip tone={RAG[c.rag] ?? "slate"}>{c.index}</Chip></td>
                      <td className="text-slate-300">{c.achievement_pct}%</td>
                      <td className="text-slate-400">{c.forecast ?? "-"}</td>
                      <td><Spark values={c.trend.map((t) => t.index)} /></td>
                      <td className="text-right text-slate-200">{c.statement ? money(c.statement.payable, c.statement.currency) : "-"}</td>
                      <td>{c.statement && <Chip tone={ST_TONE[c.statement.status] ?? "slate"}>{c.statement.status.replace("_", " ")}</Chip>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Section>
        </>
      )}

      {tab === "statements" && <StatementsTab rows={report} isAdmin={isAdmin} run={run} />}
      {tab === "mine" && <MineTab run={run} />}
      {tab === "schemes" && isAdmin && meta && <SchemesTab meta={meta} schemes={schemes} payees={payees} run={run} />}
      {tab === "payees" && isAdmin && meta && <PayeesTab meta={meta} payees={payees} run={run} />}

      {open && (
        <Drawer onClose={() => setOpen(null)} title={`${open.payee.name} - index ${open.index}`} width="max-w-3xl">
          <ScorecardDetail card={open} currency={scheme?.currency ?? "INR"} isAdmin={isAdmin} run={async (w, d) => { const ok = await run(w, d); setOpen(null); return ok; }} />
        </Drawer>
      )}
    </div>
  );
}

type Run = (what: () => Promise<unknown>, done?: string) => Promise<boolean>;

function Spark({ values }: { values: number[] }) {
  if (values.length < 2) return <span className="text-[11px] text-slate-600">-</span>;
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * 60},${20 - (Math.max(0, Math.min(100, v)) / 100) * 18}`).join(" ");
  return <svg viewBox="0 0 60 22" className="h-5 w-16"><polyline points={pts} fill="none" className="stroke-sky-400" strokeWidth={1.5} /></svg>;
}

function ScorecardDetail({ card, currency, isAdmin, run }: { card: Scorecard; currency: string; isAdmin: boolean; run: Run }) {
  const [shown, setShown] = useState<string | null>(null);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-3 gap-3">
        <Stat label="Index" value={card.index} sub={`rank ${card.rank ?? "-"}`} />
        <Stat label="Achievement" value={`${card.achievement_pct}%`} sub={card.forecast !== null ? `forecast index ${card.forecast}` : undefined} />
        <Stat label="Payable" value={card.statement ? money(card.statement.payable, currency) : "-"} />
      </div>
      <Section title="KPIs - and the records behind each number">
        <div className="space-y-2">
          {card.kpis.map((k) => (
            <div key={k.key} className="rounded-xl border border-slate-800 p-3">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="font-semibold text-slate-100">{k.label}</span>
                <span className="text-[11px] text-slate-500">weight {k.weight}</span>
                <span className="ml-auto text-slate-300">{fmt(k.value, k.unit, currency)} / target {fmt(k.target, k.unit, currency)}</span>
                <Chip tone={k.rag ? RAG[k.rag] : "slate"}>{k.score ?? "no data"}</Chip>
              </div>
              <p className="mt-1 text-[11px] text-slate-500">{k.source}{k.forecast !== null ? ` · forecast to period end ${fmt(k.forecast, k.unit, currency)}` : ""}</p>
              {k.evidence_count > 0 && (
                <button type="button" className="mt-1 text-[11px] text-sky-400" onClick={() => setShown(shown === k.key ? null : k.key)}>
                  {shown === k.key ? "Hide" : "Show"} the {k.evidence_count} record(s)
                </button>
              )}
              {shown === k.key && <ul className="mt-1 max-h-40 list-disc overflow-y-auto pl-5 text-[11px] text-slate-400">{k.evidence.map((e, i) => <li key={i}>{e.label}</li>)}</ul>}
            </div>
          ))}
        </div>
      </Section>
      {card.statement && <StatementBox st={card.statement} isAdmin={isAdmin} run={run} />}
    </div>
  );
}

function StatementBox({ st, isAdmin, run }: { st: Statement; isAdmin: boolean; run: Run }) {
  const [text, setText] = useState("");
  return (
    <Section title={`Statement ${st.number}`} action={<Chip tone={ST_TONE[st.status] ?? "slate"}>{st.status.replace("_", " ")}</Chip>}>
      <div className="space-y-1 text-sm text-slate-300">
        <p>Earned {money(st.earned, st.currency)} · payable <b className="text-slate-100">{money(st.payable, st.currency)}</b> ({st.document})</p>
        <p className="text-xs text-slate-400">{st.explain}</p>
        {st.adjustments.map((a, i) => <p key={i} className={`text-xs ${a.amount < 0 ? "text-red-300" : "text-emerald-300"}`}>{a.amount > 0 ? "+" : ""}{money(a.amount, st.currency)} · {a.label}</p>)}
        {st.dispute_note && <p className="whitespace-pre-line text-xs text-amber-300">Dispute: {st.dispute_note}</p>}
        {st.approvals.map((a) => <p key={a.step} className="text-xs text-slate-400">Step {a.step} · {a.position}: {a.decision} by {a.by_name}{a.note ? ` - ${a.note}` : ""}</p>)}
        {st.status === "in_approval" && <p className="text-xs text-sky-300">Waiting for: {st.approval_chain[st.approvals.length] ?? "an administrator"}</p>}
        {st.payout_ref && <p className="text-xs text-violet-300">Paid · {st.payout_ref}</p>}
      </div>
      {(st.status === "draft" || st.status === "disputed" || st.status === "in_approval") && (
        <div className="mt-3 space-y-2">
          <textarea className={INPUT} rows={2} value={text} onChange={(e) => setText(e.target.value)}
            placeholder={st.status === "draft" ? "What is wrong (to dispute)" : st.status === "disputed" ? "How it was settled" : "Note (optional)"} />
          <div className="flex flex-wrap gap-2">
            {st.status === "draft" && <button type="button" className={BTN_WARN} disabled={text.trim().length < 3} onClick={() => run(() => piApi.dispute(st.id, text), "Dispute raised")}>⚖ Dispute</button>}
            {st.status === "disputed" && isAdmin && <button type="button" className={BTN} disabled={text.trim().length < 3} onClick={() => run(() => piApi.resolve(st.id, text), "Dispute settled")}>Settle</button>}
            {st.status === "in_approval" && (
              <>
                <button type="button" className={BTN_GO} onClick={() => run(() => piApi.decide(st.id, "approve", text), `${st.number} approved`)}>✓ Approve</button>
                <button type="button" className={BTN_DANGER} onClick={() => run(() => piApi.decide(st.id, "reject", text), `${st.number} rejected`)}>✕ Reject</button>
              </>
            )}
          </div>
        </div>
      )}
    </Section>
  );
}

function StatementsTab({ rows, isAdmin, run }: { rows: Statement[]; isAdmin: boolean; run: Run }) {
  const [open, setOpen] = useState<Statement | null>(null);
  return (
    <Section title="Incentivisation report - who earned what, and why">
      {!rows.length ? <Empty>No statements yet - compute the index.</Empty> : (
        <table className="w-full text-sm">
          <thead className="text-left text-[11px] uppercase tracking-wide text-slate-500">
            <tr><th className="py-1">Payee</th><th>Role / type</th><th>Index</th><th>Achievement</th><th className="text-right">Earned</th><th className="text-right">Adjustments</th><th className="text-right">Payable</th><th>Status</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const adj = r.adjustments.reduce((s, a) => s + a.amount, 0);
              return (
                <tr key={r.id} className="cursor-pointer border-t border-slate-800 hover:bg-slate-800/40" onClick={() => setOpen(r)}>
                  <td className="py-2 font-semibold text-slate-100">{r.payee?.name}</td>
                  <td className="text-xs text-slate-400">{r.payee?.role_label || r.payee?.kind_label}</td>
                  <td>{r.index}</td><td>{r.achievement_pct}%</td>
                  <td className="text-right">{money(r.earned, r.currency)}</td>
                  <td className={`text-right ${adj < 0 ? "text-red-300" : adj > 0 ? "text-emerald-300" : "text-slate-500"}`}>{adj ? money(adj, r.currency) : "-"}</td>
                  <td className="text-right font-semibold text-slate-100">{money(r.payable, r.currency)}</td>
                  <td><Chip tone={ST_TONE[r.status] ?? "slate"}>{r.status.replace("_", " ")}</Chip></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
      {open && (
        <Drawer onClose={() => setOpen(null)} title={`${open.number} - ${open.payee?.name}`} width="max-w-2xl">
          <StatementBox st={open} isAdmin={isAdmin} run={async (w, d) => { const ok = await run(w, d); setOpen(null); return ok; }} />
        </Drawer>
      )}
    </Section>
  );
}

function MineTab({ run }: { run: Run }) {
  const [data, setData] = useState<Awaited<ReturnType<typeof piApi.my>> | null>(null);
  useEffect(() => { piApi.my().then(setData).catch(() => setData(null)); }, []);
  if (!data) return <Empty>Loading…</Empty>;
  if (!data.payees.length) return <Empty>You aren't measured by a performance scheme.</Empty>;
  return (
    <div className="space-y-4">
      {data.scores.slice(0, 1).map((s) => (
        <Section key={s.period.id} title={`${s.period.label} - index ${s.index}`} action={s.rank ? <Chip tone="sky">rank {s.rank}</Chip> : undefined}>
          <div className="grid gap-2 sm:grid-cols-2">
            {s.kpis.map((k) => (
              <div key={k.key} className="flex items-center gap-2 rounded-lg border border-slate-800 p-2 text-sm">
                <span className="text-slate-200">{k.label}</span>
                <span className="ml-auto text-xs text-slate-400">{fmt(k.value, k.unit)}</span>
                <Chip tone={k.rag ? RAG[k.rag] : "slate"}>{k.score ?? "-"}</Chip>
              </div>
            ))}
          </div>
        </Section>
      ))}
      {data.statements.map((st) => <StatementBox key={st.id} st={st} isAdmin={false} run={run} />)}
    </div>
  );
}

/* ---------------------------------------------------------------- setup (admins) */

function SchemesTab({ meta, schemes, payees, run }: { meta: PiMeta; schemes: Scheme[]; payees: Payee[]; run: Run }) {
  const [edit, setEdit] = useState<Partial<Scheme> | null>(null);
  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <button type="button" className={BTN_PRIMARY} onClick={() => setEdit({ family: "sales", period: "monthly", plan_amount: 0, index_floor: 70, currency: "INR" })}>＋ New scheme</button>
      </div>
      {!schemes.length && <Empty>A scheme says who is measured, on which KPIs, and how they are paid.</Empty>}
      {schemes.map((s) => (
        <Panel key={s.id} title={`${s.name} · ${s.family_label} · ${s.period}`} action={<button type="button" className={BTN} onClick={() => setEdit(s)}>Edit</button>}>
          <p className="text-xs text-slate-400">{s.kpis.map((k) => `${k.label} ${k.weight}%`).join(" · ")}</p>
          <p className="mt-1 text-xs text-slate-500">On-target {money(s.plan_amount, s.currency)} · floor {s.index_floor} · {s.members.length} payee(s) · approval: {s.approval_chain.join(" → ") || "an administrator"}</p>
        </Panel>
      ))}
      {edit && <SchemeEditor meta={meta} scheme={edit} payees={payees} onClose={() => setEdit(null)} run={run} />}
    </div>
  );
}

function SchemeEditor({ meta, scheme, payees, onClose, run }: { meta: PiMeta; scheme: Partial<Scheme>; payees: Payee[]; onClose: () => void; run: Run }) {
  const [s, setS] = useState<Partial<Scheme>>(scheme);
  const [kpis, setKpis] = useState<SchemeKpi[]>(scheme.kpis ?? (meta.default_kpis[scheme.family ?? "sales"] ?? []).map((k) => ({ ...k, target: meta.kpis.find((m) => m.key === k.key)?.target ?? 1 })));
  const [slabs, setSlabs] = useState<Slab[]>(scheme.slabs ?? meta.default_slabs);
  const [members, setMembers] = useState<number[]>((scheme.members ?? []).map((m) => m.payee_id));
  const family = s.family ?? "sales";
  const payeeKind = family === "partner" ? "partner" : family === "vendor" ? "vendor" : "staff";
  const totalWeight = kpis.reduce((t, k) => t + Number(k.weight || 0), 0);
  const kpiLabel = useMemo(() => Object.fromEntries(meta.kpis.map((k) => [k.key, k])), [meta.kpis]);

  const save = async () => {
    const body = { ...s, kpis: kpis.map((k) => ({ key: k.key, weight: Number(k.weight), target: Number(k.target) })), slabs };
    delete (body as Partial<Scheme>).members;
    const ok = await run(async () => {
      const saved = await piApi.saveScheme(body, scheme.id);
      await piApi.setMembers(saved.id, members.map((payee_id) => ({ payee_id })));
    }, "Scheme saved");
    if (ok) onClose();
  };
  return (
    <Drawer onClose={onClose} title={scheme.id ? `Edit ${scheme.name}` : "New scheme"} width="max-w-3xl">
      <div className="space-y-4">
        <div className="grid gap-2 sm:grid-cols-3">
          <Field label="Name"><input className={INPUT} value={s.name ?? ""} onChange={(e) => setS({ ...s, name: e.target.value })} /></Field>
          <Field label="Who is measured">
            <select className={INPUT} value={family} disabled={!!scheme.id} onChange={(e) => {
              setS({ ...s, family: e.target.value });
              setKpis((meta.default_kpis[e.target.value] ?? []).map((k) => ({ ...k, target: kpiLabel[k.key]?.target ?? 1 })));
              setMembers([]);
            }}>
              {Object.entries(meta.families).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          <Field label="Period">
            <select className={INPUT} value={s.period ?? "monthly"} onChange={(e) => setS({ ...s, period: e.target.value })}>
              {meta.periods.map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
          </Field>
        </div>
        <Section title={`KPIs (weights total ${totalWeight})`}>
          {kpis.map((k, i) => (
            <div key={i} className="mb-1 grid grid-cols-[1fr_5rem_7rem_2rem] items-center gap-2 text-sm">
              <select className={INPUT} value={k.key} onChange={(e) => setKpis(kpis.map((x, j) => j === i ? { ...x, key: e.target.value, target: kpiLabel[e.target.value]?.target ?? 1 } : x))}>
                {meta.kpis.map((m) => <option key={m.key} value={m.key}>{m.label}{m.computed ? "" : " (recorded)"}</option>)}
              </select>
              <input type="number" className={INPUT} value={k.weight} onChange={(e) => setKpis(kpis.map((x, j) => j === i ? { ...x, weight: Number(e.target.value) } : x))} title="Weight" />
              <input type="number" className={INPUT} value={k.target} onChange={(e) => setKpis(kpis.map((x, j) => j === i ? { ...x, target: Number(e.target.value) } : x))} title={`Target (${kpiLabel[k.key]?.unit})`} />
              <button type="button" className={BTN_DANGER} onClick={() => setKpis(kpis.filter((_, j) => j !== i))}>✕</button>
            </div>
          ))}
          <button type="button" className={BTN} onClick={() => setKpis([...kpis, { key: meta.kpis[0].key, weight: 10, target: meta.kpis[0].target }])}>＋ KPI</button>
        </Section>
        <Section title="Incentive plan">
          <div className="grid gap-2 sm:grid-cols-4">
            <Field label={`On-target amount (${s.currency ?? "INR"})`}><input type="number" className={INPUT} value={s.plan_amount ?? 0} onChange={(e) => setS({ ...s, plan_amount: Number(e.target.value) })} /></Field>
            <Field label="Index floor (gate)"><input type="number" className={INPUT} value={s.index_floor ?? 70} onChange={(e) => setS({ ...s, index_floor: Number(e.target.value) })} /></Field>
            <Field label="Achievement from">
              <select className={INPUT} value={s.achievement_kpi ?? ""} onChange={(e) => setS({ ...s, achievement_kpi: e.target.value })}>
                <option value="">the index</option>
                {kpis.map((k) => <option key={k.key} value={k.key}>{kpiLabel[k.key]?.label}</option>)}
              </select>
            </Field>
            <Field label="Cap (×)"><input type="number" step="0.05" className={INPUT} value={s.cap_multiplier ?? 1.5} onChange={(e) => setS({ ...s, cap_multiplier: Number(e.target.value) })} /></Field>
          </div>
          <p className="mt-2 text-[11px] uppercase tracking-wide text-slate-500">Payout slabs (achievement %)</p>
          {slabs.map((sl, i) => (
            <div key={i} className="mb-1 grid grid-cols-[5rem_5rem_9rem_5rem_2rem] items-center gap-2">
              <input type="number" className={INPUT} value={sl.from} onChange={(e) => setSlabs(slabs.map((x, j) => j === i ? { ...x, from: Number(e.target.value) } : x))} />
              <input type="number" className={INPUT} value={sl.to ?? ""} placeholder="∞" onChange={(e) => setSlabs(slabs.map((x, j) => j === i ? { ...x, to: e.target.value === "" ? null : Number(e.target.value) } : x))} />
              <select className={INPUT} value={sl.mode} onChange={(e) => setSlabs(slabs.map((x, j) => j === i ? { ...x, mode: e.target.value as Slab["mode"] } : x))}>
                <option value="none">No payout</option><option value="pro_rata">Pro-rata</option><option value="multiplier">Multiplier</option>
              </select>
              <input type="number" step="0.05" className={INPUT} disabled={sl.mode !== "multiplier"} value={sl.multiplier ?? 1} onChange={(e) => setSlabs(slabs.map((x, j) => j === i ? { ...x, multiplier: Number(e.target.value) } : x))} />
              <button type="button" className={BTN_DANGER} onClick={() => setSlabs(slabs.filter((_, j) => j !== i))}>✕</button>
            </div>
          ))}
          <button type="button" className={BTN} onClick={() => setSlabs([...slabs, { from: 0, to: null, mode: "pro_rata" }])}>＋ Slab</button>
          <div className="mt-3 grid gap-2 sm:grid-cols-5">
            <Field label="Cost of sale deducted (%)" hint="of the payee's lead costs - time, travel, expenses">
              <input type="number" min={0} max={100} className={INPUT} value={s.cost_of_sale_pct ?? 0} onChange={(e) => setS({ ...s, cost_of_sale_pct: Number(e.target.value) })} />
            </Field>
            <Field label="Clawback lock-in (days)"><input type="number" className={INPUT} value={s.clawback_lock_in_days ?? 180} onChange={(e) => setS({ ...s, clawback_lock_in_days: Number(e.target.value) })} /></Field>
            <Field label="Unpaid after (days)"><input type="number" className={INPUT} value={s.clawback_unpaid_days ?? 90} onChange={(e) => setS({ ...s, clawback_unpaid_days: Number(e.target.value) })} /></Field>
            <Field label="SLA offset / breach"><input type="number" className={INPUT} value={s.sla_offset_per_breach ?? 0} onChange={(e) => setS({ ...s, sla_offset_per_breach: Number(e.target.value) })} /></Field>
            <Field label="Dispute window (days)"><input type="number" className={INPUT} value={s.dispute_days ?? 5} onChange={(e) => setS({ ...s, dispute_days: Number(e.target.value) })} /></Field>
          </div>
          <Field label="Kickers - one per line: name | keywords | amount" className="mt-2" hint="e.g. SD-WAN | sd-wan, sdwan | 2000 - added for each order of a matching product">
            <textarea className={INPUT} rows={2} value={(s.kickers ?? []).map((k) => `${k.name} | ${k.keywords} | ${k.amount ?? 0}`).join("\n")}
              onChange={(e) => setS({ ...s, kickers: e.target.value.split("\n").map((l) => l.split("|").map((x) => x.trim())).filter((p) => p[0]).map(([name, keywords, amount]) => ({ name, keywords: keywords ?? name, amount: Number(amount) || 0 })) })} />
          </Field>
          <Field label="Approval chain - positions in order (maker-checker)" className="mt-2" hint="Blank: any administrator other than the one who closed the period">
            <input className={INPUT} value={(s.approval_chain ?? []).join(", ")} onChange={(e) => setS({ ...s, approval_chain: e.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} placeholder="Regional Sales Head, Finance Controller" />
          </Field>
          {payeeKind === "partner" && (
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              <Field label="GST %"><input type="number" className={INPUT} value={s.gst_pct ?? 18} onChange={(e) => setS({ ...s, gst_pct: Number(e.target.value) })} /></Field>
              <Field label="TDS %"><input type="number" className={INPUT} value={s.tds_pct ?? 2} onChange={(e) => setS({ ...s, tds_pct: Number(e.target.value) })} /></Field>
            </div>
          )}
        </Section>
        <Section title={`Payees (${members.length})`}>
          <div className="grid max-h-48 gap-1 overflow-y-auto sm:grid-cols-2">
            {payees.filter((p) => p.kind === payeeKind).map((p) => (
              <label key={p.id} className="flex items-center gap-2 text-sm text-slate-300">
                <input type="checkbox" checked={members.includes(p.id)} onChange={(e) => setMembers(e.target.checked ? [...members, p.id] : members.filter((x) => x !== p.id))} />
                {p.name} <span className="text-[11px] text-slate-500">{p.role_label}</span>
              </label>
            ))}
            {!payees.some((p) => p.kind === payeeKind) && <Empty>Add {payeeKind === "staff" ? "staff" : payeeKind + "s"} under Payees first.</Empty>}
          </div>
        </Section>
        <div className="flex gap-2">
          <button type="button" className={BTN_PRIMARY} disabled={!totalWeight} onClick={save}>Save scheme</button>
          <button type="button" className={BTN} onClick={onClose}>Cancel</button>
        </div>
      </div>
    </Drawer>
  );
}

function PayeesTab({ meta, payees, run }: { meta: PiMeta; payees: Payee[]; run: Run }) {
  const [form, setForm] = useState<Partial<Payee>>({ kind: "staff" });
  const [users, setUsers] = useState<{ id: number; name: string }[]>([]);
  useEffect(() => {
    listAssignees().then((a) => setUsers((a.users ?? []).map((u: { id: number; name: string }) => ({ id: u.id, name: u.name })))).catch(() => setUsers([]));
  }, []);
  return (
    <div className="space-y-4">
      <Section title="Add a payee">
        <div className="grid gap-2 sm:grid-cols-4">
          <Field label="Kind">
            <select className={INPUT} value={form.kind} onChange={(e) => setForm({ kind: e.target.value })}>
              {Object.entries(meta.payee_kinds).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </Field>
          {form.kind === "staff" ? (
            <Field label="User">
              <select className={INPUT} value={form.user_id ?? ""} onChange={(e) => setForm({ ...form, user_id: Number(e.target.value) || null })}>
                <option value="">Pick a user</option>
                {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
              </select>
            </Field>
          ) : <Field label="Name"><input className={INPUT} value={form.name ?? ""} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>}
          <Field label="Role / tier"><input className={INPUT} value={form.role_label ?? ""} onChange={(e) => setForm({ ...form, role_label: e.target.value })} placeholder="Key-account manager · LCO Tier 2" /></Field>
          <Field label="Circle"><input className={INPUT} value={form.circle ?? ""} onChange={(e) => setForm({ ...form, circle: e.target.value })} /></Field>
          {form.kind === "staff"
            ? <Field label="Employee code (payroll)"><input className={INPUT} value={form.employee_code ?? ""} onChange={(e) => setForm({ ...form, employee_code: e.target.value })} /></Field>
            : (
              <>
                <Field label="GSTIN"><input className={INPUT} value={form.gstin ?? ""} onChange={(e) => setForm({ ...form, gstin: e.target.value })} /></Field>
                <Field label="PAN"><input className={INPUT} value={form.pan ?? ""} onChange={(e) => setForm({ ...form, pan: e.target.value })} /></Field>
              </>
            )}
        </div>
        <button type="button" className={`${BTN_PRIMARY} mt-2`} onClick={async () => { if (await run(() => piApi.savePayee(form), "Payee added")) setForm({ kind: form.kind }); }}>Add payee</button>
      </Section>
      <Section title="Payees" count={payees.length}>
        <table className="w-full text-sm">
          <tbody>
            {payees.map((p) => (
              <tr key={p.id} className="border-t border-slate-800">
                <td className="py-2 font-semibold text-slate-100">{p.name}</td><td><Chip>{p.kind_label}</Chip></td>
                <td className="text-xs text-slate-400">{p.role_label} {p.circle && `· ${p.circle}`}</td>
                <td className="text-xs text-slate-500">{p.employee_code || p.gstin}</td>
                <td className="text-right">
                  <button type="button" className={BTN} onClick={() => run(() => piApi.savePayee({ active: !p.active }, p.id), p.active ? "Switched off" : "Switched on")}>{p.active ? "Switch off" : "Switch on"}</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
    </div>
  );
}
