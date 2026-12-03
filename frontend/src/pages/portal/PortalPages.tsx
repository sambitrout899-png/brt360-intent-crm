import { Fragment, useEffect, useMemo, useState } from "react";
import { Drawer, Modal } from "../../components/ui/Overlay";
import {
  Alert, Choice, Empty, Meter, Picture, Status, Steps, Success, allowanceText, amount, blob, cap, date, greeting, money, usePortal, words,
  type Bills, type Line, type OrderDetail, type OrderRow, type Product, type Service, type ServiceDetail,
} from "./portalKit";

/** The customer portal's pages - everything a customer does for themselves (backend: crm_core/portal_selfcare.py). */

const icon = (s: { kind: string; product?: string }) =>
  s.kind === "mobile" ? "📱" : /5g|wireless|fwa/i.test(s.product ?? "") ? "📡" : /tv|video/i.test(s.product ?? "") ? "📺" : "🌐";

// ================================================================ home

export function HomePage({ openService, openBill, pay }: { openService: (id: number) => void; openBill: (n: string) => void; pay: (invoice?: string) => void }) {
  const { home, go } = usePortal();
  const bills = home.bills;
  const services = home.services ?? [];
  const lines = home.lines ?? [];
  const openOrders = (home.orders ?? []).filter((o) => o.open);
  const openTickets = (home.tickets ?? []).filter((t) => !["resolved", "closed"].includes(t.status));
  const due = Math.max(0, Number(bills?.balance ?? 0));
  const overdue = Number(bills?.overdue ?? 0);
  const latest = bills?.invoices?.[0];
  const prepaid = lines.find((l) => l.payment_type === "prepaid");
  const first = (home.profile?.name || home.account.name || "").split(" ")[0];

  const quick = [
    { icon: "💳", label: "Pay bill", run: () => pay() },
    ...(prepaid ? [{ icon: "⚡", label: "Recharge", run: () => prepaid.asset_id ? openService(prepaid.asset_id) : go("services") }] : []),
    { icon: "🛠️", label: "Report a problem", run: () => go("support") },
    { icon: "📦", label: "Track an order", run: () => go("orders") },
    { icon: "🔄", label: "Change plan", run: () => go("services") },
    ...(home.can_shop ? [{ icon: "✨", label: "New connection", run: () => go("shop") }] : [{ icon: "🧾", label: "My bills", run: () => go("bills") }]),
  ].slice(0, 6);

  return (
    <div className="pc-stack" style={{ display: "grid", gap: 20 }}>
      <section className="pc-hero">
        <h1>{greeting()}, {first || "there"}</h1>
        <p>{home.profile?.brt_id ? `Customer ID ${home.profile.brt_id} · ` : ""}Everything about your account, in one place.</p>
        <div className="pc-hero-stats">
          <div><b>{services.length}</b><span>{services.length === 1 ? "service" : "services"}</span></div>
          <div><b>{money(due)}</b><span>amount due</span></div>
          <div><b>{openOrders.length}</b><span>open orders</span></div>
          <div><b>{openTickets.length}</b><span>open requests</span></div>
        </div>
      </section>

      <div className="pc-quick">
        {quick.map((q) => <button key={q.label} type="button" onClick={q.run}><span>{q.icon}</span><span>{q.label}</span></button>)}
      </div>

      <div className="pc-grid pc-g3">
        <section className={`pc-card pc-due ${overdue > 0 ? "pc-due-bad" : ""}`}>
          <div className="pc-row pc-between"><span className="pc-kicker">Amount due</span>{overdue > 0 ? <Status value="overdue" label={`${money(overdue)} overdue`} /> : due > 0 ? <Status value="open" label="To pay" /> : <Status value="paid" label="All paid" />}</div>
          <div className="pc-big">{money(due)}</div>
          <p className="pc-muted pc-small">{due > 0 && bills?.due_date ? `Due by ${date(bills.due_date)}` : latest ? `Last bill ${latest.invoice_number} · ${money(latest.total)}` : "No bills yet"}</p>
          <div className="pc-row">
            <button type="button" className="pc-btn pc-btn-primary" disabled={due <= 0} onClick={() => pay()}>Pay now</button>
            {latest && <button type="button" className="pc-btn pc-btn-ghost" onClick={() => openBill(latest.invoice_number)}>View bill</button>}
          </div>
        </section>
        <section className="pc-card">
          <div className="pc-row pc-between"><span className="pc-kicker">Next bill so far</span><button type="button" className="pc-link" onClick={() => go("bills")}>Details</button></div>
          {bills?.next_bill ? (
            <>
              <div className="pc-big" style={{ fontSize: 28, marginTop: 10 }}>{money(bills.next_bill.total)}</div>
              <p className="pc-muted pc-small" style={{ marginTop: 4 }}>Bill on {date(bills.next_bill.next_invoice_date)} · builds up as you use</p>
              <dl className="pc-kv pc-small" style={{ marginTop: 14 }}>
                <dt>Monthly charges</dt><dd>{money(bills.next_bill.recurring)}</dd>
                <dt>Usage</dt><dd>{money(bills.next_bill.usage)}</dd>
                <dt>Taxes &amp; one-time</dt><dd>{money(bills.next_bill.surcharges + bills.next_bill.non_recurring)}</dd>
              </dl>
            </>
          ) : <Empty icon="🧾">Nothing building up yet.</Empty>}
        </section>
        <section className="pc-card">
          <div className="pc-row pc-between"><span className="pc-kicker">In progress</span><button type="button" className="pc-link" onClick={() => go("orders")}>All orders</button></div>
          {openOrders.length || openTickets.length ? (
            <ul className="pc-list" style={{ marginTop: 6 }}>
              {openOrders.slice(0, 3).map((o) => (
                <li key={`o${o.id}`} className="pc-item"><span className="pc-item-ico">📦</span>
                  <div className="pc-item-main"><b>{o.kind} · #{o.number}</b><span>{o.products.join(", ") || "Order"}</span></div><Status value={o.status} /></li>
              ))}
              {openTickets.slice(0, 2).map((t) => (
                <li key={`t${t.id}`} className="pc-item"><span className="pc-item-ico">🛠️</span>
                  <div className="pc-item-main"><b>Request #{t.id}</b><span>{t.description}</span></div><Status value={t.status} /></li>
              ))}
            </ul>
          ) : <Empty icon="🎉">Nothing pending - all good.</Empty>}
        </section>
      </div>

      <section>
        <div className="pc-page-head" style={{ marginBottom: 12 }}><h2 style={{ fontSize: 19, fontWeight: 700 }}>My services</h2>
          <button type="button" className="pc-link" onClick={() => go("services")}>Manage</button></div>
        <ServiceCards services={services} open={openService} />
      </section>
    </div>
  );
}

