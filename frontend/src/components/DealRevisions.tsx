import { useCallback, useEffect, useState } from "react";
import { request } from "../api/client";
import { useIntentRefresh, useWorkspace } from "../workspace";

/** A quote's or order's revisions (REV-...): what changed - and whether it changes the price or how the service is
 * built -, the price impact, the path it takes (Presales, approval, the customer, the order) and where it is. */

type Change = { parameter: string; old: string; new: string; kind: string; affects_price: boolean; affects_provisioning: boolean };
type Step = { key: string; label: string; state: "done" | "current" | "ahead" | "stopped" };
type Revision = {
  id: number;
  number: string;
  source: "quote" | "installation" | "order";
  status: string;
  revision_status_label: string;
  kind: "commercial" | "technical" | "both";
  stage: string;
  stage_label: string;
  strategy: string;
  reason: string;
  quote_label: string | null;
  quote_id: number | null;
  order_id: number | null;
  order_revision: number | null;
  change_opportunity_id: number | null;
  monthly_delta: number;
  one_time_delta: number;
  changes: Change[];
  impact: { why?: string[]; needs_customer?: boolean; needs_presales?: boolean };
  timeline: { at: string; what: string; by: string }[];
  path: Step[];
  can_withdraw: boolean;
};

const KIND: Record<string, string> = { commercial: "Price", technical: "Build", both: "Price & build" };
const SOURCE: Record<string, string> = { quote: "on the quote", installation: "on site", order: "on the order" };

function money(n: number) {
  return `${n > 0 ? "+" : ""}${n.toLocaleString(undefined, { maximumFractionDigits: 2 })}`;
}

function tone(status: string) {
  if (["applied", "accepted"].includes(status)) return "text-emerald-400";
  if (["not_feasible", "rejected", "declined", "withdrawn", "replaced"].includes(status)) return "text-slate-500";
  return "text-amber-400";
}

