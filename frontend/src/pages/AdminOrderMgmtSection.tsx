import { useCallback, useEffect, useState } from "react";
import { listParties, omApi } from "../api/client";
import type { Party } from "../api/types";
import { BTN, BTN_DANGER, BTN_PRIMARY, CARD, Chip, Empty, Field, INPUT, Notice, Tabs } from "./fieldservice/ui";
import { money, useAction } from "./fieldservice/style";

type Kind = "tax-rules" | "shipping-methods" | "favorites" | "recommendations" | "promotions";
type Row = Record<string, unknown> & { id: number };

/** One editable field of a setup row. */
type Col = { key: string; label: string; type?: "number" | "bool" | "list" | "items" | "date" | "pick"; values?: string[]; wide?: boolean };

const KINDS: { id: Kind; label: string; blurb: string; cols: Col[]; title: (r: Row) => string; sub: (r: Row) => string }[] = [
  {
    id: "tax-rules", label: "Tax", blurb: "Rates by jurisdiction - a jurisdiction's own rules replace the 'ALL' ones.",
    cols: [{ key: "name", label: "Name" }, { key: "jurisdiction", label: "Jurisdiction (region, or ALL)" }, { key: "rate_pct", label: "Rate %", type: "number" },
      { key: "applies_to", label: "Applies to", type: "pick", values: ["all", "service", "equipment", "one_time", "recurring"] }, { key: "active", label: "Active", type: "bool" }],
    title: (r) => `${r.name} ${r.rate_pct}%`, sub: (r) => `${r.jurisdiction} · ${String(r.applies_to).replace("_", " ")}`,
  },
  {
    id: "shipping-methods", label: "Shipping", blurb: "Freight = base + per unit of equipment, free above an order value.",
    cols: [{ key: "name", label: "Name" }, { key: "carrier", label: "Carrier" }, { key: "base_charge", label: "Base charge", type: "number" },
      { key: "per_unit", label: "Per unit", type: "number" }, { key: "free_over", label: "Free over", type: "number" }, { key: "days", label: "Days", type: "number" },
      { key: "active", label: "Active", type: "bool" }],
    title: (r) => String(r.name), sub: (r) => `${r.carrier || "any carrier"} · ${money(Number(r.base_charge))} + ${money(Number(r.per_unit))}/unit · ${r.days} days${r.free_over ? ` · free over ${money(Number(r.free_over))}` : ""}`,
  },
  {
    id: "favorites", label: "Favorites", blurb: "Sets of products sellers add to a quote or order in one go.",
    cols: [{ key: "name", label: "Name" }, { key: "items", label: "Products (one per line: 2 x Router CPE)", type: "items", wide: true }, { key: "active", label: "Active", type: "bool" }],
    title: (r) => String(r.name), sub: (r) => ((r.items as { product: string; quantity: number }[]) ?? []).map((i) => `${i.quantity} x ${i.product}`).join(", "),
  },
  {
    id: "recommendations", label: "Recommendations", blurb: "When a quote or order has the product, the recommended one is suggested.",
    cols: [{ key: "product", label: "When it has" }, { key: "recommended_product", label: "Suggest" }, { key: "kind", label: "Kind", type: "pick", values: ["cross_sell", "up_sell"] },
      { key: "score", label: "Score", type: "number" }, { key: "message", label: "Message", wide: true }, { key: "active", label: "Active", type: "bool" }],
    title: (r) => `${r.product} → ${r.recommended_product}`, sub: (r) => `${String(r.kind).replace("_", "-")} · score ${r.score}${r.message ? ` · ${r.message}` : ""}`,
  },
  {
    id: "promotions", label: "Promotions", blurb: "A discount on qualifying lines, with a commitment and an early-termination fee.",
    cols: [{ key: "name", label: "Name" }, { key: "code", label: "Code" }, { key: "products", label: "Qualifying products (comma separated)", type: "list", wide: true },
      { key: "discount_pct", label: "Discount %", type: "number" }, { key: "discount_amount", label: "Or amount off", type: "number" },
      { key: "commitment_months", label: "Commitment (months)", type: "number" }, { key: "early_termination_fee", label: "Early termination fee", type: "number" },
      { key: "valid_from", label: "Valid from", type: "date" }, { key: "valid_to", label: "Valid to", type: "date" }, { key: "active", label: "Active", type: "bool" }],
    title: (r) => `${r.name}${r.code ? ` (${r.code})` : ""}`, sub: (r) => `${r.discount_pct ? `${r.discount_pct}% off` : money(Number(r.discount_amount)) + " off"} · ${((r.products as string[]) ?? []).join(", ") || "any line"}${r.commitment_months ? ` · ${r.commitment_months}-month commitment` : ""}`,
  },
];