function ServiceCards({ services, open }: { services: Service[]; open: (id: number) => void }) {
  const { home, go } = usePortal();
  if (!services.length) {
    return <div className="pc-card"><Empty icon="📭">No services yet.{home.can_shop && <> <button type="button" className="pc-link" onClick={() => go("shop")}>Get connected</button></>}</Empty></div>;
  }
  return (
    <div className="pc-grid pc-g3">
      {services.map((s) => (
        <button key={s.id} type="button" className="pc-card pc-svc" onClick={() => open(s.id)}>
          <div className="pc-row" style={{ alignItems: "flex-start" }}>
            <span className="pc-svc-ico">{icon(s)}</span>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div className="pc-svc-name">{s.product}</div>
              <div className="pc-muted pc-tiny" style={{ marginTop: 3 }}>{s.msisdn ?? s.identifier}{s.address ? ` · ${s.address}` : ""}</div>
            </div>
            <Status value={s.status} />
          </div>
          {s.in_progress && <div className="pc-busy">⏳ {s.in_progress.action} in progress · order #{s.in_progress.order_id}</div>}
          <div className="pc-svc-foot">
            <span className="pc-num" style={{ fontWeight: 700 }}>{money(s.monthly)}<span className="pc-muted pc-tiny" style={{ fontWeight: 500 }}> / month</span></span>
            <span className="pc-link">Manage →</span>
          </div>
        </button>
      ))}
    </div>
  );
}

// ================================================================ services

export function ServicesPage({ open }: { open: (id: number) => void }) {
  const { home } = usePortal();
  const services = home.services ?? [];
  const loose = (home.lines ?? []).filter((l) => !l.asset_id);
  return (
    <div>
      <div className="pc-page-head"><div><h1>My services</h1><p>Change your plan, move, pause or end a service - every change is priced before you confirm.</p></div></div>
      <ServiceCards services={services} open={open} />
      {loose.length > 0 && (
        <section className="pc-card" style={{ marginTop: 16 }}>
          <div className="pc-card-head"><h2>Mobile numbers</h2></div>
          <ul className="pc-list">
            {loose.map((l) => (
              <li key={l.msisdn} className="pc-item"><span className="pc-item-ico">📱</span>
                <div className="pc-item-main"><b>{l.msisdn}</b><span>{l.plan} · {words(l.payment_type)}</span></div>
                <div className="pc-item-end">{l.payment_type === "prepaid" && <div className="pc-num" style={{ fontWeight: 700 }}>{money(l.balance)}</div>}<Status value={l.status} /></div></li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

type Op = "product_change" | "modify" | "relocate" | "suspend" | "resume" | "disconnect";
const OPS: Record<Op, { icon: string; title: string; sub: string }> = {
  product_change: { icon: "🔄", title: "Change plan", sub: "Upgrade or downgrade" },
  modify: { icon: "🎛️", title: "Change options", sub: "Speed, data and extras" },
  relocate: { icon: "🏠", title: "Move to a new address", sub: "Take the service with you" },
  suspend: { icon: "⏸️", title: "Pause the service", sub: "Travelling? Suspend it for a while" },
  resume: { icon: "▶️", title: "Resume the service", sub: "Back to normal" },
  disconnect: { icon: "⛔", title: "Disconnect", sub: "End this service" },
};
type LineAct = "recharge" | "pack" | "plan";

export function ServiceDrawer({ id, onClose, report }: { id: number; onClose: () => void; report: (assetId: number) => void }) {
  const { api, reload, go } = usePortal();
  const [s, setS] = useState<ServiceDetail | null>(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"overview" | "usage" | "manage">("overview");
  const [flow, setFlow] = useState<Op | null>(null);
  const [lineFlow, setLineFlow] = useState<LineAct | null>(null);
  const load = () => api<ServiceDetail>(`/services/${id}`).then(setS).catch((e) => setError((e as Error).message));
  useEffect(() => { void load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const done = () => { setFlow(null); setLineFlow(null); reload(); void load(); };

  return (
    <Drawer skin="portal" onClose={onClose} icon={s ? icon(s) : "⏳"} title={s?.product ?? "Your service"}
      subtitle={s ? `${s.msisdn ?? s.identifier}${s.address ? ` · ${s.address}` : ""}` : undefined} width="max-w-xl">
      {error && <Alert tone="bad">{error}</Alert>}
      {!s && !error && <div className="pc-skeleton" style={{ height: 220 }} />}
      {s && flow && <ChangeFlow service={s} op={flow} onBack={() => setFlow(null)} onDone={done} />}
      {s && lineFlow && s.line && <LineFlow line={s.line} action={lineFlow} onBack={() => setLineFlow(null)} onDone={done} />}
      {s && !flow && !lineFlow && (
        <>
          <div className="pc-tabs" role="tablist">
            {(["overview", ...(s.line ? ["usage"] : []), "manage"] as const).map((t) => (
              <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t as typeof tab)}>{cap(t)}</button>
            ))}
          </div>
          {s.in_progress && (
            <div style={{ marginBottom: 14 }}><Alert tone="warn">
              <b>{s.in_progress.action}</b> is in progress (order #{s.in_progress.order_id}). Other changes open once it is done.{" "}
              <button type="button" className="pc-link" onClick={() => { onClose(); go("orders", String(s.in_progress?.order_id)); }}>Track it</button>
            </Alert></div>
          )}
          {tab === "overview" && <ServiceOverview s={s} />}
          {tab === "usage" && s.line && <LineUsage line={s.line} />}
          {tab === "manage" && (
            <div className="pc-stack">
              {s.line?.status === "pending" && <Alert tone="warn">Your number is reserved and goes live as soon as your SIM is activated - insert it when it arrives, or pick it up at a store.</Alert>}
              {s.line && s.line.status === "active" && (
                <>
                  <p className="pc-kicker">Mobile</p>
                  <div className="pc-actions">
                    {s.line.payment_type === "prepaid" && <ActionTile icon="⚡" title="Recharge" sub={`Balance ${money(s.line.balance)}`} onClick={() => setLineFlow("recharge")} />}
                    <ActionTile icon="📦" title="Add a pack" sub="Data, minutes, roaming" onClick={() => setLineFlow("pack")} />
                    {s.line.plans.length > 0 && <ActionTile icon="🔄" title="Change plan" sub={s.line.plan} onClick={() => setLineFlow("plan")} />}
                  </div>
                  <LineSwitches line={s.line} onChanged={done} />
                </>
              )}
              {s.can.length > 0 ? (
                <>
                  <p className="pc-kicker">Service</p>
                  <div className="pc-actions">
                    {(Object.keys(OPS) as Op[]).filter((o) => s.can.includes(o) && !(s.line && o === "product_change")).map((o) => (
                      <ActionTile key={o} icon={OPS[o].icon} title={OPS[o].title} sub={OPS[o].sub} danger={o === "disconnect"} onClick={() => setFlow(o)} />
                    ))}
                  </div>
                </>
              ) : !s.in_progress && <Alert>This service can't be changed online right now - raise a request and we'll help.</Alert>}
              <button type="button" className="pc-btn pc-btn-ghost pc-btn-block" onClick={() => report(s.id)}>🛠️ Report a problem with this service</button>
            </div>
          )}
        </>
      )}
    </Drawer>
  );
}

function ActionTile({ icon: ico, title, sub, onClick, danger }: { icon: string; title: string; sub: string; onClick: () => void; danger?: boolean }) {
  return (
    <button type="button" className="pc-option" onClick={onClick} style={danger ? { borderColor: "color-mix(in srgb, var(--pc-bad) 35%, var(--pc-line))" } : undefined}>
      <span className="pc-option-ico">{ico}</span>
      <span style={{ minWidth: 0 }}><b style={{ display: "block", fontSize: 14, color: danger ? "var(--pc-bad)" : undefined }}>{title}</b><span className="pc-muted pc-tiny">{sub}</span></span>
    </button>
  );
}

function ServiceOverview({ s }: { s: ServiceDetail }) {
  return (
    <div className="pc-stack">
      <div className="pc-card" style={{ boxShadow: "none" }}>
        <div className="pc-row pc-between"><span className="pc-kicker">Your plan</span><Status value={s.status} /></div>
        <div className="pc-row pc-between" style={{ marginTop: 8, alignItems: "baseline" }}>
          <b style={{ fontSize: 17 }}>{s.product}</b><span className="pc-price" style={{ fontSize: 22 }}>{money(s.monthly)}<small> /mo</small></span>
        </div>
        {s.promotion && <p className="pc-small" style={{ marginTop: 8 }}>🎁 {s.promotion}{s.commitment_end ? ` · committed until ${date(s.commitment_end)}` : ""}</p>}
      </div>
      {(s.chosen.length > 0 || s.address) && (
        <dl className="pc-kv">
          {s.address && <><dt>Address</dt><dd>{s.address}</dd></>}
          <dt>Service ID</dt><dd>{s.identifier}</dd>
          {s.chosen.map((c) => <Fragment key={c.name}><dt>{c.name}</dt><dd>{String(c.value)}</dd></Fragment>)}
        </dl>
      )}
      {s.details.length > 0 && (
        <details>
          <summary className="pc-link" style={{ cursor: "pointer" }}>Technical details</summary>
          <dl className="pc-kv pc-small" style={{ marginTop: 10 }}>
            {s.details.map((d) => <Fragment key={d.name}><dt>{d.name}</dt><dd>{String(d.value)}</dd></Fragment>)}
          </dl>
        </details>
      )}
      {s.history.length > 0 && (
        <div>
          <p className="pc-kicker" style={{ marginBottom: 6 }}>History</p>
          <ul className="pc-list">
            {s.history.slice().reverse().map((h, i) => (
              <li key={`${h.order_id}-${i}`} className="pc-item"><span className="pc-item-ico">🕘</span>
                <div className="pc-item-main"><b>{h.action}</b><span>Order #{h.order_id}</span></div><Status value={h.status} /></li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function LineUsage({ line }: { line: Line }) {
  const left = Object.entries(line.remaining ?? {}).filter(([k]) => k in { data: 1, voice: 1, sms: 1 });
  return (
    <div className="pc-stack">
      <div className="pc-grid pc-g2">
        {line.payment_type === "prepaid" ? (
          <div className="pc-card" style={{ boxShadow: "none" }}><span className="pc-kicker">Balance</span><div className="pc-big" style={{ fontSize: 26 }}>{money(line.balance)}</div>
            <p className="pc-muted pc-tiny">{line.valid_until ? `Valid until ${date(line.valid_until)}` : ""}</p></div>
        ) : (
          <div className="pc-card" style={{ boxShadow: "none" }}><span className="pc-kicker">Spent this cycle</span><div className="pc-big" style={{ fontSize: 26 }}>{money(line.cycle_spend)}</div>
            {line.credit_limit > 0 && <><Meter used={line.cycle_spend} total={line.credit_limit} /><p className="pc-muted pc-tiny" style={{ marginTop: 6 }}>of {money(line.credit_limit)} limit</p></>}</div>
        )}
        <div className="pc-card" style={{ boxShadow: "none" }}><span className="pc-kicker">Plan</span><div style={{ fontWeight: 700, marginTop: 6 }}>{line.plan}</div>
          <p className="pc-muted pc-tiny" style={{ marginTop: 4 }}>{cap(line.payment_type)} · {line.sim_type === "esim" ? "eSIM" : "SIM"} · roaming {line.roaming ? "on" : "off"}</p></div>
      </div>
      <div>
        <p className="pc-kicker" style={{ marginBottom: 8 }}>What's left</p>
        {left.length ? (
          <div className="pc-grid pc-g3">{left.map(([k, v]) => (
            <div key={k} className="pc-card" style={{ boxShadow: "none", padding: 14 }}>
              <span className="pc-kicker">{k === "voice" ? "Calls" : k === "sms" ? "SMS" : "Data"}</span>
              <div className="pc-num" style={{ fontSize: 20, fontWeight: 750, marginTop: 4 }}>{amount(k, v)}</div><span className="pc-muted pc-tiny">left</span>
            </div>
          ))}</div>
        ) : <p className="pc-muted pc-small">No allowance left - add a pack to keep going.</p>}
      </div>
      {line.packs.length > 0 && (
        <ul className="pc-list">{line.packs.map((p) => (
          <li key={`${p.name}-${p.valid_to}`} className="pc-item"><span className="pc-item-ico">{p.kind === "plan" ? "📶" : "📦"}</span>
            <div className="pc-item-main"><b>{p.name}</b><span>{allowanceText(p.remaining) || "—"} · until {date(p.valid_to)}</span></div></li>
        ))}</ul>
      )}
      {line.barrings.length > 0 && <Alert tone="warn">Barred: {line.barrings.map(words).join(", ")}</Alert>}
    </div>
  );
}

function LineSwitches({ line, onChanged }: { line: Line; onChanged: () => void }) {
  const { api, toast } = usePortal();
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [lost, setLost] = useState(false);
  const act = (action: string, values: Record<string, unknown>, done: string) => {
    setBusy(action + JSON.stringify(values));
    setError("");
    api(`/lines/${line.msisdn}/${action}`, { values }).then(() => { toast(done); onChanged(); }).catch((e) => setError((e as Error).message)).finally(() => setBusy(""));
  };
  const barred = (b: string) => line.barrings.includes(b);
  const toggles = [
    { key: "roaming", label: "International roaming", on: line.roaming, run: () => act("roaming", { on: !line.roaming }, `Roaming turned ${line.roaming ? "off" : "on"}`) },
    ...(["international", "premium", "data"] as const).map((b) => ({
      key: b, label: { international: "Allow international calls", premium: "Allow premium-rate numbers", data: "Mobile data" }[b], on: !barred(b),
      run: () => act("bar", { barring: b, on: !barred(b) }, barred(b) ? "Turned on" : "Turned off"),
    })),
  ];
  return (
    <div className="pc-card" style={{ boxShadow: "none", padding: 14 }}>
      {toggles.map((t) => (
        <div key={t.key} className="pc-row pc-between" style={{ padding: "8px 0" }}>
          <span className="pc-small">{t.label}</span>
          <button type="button" role="switch" aria-checked={t.on} disabled={!!busy} onClick={t.run} className="pc-pill" aria-pressed={t.on}>{t.on ? "On" : "Off"}</button>
        </div>
      ))}
      {error && <Alert tone="bad">{error}</Alert>}
      {!barred("lost_stolen") && (lost ? (
        <div style={{ marginTop: 10 }}><Alert tone="warn">This blocks your number at once so nobody can use it. To unblock it later, visit a store or call us with ID.
          <div className="pc-row" style={{ marginTop: 10 }}>
            <button type="button" className="pc-btn pc-btn-danger pc-btn-sm" disabled={!!busy} onClick={() => act("bar", { barring: "lost_stolen", on: true, reason: "Phone or SIM lost / stolen - reported on the portal" }, "Your number is blocked")}>Block my number</button>
            <button type="button" className="pc-btn pc-btn-ghost pc-btn-sm" onClick={() => setLost(false)}>Cancel</button></div></Alert></div>
      ) : <button type="button" className="pc-link" style={{ marginTop: 8, color: "var(--pc-bad)" }} onClick={() => setLost(true)}>Lost your phone or SIM?</button>)}
    </div>
  );
}

function LineFlow({ line, action, onBack, onDone }: { line: Line; action: LineAct; onBack: () => void; onDone: () => void }) {
  const { api } = usePortal();
  const [pick, setPick] = useState<string | null>(null);
  const [amt, setAmt] = useState("299");
  const [method, setMethod] = useState<"upi" | "net_banking" | "wallet">("upi");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [ok, setOk] = useState("");
  const submit = () => {
    setBusy(true);
    setError("");
    const values = action === "recharge" ? { amount: Number(amt), payment_method: method } : action === "pack" ? { pack: pick } : { plan: pick };
    api<{ line: Line }>(`/lines/${line.msisdn}/${action}`, { values })
      .then((r) => setOk(action === "recharge" ? `New balance ${money(r.line.balance)}` : action === "pack" ? `${pick} is active` : `You're now on ${r.line.plan}`))
      .catch((e) => setError((e as Error).message)).finally(() => setBusy(false));
  };
  if (ok) return <div className="pc-stack"><Success title="Done">{ok}</Success><button type="button" className="pc-btn pc-btn-primary pc-btn-block" onClick={onDone}>Back to my service</button></div>;
  const title = { recharge: "Recharge", pack: "Add a pack", plan: "Change plan" }[action];
  return (
    <div className="pc-stack">
      <button type="button" className="pc-link" onClick={onBack}>← Back</button>
      <h3 style={{ fontSize: 18 }}>{title} · {line.msisdn}</h3>
      {action === "recharge" && (
        <>
          <div className="pc-pills">{["99", "199", "299", "499", "999"].map((v) => <button key={v} type="button" className="pc-pill" aria-pressed={amt === v} onClick={() => setAmt(v)}>{money(v)}</button>)}</div>
          <label className="pc-field"><span>Amount</span><input className="pc-input" inputMode="decimal" value={amt} onChange={(e) => setAmt(e.target.value.replace(/[^\d.]/g, ""))} /></label>
          <PayMethods value={method} onChange={(m) => setMethod(m as typeof method)} />
        </>
      )}
      {action === "pack" && (line.packs_on_sale.length ? (
        <Choice value={pick} onChange={setPick} options={line.packs_on_sale.map((p) => ({ value: p.name, icon: p.kind === "roaming" ? "✈️" : p.kind === "vas" ? "🎵" : "📦",
          title: p.name, sub: `${allowanceText(p.allowance) || cap(p.kind)} · ${p.validity_days} days`, end: <b className="pc-num">{money(p.price)}</b> }))} />
      ) : <Empty icon="📦">No packs on sale right now.</Empty>)}
      {action === "plan" && (
        <Choice value={pick} onChange={setPick} options={line.plans.map((p) => ({ value: p.name, icon: "📶", title: p.name,
          sub: `${allowanceText(p.allowance) || "Pay as you go"} · ${p.validity_days} days`, end: <b className="pc-num">{money(p.price)}</b> }))} />
      )}
      {action === "pack" && line.payment_type === "prepaid" && <p className="pc-muted pc-tiny">Paid from your balance ({money(line.balance)}).</p>}
      {action === "pack" && line.payment_type !== "prepaid" && <p className="pc-muted pc-tiny">Added to your next bill.</p>}
      {error && <Alert tone="bad">{error}</Alert>}
      <button type="button" className="pc-btn pc-btn-primary pc-btn-block" disabled={busy || (action === "recharge" ? !(Number(amt) > 0) : !pick)} onClick={submit}>
        {busy ? "Working…" : action === "recharge" ? `Pay ${money(amt)}` : "Confirm"}
      </button>
    </div>
  );
}

type Priced = { current_monthly?: number; new_monthly?: number; monthly_change?: number; one_time?: number; promotion_penalty?: number; commitment_end?: string;
  direction?: string; lines?: { action: string; product: string; net_price: number; price_type: string }[] };
type Changed = { order_id?: number; retention_window_deadline?: string; retained?: boolean; route?: string; suspension_grace_deadline?: string; due_date?: string };

function ChangeFlow({ service, op, onBack, onDone }: { service: ServiceDetail; op: Op; onBack: () => void; onDone: () => void }) {
  const { api } = usePortal();
  const [plan, setPlan] = useState<string | null>(null);
  const [opts, setOpts] = useState<Record<string, string>>(() => Object.fromEntries(service.options.map((o) => [o.name, String(o.current ?? "")])));
  const [site, setSite] = useState("");
  const [when, setWhen] = useState("");
  const [reason, setReason] = useState("");
  const [priced, setPriced] = useState<Priced | null>(null);
  const [result, setResult] = useState<Changed | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const values = useMemo(() => {
    const v: Record<string, unknown> = {};
    if (op === "product_change") v.offering_name = plan;
    if (op === "modify") v.pricing_attributes = Object.fromEntries(Object.entries(opts).filter(([k, val]) => String(service.options.find((o) => o.name === k)?.current ?? "") !== val));
    if (op === "relocate") v.target_site = site;
    if (when) v.due_date = when;
    if (reason) v.reason = reason;
    return v;
  }, [op, plan, opts, site, when, reason, service.options]);
  const ready = op === "product_change" ? !!plan : op === "modify" ? Object.keys(values.pricing_attributes as object).length > 0 : op === "relocate" ? site.trim().length >= 10 : true;
  const run = (path: "price" | "change") => {
    setBusy(true);
    setError("");
    api<Priced & Changed>(`/services/${service.id}/${path}`, { operation: op, values })
      .then((r) => (path === "price" ? setPriced(r) : setResult(r))).catch((e) => setError((e as Error).message)).finally(() => setBusy(false));
  };
  const meta = OPS[op];

  if (result) {
    const text = result.retention_window_deadline
      ? `We've got your request. Your service stays on while our team reviews it - they may call you with an offer before ${date(result.retention_window_deadline)}.`
      : result.route === "quote" ? "Your Account Manager will send you a quote for this change to approve."
      : `Order #${result.order_id} is placed${result.due_date ? ` for ${date(result.due_date)}` : ""}. You can follow it under Orders.`;
    return <div className="pc-stack"><Success title={result.retention_window_deadline ? "Request received" : "Change ordered"}>{text}</Success>
      <button type="button" className="pc-btn pc-btn-primary pc-btn-block" onClick={onDone}>Done</button></div>;
  }

  return (
    <div className="pc-stack">
      <button type="button" className="pc-link" onClick={priced ? () => setPriced(null) : onBack}>← Back</button>
      <div className="pc-row"><span className="pc-option-ico">{meta.icon}</span><div><h3 style={{ fontSize: 18 }}>{meta.title}</h3><p className="pc-muted pc-small">{service.product}</p></div></div>
      {!priced ? (
        <>
          {op === "product_change" && <Choice value={plan} onChange={setPlan} options={service.plans.map((p) => ({ value: p.name, icon: p.price > service.monthly ? "⬆️" : "⬇️",
            title: p.name, sub: p.price > service.monthly ? "Upgrade" : p.price < service.monthly ? "Downgrade" : "Same price", end: <b className="pc-num">{money(p.price)}<span className="pc-muted pc-tiny">/mo</span></b> }))} />}
          {op === "modify" && service.options.map((o) => (
            <label key={o.name} className="pc-field"><span>{o.name}{o.unit ? ` (${o.unit})` : ""}</span>
              <select className="pc-input" value={opts[o.name] ?? ""} onChange={(e) => setOpts({ ...opts, [o.name]: e.target.value })}>
                {o.values.map((v) => <option key={v.value} value={v.value}>{v.value}{v.extra ? ` (+${money(v.extra)}/mo)` : ""}</option>)}
              </select></label>
          ))}
          {op === "relocate" && <label className="pc-field"><span>New address</span><textarea className="pc-input" value={site} onChange={(e) => setSite(e.target.value)} placeholder="Flat / house, street, area, city, PIN code" />
            <small>We check the service is available there before the move.</small></label>}
          {["relocate", "suspend", "product_change", "modify"].includes(op) && (
            <label className="pc-field"><span>{op === "relocate" ? "Moving date" : op === "suspend" ? "Pause from" : "From"} <span className="pc-muted">(optional)</span></span>
              <input className="pc-input" type="date" min={new Date().toISOString().slice(0, 10)} value={when} onChange={(e) => setWhen(e.target.value)} /><small>Leave empty for as soon as possible.</small></label>
          )}
          {op === "disconnect" && (
            <>
              <Alert tone="warn">Disconnecting ends the service for good{service.commitment_end ? ` - you're committed until ${date(service.commitment_end)}, so an early-exit charge may apply` : ""}. Want a cheaper plan or a pause instead? Look at Change plan or Pause.</Alert>
              <label className="pc-field"><span>Why are you leaving?</span>
                <select className="pc-input" value={reason} onChange={(e) => setReason(e.target.value)}>
                  <option value="">Choose…</option>{["Moving abroad", "Too expensive", "Service quality", "Switching provider", "Don't need it anymore", "Other"].map((r) => <option key={r}>{r}</option>)}
                </select></label>
            </>
          )}
          {op === "suspend" && <label className="pc-field"><span>Reason <span className="pc-muted">(optional)</span></span><input className="pc-input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. travelling for two months" /></label>}
          {error && <Alert tone="bad">{error}</Alert>}
          <button type="button" className="pc-btn pc-btn-primary pc-btn-block" disabled={busy || !ready} onClick={() => run("price")}>{busy ? "Working out the price…" : "See the price"}</button>
        </>
      ) : (
        <>
          <div className="pc-card" style={{ boxShadow: "none" }}>
            <dl className="pc-kv">
              <dt>Today</dt><dd>{money(priced.current_monthly)}/mo</dd>
              <dt>After the change</dt><dd style={{ color: "var(--pc-accent)" }}>{money(priced.new_monthly)}/mo</dd>
              {!!priced.monthly_change && <><dt>Difference</dt><dd>{(priced.monthly_change ?? 0) > 0 ? "+" : ""}{money(priced.monthly_change)}/mo</dd></>}
              {!!priced.one_time && <><dt>One-time charges</dt><dd>{money(priced.one_time)}</dd></>}
              {!!priced.promotion_penalty && <><dt>Early-exit charge</dt><dd style={{ color: "var(--pc-bad)" }}>{money(priced.promotion_penalty)}</dd></>}
            </dl>
          </div>
          {priced.lines && priced.lines.length > 0 && (
            <details><summary className="pc-link" style={{ cursor: "pointer" }}>What changes on your order</summary>
              <ul className="pc-list" style={{ marginTop: 6 }}>{priced.lines.map((l, i) => (
                <li key={i} className="pc-item pc-small"><span className="pc-chip">{l.action}</span><div className="pc-item-main"><b>{l.product}</b></div><span className="pc-num">{money(l.net_price)}{l.price_type === "recurring" ? "/mo" : ""}</span></li>
              ))}</ul></details>
          )}
          <p className="pc-muted pc-tiny">Charges show on your next bill. Nothing changes until the work is done - you can follow it under Orders.</p>
          {error && <Alert tone="bad">{error}</Alert>}
          <button type="button" className={`pc-btn pc-btn-block ${op === "disconnect" ? "pc-btn-danger" : "pc-btn-primary"}`} disabled={busy} onClick={() => run("change")}>
            {busy ? "Placing it…" : `Confirm - ${meta.title.toLowerCase()}`}
          </button>
        </>
      )}
    </div>
  );
}

// ================================================================ bills

export function BillsPage({ openBill, pay }: { openBill: (n: string) => void; pay: (invoice?: string) => void }) {
  const { home, slug, token, toast } = usePortal();
  const b = home.bills as Bills | undefined;
  const [tab, setTab] = useState<"bills" | "payments" | "usage">("bills");
  if (!b) return <div className="pc-skeleton" style={{ height: 300 }} />;
  const due = Math.max(0, Number(b.balance));
  const download = (n: string) => blob(slug, `/bills/${n}/pdf`, token).then((file) => {
    const url = URL.createObjectURL(file);
    const a = Object.assign(document.createElement("a"), { href: url, download: `${n}.pdf` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }).catch((e) => toast((e as Error).message));
  return (
    <div>
      <div className="pc-page-head"><div><h1>Bills &amp; payments</h1><p>Every bill explained in plain words, downloadable, and payable in a tap.</p></div>
        <button type="button" className="pc-btn pc-btn-primary" disabled={due <= 0} onClick={() => pay()}>Pay {money(due)}</button></div>
      <div className="pc-grid pc-g4" style={{ marginBottom: 16 }}>
        <Stat label="Amount due" value={money(due)} note={b.due_date ? `by ${date(b.due_date)}` : "nothing to pay"} />
        <Stat label="Overdue" value={money(b.overdue)} note={b.overdue > 0 ? "please pay to avoid a stop" : "you're up to date"} tone={b.overdue > 0 ? "bad" : undefined} />
        <Stat label="Next bill so far" value={money(b.next_bill?.total ?? 0)} note={b.next_bill ? `on ${date(b.next_bill.next_invoice_date)}` : ""} />
        <Stat label="Paying with" value={b.card_on_file ? `•••• ${b.card_on_file}` : "UPI / net banking"} note={b.bill_media ? `bills by ${b.bill_media}` : ""} small />
      </div>
      <div className="pc-tabs" role="tablist" style={{ maxWidth: 420 }}>
        {(["bills", "payments", "usage"] as const).map((t) => <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>{cap(t)}</button>)}
      </div>
      {tab === "bills" && (
        <section className="pc-card">
          {b.invoices.length ? (
            <ul className="pc-list">{b.invoices.map((i) => (
              <li key={i.invoice_number} className="pc-item">
                <span className="pc-item-ico">🧾</span>
                <button type="button" className="pc-item-main pc-item-btn" onClick={() => openBill(i.invoice_number)}>
                  <b>{date(i.period_start, false)} – {date(i.period_end)}</b><span>{i.invoice_number} · due {date(i.due_date)}</span></button>
                <div className="pc-item-end"><div className="pc-num" style={{ fontWeight: 700 }}>{money(i.total)}</div><Status value={i.status} /></div>
                <div className="pc-row" style={{ gap: 6 }}>
                  <button type="button" className="pc-icon-btn" title="Download PDF" aria-label={`Download ${i.invoice_number}`} onClick={() => download(i.invoice_number)}>⬇</button>
                  {i.balance_due > 0 && <button type="button" className="pc-btn pc-btn-soft pc-btn-sm" onClick={() => pay(i.invoice_number)}>Pay</button>}
                </div>
              </li>
            ))}</ul>
          ) : <Empty icon="🧾">Your first bill appears here once your service has run a billing period.</Empty>}
        </section>
      )}
      {tab === "payments" && (
        <section className="pc-card">
          {b.payments.length ? (
            <ul className="pc-list">{b.payments.map((p) => (
              <li key={p.number} className="pc-item"><span className="pc-item-ico">💳</span>
                <div className="pc-item-main"><b>{money(p.amount)} · {cap(p.method)}</b><span>{p.number} · {date(p.at)}{p.bills.length ? ` · for ${p.bills.join(", ")}` : ""}</span></div><Status value={p.status} /></li>
            ))}</ul>
          ) : <Empty icon="💳">No payments yet.</Empty>}
        </section>
      )}
      {tab === "usage" && <UsageChart usage={b.usage} allowances={b.allowances} />}
    </div>
  );
}

function Stat({ label, value, note, tone, small }: { label: string; value: string; note?: string; tone?: "bad"; small?: boolean }) {
  return (
    <div className="pc-card">
      <span className="pc-kicker">{label}</span>
      <div className="pc-big" style={{ fontSize: small ? 19 : 25, marginTop: 6, color: tone === "bad" ? "var(--pc-bad)" : undefined }}>{value}</div>
      {note && <p className="pc-muted pc-tiny" style={{ marginTop: 4 }}>{note}</p>}
    </div>
  );
}

/** Usage charges by month - one series (the title names it), thin bars, hover for the figure, the table below. */
function UsageChart({ usage, allowances }: { usage: Bills["usage"]; allowances: Bills["allowances"] }) {
  const top = Math.max(1, ...usage.map((u) => u.amount));
  const month = (m: string) => new Date(`${m}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short" });
  return (
    <div className="pc-grid pc-g2">
      <section className="pc-card">
        <div className="pc-card-head"><h2>Usage charges by month</h2></div>
        {usage.length ? (
          <>
            <div className="pc-chart" role="img" aria-label="Usage charges by month">
              {usage.map((u) => (
                <div key={u.month} className="pc-bar" tabIndex={0}>
                  <span className="pc-bar-tip">{month(u.month)}: {money(u.amount)}</span>
                  <i style={{ height: `${(u.amount / top) * 100}%` }} />
                </div>
              ))}
            </div>
            <div className="pc-chart-x">{usage.map((u) => <span key={u.month}>{month(u.month)}</span>)}</div>
            <table className="pc-small" style={{ width: "100%", marginTop: 14, borderCollapse: "collapse" }}>
              <thead><tr className="pc-muted"><th style={{ textAlign: "left", fontWeight: 500 }}>Month</th><th style={{ textAlign: "right", fontWeight: 500 }}>Data</th><th style={{ textAlign: "right", fontWeight: 500 }}>Calls</th><th style={{ textAlign: "right", fontWeight: 500 }}>Charged</th></tr></thead>
              <tbody>{usage.slice().reverse().map((u) => (
                <tr key={u.month} style={{ borderTop: "1px solid var(--pc-line)" }}><td style={{ padding: "7px 0" }}>{month(u.month)}</td><td style={{ textAlign: "right" }}>{amount("data", u.data)}</td>
                  <td style={{ textAlign: "right" }}>{amount("voice", u.voice)}</td><td style={{ textAlign: "right" }} className="pc-num">{money(u.amount)}</td></tr>
              ))}</tbody>
            </table>
          </>
        ) : <Empty icon="📊">No usage recorded in the last six months.</Empty>}
      </section>
      <section className="pc-card">
        <div className="pc-card-head"><h2>Allowances this period</h2></div>
        {allowances.length ? allowances.map((a) => (
          <div key={a.name} style={{ marginBottom: 14 }}>
            <div className="pc-row pc-between pc-small"><span>{a.name}</span><b className="pc-num">{a.remaining.toLocaleString("en-IN")} {a.unit} left</b></div>
            <Meter used={a.used} total={a.granted} />
          </div>
        )) : <Empty icon="📶">No allowances on your plan.</Empty>}
      </section>
    </div>
  );
}

type BillView = { invoice: Bills["invoices"][number] & { adjustments: number; credited: number }; lines: { kind: string; description: string; service: string; quantity: number; amount: number }[];
  explanation: { headline: string; points: string[]; by: string } | null; changes: { part: string; previous: number; now: number; change: number }[];
  previous: { invoice_number: string; total: number } | null };

export function BillDrawer({ number, onClose, pay }: { number: string; onClose: () => void; pay: (invoice: string) => void }) {
  const { api, slug, token, toast } = usePortal();
  const [b, setB] = useState<BillView | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { api<BillView>(`/bills/${number}`).then(setB).catch((e) => setError((e as Error).message)); }, [number]); // eslint-disable-line react-hooks/exhaustive-deps
  const download = () => blob(slug, `/bills/${number}/pdf`, token).then((file) => {
    const url = URL.createObjectURL(file);
    Object.assign(document.createElement("a"), { href: url, download: `${number}.pdf` }).click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }).catch((e) => toast((e as Error).message));
  const i = b?.invoice;
  const parts = i ? ([["Monthly charges", i.recurring], ["Usage", i.usage], ["One-time", i.one_time], ["Adjustments", i.adjustments], ["Taxes", i.taxes]] as [string, number][]).filter(([, v]) => Math.abs(v) >= 0.01) : [];
  return (
    <Drawer skin="portal" onClose={onClose} icon="🧾" title={`Bill ${number}`} subtitle={i ? `${date(i.period_start)} – ${date(i.period_end)}` : undefined}
      footer={i && <><button type="button" className="pc-btn pc-btn-ghost" onClick={download}>⬇ Download PDF</button>
        {i.balance_due > 0 && <button type="button" className="pc-btn pc-btn-primary" onClick={() => pay(number)}>Pay {money(i.balance_due)}</button>}</>}>
      {error && <Alert tone="bad">{error}</Alert>}
      {!b && !error && <div className="pc-skeleton" style={{ height: 260 }} />}
      {b && i && (
        <div className="pc-stack">
          <div className="pc-row pc-between"><div><span className="pc-kicker">Total</span><div className="pc-big">{money(i.total)}</div></div>
            <div style={{ textAlign: "right" }}><Status value={i.status} /><p className="pc-muted pc-tiny" style={{ marginTop: 6 }}>Due {date(i.due_date)}</p></div></div>
          {b.explanation && (
            <div className="pc-card" style={{ boxShadow: "none", background: "var(--pc-accent-soft)", borderColor: "transparent" }}>
              <p className="pc-kicker" style={{ color: "var(--pc-accent)" }}>{b.explanation.by === "ai" ? "✨ Your bill, explained" : "Your bill, explained"}</p>
              <p style={{ fontWeight: 600, marginTop: 6, lineHeight: 1.45 }}>{b.explanation.headline}</p>
              <ul style={{ margin: "8px 0 0", paddingLeft: 18, lineHeight: 1.55 }} className="pc-small">{b.explanation.points.map((p, n) => <li key={n}>{p}</li>)}</ul>
            </div>
          )}
          <div>
            <p className="pc-kicker" style={{ marginBottom: 8 }}>What it's made of</p>
            <div style={{ display: "flex", height: 10, borderRadius: 999, overflow: "hidden", gap: 2, marginBottom: 10 }} aria-hidden>
              {parts.filter(([, v]) => v > 0).map(([k, v], n) => <span key={k} title={`${k} ${money(v)}`} style={{ flex: v, background: `color-mix(in srgb, var(--pc-accent) ${100 - n * 18}%, var(--pc-surface-2))` }} />)}
            </div>
            <dl className="pc-kv pc-small">{parts.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{money(v)}</dd></Fragment>)}</dl>
          </div>
          {b.lines.length > 0 && (
            <div><p className="pc-kicker" style={{ marginBottom: 4 }}>Every item</p>
              <ul className="pc-list">{b.lines.map((l, n) => (
                <li key={n} className="pc-item pc-small"><div className="pc-item-main"><b>{l.description || cap(l.kind)}</b>{l.service && <span>{l.service}</span>}</div><span className="pc-num">{money(l.amount)}</span></li>
              ))}</ul></div>
          )}
          {b.previous && <p className="pc-muted pc-small">Previous bill {b.previous.invoice_number}: {money(b.previous.total)}</p>}
          {i.paid > 0 && <p className="pc-small">Paid so far: <b>{money(i.paid)}</b></p>}
        </div>
      )}
    </Drawer>
  );
}

function PayMethods({ value, onChange, card }: { value: string; onChange: (v: string) => void; card?: string | null }) {
  return <Choice value={value} onChange={onChange} options={[
    { value: "upi", icon: "📲", title: "UPI", sub: "Any UPI app" },
    { value: "net_banking", icon: "🏦", title: "Net banking", sub: "All major banks" },
    { value: "wallet", icon: "👛", title: "Wallet", sub: "Paytm, PhonePe and more" },
    ...(card ? [{ value: "card", icon: "💳", title: `Card •••• ${card}`, sub: "Saved on your account" }] : []),
  ]} />;
}

export function PayModal({ invoice, onClose }: { invoice?: string; onClose: () => void }) {
  const { home, api, reload } = usePortal();
  const b = home.bills as Bills | undefined;
  const bill = invoice ? b?.invoices.find((i) => i.invoice_number === invoice) : undefined;
  const owed = Math.max(0, Number(bill ? bill.balance_due : b?.balance ?? 0));
  const [amt, setAmt] = useState(owed ? String(owed) : "");
  const [method, setMethod] = useState("upi");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState<{ confirmation: string; amount: number; balance: number } | null>(null);
  const submit = () => {
    setBusy(true);
    setError("");
    api<{ confirmation: string; amount: number; balance: number }>("/pay", { amount: Number(amt), method, invoice: invoice ?? "" })
      .then((r) => { setDone(r); reload(); }).catch((e) => setError((e as Error).message)).finally(() => setBusy(false));
  };
  return (
    <Modal skin="portal" size="sm" onClose={onClose} busy={busy} icon="💳" title={done ? "Payment received" : "Pay your bill"} subtitle={!done ? (invoice ? `Bill ${invoice}` : "Oldest bills are paid first") : undefined}
      footer={done ? <button type="button" className="pc-btn pc-btn-primary" onClick={onClose}>Done</button>
        : <button type="button" className="pc-btn pc-btn-primary pc-btn-block" disabled={busy || !(Number(amt) > 0)} onClick={submit}>{busy ? "Processing…" : `Pay ${money(amt)}`}</button>}>
      {done ? (
        <Success title={`${money(done.amount)} paid`}>Reference <b>{done.confirmation}</b>. {done.balance > 0 ? `Still to pay: ${money(done.balance)}.` : "You're all paid up."}</Success>
      ) : (
        <div className="pc-stack">
          <label className="pc-field"><span>Amount</span><input className="pc-input pc-num" style={{ fontSize: 22, fontWeight: 700 }} inputMode="decimal" value={amt} onChange={(e) => setAmt(e.target.value.replace(/[^\d.]/g, ""))} />
            {owed > 0 && Number(amt) !== owed && <small><button type="button" className="pc-link" onClick={() => setAmt(String(owed))}>Pay the full {money(owed)}</button></small>}</label>
          <PayMethods value={method} onChange={setMethod} card={b?.card_on_file} />
          {error && <Alert tone="bad">{error}</Alert>}
          <p className="pc-muted pc-tiny">🔒 Payments are confirmed at once and show on your account straight away.</p>
        </div>
      )}
    </Modal>
  );
}

// ================================================================ orders

export function OrdersPage({ open }: { open: (id: number) => void }) {
  const { home } = usePortal();
  const orders = home.orders ?? [];
  const [show, setShow] = useState<"open" | "all">("open");
  const list = show === "open" ? orders.filter((o) => o.open) : orders;
  return (
    <div>
      <div className="pc-page-head"><div><h1>Orders</h1><p>New connections and changes to your services, step by step.</p></div></div>
      <div className="pc-tabs" style={{ maxWidth: 300 }}>{(["open", "all"] as const).map((t) => <button key={t} type="button" aria-selected={show === t} onClick={() => setShow(t)}>{t === "open" ? `In progress (${orders.filter((o) => o.open).length})` : "All"}</button>)}</div>
      <section className="pc-card">
        {list.length ? <ul className="pc-list">{list.map((o) => <OrderItem key={o.id} o={o} open={open} />)}</ul>
          : <Empty icon="📦">{show === "open" ? "Nothing in progress." : "No orders yet."}</Empty>}
      </section>
    </div>
  );
}

function OrderItem({ o, open }: { o: OrderRow; open: (id: number) => void }) {
  return (
    <li className="pc-item">
      <span className="pc-item-ico">{o.kind === "New connection" ? "✨" : "🔧"}</span>
      <button type="button" className="pc-item-main pc-item-btn" onClick={() => open(o.id)}>
        <b>{o.kind}{o.products.length ? ` · ${o.products.join(", ")}` : ""}</b><span>#{o.number}{o.created_at ? ` · ${date(o.created_at)}` : ""}{o.on_hold ? " · on hold" : ""}</span>
      </button>
      <div className="pc-item-end"><Status value={o.status} /></div>
    </li>
  );
}

export function OrderDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { api, reload, toast } = usePortal();
  const [o, setO] = useState<OrderDetail | null>(null);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api<OrderDetail>(`/orders/${id}`).then(setO).catch((e) => setError((e as Error).message)); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const cancel = () => {
    setBusy(true);
    api<OrderDetail>(`/orders/${id}/cancel`, {}).then((r) => { setO(r); setConfirm(false); reload(); toast("Change cancelled - your service stays as it is"); })
      .catch((e) => setError((e as Error).message)).finally(() => setBusy(false));
  };
  return (
    <Drawer skin="portal" onClose={onClose} icon="📦" title={o ? `${o.kind} · #${o.number}` : "Order"} subtitle={o?.products.join(", ")} busy={busy}
      footer={o?.can_cancel && (confirm
        ? <><span className="pc-small pc-muted" style={{ marginRight: "auto" }}>Cancel this change?</span><button type="button" className="pc-btn pc-btn-ghost" onClick={() => setConfirm(false)}>Keep it</button>
          <button type="button" className="pc-btn pc-btn-danger" disabled={busy} onClick={cancel}>Yes, cancel</button></>
        : <button type="button" className="pc-btn pc-btn-ghost" onClick={() => setConfirm(true)}>Cancel this change</button>)}>
      {error && <Alert tone="bad">{error}</Alert>}
      {!o && !error && <div className="pc-skeleton" style={{ height: 240 }} />}
      {o && (
        <div className="pc-stack">
          <div className="pc-row pc-between"><Status value={o.status} />{o.created_at && <span className="pc-muted pc-small">Placed {date(o.created_at)}</span>}</div>
          <div className="pc-card" style={{ boxShadow: "none" }}><Steps steps={o.progress} /></div>
          {o.hold_reason && <Alert tone="warn">On hold: {o.hold_reason}</Alert>}
          {o.installation_address && <dl className="pc-kv pc-small"><dt>Address</dt><dd>{o.installation_address}</dd>{o.channel && <><dt>Ordered on</dt><dd>{o.channel}</dd></>}</dl>}
          {o.lines.length > 0 && (
            <div><p className="pc-kicker" style={{ marginBottom: 4 }}>What's on it</p>
              <ul className="pc-list">{o.lines.map((l, n) => (
                <li key={n} className="pc-item pc-small"><span className="pc-chip">{l.action === "-" ? "Keep" : l.action}</span><div className="pc-item-main"><b>{l.quantity > 1 ? `${l.quantity} × ` : ""}{l.product}</b></div>
                  <span className="pc-num">{money(l.price)}{l.price_type === "recurring" ? "/mo" : ""}</span></li>
              ))}</ul></div>
          )}
          <dl className="pc-kv pc-small"><dt>Monthly</dt><dd>{money(o.totals.recurring)}</dd>{!!o.totals.one_time && <><dt>One-time</dt><dd>{money(o.totals.one_time)}</dd></>}</dl>
          {o.shipments.length > 0 && o.shipments.map((s, n) => <Alert key={n}>📮 {s.carrier} {s.tracking_number} - {words(s.status)}</Alert>)}
          {o.milestones.length > 0 && (
            <div><p className="pc-kicker" style={{ marginBottom: 4 }}>Timeline</p>
              <ul className="pc-list">{o.milestones.slice().reverse().map((m, n) => <li key={n} className="pc-item pc-small"><span>•</span><div className="pc-item-main"><b>{m.label}</b></div><span className="pc-muted">{date(m.at)}</span></li>)}</ul></div>
          )}
        </div>
      )}
    </Drawer>
  );
}

// ================================================================ support

export function SupportPage({ about, clearAbout }: { about: number | null; clearAbout: () => void }) {
  const { home, api, reload } = usePortal();
  const [topic, setTopic] = useState("");
  const [asset, setAsset] = useState<string>(about ? String(about) : "");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [made, setMade] = useState<number | null>(null);
  useEffect(() => { if (about) setAsset(String(about)); }, [about]);
  const tickets = home.tickets ?? [];
  const submit = () => {
    setBusy(true);
    setError("");
    api<{ ticket_id: number }>("/tickets", { description: text, topic, asset_id: asset ? Number(asset) : null })
      .then((r) => { setMade(r.ticket_id); setText(""); setTopic(""); clearAbout(); reload(); }).catch((e) => setError((e as Error).message)).finally(() => setBusy(false));
  };
  const topics: Record<string, string> = { no_service: "📵", slow: "🐢", device: "📟", billing: "🧾", move: "🏠", other: "💬" };
  return (
    <div>
      <div className="pc-page-head"><div><h1>Help &amp; support</h1><p>Tell us what's wrong - we'll get on it and keep you posted here.</p></div></div>
      <div className="pc-grid pc-g2">
        <section className="pc-card">
          {made ? (
            <div className="pc-stack"><Success title={`Request #${made} raised`}>We've logged it and will be in touch. Follow its progress on the right.</Success>
              <button type="button" className="pc-btn pc-btn-ghost pc-btn-block" onClick={() => setMade(null)}>Raise another</button></div>
          ) : (
            <div className="pc-stack">
              <p className="pc-kicker">What is it about?</p>
              <div className="pc-pills">{(home.topics ?? []).map((t) => (
                <button key={t.key} type="button" className="pc-pill" aria-pressed={topic === t.key} onClick={() => setTopic(t.key)}>{topics[t.key] ?? "•"} {t.label}</button>
              ))}</div>
              {(home.services ?? []).length > 0 && (
                <label className="pc-field"><span>Which service?</span>
                  <select className="pc-input" value={asset} onChange={(e) => setAsset(e.target.value)}>
                    <option value="">Not about a particular service</option>
                    {(home.services ?? []).map((s) => <option key={s.id} value={s.id}>{s.product} · {s.msisdn ?? s.identifier}</option>)}
                  </select></label>
              )}
              <label className="pc-field"><span>Describe the problem</span>
                <textarea className="pc-input" rows={5} value={text} onChange={(e) => setText(e.target.value)} placeholder="What happened, since when, anything you've already tried…" />
                <small>{text.trim().length < 10 ? "A few more words help us fix it faster." : "Thanks - that's helpful."}</small></label>
              {error && <Alert tone="bad">{error}</Alert>}
              <button type="button" className="pc-btn pc-btn-primary pc-btn-block" disabled={busy || text.trim().length < 10} onClick={submit}>{busy ? "Sending…" : "Raise a request"}</button>
            </div>
          )}
        </section>
        <section className="pc-card">
          <div className="pc-card-head"><h2>My requests</h2></div>
          {tickets.length ? (
            <ul className="pc-list">{tickets.map((t) => (
              <li key={t.id} className="pc-item" style={{ alignItems: "flex-start" }}><span className="pc-item-ico">🛠️</span>
                <div className="pc-item-main"><b>#{t.id} · {cap(t.category)}</b><span style={{ whiteSpace: "normal" }}>{t.description}</span>
                  <span>Raised {date(t.created_at)}{t.updated_at && t.updated_at !== t.created_at ? ` · updated ${date(t.updated_at)}` : ""}</span></div>
                <Status value={t.status} /></li>
            ))}</ul>
          ) : <Empty icon="🙌">No requests - we hope it stays that way.</Empty>}
        </section>
      </div>
    </div>
  );
}

// ================================================================ shop

export function ShopPage() {
  const { api } = usePortal();
  const [items, setItems] = useState<Product[] | null>(null);
  const [error, setError] = useState("");
  const [kind, setKind] = useState<"home" | "mobile">("home");
  const [buy, setBuy] = useState<Product | null>(null);
  useEffect(() => { api<Product[]>("/shop").then((r) => { setItems(r); if (!r.some((p) => p.kind === "home") && r.length) setKind("mobile"); }).catch((e) => setError((e as Error).message)); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const list = (items ?? []).filter((p) => p.kind === kind);
  return (
    <div>
      <div className="pc-page-head"><div><h1>Get a new connection</h1><p>Home broadband and mobile plans - order online in a minute.</p></div></div>
      <div className="pc-tabs" style={{ maxWidth: 340 }}>
        <button type="button" aria-selected={kind === "home"} onClick={() => setKind("home")}>🏠 Home internet</button>
        <button type="button" aria-selected={kind === "mobile"} onClick={() => setKind("mobile")}>📱 Mobile</button>
      </div>
      {error && <Alert tone="bad">{error}</Alert>}
      {!items && !error && <div className="pc-grid pc-g3">{[0, 1, 2].map((n) => <div key={n} className="pc-skeleton" style={{ height: 320 }} />)}</div>}
      {items && (list.length ? (
        <div className="pc-grid pc-g3">{list.map((p) => (
          <article key={p.name} className="pc-card pc-product">
            <div className="pc-product-art">{p.image_id ? <Picture name={p.name} id={p.image_id} alt={p.name} /> : <span>{p.kind === "mobile" ? "📱" : /5g|wireless/i.test(p.name) ? "📡" : "🌐"}</span>}</div>
            <div className="pc-product-body">
              <div><h3 style={{ fontSize: 17 }}>{p.name}</h3>{p.payment_type && <span className="pc-chip pc-chip-info" style={{ marginTop: 6 }}>{cap(p.payment_type)}</span>}</div>
              <div className="pc-price">{money(p.price)}<small>{p.kind === "mobile" && p.payment_type === "prepaid" ? ` / ${p.validity_days} days` : " / month"}</small></div>
              <ul className="pc-ticks">
                {p.allowance && allowanceText(p.allowance) && <li>{allowanceText(p.allowance)}</li>}
                {p.features.map((f) => <li key={f.title}>{f.title}</li>)}
                {!p.features.length && !p.allowance && <li>{p.kind === "home" ? "Professional installation" : "Instant activation"}</li>}
              </ul>
              <div className="pc-spacer" />
              <button type="button" className="pc-btn pc-btn-primary pc-btn-block" onClick={() => setBuy(p)}>Get it</button>
            </div>
          </article>
        ))}</div>
      ) : <div className="pc-card"><Empty icon="🛍️">Nothing on sale here right now.</Empty></div>)}
      {buy && <Checkout product={buy} onClose={() => setBuy(null)} />}
    </div>
  );
}

function Checkout({ product, onClose }: { product: Product; onClose: () => void }) {
  const { api, reload, go } = usePortal();
  const [address, setAddress] = useState("");
  const [sim, setSim] = useState("physical");
  const [method, setMethod] = useState("upi");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState<{ order_id?: number; order_number?: string; feasibility?: string; held?: boolean; note?: string; msisdn?: string } | null>(null);
  const prepaid = product.kind === "mobile" && product.payment_type === "prepaid" && product.price > 0;
  const ready = product.kind === "home" ? address.trim().length >= 10 : true;
  const submit = () => {
    setBusy(true);
    setError("");
    api<typeof done>("/shop/order", { offering_name: product.name, installation_address: address, sim_type: product.kind === "mobile" ? sim : "", payment_method: method,
      initial_recharge: prepaid ? product.price : null }).then((r) => { setDone(r); reload(); }).catch((e) => setError((e as Error).message)).finally(() => setBusy(false));
  };
  return (
    <Modal skin="portal" size="md" onClose={onClose} busy={busy} icon={product.kind === "mobile" ? "📱" : "🌐"} title={done ? "Order placed" : product.name}
      subtitle={done ? undefined : `${money(product.price)}${product.kind === "mobile" && prepaid ? " first recharge" : " / month"}`}
      footer={done ? <><button type="button" className="pc-btn pc-btn-ghost" onClick={onClose}>Close</button><button type="button" className="pc-btn pc-btn-primary" onClick={() => { onClose(); go("orders", done.order_id ? String(done.order_id) : undefined); }}>Track my order</button></>
        : <button type="button" className="pc-btn pc-btn-primary pc-btn-block" disabled={busy || !ready} onClick={submit}>{busy ? "Placing your order…" : prepaid ? `Pay ${money(product.price)} & activate` : "Place order"}</button>}>
      {done ? (
        <Success title={done.msisdn ? `Your number is ${done.msisdn}` : `Order ${done.order_number ?? `#${done.order_id}`}`}>
          {done.msisdn ? "Your line is active."
            : done.held || done.feasibility === "presales" ? "We're checking the service at your address - we'll confirm shortly."
            : product.kind === "mobile" ? "We're getting your number and SIM ready - follow each step under Orders."
            : "We'll contact you to book the installation - follow each step under Orders."}
        </Success>
      ) : (
        <div className="pc-stack">
          {product.kind === "home" ? (
            <label className="pc-field"><span>Installation address</span><textarea className="pc-input" value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Flat / house, street, area, city, PIN code" />
              <small>We check the service is available at this address before we book the installation.</small></label>
          ) : (
            <>
              <p className="pc-kicker">SIM</p>
              <Choice value={sim} onChange={setSim} options={[{ value: "physical", icon: "💳", title: "SIM card", sub: "Delivered to you" }, { value: "esim", icon: "📲", title: "eSIM", sub: "Activate instantly on a compatible phone" }]} />
              {prepaid && <><p className="pc-kicker">First recharge</p><PayMethods value={method} onChange={setMethod} /></>}
            </>
          )}
          <dl className="pc-kv pc-small"><dt>{product.name}</dt><dd>{money(product.price)}</dd><dt>Ordered from</dt><dd>Web</dd></dl>
          {error && <Alert tone="bad">{error}</Alert>}
        </div>
      )}
    </Modal>
  );
}

// ================================================================ profile

export function ProfilePage({ signOut }: { signOut: () => void }) {
  const { home, op, api, toast } = usePortal();
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState("");
  const p = home.profile;
  const change = () => api("/password", { current: cur, new: next }).then(() => { setCur(""); setNext(""); setError(""); toast("Password changed"); }).catch((e) => setError((e as Error).message));
  return (
    <div>
      <div className="pc-page-head"><div><h1>My profile</h1><p>Your details with {op.name}.</p></div></div>
      <div className="pc-grid pc-g2">
        <section className="pc-card">
          <div className="pc-row" style={{ marginBottom: 16 }}><span className="pc-avatar" style={{ width: 54, height: 54, display: "grid", placeItems: "center", fontSize: 20 }}>{(p?.name || home.account.name || "?").slice(0, 1).toUpperCase()}</span>
            <div><b style={{ fontSize: 17 }}>{p?.name || home.account.name}</b><p className="pc-muted pc-small">{home.account.kind === "b2b" ? "Business account" : "Personal account"}</p></div></div>
          <dl className="pc-kv">
            {p?.brt_id && <><dt>Customer ID</dt><dd>{p.brt_id}</dd></>}
            <dt>Email</dt><dd>{p?.email || home.account.email}</dd>
            {p?.phone && <><dt>Mobile</dt><dd>{p.phone}</dd></>}
            <dt>Sign-in</dt><dd>{home.account.email}</dd>
            {home.account.last_login_at && <><dt>Last sign-in</dt><dd>{date(home.account.last_login_at)}</dd></>}
          </dl>
          <p className="pc-muted pc-tiny" style={{ marginTop: 14 }}>To change your name, address or ID details, raise a request under Support - we verify these changes.</p>
        </section>
        <section className="pc-card pc-stack">
          <h2 style={{ fontSize: 16 }}>Change password</h2>
          <label className="pc-field"><span>Current password</span><input className="pc-input" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} /></label>
          <label className="pc-field"><span>New password</span><input className="pc-input" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} /></label>
          {error && <Alert tone="bad">{error}</Alert>}
          <button type="button" className="pc-btn pc-btn-primary" disabled={!cur || !next} onClick={change}>Save password</button>
          <button type="button" className="pc-btn pc-btn-ghost" onClick={signOut}>Sign out</button>
        </section>
      </div>
    </div>
  );
}
