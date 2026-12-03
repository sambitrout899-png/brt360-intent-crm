import { useCallback, useEffect, useState } from "react";
import { errText, matApi, type OrderMaterials as View } from "../../api/materials";
import { fmtWhen } from "../../pages/fieldservice/style";
import { BTN, BTN_DANGER, BTN_PRIMARY, CARD, Chip, Notice } from "../../pages/fieldservice/ui";

export const MAT_STATUS: Record<string, { label: string; tone: "slate" | "sky" | "emerald" | "amber" | "red" | "violet" }> = {
  none: { label: "Not reserved yet", tone: "slate" },
  reserved: { label: "Reserved", tone: "sky" },
  short: { label: "Waiting for stock", tone: "amber" },
  issued: { label: "Issued", tone: "violet" },
  installed: { label: "Installed", tone: "emerald" },
  consumed: { label: "Installed", tone: "emerald" },
  released: { label: "Released", tone: "slate" },
};
const EVENT_TONE: Record<string, string> = { ok: "text-emerald-300", short: "text-amber-300", error: "text-red-300", skipped: "text-slate-500" };

/** An order's materials (Material Management): what it needs, where it is set aside, what went out and was installed.
 * Shows nothing when the organization doesn't have Material Management. */
export default function OrderMaterials({ orderId, compact = false }: { orderId: number; compact?: boolean }) {
  const [view, setView] = useState<View | null>(null);
  const [hidden, setHidden] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const load = useCallback(() => {
    matApi.order(orderId).then((v) => (setView(v), setHidden(false))).catch(() => setHidden(true));
  }, [orderId]);
  useEffect(load, [load]);

  if (hidden || view === null) return null;

  const act = async (action: "reserve" | "issue" | "release", to?: "engineer" | "customer") => {
    setBusy(true);
    setProblem(null);
    try {
      setView(await matApi.orderAction(orderId, action, to ? { to } : {}));
    } catch (e) {
      setProblem(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const live = view.lines.filter((l) => l.status !== "released");
  const canIssue = live.some((l) => l.reserved_qty > 0);
  const st = MAT_STATUS[view.status] ?? MAT_STATUS.none;

  return (
    <div className={`${CARD} space-y-3 p-4`}>
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">📦 Materials</h3>
        <Chip tone={st.tone}>{st.label}</Chip>
        {!view.auto && <span className="text-[11px] text-slate-500">(order journeys don't use it automatically - Material Management → Setup)</span>}
        <span className="flex-1" />
        {!compact && (
          <div className="flex flex-wrap gap-1.5">
            {(view.status === "none" || view.status === "short" || view.status === "released") && (
              <button type="button" className={BTN_PRIMARY} disabled={busy} onClick={() => act("reserve")}>Reserve</button>
            )}
            {canIssue && (
              <>
                <button type="button" className={BTN} disabled={busy} onClick={() => act("issue", "engineer")}>Issue to engineer</button>
                <button type="button" className={BTN} disabled={busy} onClick={() => act("issue", "customer")}>Ship to customer</button>
              </>
            )}
            {live.some((l) => l.status !== "consumed") && (
              <button type="button" className={BTN_DANGER} disabled={busy} onClick={() => act("release")}>Release</button>
            )}
          </div>
        )}
      </div>
      <Notice text={problem} onClose={() => setProblem(null)} />

      {view.lines.length === 0 && view.needs && (
        view.needs.length ? (
          <div className="text-xs text-slate-400">
            Needs: {view.needs.map((n) => `${n.quantity} ${n.unit} ${n.material_name}`).join(" · ")}
            {view.facts && <span className="text-slate-500"> - {view.facts.service_type.replace("_", " ") || "service"}{view.facts.installation ? `, ${view.facts.installation} installation` : ""}</span>}
          </div>
        ) : (
          <p className="text-xs text-slate-500">No materials for this order - its products have no material list (Material Management → Setup).</p>
        )
      )}

      {view.lines.length > 0 && (
        <div className="thin-scroll overflow-x-auto">
          <table className="w-full min-w-[560px] text-left text-xs">
            <thead className="text-[10px] uppercase tracking-wider text-slate-500">
              <tr><th className="py-1 pr-2">Material</th><th className="pr-2 text-right">Needed</th><th className="pr-2 text-right">Set aside</th><th className="pr-2 text-right">Out</th><th className="pr-2 text-right">Installed</th><th className="pr-2">Where</th><th>Status</th></tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {view.lines.map((l) => (
                <tr key={l.id} className={l.status === "released" ? "opacity-50" : ""}>
                  <td className="py-1.5 pr-2">
                    <span className="font-mono text-slate-200">{l.material}</span> <span className="text-slate-400">{l.material_name}</span>
                    {l.serials.length > 0 && <span className="block text-[10px] text-slate-500">S/N {l.serials.join(", ")}</span>}
                  </td>
                  <td className="pr-2 text-right text-slate-300">{l.quantity} {l.unit}</td>
                  <td className="pr-2 text-right text-slate-300">{l.reserved_qty || "—"}</td>
                  <td className="pr-2 text-right text-slate-300">{l.issued_qty ? `${l.issued_qty}${l.issued_to ? ` (${l.issued_to})` : ""}` : "—"}</td>
                  <td className="pr-2 text-right text-slate-300">{l.consumed_qty || "—"}</td>
                  <td className="pr-2 text-slate-400">{l.location ?? "—"}</td>
                  <td>
                    <Chip tone={(MAT_STATUS[l.status] ?? MAT_STATUS.none).tone}>{(MAT_STATUS[l.status] ?? MAT_STATUS.none).label}</Chip>
                    {l.short_qty > 0 && <span className="ml-1 text-[10px] text-amber-300">{l.short_qty} short</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {view.purchase_orders.length > 0 && (
        <p className="text-xs text-slate-400">
          Bought for it: {view.purchase_orders.map((p) => `${p.number} (${p.status.replace("_", " ")}${p.expected_date ? `, expected ${p.expected_date}` : ""})`).join(" · ")}
        </p>
      )}

      {!compact && view.events.length > 0 && (
        <details className="text-xs">
          <summary className="cursor-pointer text-slate-500">What Material Management did ({view.events.length})</summary>
          <ul className="mt-1 space-y-1">
            {view.events.map((e, i) => (
              <li key={i} className="flex gap-2">
                <span className="w-28 shrink-0 text-slate-500">{fmtWhen(e.at)}</span>
                <span className={`w-16 shrink-0 font-semibold ${EVENT_TONE[e.status] ?? "text-slate-300"}`}>{e.event}</span>
                <span className="min-w-0 text-slate-300">{e.message}{e.source && <span className="text-slate-500"> · {e.source}</span>}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
