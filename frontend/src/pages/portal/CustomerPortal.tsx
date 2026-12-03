import { useCallback, useEffect, useMemo, useState } from "react";
import "./portal.css";
import { BillDrawer, BillsPage, HomePage, OrderDrawer, OrdersPage, PayModal, ProfilePage, ServiceDrawer, ServicesPage, ShopPage, SupportPage } from "./PortalPages";
import { Alert, PortalCtx, call, keepSession, readSession, type Home, type Operator, type Page } from "./portalKit";

/** The customer portal (/portal/<operator>): consumers register themselves; businesses sign in with what their
 * Account Manager gave them and set their own password first. Its own session - never the staff sign-in - and its
 * own look (portal.css), in the operator's colour. Self-care: services, mobile lines, bills, orders, support, shop. */

const THEME_KEY = "brt360.portal.theme";
type Theme = "light" | "dark";

function useTheme(accent: string | null | undefined): [Theme, () => void] {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      const kept = localStorage.getItem(THEME_KEY);
      if (kept === "light" || kept === "dark") return kept;
    } catch { /* private window */ }
    return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  });
  useEffect(() => {
    const html = document.documentElement;
    html.setAttribute("data-pc-theme", theme);
    if (accent && /^#[0-9a-f]{3,8}$/i.test(accent)) html.style.setProperty("--pc-accent", accent);
    return () => { html.removeAttribute("data-pc-theme"); html.style.removeProperty("--pc-accent"); };
  }, [theme, accent]);
  return [theme, () => setTheme((t) => {
    const next = t === "dark" ? "light" : "dark";
    try { localStorage.setItem(THEME_KEY, next); } catch { /* private window */ }
    return next;
  })];
}

const PAGES: { key: Page; label: string; icon: string; b2c?: boolean }[] = [
  { key: "home", label: "Home", icon: "🏠" }, { key: "services", label: "Services", icon: "📶" }, { key: "bills", label: "Bills", icon: "🧾" },
  { key: "orders", label: "Orders", icon: "📦" }, { key: "support", label: "Support", icon: "💬" }, { key: "shop", label: "Shop", icon: "✨", b2c: true },
];

function pageFromHash(): { page: Page; focus?: string } {
  const [page, focus] = window.location.hash.replace(/^#\/?/, "").split("/");
  return { page: (["home", "services", "bills", "orders", "support", "shop", "profile"].includes(page) ? page : "home") as Page, focus };
}

function Brand({ op }: { op: Operator | null }) {
  return (
    <div className="pc-brand">
      {op?.logo ? <img className="pc-brand-logo" src={op.logo} alt="" /> : <span className="pc-brand-mark">{(op?.name ?? "B").slice(0, 1)}</span>}
      <span className="pc-brand-name">{op?.name ?? "Customer portal"}</span>
    </div>
  );
}

// ---------------------------------------------------------------- signing in

function SignIn({ op, onSignedIn, theme, toggleTheme }: { op: Operator; onSignedIn: (token: string) => void; theme: Theme; toggleTheme: () => void }) {
  // /portal/<operator>?signup opens straight on "New customer" - the link an operator gives consumers to register
  const [mode, setMode] = useState<"in" | "up">(() => new URLSearchParams(window.location.search).has("signup") ? "up" : "in");
  const [f, setF] = useState({ name: "", email: "", phone: "", password: "", consent: false });
  const [details, setDetails] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    setError("");
    try {
      const out = mode === "in"
        ? await call<{ token: string }>(op.slug, "/login", { method: "POST", body: JSON.stringify({ email: f.email, password: f.password }) })
        : await call<{ token: string }>(op.slug, "/register", { method: "POST", body: JSON.stringify({ name: f.name, email: f.email, phone: f.phone, password: f.password,
            marketing_consent: f.consent, details }) });
      onSignedIn(out.token);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const ready = !!f.email && !!f.password && (mode === "in" || (f.name.trim().length > 1 && (!op.phone_required || !!f.phone)));
  return (
    <div className="pc pc-auth">
      <aside className="pc-auth-art">
        <div className="pc-row"><Brand op={op} /></div>
        <div>
          <h1>Your account, bills and services - all in one place.</h1>
          <ul>
            <li><span>🧾</span>See every bill explained, download it and pay in a tap</li>
            <li><span>🔄</span>Upgrade, pause, move or change your plan yourself</li>
            <li><span>⚡</span>Recharge, add data packs and manage roaming</li>
            <li><span>🛠️</span>Report a problem and follow it to the fix</li>
          </ul>
        </div>
        <p style={{ opacity: 0.6, fontSize: 12 }}>Secure sign-in · your session ends when you close the tab</p>
      </aside>
      <main className="pc-auth-form">
        <div className="pc-auth-card">
          <div className="pc-row pc-between" style={{ marginBottom: 22 }}>
            <div><h2 style={{ fontSize: 24, fontWeight: 760 }}>{mode === "in" ? "Welcome back" : "Create your account"}</h2>
              <p className="pc-muted pc-small" style={{ marginTop: 4 }}>{mode === "in" ? `Sign in to ${op.name}` : "Takes less than a minute"}</p></div>
            <button type="button" className="pc-icon-btn" onClick={toggleTheme} aria-label="Switch light / dark">{theme === "dark" ? "☀️" : "🌙"}</button>
          </div>
          <div className="pc-tabs" role="tablist">
            {(["in", "up"] as const).map((m) => (
              <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => { setMode(m); setError(""); }}>{m === "in" ? "Sign in" : "New customer"}</button>
            ))}
          </div>
          <form className="pc-stack" onSubmit={(e) => { e.preventDefault(); if (ready && !busy) void go(); }}>
            {mode === "up" && <label className="pc-field"><span>Full name</span><input className="pc-input" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} autoComplete="name" /></label>}
            <label className="pc-field"><span>Email</span><input className="pc-input" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} autoComplete="email" /></label>
            {mode === "up" && <label className="pc-field"><span>Mobile number{op.phone_required ? "" : " (optional)"}</span><input className="pc-input" value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} autoComplete="tel" inputMode="tel" /></label>}
            {mode === "up" && op.signup_fields.map((fld) => (
              <label key={fld.key} className="pc-field"><span>{fld.label}</span>
                {fld.values.length ? (
                  <select className="pc-input" value={details[fld.key] ?? ""} onChange={(e) => setDetails({ ...details, [fld.key]: e.target.value })}>
                    <option value="">Choose…</option>{fld.values.map((v) => <option key={v}>{v}</option>)}
                  </select>
                ) : <input className="pc-input" value={details[fld.key] ?? ""} onChange={(e) => setDetails({ ...details, [fld.key]: e.target.value })} type={fld.type === "date" ? "date" : "text"} />}
                {fld.help && <small>{fld.help}</small>}
              </label>
            ))}
            <label className="pc-field"><span>Password</span><input className="pc-input" type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })}
              autoComplete={mode === "in" ? "current-password" : "new-password"} />{mode === "up" && <small>At least 12 characters - a short phrase is easiest to remember.</small>}</label>
            {mode === "up" && (
              <label className="pc-row pc-small pc-muted" style={{ gap: 8 }}><input type="checkbox" checked={f.consent} onChange={(e) => setF({ ...f, consent: e.target.checked })} /> Send me offers and news</label>
            )}
            {error && <Alert tone="bad">{error}</Alert>}
            <button type="submit" className="pc-btn pc-btn-primary pc-btn-block" disabled={busy || !ready}>{busy ? "Please wait…" : mode === "in" ? "Sign in" : "Create my account"}</button>
            {mode === "in" && <p className="pc-muted pc-tiny" style={{ textAlign: "center" }}>Business customer? Use the sign-in your Account Manager gave you.</p>}
          </form>
        </div>
      </main>
    </div>
  );
}

