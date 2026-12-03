import { useEffect, useState } from "react";
import { request } from "../api/client";

/** Admin: how quote and order revisions move (crm_core/deal_revision.py) - when Presales is asked, when the customer must
 * accept, the points of no return per kind of change, and what a price change found on site does to the order. */

type Settings = {
  presales_for_technical: boolean;
  presales_from_site: boolean;
  auto_submit: boolean;
  auto_proposal: boolean;
  customer_acceptance: string;
  ponr_commercial: string;
  ponr_technical: string;
  strategy: string;
  hold_installation: boolean;
};
type Info = { settings: Settings; stages: { key: string; label: string }[] };

const SELECT = "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-200";

export default function RevisionPolicy() {
  const [info, setInfo] = useState<Info | null>(null);
  const [s, setS] = useState<Settings | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    request<Info>("/api/revisions/settings", { cache: "no-store" }).then((i) => { setInfo(i); setS(i.settings); }).catch((e) => setMessage(String(e)));
  }, []);
  if (!info || !s) return message ? <p className="text-xs text-red-400">{message}</p> : null;

  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => setS({ ...s, [k]: v });
  const save = async () => {
    try {
      const out = await request<{ settings: Settings }>("/api/revisions/settings", { method: "PUT", body: JSON.stringify(s) });
      setS(out.settings);
      setMessage("Saved");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    }
  };
  const check = (k: keyof Settings, label: string, help: string) => (
    <label className="flex items-start gap-2 text-sm text-slate-300">
      <input type="checkbox" checked={Boolean(s[k])} onChange={(e) => set(k, e.target.checked as never)} className="mt-1" />
      <span>{label}<span className="block text-xs text-slate-500">{help}</span></span>
    </label>
  );

  return (
    <div className="rounded-xl border border-slate-700 bg-slate-900/60 p-5">
      <h3 className="text-base font-bold text-slate-100">Quote & order revisions</h3>
      <p className="mb-4 mt-1 text-xs text-slate-400">
        Revising a quote makes its next version under the same quote number. A change found on site is applied to the order in
        flight: the engineer's own network parameters at once, a price change requoted, approved and accepted, then reconciled
        into the order down to its work orders - only the installation waits meanwhile.
      </p>
      <div className="grid gap-3 md:grid-cols-2">
        {check("presales_for_technical", "A change to how the service is built goes to Presales", "A change opportunity is opened for the feasibility check")}
        {check("presales_from_site", "...also when found on site", "Only for parameters decided while selling, or a new site - never what the engineer sets")}
        {check("auto_submit", "Submit the new version for approval by itself", "Once changed - and Presales is happy")}
        {check("auto_proposal", "Send the revised proposal by itself", "Once the new version is approved")}
        {check("hold_installation", "The installation waits while a price change is requoted", "It can't be closed until the revision is decided; the rest of the order goes on")}
        <label className="text-xs text-slate-400">
          The customer accepts an order change
          <select value={s.customer_acceptance} onChange={(e) => set("customer_acceptance", e.target.value)} className={SELECT}>
            <option value="price_up">when they pay more</option>
            <option value="price_change">whenever the price changes</option>
            <option value="always">for every price-related change</option>
            <option value="never">never (approval is enough)</option>
          </select>
        </label>
        <label className="text-xs text-slate-400">
          A price change found on site
          <select value={s.strategy} onChange={(e) => set("strategy", e.target.value)} className={SELECT}>
            <option value="in_flight">requote, then reconcile the order in flight</option>
            <option value="after_activation">finish the order as ordered, change the service once live</option>
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Point of no return - price changes
          <select value={s.ponr_commercial} onChange={(e) => set("ponr_commercial", e.target.value)} className={SELECT}>
            {info.stages.map((st) => <option key={st.key} value={st.key}>from: {st.label}</option>)}
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Point of no return - build changes
          <select value={s.ponr_technical} onChange={(e) => set("ponr_technical", e.target.value)} className={SELECT}>
            {info.stages.map((st) => <option key={st.key} value={st.key}>from: {st.label}</option>)}
          </select>
        </label>
      </div>
      <p className="mt-3 text-xs text-slate-500">From its point of no return on, a change is no longer made in flight: the order finishes as ordered and the change is placed on the installed service the moment it goes live.</p>
      <div className="mt-4 flex items-center gap-3">
        <button onClick={save} className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-bold text-white hover:bg-sky-500">Save</button>
        {message && <span className="text-xs text-slate-400">{message}</span>}
      </div>
    </div>
  );
}
