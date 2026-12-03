import { useCallback, useEffect, useState } from "react";
import { logout } from "../../api/client";
import type { CurrentUser } from "../../api/types";
import { Modal } from "../../components/ui/Overlay";
import { dropEntry, flush, forgetPhone, mApi, onOutbox, openOutbox, reason, recall, remember, retryEntry } from "./api";
import type { Entry, Me } from "./api";
import JobsTab from "./JobsTab";
import SalesTab from "./SalesTab";
import { ago, Note, QUIET } from "./ui";

/** BRT 360 on the phone (/m): a sales executive's leads and visits, a field delivery agent's jobs - the fewest fields,
 * one-tap choices, the phone's position filled in, and it keeps working with no signal (the outbox sends later). */
export default function FieldApp({ user, onLoggedOut }: { user: CurrentUser; onLoggedOut: () => void }) {
  const [me, setMe] = useState<Me | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [tab, setTab] = useState<"sales" | "field">(() => (readTab() === "field" ? "field" : "sales"));
  const [outbox, setOutbox] = useState<Entry[]>([]);
  const [online, setOnline] = useState(() => navigator.onLine);
  const [showOutbox, setShowOutbox] = useState(false);
  const [toast, setToast] = useState<{ text: string; tone: "emerald" | "amber" | "red" } | null>(null);

  useEffect(() => {
    openOutbox(user.id);
    const off = onOutbox(setOutbox);
    installable();
    mApi.me()
      .then((m) => {
        setMe(m);
        remember("me", m);
        if (!m.sales && (m.field || m.field_page)) setTab("field");
        if (m.sales && !m.field) setTab("sales");
      })
      .catch((e) => {
        const kept = recall<Me>("me");
        if (kept) setMe(kept);
        else setProblem(reason(e));
      });
    return off;
  }, [user.id]);

  // send what waits: now, when the signal comes back, and every half minute
  useEffect(() => {
    const go = () => {
      setOnline(navigator.onLine);
      if (navigator.onLine) void flush();
    };
    go();
    window.addEventListener("online", go);
    window.addEventListener("offline", go);
    const timer = window.setInterval(go, 30000);
    return () => {
      window.removeEventListener("online", go);
      window.removeEventListener("offline", go);
      window.clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 4500);
    return () => window.clearTimeout(t);
  }, [toast]);

  const notify = useCallback((text: string, tone: "emerald" | "amber" | "red" = "emerald") => setToast({ text, tone }), []);
  const pick = (t: "sales" | "field") => {
    setTab(t);
    try {
      window.localStorage.setItem("brt360.m.tab", t);
    } catch {
      /* per-phone convenience */
    }
  };
  const signOut = () => {
    if (outbox.length && !window.confirm(`${outbox.length} change(s) haven't been sent yet. Sign out and lose them?`)) return;
    forgetPhone();
    logout();
    onLoggedOut();
  };

  const waiting = outbox.filter((e) => e.state !== "failed").length;
  const failed = outbox.filter((e) => e.state === "failed").length;
  // the Jobs tab is there for anyone with the Field Service page - with the reason when they aren't on the roster yet
  const both = !!me?.sales && (!!me?.field || !!me?.field_page);

  return (
    <div className="flex min-h-[100dvh] flex-col bg-[var(--app-bg)] text-slate-100">
      <header className="sticky top-0 z-20 border-b border-slate-800 bg-[var(--app-panel)] px-4 pb-2.5 pt-[max(0.625rem,env(safe-area-inset-top))] backdrop-blur">
        <div className="flex items-center gap-3">
          <img src="/brt-icon-64.png" alt="" className="h-8 w-8 rounded-lg" />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-bold">BRT 360 · {tab === "field" ? "Field" : "Sales"}</p>
            <p className="truncate text-xs text-slate-400">{me?.name ?? user.name ?? user.email}</p>
          </div>
          <button type="button" onClick={() => setShowOutbox(true)}
            className={`min-h-10 rounded-full px-3 text-xs font-semibold ${failed ? "bg-red-500/15 text-red-300" : waiting ? "bg-amber-500/15 text-amber-300" : online ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-800 text-slate-300"}`}>
            {failed ? `⚠ ${failed} to fix` : waiting ? `⏳ ${waiting} to send` : online ? "● Online" : "○ Offline"}
          </button>
          <button type="button" onClick={signOut} className="min-h-10 rounded-full px-2 text-xs font-semibold text-slate-400" aria-label="Sign out">⎋</button>
        </div>
        {!online && <p className="mt-2 text-xs text-amber-300">No signal - keep working; your entries are sent when you're back online.</p>}
      </header>

      <main className={`mx-auto w-full max-w-xl flex-1 px-4 pt-4 ${both ? "pb-28" : "pb-10"}`}>
        {toast && <div className="mb-3"><Note tone={toast.tone} onClose={() => setToast(null)}>{toast.text}</Note></div>}
        {problem && <Note tone="red">{problem}</Note>}
        {!me && !problem && <p className="py-16 text-center text-sm text-slate-500">Loading…</p>}
        {me && !me.sales && !me.field && !me.field_page && (
          <Note tone="amber">
            {me.field_note ?? "Your role doesn't include the Sales Pipeline or Field Service pages, so there's nothing to show here yet."}
            <a href="/" className="mt-2 block font-semibold underline">Open the full app</a>
          </Note>
        )}
        {me && !me.can_change && (me.sales || me.field) && <div className="mb-3"><Note tone="amber">Your role can look but not change anything.</Note></div>}
        {me?.sales && tab === "sales" && <SalesTab me={me} notify={notify} />}
        {me && tab === "field" && (me.field ? <JobsTab notify={notify} /> : <Note tone="amber">{me.field_note ?? "Field jobs aren't available to you."}</Note>)}
      </main>

      {both && (
        <nav className="fixed inset-x-0 bottom-0 z-20 border-t border-slate-800 bg-[var(--app-panel)] pb-[env(safe-area-inset-bottom)]">
          <div className="mx-auto grid max-w-xl grid-cols-2">
            {([["sales", "🎯", "Leads"], ["field", "🛠️", "Jobs"]] as const).map(([k, icon, label]) => (
              <button key={k} type="button" onClick={() => pick(k)} aria-current={tab === k ? "page" : undefined}
                className={`flex min-h-14 flex-col items-center justify-center text-xs font-semibold ${tab === k ? "text-sky-300" : "text-slate-500"}`}>
                <span className="text-xl leading-none">{icon}</span>
                {label}
              </button>
            ))}
          </div>
        </nav>
      )}

      {showOutbox && (
        <Modal title="Waiting to send" subtitle="Entries made with no signal are sent by themselves when you're back online." onClose={() => setShowOutbox(false)} size="md">
          {outbox.length === 0 ? (
            <p className="py-6 text-center text-sm text-slate-400">Everything has been sent.</p>
          ) : (
            <ul className="space-y-2">
              {outbox.map((e) => (
                <li key={e.ref} className="rounded-xl border border-slate-800 bg-slate-950/40 px-3 py-2.5">
                  <p className="text-sm font-semibold text-slate-100">{e.label}</p>
                  <p className="text-xs text-slate-500">{ago(e.at)} · {e.state === "failed" ? "not accepted" : e.state === "sending" ? "sending…" : "waiting for signal"}</p>
                  {e.error && <p className="mt-1 text-xs text-red-300">{e.error}</p>}
                  {e.state === "failed" && (
                    <div className="mt-2 flex gap-2">
                      <button type="button" className="min-h-10 flex-1 rounded-xl border border-slate-700 text-sm" onClick={() => retryEntry(e.ref)}>Try again</button>
                      <button type="button" className="min-h-10 flex-1 rounded-xl border border-red-500/40 text-sm text-red-300" onClick={() => dropEntry(e.ref)}>Discard</button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
          {waiting > 0 && online && <button type="button" className={`${QUIET} mt-3`} onClick={() => void flush()}>Send now</button>}
        </Modal>
      )}
    </div>
  );
}

function readTab(): string | null {
  try {
    return window.localStorage.getItem("brt360.m.tab");
  } catch {
    return null;
  }
}

/** Installable: the app's manifest and its offline shell (public/m.webmanifest, public/m-sw.js) - for /m only. */
function installable(): void {
  if (!document.querySelector('link[rel="manifest"]')) {
    const link = document.createElement("link");
    link.rel = "manifest";
    link.href = "/m.webmanifest";
    document.head.appendChild(link);
  }
  document.title = "BRT 360 Field";
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/m-sw.js", { scope: "/m" }).catch(() => undefined);
}