export default function AdminOrderMgmtSection({ onOpen }: { onOpen?: (section: "fulfillment" | "functionmap") => void } = {}) {
  const [tab, setTab] = useState<Kind | "credit" | "b2c">("b2c");
  const act = useAction();
  const [nonce, setNonce] = useState(0);
  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-xl font-bold text-slate-100">Order Management</h2>
        <p className="text-sm text-slate-400">Tax, shipping, favorites, recommendations, promotions and customers' credit limits - what quotes and orders are priced and checked with.</p>
      </div>
      <div className={`${CARD} flex flex-wrap items-center gap-3 p-4`}>
        <p className="min-w-0 flex-1 text-sm text-slate-300">Starter setup: VAT 15%, Standard and Express shipping, a favorite, two recommendations and a promotion - only what is missing is added.</p>
        <button
          type="button"
          className={BTN_PRIMARY}
          disabled={act.busy}
          onClick={async () => {
            const out = await act.run(() => omApi<{ created: string[] }>("/setup/sample", "POST", {}, true));
            if (out) {
              act.setDone(out.created.length ? `Added: ${out.created.join(", ")}` : "Everything was already set up.");
              setNonce((n) => n + 1);
            }
          }}
        >
          Load starter setup
        </button>
      </div>
      <Notice text={act.error} onClose={() => act.setError(null)} />
      <Notice text={act.done} tone="emerald" onClose={() => act.setDone(null)} />
      <Tabs
        value={tab}
        onChange={setTab}
        items={[{ id: "b2c", label: "B2C order journey" }, ...KINDS.map((k) => ({ id: k.id as Kind | "credit" | "b2c", label: k.label })), { id: "credit", label: "Credit limits" }]}
      />
      {tab === "b2c" ? <B2cJourney onOpen={onOpen} /> : tab === "credit" ? <CreditLimits key={nonce} /> : <SetupList key={`${tab}-${nonce}`} spec={KINDS.find((k) => k.id === tab)!} />}
    </div>
  );
}

function toForm(cols: Col[], row?: Row): Record<string, string | boolean> {
  const out: Record<string, string | boolean> = {};
  for (const c of cols) {
    const v = row?.[c.key];
    if (c.type === "bool") out[c.key] = row ? Boolean(v) : true;
    else if (c.type === "items") out[c.key] = ((v as { product: string; quantity: number }[]) ?? []).map((i) => `${i.quantity} x ${i.product}`).join("\n");
    else if (c.type === "list") out[c.key] = ((v as string[]) ?? []).join(", ");
    else out[c.key] = v === null || v === undefined ? "" : String(v);
  }
  return out;
}

function fromForm(cols: Col[], form: Record<string, string | boolean>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const c of cols) {
    const v = form[c.key];
    if (c.type === "bool") out[c.key] = Boolean(v);
    else if (c.type === "number") out[c.key] = v === "" ? null : Number(v);
    else if (c.type === "list") out[c.key] = String(v).split(",").map((s) => s.trim()).filter(Boolean);
    else if (c.type === "items")
      out[c.key] = String(v)
        .split("\n")
        .map((l) => l.trim())
        .filter(Boolean)
        .map((l) => {
          const m = l.match(/^(\d+(?:\.\d+)?)\s*[x×]\s*(.+)$/i);
          return { quantity: m ? Number(m[1]) : 1, product: (m ? m[2] : l).trim() };
        });
    else out[c.key] = v === "" ? null : v;
  }
  return out;
}