export default function DealRevisions({ entityType, entityId, onOpenRecord }: {
  entityType: "quote" | "order";
  entityId: number;
  onOpenRecord: (entityType: "quote" | "opportunity" | "order", id: number) => void;
}) {
  const { runIntent } = useWorkspace();
  const [rows, setRows] = useState<Revision[]>([]);
  const [open, setOpen] = useState<number | null>(null);

  const load = useCallback(() => {
    request<Revision[]>(`/api/revisions?${entityType}_id=${entityId}`, { cache: "no-store" })
      .then((r) => {
        setRows(r);
        setOpen((o) => o ?? r.find((x) => ["draft", "presales", "approval", "customer", "scheduled"].includes(x.status))?.id ?? null);
      })
      .catch(() => setRows([]));
  }, [entityType, entityId]);
  useEffect(load, [load]);
  useIntentRefresh(load);

  if (!rows.length) return null;
  return (
    <div>
      <h3 className="mb-2 text-xs font-bold uppercase tracking-wide text-slate-500">Changes to this deal</h3>
      <div className="space-y-1.5">
        {rows.map((r) => (
          <div key={r.id} className="rounded-md bg-slate-950 text-xs">
            <button onClick={() => setOpen(open === r.id ? null : r.id)} className="flex w-full flex-wrap items-center gap-2 px-3 py-2 text-left">
              <span className="font-mono font-semibold text-slate-200">{r.number}</span>
              <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">{KIND[r.kind] ?? r.kind}</span>
              <span className="text-slate-500">{SOURCE[r.source]}</span>
              {r.quote_label && <span className="text-slate-400">{r.quote_label}</span>}
              {(r.monthly_delta !== 0 || r.one_time_delta !== 0) && (
                <span className={r.monthly_delta > 0 || r.one_time_delta > 0 ? "text-amber-300" : "text-emerald-300"}>
                  {r.monthly_delta !== 0 && `${money(r.monthly_delta)}/mo`}
                  {r.monthly_delta !== 0 && r.one_time_delta !== 0 && " · "}
                  {r.one_time_delta !== 0 && `${money(r.one_time_delta)} once`}
                </span>
              )}
              <span className={`ml-auto font-semibold ${tone(r.status)}`}>{r.revision_status_label}</span>
            </button>
            {open === r.id && (
              <div className="space-y-3 border-t border-slate-800 px-3 py-2">
                <ol className="flex flex-wrap items-center gap-1">
                  {r.path.map((s, i) => (
                    <li key={s.key} className="flex items-center gap-1">
                      <span className={`rounded-full px-2 py-0.5 text-[10px] ${
                        s.state === "done" ? "bg-emerald-500/15 text-emerald-300"
                          : s.state === "current" ? "bg-sky-500/20 text-sky-200 ring-1 ring-sky-500/40"
                          : s.state === "stopped" ? "bg-red-500/15 text-red-300" : "bg-slate-800 text-slate-500"}`}>
                        {s.label}
                      </span>
                      {i < r.path.length - 1 && <span className="text-slate-600">›</span>}
                    </li>
                  ))}
                </ol>
                {r.order_id && (
                  <p className="text-slate-400">
                    Raised at <span className="text-slate-200">{r.stage_label}</span>
                    {r.strategy === "after_activation"
                      ? " - the order finishes as ordered; the change is placed on the service once it is live."
                      : " - reconciled into the order in flight" + (r.order_revision ? ` (order revision ${r.order_revision})` : "") + "."}
                  </p>
                )}
                {r.reason && <p className="italic text-slate-400">“{r.reason}”</p>}
                <table className="w-full text-left">
                  <thead className="text-[10px] uppercase text-slate-500">
                    <tr><th className="py-1 font-semibold">What</th><th className="font-semibold">Was</th><th className="font-semibold">Now</th><th className="font-semibold">Affects</th></tr>
                  </thead>
                  <tbody>
                    {r.changes.map((c) => (
                      <tr key={c.parameter} className="border-t border-slate-800/60">
                        <td className="py-1 text-slate-200">{c.parameter}</td>
                        <td className="text-slate-500">{c.old || "—"}</td>
                        <td className="text-slate-200">{c.new || "—"}</td>
                        <td className="text-slate-400">{[c.affects_price && "price", c.affects_provisioning && "build"].filter(Boolean).join(", ") || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {r.impact.why && r.impact.why.length > 0 && (
                  <ul className="list-disc pl-4 text-slate-400">{r.impact.why.map((w) => <li key={w}>{w}</li>)}</ul>
                )}
                <div className="flex flex-wrap gap-2">
                  {r.quote_id && (
                    <button onClick={() => onOpenRecord("quote", r.quote_id!)} className="rounded border border-slate-700 px-2 py-0.5 text-slate-300 hover:bg-slate-800">
                      Open {r.quote_label ?? "the quote version"}
                    </button>
                  )}
                  {r.change_opportunity_id && (
                    <button onClick={() => onOpenRecord("opportunity", r.change_opportunity_id!)} className="rounded border border-slate-700 px-2 py-0.5 text-slate-300 hover:bg-slate-800">
                      Presales opportunity #{r.change_opportunity_id}
                    </button>
                  )}
                  {r.can_withdraw && (
                    <button onClick={() => runIntent("INT-181", { revision_ref: r.number })} className="rounded border border-red-500/40 px-2 py-0.5 text-red-300 hover:bg-red-500/10">
                      Withdraw
                    </button>
                  )}
                </div>
                <ol className="space-y-0.5 border-l border-slate-800 pl-3 text-slate-400">
                  {r.timeline.map((t, i) => (
                    <li key={i}>
                      <span className="text-slate-600">{new Date(t.at + "Z").toLocaleString()}</span> {t.what}
                      {t.by && <span className="text-slate-500"> - {t.by}</span>}
                    </li>
                  ))}
                </ol>
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
