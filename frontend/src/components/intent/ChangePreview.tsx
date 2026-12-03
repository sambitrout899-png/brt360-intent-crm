import type { ChangePreview as Preview } from "../../api/types";
import { lineTree } from "../orders/lineTree";

const money = (v: number | undefined) => `₹${Number(v ?? 0).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const shown = (v: unknown) => (v === null || v === undefined || v === "" ? "—" : String(v));

/** Change an asset: what the change does to the installed service - each parameter old -> new, the monthly price
 * before and after, and whether it is an Upgrade (price up) or a Downgrade (price down). */
export default function ChangePreview({ preview }: { preview: Preview }) {
  if (preview.error) {
    return (
      <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-200" role="status">
        <span className="font-semibold">What this change does: </span>{preview.error}
      </div>
    );
  }
  const up = preview.direction === "upgrade";
  const down = preview.direction === "downgrade";
  const tone = up ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200" : down ? "border-amber-500/40 bg-amber-500/10 text-amber-200" : "border-slate-700 bg-slate-900/40 text-slate-300";
  const changes = preview.changes ?? [];
  const delta = preview.monthly_change ?? 0;
  const lines = lineTree(preview.lines ?? []);
  return (
    <section className={`rounded-xl border px-3 py-3 text-xs ${tone}`} aria-label="What this change does">
      <div className="flex flex-wrap items-center gap-2">
        <span className="rounded-full bg-black/20 px-2.5 py-0.5 text-[11px] font-bold uppercase tracking-wider">
          {up ? "▲ " : down ? "▼ " : ""}{preview.label ?? "Modify"} order
        </span>
        <span>
          {money(preview.current_monthly)}/mo → <b>{money(preview.new_monthly)}/mo</b>
          {delta !== 0 && <> ({delta > 0 ? "+" : ""}{money(delta).replace("₹-", "-₹")})</>}
          {!up && !down && " · no price impact"}
        </span>
        {Number(preview.one_time) > 0 && <span>· one-time {money(preview.one_time)}</span>}
      </div>
      {changes.length === 0 ? (
        <p className="mt-2 text-slate-400">Nothing changes yet - pick the new values below (the installed values are filled in).</p>
      ) : (
        <table className="mt-2 w-full text-left">
          <thead className="text-[10px] uppercase tracking-wider opacity-70">
            <tr><th className="py-1 pr-2 font-semibold">Parameter</th><th className="py-1 pr-2 font-semibold">Now</th><th className="py-1 font-semibold">After the change</th></tr>
          </thead>
          <tbody>
            {changes.map((c) => (
              <tr key={`${c.kind}-${c.name}`} className="border-t border-white/10">
                <td className="py-1 pr-2 font-semibold">{c.name}{c.kind === "component" && <span className="ml-1 font-normal opacity-60">({c.action === "Add" ? "added" : c.action === "Delete" ? "removed" : "quantity"})</span>}</td>
                <td className="py-1 pr-2 opacity-80">{shown(c.old)}</td>
                <td className="py-1 font-semibold">{shown(c.new)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {lines.length > 1 && (
        <details className="mt-2">
          <summary className="cursor-pointer opacity-80">The order's lines ({lines.length})</summary>
          <ul className="mt-1 space-y-0.5">
            {lines.map(({ row, depth, number }) => (
              <li key={row.id} style={{ paddingLeft: `${(depth - 1) * 16}px` }} className="flex gap-2">
                <span className="w-10 shrink-0 opacity-60">{number}</span>
                <span className="w-14 shrink-0 font-semibold">{row.action}</span>
                <span className="min-w-0 flex-1">{depth > 1 ? "└ " : ""}{row.product}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