function SetPassword({ op, token, onDone, onSignOut }: { op: Operator; token: string; onDone: () => void; onSignOut: () => void }) {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState("");
  return (
    <div className="pc pc-auth" style={{ gridTemplateColumns: "1fr" }}>
      <main className="pc-auth-form"><div className="pc-auth-card pc-card pc-stack">
        <Brand op={op} />
        <h2 style={{ fontSize: 22, fontWeight: 740 }}>Set your own password</h2>
        <p className="pc-muted pc-small">Your Account Manager gave you a one-time password. Replace it to open your account.</p>
        <label className="pc-field"><span>One-time password</span><input className="pc-input" type="password" value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" /></label>
        <label className="pc-field"><span>New password</span><input className="pc-input" type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" /></label>
        {error && <Alert tone="bad">{error}</Alert>}
        <button type="button" className="pc-btn pc-btn-primary pc-btn-block" disabled={!cur || !next} onClick={() => call(op.slug, "/password", { method: "POST", body: JSON.stringify({ current: cur, new: next }) }, token)
          .then(onDone).catch((e) => setError((e as Error).message))}>Save and continue</button>
        <button type="button" className="pc-link" onClick={onSignOut}>Sign out</button>
      </div></main>
    </div>
  );
}

// ---------------------------------------------------------------- the signed-in portal

