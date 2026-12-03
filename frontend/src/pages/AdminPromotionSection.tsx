import { useEffect, useState } from "react";
import {
  approveForProduction,
  checkPromotion,
  deployPromotion,
  promotionOverview,
  type PromotionOverview,
  type PromotionResult,
} from "../api/promotion";
import { Modal } from "../components/ui/Overlay";

const when = (iso: string | null | undefined) => (iso ? iso.replace("T", " ").slice(0, 16) : "");
const ENV: Record<string, string> = {
  production: "border-rose-500/50 bg-rose-500/10 text-rose-200",
  staging: "border-amber-500/50 bg-amber-500/10 text-amber-200",
  development: "border-slate-600 bg-slate-800 text-slate-300",
};

function Result({ result }: { result: PromotionResult }) {
  const list = (title: string, items: string[], tone: string) =>
    items.length > 0 && (
      <div>
        <p className={`text-[11px] font-semibold uppercase tracking-wider ${tone}`}>{title} ({items.length})</p>
        <ul className="mt-1 max-h-40 list-disc space-y-0.5 overflow-y-auto pl-5 text-xs text-slate-300">
          {items.map((i, n) => <li key={n}>{i}</li>)}
        </ul>
      </div>
    );
  return (
    <div className="space-y-3">
      <p className="text-sm text-slate-200">
        {result.dry_run ? "Production checked it and kept nothing: " : "Done in production: "}
        <span className="font-semibold">{result.headline}</span>
        {result.version && <> · map version <span className="font-semibold">{result.version}</span></>}
      </p>
      {result.plan && (result.plan.changes.length > 0 || result.plan.problems.length > 0) && (
        <div className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
          {list("What activating does in production", result.plan.changes, "text-slate-400")}
          {list("Can't be done there - fix on staging first", result.plan.problems, "text-amber-300")}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        {list("New", result.created, "text-emerald-300")}
        {list("Changed", result.updated, "text-sky-300")}
        {list("Left out", result.skipped, "text-amber-300")}
        {list("Already the same", result.kept, "text-slate-500")}
      </div>
    </div>
  );
}

/** Admin -> Promote to production. On staging the root administrator approves the map version running there and deploys
 * the approved changes - with the direct Flow Studio, Page Designer, field and action edits - to production, where they go
 * live together or not at all. On production it shows what arrived. (backend orchestration/promotion.py) */
export default function AdminPromotionSection() {
  const [data, setData] = useState<PromotionOverview | null>(null);
  const [result, setResult] = useState<PromotionResult | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = () => promotionOverview().then(setData).catch((e) => setError(e instanceof Error ? e.message : String(e)));
  useEffect(() => {
    load();
  }, []);

  async function act(what: string, job: () => Promise<unknown>) {
    setBusy(what);
    setError("");
    try {
      await job();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work");
    } finally {
      setBusy("");
    }
  }

  if (!data) return <p className="text-sm text-slate-400">{error || "Loading…"}</p>;
  const production = data.environment === "production";
  const btn = "rounded-lg border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-slate-500 disabled:opacity-40";
  const panel = "rounded-xl border border-slate-800 bg-slate-900/50 p-4";
  const c = data.contents;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="text-lg font-semibold text-slate-100">🚢 Promote to production</h2>
          <p className="text-xs leading-relaxed text-slate-400">
            Customizations - processes, automations, pages, fields and actions over and above BRT's - are made and tested on staging, approved there,
            and then deployed to production in one step. Production never takes them directly, so the live business only ever runs what was tested.
          </p>
        </div>
        <span className={`rounded-full border px-3 py-1 text-xs font-bold uppercase tracking-wider ${ENV[data.environment]}`}>
          This server: {data.environment}
        </span>
      </div>

      {error && <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-200">{error}</p>}

      {production ? (
        <div className={panel}>
          <p className="text-sm text-slate-200">
            This is production: customizations arrive here only from staging
            {data.staging_url ? (
              <> (<a href={data.staging_url} target="_blank" rel="noreferrer" className="text-sky-300 hover:underline">{data.staging_url}</a>)</>
            ) : ""}
            . Make and test a change there, approve it, and deploy it from the same screen on staging.
          </p>
          {!data.receives_promotions && <p className="mt-2 text-xs text-amber-300">Receiving isn't set up yet - the deploy script adds the shared promotion token.</p>}
          {data.versions.length > 0 && (
            <ul className="mt-3 space-y-1 text-xs text-slate-300">
              {data.versions.map((v) => (
                <li key={v.id}>{v.label} · {v.name} · <span className="text-slate-500">{v.status}</span></li>
              ))}
            </ul>
          )}
        </div>
      ) : (
        <>
          <ol className="grid gap-2 text-xs text-slate-300 sm:grid-cols-3">
            {[
              ["1", "Activate a map version on staging", "Process Builder, BRD and map changes go live here first - test them with real work."],
              ["2", "Approve it for production", "Only the version running here, and only the root administrator."],
              ["3", "Deploy", "The approved version and your direct edits go live in production together - or not at all."],
            ].map(([n, t, d]) => (
              <li key={n} className="rounded-lg border border-slate-800 bg-slate-950/40 p-3">
                <span className="mr-1.5 inline-flex h-5 w-5 items-center justify-center rounded-full bg-sky-600 text-[11px] font-bold text-white">{n}</span>
                <span className="font-semibold text-slate-100">{t}</span>
                <p className="mt-1 text-slate-400">{d}</p>
              </li>
            ))}
          </ol>

          <div className={panel}>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Map versions</p>
            <table className="mt-2 w-full text-left text-xs">
              <thead className="text-[11px] uppercase tracking-wide text-slate-500">
                <tr><th className="py-1 pr-3">Version</th><th className="pr-3">Here</th><th className="pr-3">Approved</th><th className="pr-3">In production</th><th /></tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {data.versions.map((v) => (
                  <tr key={v.id}>
                    <td className="py-2 pr-3 text-slate-200"><span className="font-semibold">{v.label}</span> · {v.name}</td>
                    <td className="pr-3 text-slate-400">{v.status === "active" ? "running" : v.status}</td>
                    <td className="pr-3 text-slate-300">{v.approved_at ? `${v.approved_by ?? ""} · ${when(v.approved_at)}` : "-"}</td>
                    <td className="pr-3 text-slate-300">{v.promoted_at ? `${v.production_version ?? ""} · ${when(v.promoted_at)}` : "-"}</td>
                    <td className="text-right">
                      {!v.approved_at && v.status === "active" && (
                        <button disabled={!!busy} onClick={() => act("approve", () => approveForProduction(v.id))} className="rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40">
                          Approve for production
                        </button>
                      )}
                      {v.approved_at && !v.promoted_at && (
                        <button disabled={!!busy} onClick={() => act("withdraw", () => approveForProduction(v.id, false))} className={btn}>
                          Take back the approval
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
                {data.versions.length === 0 && (
                  <tr><td colSpan={5} className="py-3 text-slate-500">No map version runs here yet - BRT's original map is in use. Activate one in Admin → Functional Map.</td></tr>
                )}
              </tbody>
            </table>
          </div>

          <div className={`${panel} space-y-3`}>
            <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Ready to deploy</p>
            <p className="text-sm text-slate-200">
              {data.pending ? <>Approved: <span className="font-semibold">{data.pending.label} · {data.pending.name}</span> ({c.processes} process{c.processes === 1 ? "" : "es"} to build there)</>
                : "No approved map version is waiting - a deploy would send only the direct edits below."}
            </p>
            <p className="text-xs text-slate-400">
              With it: {c.flows} Flow Studio flow{c.flows === 1 ? "" : "s"}, {c.pages} page{c.pages === 1 ? "" : "s"}, {c.rules} validation rule{c.rules === 1 ? "" : "s"},{" "}
              {c.fields} field{c.fields === 1 ? "" : "s"} and {c.intents} action setting{c.intents === 1 ? "" : "s"} - matched in production by name, nothing there deleted.
            </p>
            {!data.can_promote && (
              <p className="text-xs text-amber-300">
                Deploying isn't set up on this server - the deploy script writes PROMOTION_TARGET_URL and the shared PROMOTION_TOKEN once both servers are deployed.
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              <button disabled={!data.can_promote || !!busy} onClick={() => act("check", async () => setResult(await checkPromotion()))} className={btn}>
                {busy === "check" ? "Checking…" : "🔍 Check against production"}
              </button>
              <button disabled={!data.can_promote || !!busy} onClick={() => setConfirming(true)}
                className="rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-40">
                🚢 Deploy to production
              </button>
            </div>
            {result && <Result result={result} />}
          </div>
        </>
      )}

      {data.history.length > 0 && (
        <div className={panel}>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Deployed before</p>
          <ul className="mt-2 space-y-1 text-xs text-slate-300">
            {data.history.map((h, i) => (
              <li key={i}>{when(h.at)} · {h.by} · {h.version} {h.name} → production {h.production_version ?? ""} · <span className="text-slate-400">{h.result}</span></li>
            ))}
          </ul>
        </div>
      )}

      {confirming && (
        <Modal
          onClose={() => setConfirming(false)}
          busy={busy === "deploy"}
          size="sm"
          icon="🚢"
          title="Deploy to production?"
          subtitle="It goes live for everyone in production at once - all of it, or nothing if anything fails."
          footer={
            <>
              <button onClick={() => setConfirming(false)} disabled={busy === "deploy"} className={btn}>Not now</button>
              <button
                disabled={busy === "deploy"}
                onClick={() =>
                  act("deploy", async () => {
                    setResult(await deployPromotion());
                    setConfirming(false);
                  })
                }
                className="rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-sky-500 disabled:opacity-40"
              >
                {busy === "deploy" ? "Deploying…" : "Deploy"}
              </button>
            </>
          }
        >
          <p className="text-sm text-slate-300">
            {data.pending ? <>The approved version <b>{data.pending.label} · {data.pending.name}</b> is activated in production, </> : "No map version goes; "}
            with your direct edits ({c.flows} flows, {c.pages} pages, {c.fields} fields, {c.intents} action settings). Tip: “Check against production” first shows exactly what changes.
          </p>
        </Modal>
      )}
    </div>
  );
}