function SetupList({ spec }: { spec: (typeof KINDS)[number] }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [editing, setEditing] = useState<Row | "new" | null>(null);
  const [form, setForm] = useState<Record<string, string | boolean>>({});
  const load = useCallback(() => {
    omApi<Row[]>(`/${spec.id}`, "GET", undefined, true).then(setRows).catch(() => setRows([]));
  }, [spec.id]);
  useEffect(load, [load]);
  const act = useAction(load);
  const open = (r: Row | "new") => {
    setEditing(r);
    setForm(toForm(spec.cols, r === "new" ? undefined : r));
  };
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <p className="min-w-0 flex-1 text-sm text-slate-400">{spec.blurb}</p>
        <button type="button" className={BTN} onClick={() => open("new")}>
          + Add
        </button>
      </div>
      <Notice text={act.error} onClose={() => act.setError(null)} />
      {editing && (
        <div className={`${CARD} space-y-3 p-4`}>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {spec.cols.map((c) => (
              <Field key={c.key} label={c.label} className={c.wide ? "sm:col-span-2 lg:col-span-3" : ""}>
                {c.type === "bool" ? (
                  <input type="checkbox" className="h-4 w-4" checked={Boolean(form[c.key])} onChange={(e) => setForm({ ...form, [c.key]: e.target.checked })} />
                ) : c.type === "pick" ? (
                  <select className={INPUT} value={String(form[c.key] || c.values?.[0])} onChange={(e) => setForm({ ...form, [c.key]: e.target.value })}>
                    {c.values?.map((v) => (
                      <option key={v} value={v}>
                        {v.replace("_", " ")}
                      </option>
                    ))}
                  </select>
                ) : c.type === "items" ? (
                  <textarea className={INPUT} rows={3} value={String(form[c.key] ?? "")} onChange={(e) => setForm({ ...form, [c.key]: e.target.value })} />
                ) : (
                  <input
                    className={INPUT}
                    type={c.type === "number" ? "number" : c.type === "date" ? "date" : "text"}
                    value={String(form[c.key] ?? "")}
                    onChange={(e) => setForm({ ...form, [c.key]: e.target.value })}
                  />
                )}
              </Field>
            ))}
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              className={BTN_PRIMARY}
              disabled={act.busy}
              onClick={async () => {
                const body = fromForm(spec.cols, form);
                const pick = spec.cols.find((c) => c.type === "pick");
                if (pick && !body[pick.key]) body[pick.key] = pick.values?.[0];
                const ok = await act.run(() => (editing === "new" ? omApi(`/${spec.id}`, "POST", body, true) : omApi(`/${spec.id}/${editing.id}`, "PUT", body, true)));
                if (ok) setEditing(null);
              }}
            >
              Save
            </button>
            <button type="button" className={BTN} onClick={() => setEditing(null)}>
              Close
            </button>
            {editing !== "new" && (
              <button
                type="button"
                className={`${BTN_DANGER} ml-auto`}
                onClick={async () => {
                  const ok = await act.run(() => omApi(`/${spec.id}/${editing.id}`, "DELETE", undefined, true));
                  if (ok) setEditing(null);
                }}
              >
                Delete
              </button>
            )}
          </div>
        </div>
      )}
      {rows.length === 0 ? (
        <Empty>Nothing set up yet.</Empty>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {rows.map((r) => (
            <button key={r.id} type="button" onClick={() => open(r)} className={`${CARD} p-4 text-left transition hover:border-slate-600 ${r.active === false ? "opacity-50" : ""}`}>
              <div className="flex items-start gap-2">
                <p className="min-w-0 flex-1 truncate text-sm font-semibold text-slate-100">{spec.title(r)}</p>
                {r.active === false && <Chip>off</Chip>}
              </div>
              <p className="mt-1 line-clamp-2 text-xs text-slate-400">{spec.sub(r)}</p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

interface PlanRow {
  service_type: string;
  service: string;
  payment_type: string;
  plan: { id: number; name: string; standard: boolean; visits: string[] } | null;
  product_plans: string[];
}

interface Journey {
  settings: {
    direct_order: boolean; path_from: "map" | "earlier" | "default"; auto_submit: boolean; require_installation_address: boolean; channels: string[];
    /** the Functional Map's: "installed" = fixed-line orders and technical changes go to Presales first */
    presales_check: "installed" | "off";
  };
  channels: { key: string; label: string }[];
  fulfilment: PlanRow[];
}

type Stage = { title: string; detail: string; tone: "sky" | "slate" | "emerald" | "violet" };

/** The journey as it runs with these settings - each stage says what actually happens. */
function stages(s: Journey["settings"], channels: number): Stage[] {
  const sell: Stage[] = s.direct_order
    ? [{ title: "Sale", tone: "sky", detail: "Add the consumer (with products, the order is placed straight away) or place a B2C order. No lead, opportunity, quote or Presales check." }]
    : [{ title: "Lead → opportunity → quote", tone: "sky", detail: "The consumer goes through the same sales stages as a business; an order can still be placed directly." }];
  return [
    { title: "Consumer", tone: "slate", detail: `Comes in on any of ${channels} channel${channels === 1 ? "" : "s"} switched on below.` },
    ...sell,
    { title: "Order checks", tone: "violet", detail: `Eligibility, stock and credit${s.require_installation_address ? ", and service at the installation address for fixed lines" : ""}. Mobile plans never need an address.` },
    { title: s.auto_submit ? "Submitted automatically" : "Waits to be submitted", tone: "violet", detail: s.auto_submit ? "An order that passes the checks is submitted and booked at once." : "The order stays a draft until someone submits it." },
    { title: "Fulfilment", tone: "emerald", detail: "By the fulfillment plan that fits the service and how it's paid - see below." },
    { title: "Live & billing", tone: "emerald", detail: "The service becomes the customer's asset and billing starts." },
  ];
}

const TONE: Record<Stage["tone"], string> = {
  sky: "border-sky-500/40 bg-sky-500/10",
  violet: "border-violet-500/40 bg-violet-500/10",
  emerald: "border-emerald-500/40 bg-emerald-500/10",
  slate: "border-slate-700 bg-slate-900/60",
};

function Toggle({ on, title, detail, disabled, onChange }: { on: boolean; title: string; detail: string; disabled: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-800 p-3 hover:border-slate-700">
      <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className="min-w-0">
        <span className="block text-sm font-semibold text-slate-100">{title}</span>
        <span className="block text-xs text-slate-400">{detail}</span>
      </span>
    </label>
  );
}

/** How a B2C sale becomes a live service: the sales path, the order rules, the fulfillment plans used and the channels. */
function B2cJourney({ onOpen }: { onOpen?: (section: "fulfillment" | "functionmap") => void }) {
  const [data, setData] = useState<Journey | null>(null);
  const load = useCallback(() => {
    omApi<Journey>("/b2c-journey", "GET", undefined, true).then(setData).catch(() => setData(null));
  }, []);
  useEffect(load, [load]);
  const act = useAction(load);
  if (!data) return <Empty>Loading…</Empty>;
  const s = data.settings;
  const save = (patch: Partial<Omit<Journey["settings"], "direct_order" | "path_from" | "presales_check">>) =>
    act.run(() => omApi<Journey>("/b2c-journey", "PUT", patch, true).then((out) => {
      setData(out);
      act.setDone("Saved.");
      return out;
    }));
  const flow = stages(s, s.channels.length);
  const unplanned = data.fulfilment.filter((r) => !r.plan);
  return (
    <div className="space-y-4">
      <Notice text={act.error} onClose={() => act.setError(null)} />
      <Notice text={act.done} tone="emerald" onClose={() => act.setDone(null)} />

      {/* 1. how a consumer is sold to */}
      <div className={`${CARD} space-y-3 p-4`}>
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-slate-100">How a consumer is sold to</p>
            <p className="text-xs text-slate-400">
              Set in the Functional Map (process “B2C New Connect”) and live when that map version is activated - so it is versioned, simulated and promoted like any other process change. Business customers always follow the lead, opportunity and quote path.
            </p>
          </div>
          {onOpen && (
            <button type="button" className={BTN} onClick={() => onOpen("functionmap")}>
              Change it in the Functional Map →
            </button>
          )}
        </div>
        <div className="grid gap-3 sm:grid-cols-2" aria-label="B2C sales path">
          {[
            { on: true, title: "Direct order", badge: "Recommended", detail: "Consumer → order. Lead, opportunity and quote are skipped and refused for B2C customers - the fastest path for retail sales." },
            { on: false, title: "Lead path", badge: "", detail: "Consumer → lead → opportunity → quote → order, like a business. Use it when consumer sales need a quote or follow-up." },
          ].map((o) => {
            const picked = s.direct_order === o.on;
            return (
              <div key={o.title} className={`rounded-xl border p-3 ${picked ? "border-sky-500 bg-sky-500/10" : "border-slate-800 opacity-60"}`}>
                <span className="flex flex-wrap items-center gap-2 text-sm font-semibold text-slate-100">
                  <span className={`h-3.5 w-3.5 rounded-full border-2 ${picked ? "border-sky-400 bg-sky-400" : "border-slate-600"}`} />
                  {o.title}
                  {picked && <Chip tone="sky">In use</Chip>}
                  {o.badge && <Chip tone="emerald">{o.badge}</Chip>}
                </span>
                <span className="mt-1 block text-xs text-slate-400">{o.detail}</span>
              </div>
            );
          })}
        </div>
        <p className="text-[11px] text-slate-500">
          {s.path_from === "map" ? "Set by the map version in use." : s.path_from === "earlier" ? "Kept from the choice made on this page before the map governed it - set it in a map version to change it." : "BRT's default - no map version sets it."}
        </p>
        <div className={`rounded-xl border p-3 ${s.presales_check === "installed" ? "border-sky-500 bg-sky-500/10" : "border-slate-800"}`} aria-label="Presales feasibility check">
          <span className="flex flex-wrap items-center gap-2 text-sm font-semibold text-slate-100">
            Presales feasibility check
            <Chip tone={s.presales_check === "installed" ? "sky" : "slate"}>{s.presales_check === "installed" ? "Fixed line" : "Off"}</Chip>
          </span>
          <span className="mt-1 block text-xs text-slate-400">
            {s.presales_check === "installed"
              ? "Orders that install a fixed-line service (fibre, broadband, fixed voice) - and changes that alter how one is built (relocation, product or speed change) - wait for Presales' feasibility check, as B2B fixed line does. Feasible sends them on; mobile-only orders never wait."
              : "No Presales - the Order Module's automatic checks (feasibility at the address, eligibility, stock, credit) decide every B2C order."}
          </span>
        </div>
      </div>

      {/* 2. the journey as it runs now */}
      <div className={`${CARD} space-y-3 p-4`}>
        <p className="text-sm font-semibold text-slate-100">The journey with these settings</p>
        <ol className="grid gap-2 sm:grid-cols-2 xl:grid-cols-6">
          {flow.map((st, i) => (
            <li key={st.title} className={`rounded-xl border p-3 ${TONE[st.tone]}`}>
              <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">Step {i + 1}</p>
              <p className="text-sm font-semibold text-slate-100">{st.title}</p>
              <p className="mt-1 text-xs text-slate-300">{st.detail}</p>
            </li>
          ))}
        </ol>
      </div>

      {/* 3. order rules */}
      <div className={`${CARD} space-y-3 p-4`}>
        <p className="text-sm font-semibold text-slate-100">Order rules</p>
        <div className="grid gap-3 sm:grid-cols-2">
          <Toggle
            on={s.auto_submit}
            disabled={act.busy}
            onChange={(v) => save({ auto_submit: v })}
            title="Submit orders automatically"
            detail="An order that passes the checks is submitted and booked at once. Off: it stays a draft until someone submits it."
          />
          <Toggle
            on={s.require_installation_address}
            disabled={act.busy}
            onChange={(v) => save({ require_installation_address: v })}
            title="Installation address required for fixed lines"
            detail="Service availability is checked at that address. Mobile-only orders never ask for one."
          />
        </div>
      </div>

      {/* 4. how the order is fulfilled */}
      <div className={`${CARD} space-y-3 p-4`}>
        <div className="flex flex-wrap items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-slate-100">How a B2C order is fulfilled</p>
            <p className="text-xs text-slate-400">The fulfillment plan used for each kind of service and payment, and what it sends a technician for. Plans are edited in Fulfillment.</p>
          </div>
          {onOpen && (
            <button type="button" className={BTN} onClick={() => onOpen("fulfillment")}>
              Edit fulfillment plans →
            </button>
          )}
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-left text-sm">
            <thead className="text-[11px] uppercase tracking-wider text-slate-500">
              <tr>
                <th className="py-2 pr-3 font-semibold">Service</th>
                <th className="py-2 pr-3 font-semibold">Paid</th>
                <th className="py-2 pr-3 font-semibold">Fulfillment plan</th>
                <th className="py-2 font-semibold">Technician visit</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {data.fulfilment.map((r) => (
                <tr key={`${r.service_type}-${r.payment_type}`} className="align-top">
                  <td className="py-2 pr-3 text-slate-200">{r.service}</td>
                  <td className="py-2 pr-3 capitalize text-slate-300">{r.payment_type}</td>
                  <td className="py-2 pr-3">
                    {r.plan ? (
                      <span className="text-slate-100">
                        {r.plan.name} {r.plan.standard ? <Chip>out of the box</Chip> : <Chip tone="violet">your own</Chip>}
                      </span>
                    ) : (
                      <Chip tone="amber">No plan - installation work order only</Chip>
                    )}
                    {r.product_plans.length > 0 && <p className="mt-1 text-xs text-slate-500">Named products use: {r.product_plans.join(", ")}</p>}
                  </td>
                  <td className="py-2 text-xs text-slate-300">
                    {r.plan ? (r.plan.visits.length ? r.plan.visits.join(" → ") : <span className="text-emerald-300">None - activated remotely</span>) : "Installation"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {unplanned.length > 0 && (
          <Notice tone="amber" text={`${unplanned.length} kind(s) of B2C order have no active fulfillment plan and fall back to the classic chain (an installation work order). Switch a plan on for them in Fulfillment.`} />
        )}
      </div>

      {/* 5. channels */}
      <div className={`${CARD} space-y-2 p-4`}>
        <p className="text-sm font-semibold text-slate-100">Order channels</p>
        <p className="text-xs text-slate-400">Where B2C orders are accepted - orders from a channel that is off are refused. One order can start on one channel and continue on another; every touch is on the order's timeline.</p>
        <div className="flex flex-wrap gap-2">
          {data.channels.map((c) => {
            const on = s.channels.includes(c.key);
            return (
              <button
                key={c.key}
                type="button"
                aria-pressed={on}
                disabled={act.busy || (on && s.channels.length === 1)}
                onClick={() => save({ channels: on ? s.channels.filter((x) => x !== c.key) : [...s.channels, c.key] })}
                className={`rounded-full border px-3 py-1.5 text-xs font-semibold ${on ? "border-sky-500 bg-sky-500/15 text-sky-200" : "border-slate-700 text-slate-400"}`}
              >
                {on ? "✓ " : ""}
                {c.label}
              </button>
            );
          })}
        </div>
      </div>

      {onOpen && (
        <div className={`${CARD} flex flex-wrap items-center gap-3 p-4`}>
          <p className="min-w-0 flex-1 text-xs text-slate-400">
            In the Functional Map you also re-wire the steps offered after each action (for example what comes after adding a consumer), with conditions. The order rules and channels on this page apply whatever the map says.
          </p>
          <button type="button" className={BTN} onClick={() => onOpen("functionmap")}>
            Open the Functional Map →
          </button>
        </div>
      )}
    </div>
  );
}

interface Credit {
  party_id: number;
  party_name: string | null;
  credit_limit: number;
  payment_terms: string;
  on_hold: boolean;
  exposure: number;
}

function CreditLimits() {
  const [rows, setRows] = useState<Credit[]>([]);
  const [parties, setParties] = useState<Party[]>([]);
  const [q, setQ] = useState("");
  const [f, setF] = useState({ party_id: "", credit_limit: "", payment_terms: "Net 30", on_hold: false });
  const load = useCallback(() => {
    omApi<Credit[]>("/credit/profiles", "GET", undefined, true).then(setRows).catch(() => setRows([]));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    const t = setTimeout(() => listParties(q || undefined, 50).then((p) => setParties(p.slice(0, 50))).catch(() => setParties([])), 200);
    return () => clearTimeout(t);
  }, [q]);
  const act = useAction(load);
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-400">Purchase-order and on-account payments are checked against the limit: what the customer owes + their open orders + this order.</p>
      <Notice text={act.error} onClose={() => act.setError(null)} />
      <div className={`${CARD} grid gap-2 p-4 sm:grid-cols-2 lg:grid-cols-5`}>
        <Field label="Customer" className="lg:col-span-2">
          <input className={INPUT} placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
          <select className={`${INPUT} mt-2`} value={f.party_id} onChange={(e) => setF({ ...f, party_id: e.target.value })}>
            <option value="">— choose —</option>
            {parties.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Credit limit">
          <input className={INPUT} type="number" min={0} value={f.credit_limit} onChange={(e) => setF({ ...f, credit_limit: e.target.value })} />
        </Field>
        <Field label="Payment terms">
          <input className={INPUT} value={f.payment_terms} onChange={(e) => setF({ ...f, payment_terms: e.target.value })} />
        </Field>
        <Field label="Credit on hold">
          <input type="checkbox" className="h-4 w-4" checked={f.on_hold} onChange={(e) => setF({ ...f, on_hold: e.target.checked })} />
        </Field>
        <div className="sm:col-span-2 lg:col-span-5">
          <button
            type="button"
            className={BTN_PRIMARY}
            disabled={!f.party_id || act.busy}
            onClick={() =>
              act.run(() => omApi(`/credit/profiles/${f.party_id}`, "PUT", { credit_limit: Number(f.credit_limit || 0), payment_terms: f.payment_terms, on_hold: f.on_hold }, true))
            }
          >
            Save credit line
          </button>
        </div>
      </div>
      {rows.length === 0 ? (
        <Empty>No credit lines yet - orders paid by PO or on account go to review.</Empty>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {rows.map((r) => (
            <button
              key={r.party_id}
              type="button"
              onClick={() => setF({ party_id: String(r.party_id), credit_limit: String(r.credit_limit), payment_terms: r.payment_terms, on_hold: r.on_hold })}
              className={`${CARD} p-4 text-left hover:border-slate-600`}
            >
              <div className="flex items-center gap-2">
                <p className="min-w-0 flex-1 truncate text-sm font-semibold text-slate-100">{r.party_name}</p>
                {r.on_hold && <Chip tone="red">on hold</Chip>}
              </div>
              <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-slate-800">
                <div className={`h-full rounded-full ${r.exposure > r.credit_limit ? "bg-red-400" : "bg-emerald-400"}`} style={{ width: `${Math.min(100, (100 * r.exposure) / Math.max(1, r.credit_limit))}%` }} />
              </div>
              <p className="mt-1 text-xs text-slate-400">
                {money(r.exposure)} used of {money(r.credit_limit)} · {r.payment_terms}
              </p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