function Portal({ op, token, home, reload, signOut, theme, toggleTheme }: { op: Operator; token: string; home: Home; reload: () => void; signOut: () => void;
  theme: Theme; toggleTheme: () => void }) {
  const [{ page, focus }, setRoute] = useState(pageFromHash);
  const [service, setService] = useState<number | null>(null);
  const [bill, setBill] = useState<string | null>(null);
  const [order, setOrder] = useState<number | null>(null);
  const [pay, setPay] = useState<{ invoice?: string } | null>(null);
  const [about, setAbout] = useState<number | null>(null);
  const [toastText, setToastText] = useState("");
  useEffect(() => {
    const onHash = () => setRoute(pageFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => { if (page === "orders" && focus && /^\d+$/.test(focus)) setOrder(Number(focus)); }, [page, focus]);
  useEffect(() => { if (!toastText) return; const t = setTimeout(() => setToastText(""), 3200); return () => clearTimeout(t); }, [toastText]);
  const go = useCallback((p: Page, f?: string) => {
    window.location.hash = `/${p}${f ? `/${f}` : ""}`;
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, []);
  const api = useCallback(<T,>(path: string, body?: unknown, method?: string) =>
    call<T>(op.slug, path, body === undefined ? undefined : { method: method ?? "POST", body: JSON.stringify(body) }, token), [op.slug, token]);
  const ctx = useMemo(() => ({ slug: op.slug, token, op, home, reload, go, toast: setToastText, api }), [op, token, home, reload, go, api]);
  const pages = PAGES.filter((p) => !p.b2c || home.can_shop);
  const initial = (home.profile?.name || home.account.name || "?").slice(0, 1).toUpperCase();

  return (
    <PortalCtx.Provider value={ctx}>
      <div className="pc">
        <header className="pc-top"><div className="pc-top-in">
          <Brand op={op} />
          <nav className="pc-nav" aria-label="Portal">{pages.map((p) => <button key={p.key} type="button" aria-current={page === p.key ? "page" : undefined} onClick={() => go(p.key)}>{p.label}</button>)}</nav>
          <div className="pc-top-end">
            <button type="button" className="pc-icon-btn" onClick={toggleTheme} aria-label="Switch light / dark">{theme === "dark" ? "☀️" : "🌙"}</button>
            <button type="button" className="pc-avatar" onClick={() => go("profile")} aria-label="My profile" title={home.account.email}>{initial}</button>
          </div>
        </div></header>
        <main className="pc-main">
          {page === "home" && <HomePage openService={setService} openBill={setBill} pay={(invoice) => setPay({ invoice })} />}
          {page === "services" && <ServicesPage open={setService} />}
          {page === "bills" && <BillsPage openBill={setBill} pay={(invoice) => setPay({ invoice })} />}
          {page === "orders" && <OrdersPage open={setOrder} />}
          {page === "support" && <SupportPage about={about} clearAbout={() => setAbout(null)} />}
          {page === "shop" && (home.can_shop ? <ShopPage /> : <Alert>Business orders are placed with your Account Manager.</Alert>)}
          {page === "profile" && <ProfilePage signOut={signOut} />}
        </main>
        <nav className="pc-bottom" aria-label="Portal">
          {pages.slice(0, 5).map((p) => <button key={p.key} type="button" aria-current={page === p.key ? "page" : undefined} onClick={() => go(p.key)}><span>{p.icon}</span><span>{p.label}</span></button>)}
        </nav>
        {service !== null && <ServiceDrawer id={service} onClose={() => setService(null)} report={(id) => { setService(null); setAbout(id); go("support"); }} />}
        {bill && <BillDrawer number={bill} onClose={() => setBill(null)} pay={(invoice) => setPay({ invoice })} />}
        {order !== null && <OrderDrawer id={order} onClose={() => { setOrder(null); if (focus) go("orders"); }} />}
        {pay && <PayModal invoice={pay.invoice} onClose={() => setPay(null)} />}
        {toastText && <div className="pc-toast pc-skin" role="status">{toastText}</div>}
      </div>
    </PortalCtx.Provider>
  );
}

function Loading({ op }: { op: Operator | null }) {
  return (
    <div className="pc" style={{ display: "grid", placeItems: "center" }}>
      <div className="pc-stack" style={{ textAlign: "center" }}><Brand op={op} /><p className="pc-muted pc-small">Loading…</p></div>
    </div>
  );
}

export default function CustomerPortal({ slug }: { slug: string }) {
  const [op, setOp] = useState<Operator | null>(null);
  const [token, setToken] = useState<string | null>(readSession);
  const [home, setHome] = useState<Home | null>(null);
  const [error, setError] = useState("");
  const [theme, toggleTheme] = useTheme(op?.brand_color);
  useEffect(() => {
    call<Operator>(slug, "").then((o) => { setOp(o); document.title = o.name; }).catch((e) => setError((e as Error).message));
  }, [slug]);
  const signOut = useCallback(() => { keepSession(null); setToken(null); setHome(null); }, []);
  const load = useCallback(() => {
    if (!token) return;
    call<Home>(slug, "/me", undefined, token).then(setHome).catch(signOut);
  }, [slug, token, signOut]);
  useEffect(load, [load]);
  const signIn = (t: string) => { keepSession(t); setToken(t); };

  if (error) return <div className="pc" style={{ display: "grid", placeItems: "center", padding: 16 }}><Alert tone="bad">{error}</Alert></div>;
  if (!op) return <Loading op={null} />;
  if (!token) return <SignIn op={op} onSignedIn={signIn} theme={theme} toggleTheme={toggleTheme} />;
  if (!home) return <Loading op={op} />;
  if (home.account.must_change_password) return <SetPassword op={op} token={token} onDone={load} onSignOut={signOut} />;
  return <Portal op={op} token={token} home={home} reload={load} signOut={signOut} theme={theme} toggleTheme={toggleTheme} />;
}
