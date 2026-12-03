import { useWorkspace } from "../../workspace";
import { BTN_PRIMARY, CARD, Chip } from "../../pages/fieldservice/ui";
import { fmtWhen, money } from "../../pages/fieldservice/style";
import PresalesNetwork from "../PresalesNetwork";
import NumberChoices from "./NumberChoices";

/* A consumer order's journey (backend crm_core/b2c_journey.py; stages and eTOM elements in app/etom.py): where the order
   is, what was done, what was reserved, and the one step to run next. */

export interface JourneyStage {
  key: string;
  label: string;
  etom: string;
  intent: string | null;
  status: "done" | "current" | "upcoming" | "skipped";
  note: string;
  at: string | null;
}
export interface Journey {
  order_id: number;
  service_type: string;
  payment_type: string;
  sim_type: string;
  channel: string | null;
  stage: string;
  stages: JourneyStage[];
  next: { code: string; label: string; entities: Record<string, unknown> } | null;
  selection: {
    msisdn?: string; iccid?: string; imsi?: string; sim?: string; resources?: { type?: string; identifier?: string }[]; location?: string; note?: string;
    number_class?: string; number_pattern?: string; number_charge?: number;
  };
  advance_due: number;
  advance_paid: number;
  shipping: string;
  shipping_detail: { carrier?: string; tracking_number?: string; address?: string };
  approval_waiting_for: string | null;
  process: string;
}

const DOT: Record<JourneyStage["status"], string> = {
  done: "bg-emerald-500 border-emerald-500",
  current: "bg-sky-500 border-sky-400 ring-4 ring-sky-500/20",
  upcoming: "bg-transparent border-slate-600",
  skipped: "bg-transparent border-slate-700 border-dashed",
};

export default function ConsumerJourney({ journey }: { journey: Journey }) {
  const { runIntent, canRun } = useWorkspace();
  const j = journey;
  const kind = `${j.service_type === "mobile" ? "Mobile" : "Fixed line"} · ${j.payment_type}${j.service_type === "mobile" && j.sim_type ? ` · ${j.sim_type === "esim" ? "eSIM" : "physical SIM"}` : ""}`;
  return (
    <section className={`${CARD} space-y-3 p-4`} aria-label="Consumer order journey">
      <div className="flex flex-wrap items-center gap-2">
        <p className="min-w-0 flex-1 text-sm font-semibold text-slate-100">Consumer order journey</p>
        <Chip tone="violet">{kind}</Chip>
        <span className="text-[11px] text-slate-500">eTOM Order Handling · process {j.process}</span>
      </div>

      <ol className="space-y-2">
        {j.stages.map((s) => (
          <li key={s.key} className={`flex gap-3 ${s.status === "skipped" ? "opacity-50" : ""}`}>
            <span className={`mt-1 h-3 w-3 shrink-0 rounded-full border-2 ${DOT[s.status]}`} aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="flex flex-wrap items-center gap-x-2 text-sm">
                <span className={s.status === "current" ? "font-semibold text-sky-200" : s.status === "done" ? "text-slate-200" : "text-slate-400"}>{s.label}</span>
                {s.status === "skipped" && <span className="text-[11px] text-slate-500">not needed</span>}
                {s.status === "current" && <span className="text-[11px] font-semibold text-sky-300">now</span>}
              </p>
              <p className="text-[11px] text-slate-500">{s.etom}</p>
              {s.note && <p className="text-xs text-slate-400">{s.note}{s.at ? ` · ${fmtWhen(s.at)}` : ""}</p>}
            </div>
          </li>
        ))}
      </ol>

      {j.service_type !== "mobile" && ["feasibility", "reserve"].includes(j.stage) && (
        // a fixed line: the site, the location serving it and each network resource - as Presales sees a B2B deal
        <div className="rounded-lg border border-slate-800 p-3">
          <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Network at the site</p>
          <PresalesNetwork orderId={j.order_id} />
        </div>
      )}

      {j.service_type === "mobile" && ["feasibility", "reserve"].includes(j.stage) && (
        // number feasibility: vanity (by tier, one-time charge) and standard numbers - reserve one; no site, no installation
        <NumberChoices orderId={j.order_id} onReserve={(msisdn) => runIntent("INT-162", { order_id: j.order_id, msisdn })}
          blockedReason={j.stage !== "reserve" ? "Run Number feasibility first - then reserve the number you selected"
            : !canRun("INT-162") ? "You can't reserve numbers - ask someone who can" : undefined} />
      )}

      {(j.selection.msisdn || j.selection.iccid || j.selection.resources?.length) && (
        <div className="rounded-lg border border-slate-800 bg-slate-950/40 px-3 py-2 text-xs text-slate-300">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Reserved</p>
          {j.selection.msisdn && (
            <p>
              Number (MSISDN): <span className="font-mono">{j.selection.msisdn}</span>
              {j.selection.number_charge
                ? ` · ${(j.selection.number_class ?? "").replace(/^./, (c) => c.toUpperCase())} vanity (${j.selection.number_pattern}) · ${money(j.selection.number_charge)} one-time`
                : j.selection.number_class ? " · standard" : ""}
            </p>
          )}
          {j.selection.iccid && <p>SIM (ICCID): <span className="font-mono">{j.selection.iccid}</span>{j.selection.imsi ? <> · IMSI <span className="font-mono">{j.selection.imsi}</span></> : null}</p>}
          {j.selection.sim && <p>{j.selection.sim}</p>}
          {j.selection.resources?.map((r, i) => <p key={i}>{r.type}: <span className="font-mono">{r.identifier}</span></p>)}
          {j.selection.location && <p>At {j.selection.location}</p>}
        </div>
      )}
      {j.payment_type === "prepaid" && j.advance_due > 0 && (
        <p className="text-xs text-slate-400">Advance: {money(j.advance_paid)} paid of {money(j.advance_due)}</p>
      )}
      {j.shipping_detail.tracking_number && (
        <p className="text-xs text-slate-400">SIM shipped by {j.shipping_detail.carrier} · {j.shipping_detail.tracking_number}</p>
      )}
      {j.approval_waiting_for && <p className="text-xs text-amber-300">Waiting for {j.approval_waiting_for} to approve the discount</p>}

      {j.next && canRun(j.next.code) && (
        <button type="button" className={BTN_PRIMARY} onClick={() => runIntent(j.next!.code, j.next!.entities)}>
          Next: {j.next.label} →
        </button>
      )}
    </section>
  );
}
