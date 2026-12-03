import { useEffect, useMemo, useState } from "react";
import {
  priceSheet,
  savePriceSheet,
  tryPriceSheet,
  type Charge,
  type PriceExample,
  type PriceFinding,
  type PriceSheet,
  type PriceSheetSave,
  type SheetAttribute,
  type SheetImpact,
} from "../../api/client";
import { INPUT_CLS } from "../intent/intentUi";

/* A product's price sheet (backend crm_core/product_price_sheet.py): every price in one place - the base price,
   each child product, each option of each pricing attribute - monthly or one-time, checked for what makes a
   roll-up wrong (each problem with its fix), and the roll-up itself: the same one quotes and orders use. */

const clean = (e: unknown) => String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1").replace(/\\"/g, '"');
const inr = (v: number) => `₹${Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
const signed = (v: number) => `${v < 0 ? "−" : "+"}${inr(v)}`;
const LEVEL: Record<PriceFinding["level"], string> = {
  error: "border-red-500/40 bg-red-500/10 text-red-200",
  warning: "border-amber-500/40 bg-amber-500/10 text-amber-200",
  info: "border-slate-600 bg-slate-800/40 text-slate-300",
};

function ChargeSwitch({ value, onChange }: { value: Charge; onChange: (c: Charge) => void }) {
  return (
    <div className="inline-flex shrink-0 rounded-md border border-slate-700 p-0.5 text-[11px]" role="group" aria-label="Charged">
      {(["recurring", "one_time"] as const).map((c) => (
        <button key={c} type="button" onClick={() => onChange(c)} aria-pressed={value === c}
          className={`rounded px-2 py-0.5 font-semibold ${value === c ? "bg-sky-600 text-white" : "text-slate-400 hover:text-slate-200"}`}>
          {c === "recurring" ? "Monthly" : "One-time"}
        </button>
      ))}
    </div>
  );
}

type Draft = { base: number; components: Record<string, { price: number | null; charge: Charge }>; attributes: Record<string, SheetImpact[]> };

function draftOf(s: PriceSheet): Draft {
  return {
    base: s.base.list_price,
    components: Object.fromEntries(s.components.map((c) => [c.name, { price: c.price, charge: c.charge }])),
    attributes: Object.fromEntries(s.attributes.map((a) => [a.name, a.impacts.map((i) => ({ ...i }))])),
  };
}

/** One pricing attribute: a list priced option by option (and by band), or a number priced per unit. */
function AttributePrices({ a, impacts, of, onChange }: { a: SheetAttribute; impacts: SheetImpact[]; of: { name: string; amount: number }; onChange: (next: SheetImpact[]) => void }) {
  const set = (value: string, patch: Partial<SheetImpact> | null) => {
    const rest = impacts.filter((i) => i.value !== value);
    const old = impacts.find((i) => i.value === value) ?? { value, type: "flat" as const, amount: 0, charge: "recurring" as Charge };
    onChange(patch === null ? rest : [...rest, { ...old, ...patch }]);
  };
  // on a list, an option's "each" (per unit) price is its own price - shown and saved as ₹
  const effect = (i: SheetImpact | undefined) =>
    !i || !i.amount ? "no extra charge" : i.type === "percent" ? `${signed((of.amount * i.amount) / 100)} (${i.amount}% of ${of.name})` : signed(i.amount);
  const bands = impacts.filter((i) => i.value !== "*" && !a.options.some((o) => o.toLowerCase() === i.value.toLowerCase()));
  // one "per unit" price on the whole list - an option's own "each" price is just its price
  const stale = !a.number && !a.per_unit_ok && impacts.some((i) => i.type === "per_unit" && i.value === "*");
  const perUnit = impacts.find((i) => i.value === "*" && i.type === "per_unit");
  const row = (label: React.ReactNode, i: SheetImpact | undefined, value: string, removable = false) => (
    <div key={value} className="grid grid-cols-1 items-center gap-2 border-t border-slate-800/70 py-1.5 sm:grid-cols-[minmax(0,1fr)_auto_auto_auto]">
      <div className="min-w-0 text-sm text-slate-200">{label}</div>
      <div className="flex items-center gap-1">
        <input type="number" inputMode="decimal" value={i?.amount ?? ""} placeholder="0" aria-label={`Price for ${value}`}
          onChange={(e) => set(value, e.target.value === "" ? null : { amount: Number(e.target.value) })}
          className={`${INPUT_CLS} w-24 text-right`} />
        <div className="inline-flex rounded-md border border-slate-700 p-0.5 text-[11px]" role="group" aria-label="Amount or percentage">
          {(["flat", "percent"] as const).map((t) => (
            <button key={t} type="button" aria-pressed={(i?.type === "percent" ? "percent" : "flat") === t} onClick={() => set(value, { type: t, amount: i?.amount ?? 0 })}
              className={`rounded px-1.5 py-0.5 font-bold ${(i?.type === "percent" ? "percent" : "flat") === t ? "bg-slate-600 text-white" : "text-slate-400"}`}>
              {t === "flat" ? "₹" : "%"}
            </button>
          ))}
        </div>
      </div>
      <ChargeSwitch value={i?.charge ?? "recurring"} onChange={(c) => set(value, { charge: c, amount: i?.amount ?? 0 })} />
      <div className="flex items-center gap-2 text-xs text-slate-400 sm:w-44 sm:justify-end">
        <span>{effect(i)}{i?.amount && i.charge === "one_time" ? " once" : i?.amount ? " /mo" : ""}</span>
        {removable && <button type="button" onClick={() => set(value, null)} className="text-slate-500 hover:text-red-400" aria-label={`Remove ${value}`}>✕</button>}
      </div>
    </div>
  );
  const [band, setBand] = useState("");

  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-slate-100">{a.name}</span>
        {a.component && <span className="rounded bg-violet-500/15 px-1.5 py-0.5 text-[11px] text-violet-300">on {a.component}</span>}
        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[11px] text-slate-400">
          {a.number ? `a number the seller types${a.unit ? ` (${a.unit})` : ""}` : `${a.options.length} options`}
        </span>
        {a.inherited_from && <span className="text-[11px] text-slate-500">from class {a.inherited_from}</span>}
      </div>
      {stale && (
        <p className="mt-2 rounded border border-red-500/40 bg-red-500/10 px-2 py-1 text-xs text-red-200">
          A hidden "per unit" price is set on this list - it multiplied the number in each option's name. Remove it below and price each option.
        </p>
      )}
      {a.number ? (
        row(<span>Price per {a.unit || "unit"} <span className="text-xs text-slate-500">× the number entered</span></span>, perUnit, "*")
      ) : (
        <>
          {a.per_unit_ok && perUnit && row(<span>Price per {a.unit || "unit"} <span className="text-xs text-slate-500">× the option picked</span></span>, perUnit, "*")}
          {a.options.map((o) => row(<span>{o}{a.default === o && <span className="ml-1.5 text-[11px] text-slate-500">default</span>}</span>,
            impacts.find((i) => i.value.toLowerCase() === o.toLowerCase()), o))}
          {bands.map((i) => row(<span>Band <span className="font-mono text-xs">{i.value}</span> <span className="text-xs text-slate-500">every option in it</span></span>, i, i.value, true))}
          {!a.per_unit_ok && impacts.filter((i) => i.type === "per_unit" && i.value === "*").map((i) => (
            <div key={`stale-${i.value}`} className="flex items-center justify-between border-t border-slate-800/70 py-1.5 text-xs text-red-300">
              <span>{i.amount} per unit on a list (not applied)</span>
              <button type="button" onClick={() => onChange(impacts.filter((x) => x !== i))} className="rounded border border-red-500/50 px-2 py-0.5 hover:bg-red-500/10">Remove</button>
            </div>
          ))}
          <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs">
            <input value={band} onChange={(e) => setBand(e.target.value)} placeholder="Add a band - e.g. 101-300 Mbps, 500+" className={`${INPUT_CLS} w-56`} aria-label="New price band" />
            <button type="button" disabled={!band.trim()} onClick={() => (set(band.trim(), { amount: 0 }), setBand(""))}
              className="rounded-md border border-slate-600 px-2 py-1 text-slate-300 disabled:opacity-40">+ Band</button>
            <span className="text-slate-500">A band prices every option in its range.</span>
          </div>
        </>
      )}
    </div>
  );
}

function RollUp({ ex, title }: { ex: PriceExample; title: string }) {
  if (!ex.ok) {
    return (
      <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
        <p className="font-semibold">{title}: not a valid configuration</p>
        {ex.errors.map((e) => <p key={e}>• {e}</p>)}
      </div>
    );
  }
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</p>
      <table className="mt-1 w-full text-sm">
        <tbody>
          <tr className="border-b border-slate-800/70"><td className="py-1 text-slate-300">Base price</td><td className="text-xs text-slate-500" /><td className="py-1 text-right tabular-nums text-slate-100">{inr(ex.base ?? 0)}</td></tr>
          {ex.lines.map((l, i) => (
            <tr key={i} className="border-b border-slate-800/70">
              <td className="py-1 text-slate-300">{l.label}</td>
              <td className="px-2 text-xs text-slate-500">{l.how}{l.qty && l.qty > 1 ? ` × ${l.qty}` : ""}</td>
              <td className={`py-1 text-right tabular-nums ${l.one_time ? "text-slate-400" : "text-slate-100"}`}>{signed(l.amount)}{l.one_time ? " once" : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-2 flex flex-wrap items-baseline justify-end gap-x-4 gap-y-1">
        <span className="text-lg font-bold tabular-nums text-slate-50">{inr(ex.monthly ?? 0)} <span className="text-xs font-normal text-slate-400">/ month</span></span>
        {!!ex.one_time && <span className="tabular-nums text-slate-300">+ {inr(ex.one_time)} <span className="text-xs text-slate-400">one-time</span></span>}
      </div>
    </div>
  );
}

export default function PriceSheetPanel({ product, onChanged }: { product: string; onChanged: () => void }) {
  const [sheet, setSheet] = useState<PriceSheet | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [error, setError] = useState("");
  const [status, setStatus] = useState("");
  const [saving, setSaving] = useState(false);
  const [picks, setPicks] = useState<Record<string, string>>({});
  const [tried, setTried] = useState<PriceExample | null>(null);

  const load = (s: PriceSheet) => (setSheet(s), setDraft(draftOf(s)));
  useEffect(() => {
    setSheet(null);
    setTried(null);
    setPicks({});
    priceSheet(product).then(load).catch((e) => setError(clean(e)));
  }, [product]);

  const changes = useMemo<PriceSheetSave>(() => {
    if (!sheet || !draft) return {};
    const out: PriceSheetSave = {};
    if (draft.base !== sheet.base.list_price) out.base = draft.base;
    const comps = sheet.components.filter((c) => {
      const d = draft.components[c.name];
      return d && (d.price !== c.price || d.charge !== c.charge || (!c.charge_set && !!d.price));
    });
    if (comps.length) out.components = comps.map((c) => ({ name: c.name, price: draft.components[c.name].price, charge_type: draft.components[c.name].charge }));
    const norm = (l: SheetImpact[]) => JSON.stringify([...l].sort((x, y) => x.value.localeCompare(y.value)));
    const attrs = sheet.attributes.filter((a) => norm(a.impacts) !== norm(draft.attributes[a.name] ?? []));
    if (attrs.length) out.attributes = attrs.map((a) => ({ name: a.name, impacts: draft.attributes[a.name] ?? [] }));
    return out;
  }, [sheet, draft]);
  const dirty = Object.keys(changes).length > 0;

  const save = (body: PriceSheetSave, note?: string) => {
    setSaving(true);
    setError("");
    savePriceSheet(product, body)
      .then((r) => (load(r.sheet), setTried(null), setStatus(note ?? (r.changes.join(" · ") || "Saved")), onChanged()))
      .catch((e) => setError(clean(e)))
      .finally(() => setSaving(false));
  };

  if (error && !sheet) return <p className="text-xs text-red-400">{error}</p>;
  if (!sheet || !draft) return <p className="text-xs text-slate-500">Loading the price sheet…</p>;
  const baseAmount = sheet.base.amount;
  const compPrice = (name: string) => draft.components[name]?.price ?? 0;
  const problems = sheet.findings.filter((f) => f.level !== "info");

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-950/40 p-3">
        <div className="min-w-0 flex-1">
          <p className="font-semibold text-slate-100">Price sheet</p>
          <p className="text-xs text-slate-400">
            {sheet.price_points} prices · every price is monthly unless set to one-time · the total below is worked out exactly as on a quote and an order
          </p>
        </div>
        {problems.length > 0 && <span className="rounded-full bg-red-500/15 px-2 py-0.5 text-xs font-semibold text-red-300">{problems.length} to fix</span>}
        <button type="button" disabled={!dirty || saving} onClick={() => save(changes)} className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-40">
          {saving ? "Saving…" : "Save prices"}
        </button>
        {dirty && <button type="button" onClick={() => setDraft(draftOf(sheet))} className="text-xs text-slate-400 hover:text-slate-200">Undo changes</button>}
      </div>
      {error && <p className="text-xs text-red-400">{error}</p>}
      {status && !error && <p className="text-xs text-emerald-400">{status}</p>}

      {sheet.findings.length > 0 && (
        <section className="space-y-1.5" aria-label="Price check">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Price check</p>
          {sheet.findings.map((f, i) => (
            <div key={i} className={`flex flex-wrap items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs ${LEVEL[f.level]}`}>
              <span className="min-w-0 flex-1">{f.text}</span>
              {f.fix && <button type="button" disabled={saving} onClick={() => save(f.fix!, `Fixed: ${f.text.split(" - ")[0]}`)}
                className="shrink-0 rounded border border-current px-2 py-0.5 font-semibold disabled:opacity-40">{f.fix_label || "Fix"}</button>}
            </div>
          ))}
        </section>
      )}

      <section className="rounded-xl border border-slate-800 p-3" aria-label="Base price">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Base price</p>
        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-sm">
          <input type="number" min={0} value={draft.base} onChange={(e) => setDraft({ ...draft, base: Number(e.target.value || 0) })} className={`${INPUT_CLS} w-32 text-right`} aria-label="List price" />
          <span className="text-slate-400">a month - the list price</span>
          {sheet.base.price_list && sheet.base.amount !== sheet.base.list_price && (
            <span className="text-xs text-slate-500">· sold at {inr(sheet.base.amount)} on {sheet.base.source}</span>
          )}
        </div>
      </section>

      {sheet.components.length > 0 && (
        <section className="rounded-xl border border-slate-800 p-3" aria-label="Child products">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Child products</p>
          <p className="text-[11px] text-slate-500">Price × how many are chosen (inside a child chosen twice, twice as many).</p>
          {sheet.components.map((c) => {
            const d = draft.components[c.name];
            return (
              <div key={c.name} className="grid grid-cols-1 items-center gap-2 border-t border-slate-800/70 py-1.5 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
                <div className="min-w-0" style={{ paddingLeft: `${Math.max(0, c.path.length - 1) * 14}px` }}>
                  <span className="text-sm text-slate-200">{c.name}</span>
                  <span className="ml-2 text-[11px] text-slate-500">
                    {c.min_qty > 0 ? "mandatory" : "optional"} · {c.min_qty}–{c.max_qty}{c.default_qty ? ` (default ${c.default_qty})` : ""}
                  </span>
                </div>
                {c.slot ? (
                  <span className="text-xs text-slate-400 sm:col-span-2">
                    priced by the product filling it: {c.slot.products.map((p) => `${p.name} ${inr(p.price)}`).join(", ") || "none available"}
                  </span>
                ) : (
                  <>
                    <input type="number" min={0} value={d?.price ?? ""} placeholder="0" aria-label={`Price of ${c.name}`}
                      onChange={(e) => setDraft({ ...draft, components: { ...draft.components, [c.name]: { ...d, price: e.target.value === "" ? null : Number(e.target.value) } } })}
                      className={`${INPUT_CLS} w-28 text-right`} />
                    <ChargeSwitch value={d?.charge ?? "recurring"} onChange={(ch) => setDraft({ ...draft, components: { ...draft.components, [c.name]: { ...d, charge: ch } } })} />
                  </>
                )}
              </div>
            );
          })}
        </section>
      )}

      <section className="space-y-2 rounded-xl border border-slate-800 p-3" aria-label="Option prices">
        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Option prices</p>
        {sheet.attributes.length === 0 && <p className="text-xs text-slate-500">No pricing attribute - add one on the Hierarchy tab (💰 changes the price).</p>}
        {sheet.attributes.map((a) => (
          <AttributePrices key={a.name} a={a} impacts={draft.attributes[a.name] ?? []}
            of={a.component ? { name: a.component, amount: compPrice(a.component) } : { name: "base price", amount: baseAmount }}
            onChange={(next) => setDraft({ ...draft, attributes: { ...draft.attributes, [a.name]: next } })} />
        ))}
        <p className="text-[11px] text-slate-500">
          ₹ adds an amount · % is a percentage of what the attribute belongs to (the base price, or its child product's price) · an attribute on a child product counts once per unit of that child.
        </p>
      </section>

      <div className="grid gap-3 lg:grid-cols-2">
        <RollUp ex={sheet.example} title={dirty ? "Default configuration (as saved)" : "Default configuration"} />
        <div className="space-y-2 rounded-xl border border-slate-800 p-3">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">Try a configuration</p>
          {sheet.components.filter((c) => !c.slot && c.max_qty > 0).map((c) => (
            <label key={c.name} className="flex items-center justify-between gap-2 text-sm text-slate-300">
              <span className="min-w-0 truncate">{c.name}</span>
              <input type="number" min={c.min_qty} max={c.max_qty} value={picks[c.name] ?? ""} placeholder={String(Math.max(c.min_qty, c.default_qty))}
                onChange={(e) => setPicks({ ...picks, [c.name]: e.target.value })} className={`${INPUT_CLS} w-20 text-right`} />
            </label>
          ))}
          {sheet.attributes.map((a) => (
            <label key={a.name} className="flex items-center justify-between gap-2 text-sm text-slate-300">
              <span className="min-w-0 truncate">{a.name}</span>
              {a.number ? (
                <input value={picks[a.name] ?? ""} placeholder={a.default ?? ""} onChange={(e) => setPicks({ ...picks, [a.name]: e.target.value })} className={`${INPUT_CLS} w-28`} />
              ) : (
                <select value={picks[a.name] ?? ""} onChange={(e) => setPicks({ ...picks, [a.name]: e.target.value })} className={`${INPUT_CLS} w-44`}>
                  <option value="">{a.default ? `${a.default} (default)` : "—"}</option>
                  {a.options.map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              )}
            </label>
          ))}
          <button type="button"
            onClick={() => tryPriceSheet(product, Object.fromEntries(Object.entries(picks).filter(([, v]) => v !== ""))).then(setTried).catch((e) => setError(clean(e)))}
            className="rounded-lg border border-slate-600 px-3 py-1 text-xs font-semibold text-slate-200">Work out the price</button>
          {tried && <RollUp ex={tried} title="This configuration" />}
        </div>
      </div>
    </div>
  );
}
