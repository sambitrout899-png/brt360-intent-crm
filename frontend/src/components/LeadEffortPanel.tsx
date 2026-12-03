import { useCallback, useEffect, useState } from "react";
import { phonePosition } from "../api/gisPerformance";
import { errText, leadApi, money, STATUS_LABEL, type LeadGeoInfo, type LeadSummary } from "../api/leadTracking";
import { Field, INPUT } from "../pages/fieldservice/ui";
import GeoMap from "./map/GeoMap";

const BTN = "rounded-md border border-slate-700 px-2.5 py-1 text-xs font-semibold text-slate-300 transition hover:border-sky-500 hover:text-sky-300 disabled:opacity-50";
const BTN_PRIMARY = "rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:opacity-50";
const GEO_FIELDS: [keyof LeadGeoInfo, string][] = [["country", "Country"], ["state", "State"], ["district", "District"], ["city", "City"], ["locality", "Locality"], ["postal_code", "PIN code"]];
const day = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) : "—");
const localNow = () => {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
};

/** One lead's effort and cost: who owned it and for how long, who worked on it, the time / travel / expenses each spent,
 * where the lead is - and a form to log a call, meeting or site visit. */
export default function LeadEffortPanel({ leadId, userId, isAdmin }: { leadId: number; userId: number; isAdmin: boolean }) {
  const [data, setData] = useState<LeadSummary | null>(null);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [editGeo, setEditGeo] = useState<Partial<LeadGeoInfo> | null>(null);
  const [form, setForm] = useState({ kind: "call", minutes: "30", worked_at: localNow(), travel_mode: "none", travel_km: "", other_cost: "", notes: "", here: false });

  const load = useCallback(() => leadApi.summary(leadId).then(setData).catch((e) => setProblem(errText(e))), [leadId]);
  useEffect(() => { void load(); }, [load]);

  const act = async (fn: () => Promise<unknown>, done?: string) => {
    setBusy(true);
    setProblem("");
    setNote("");
    try {
      const out = await fn();
      if (done) setNote(done);
      if (out && typeof out === "object" && "warning" in out && (out as { warning?: string }).warning) setNote((out as { warning: string }).warning);
      await load();
      return true;
    } catch (e) {
      setProblem(errText(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const log = () =>
    act(async () => {
      const body: Record<string, unknown> = {
        kind: form.kind, minutes: Number(form.minutes) || 0, worked_at: new Date(form.worked_at).toISOString(), travel_mode: form.travel_mode,
        other_cost: Number(form.other_cost) || 0, notes: form.notes,
      };
      if (form.travel_mode !== "none" && form.travel_km !== "") body.travel_km = Number(form.travel_km);
      if (form.travel_mode !== "none" && form.travel_km === "" && form.here) {
        const p = await phonePosition();
        body.from_lat = p.lat;
        body.from_lon = p.lon;
      }
      const out = await leadApi.logWork(leadId, body);
      setForm((f) => ({ ...f, minutes: "30", travel_km: "", other_cost: "", notes: "", worked_at: localNow() }));
      return out;
    }, "Logged");

  if (!data) return <p className="text-sm text-slate-500">{problem || "Loading…"}</p>;
  const cur = data.currency;
  const st = STATUS_LABEL[data.lead.status] ?? STATUS_LABEL.open;
  const g = data.geo;

  return (
    <div className="space-y-5">
      {problem && <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">{problem}</p>}
      {note && <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">{note}</p>}

      {/* the numbers */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        {[
          ["Status", <span key="s" className={`rounded-full px-2 py-0.5 text-xs font-semibold ${st.cls}`}>{st.label}</span>, data.lead.cycle_days != null ? `closed in ${data.lead.cycle_days} days` : `${data.lead.age_days} days old`],
          ["Total cost", money(data.totals.cost, cur), `${money(data.totals.labour_cost, cur)} time · ${money(data.totals.travel_cost, cur)} travel`],
          ["Time spent", `${data.totals.hours} h`, `${data.totals.people} ${data.totals.people === 1 ? "person" : "people"}`],
          ["Travel", `${data.totals.km} km`, data.totals.other_cost ? `${money(data.totals.other_cost, cur)} expenses` : "no other expenses"],
        ].map(([label, value, sub]) => (
          <div key={String(label)} className="min-w-0 rounded-xl border border-slate-800 bg-slate-900/60 px-3 py-2.5">
            <p className="truncate text-[11px] font-semibold uppercase tracking-wider text-slate-500">{label}</p>
            <div className="mt-1 truncate text-lg font-bold text-slate-100">{value}</div>
            <p className="truncate text-[11px] text-slate-500">{sub}</p>
          </div>
        ))}
      </div>

      {/* where it is */}
      <section className="rounded-xl border border-slate-800 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="flex-1 text-sm font-semibold text-slate-100">Where the lead is</h3>
          <button type="button" className={BTN} disabled={busy} onClick={() => act(() => leadApi.refreshGeo(leadId), "Read again from the customer's address")}>↻ From address</button>
          <button type="button" className={BTN} onClick={() => setEditGeo(editGeo ? null : { ...g })}>{editGeo ? "Cancel" : "Edit"}</button>
        </div>
        {editGeo ? (
          <div className="mt-3 grid gap-2 sm:grid-cols-3">
            {GEO_FIELDS.map(([k, label]) => (
              <Field key={k} label={label}>
                <input className={INPUT} value={String(editGeo[k] ?? "")} onChange={(e) => setEditGeo({ ...editGeo, [k]: e.target.value })} />
              </Field>
            ))}
            <div className="sm:col-span-3">
              <p className="mb-1 text-[11px] text-slate-500">
                Click the map where the lead is{editGeo.lat != null && editGeo.lon != null ? ` - ${Number(editGeo.lat).toFixed(5)}, ${Number(editGeo.lon).toFixed(5)}` : ""}
              </p>
              <GeoMap height={240} drawing fitKey={leadId}
                data={{ markers: editGeo.lat != null && editGeo.lon != null ? [{ id: "lead", lat: Number(editGeo.lat), lon: Number(editGeo.lon), color: "#0ea5e9", shape: "pin" }] : [] }}
                onMapClick={(lat, lon) => setEditGeo({ ...editGeo, lat: Math.round(lat * 1e6) / 1e6, lon: Math.round(lon * 1e6) / 1e6 })} />
            </div>
            <div className="sm:col-span-3">
              <button type="button" className={BTN_PRIMARY} disabled={busy}
                onClick={async () => { if (await act(() => leadApi.setGeo(leadId, editGeo), "Location saved")) setEditGeo(null); }}>Save location</button>
            </div>
          </div>
        ) : (
          <>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {GEO_FIELDS.map(([k, label]) => (
                <span key={k} className="rounded-md bg-slate-800/80 px-2 py-0.5 text-[11px] text-slate-300" title={label}>
                  <span className="text-slate-500">{label}:</span> {String(g[k] || "—")}
                </span>
              ))}
            </div>
            <p className="mt-1.5 truncate text-[11px] text-slate-500">
              {g.address || "No address on the customer yet"}
              {g.lat != null ? ` · on the map (${g.source === "gis" ? "from the GIS" : g.source})` : " · not on the map - travel km is entered by hand"}
            </p>
            {g.lat != null && g.lon != null && (
              <GeoMap className="mt-2" height={220} fitKey={`${leadId}-${g.lat}-${g.lon}`}
                data={{ markers: [{ id: "lead", lat: g.lat, lon: g.lon, color: "#0ea5e9", shape: "pin", label: g.address || `Lead #${leadId}`,
                  popup: [`Lead #${leadId}`, g.address, [g.locality, g.city, g.state].filter(Boolean).join(", ")].filter(Boolean) }] }} />
            )}
          </>
        )}
      </section>

      {/* who worked on it */}
      <section className="space-y-2">
        <h3 className="text-sm font-semibold text-slate-100">Salespeople on this lead</h3>
        {data.people.length === 0 ? (
          <p className="text-xs text-slate-500">Nobody yet.</p>
        ) : (
          <div className="thin-scroll overflow-x-auto rounded-xl border border-slate-800">
            <table className="w-full min-w-[36rem] text-xs">
              <thead className="bg-slate-900/80 text-left text-[11px] uppercase tracking-wider text-slate-500">
                <tr>{["Salesperson", "Owned", "Hours", "Km", "Time", "Travel", "Other", "Total"].map((h) => <th key={h} className="px-2.5 py-2 font-semibold">{h}</th>)}</tr>
              </thead>
              <tbody>
                {data.people.map((p) => (
                  <tr key={p.user_id} className="border-t border-slate-800 text-slate-300">
                    <td className="px-2.5 py-2 font-medium text-slate-100">
                      {p.name}
                      {p.is_owner && <span className="ml-1.5 rounded-full bg-sky-500/15 px-1.5 text-[10px] text-sky-300">owner</span>}
                    </td>
                    <td className="px-2.5 py-2" title={p.owned_from ? `${day(p.owned_from)} – ${day(p.owned_to)}` : "never owned it"}>{p.owned_days ? `${p.owned_days} d` : "—"}</td>
                    <td className="px-2.5 py-2">{p.hours}</td>
                    <td className="px-2.5 py-2">{p.km}</td>
                    <td className="px-2.5 py-2">{money(p.labour_cost, cur)}</td>
                    <td className="px-2.5 py-2">{money(p.travel_cost, cur)}</td>
                    <td className="px-2.5 py-2">{money(p.other_cost, cur)}</td>
                    <td className="px-2.5 py-2 font-semibold text-slate-100">{money(p.cost, cur)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.tenures.length > 1 && (
          <p className="text-[11px] text-slate-500">
            Ownership: {data.tenures.map((t) => `${t.name} ${day(t.from)} (${t.days} d)`).join(" → ")}
          </p>
        )}
      </section>

      {/* log work */}
      <section className="rounded-xl border border-slate-800 p-3">
        <h3 className="text-sm font-semibold text-slate-100">Log work on this lead</h3>
        <div className="mt-3 grid gap-2 sm:grid-cols-3">
          <Field label="What">
            <select className={INPUT} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value, travel_mode: e.target.value === "visit" ? "car" : form.travel_mode })}>
              {Object.entries(data.kinds).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </Field>
          <Field label="Minutes"><input type="number" min={0} max={1440} className={INPUT} value={form.minutes} onChange={(e) => setForm({ ...form, minutes: e.target.value })} /></Field>
          <Field label="When"><input type="datetime-local" className={INPUT} value={form.worked_at} onChange={(e) => setForm({ ...form, worked_at: e.target.value })} /></Field>
          <Field label="Travel">
            <select className={INPUT} value={form.travel_mode} onChange={(e) => setForm({ ...form, travel_mode: e.target.value })}>
              {Object.entries(data.travel_modes).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
          </Field>
          {form.travel_mode !== "none" && (
            <Field label="Km (round trip)" hint={form.travel_km === "" ? (g.lat != null ? "blank = measured on the map from your base" : "the lead isn't on the map - enter it") : undefined}>
              <input type="number" min={0} className={INPUT} placeholder="measure on the map" value={form.travel_km} onChange={(e) => setForm({ ...form, travel_km: e.target.value })} />
            </Field>
          )}
          <Field label={`Other expenses (${cur})`} hint="tolls, parking, meals, stay"><input type="number" min={0} className={INPUT} value={form.other_cost} onChange={(e) => setForm({ ...form, other_cost: e.target.value })} /></Field>
          <Field label="Notes" className="sm:col-span-3"><input className={INPUT} value={form.notes} maxLength={2000} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button type="button" className={BTN_PRIMARY} disabled={busy} onClick={log}>{busy ? "Saving…" : "Log it"}</button>
          {form.travel_mode !== "none" && form.travel_km === "" && (
            <label className="flex items-center gap-1.5 text-xs text-slate-400">
              <input type="checkbox" checked={form.here} onChange={(e) => setForm({ ...form, here: e.target.checked })} /> I'm starting from where I am now (not my base)
            </label>
          )}
        </div>
      </section>

      {/* the log */}
      <section className="space-y-2">
        <h3 className="text-sm font-semibold text-slate-100">Work log <span className="rounded-full bg-slate-800 px-2 text-xs font-normal text-slate-300">{data.work.length}</span></h3>
        {data.work.length === 0 && <p className="text-xs text-slate-500">Nothing logged yet.</p>}
        {data.work.map((w) => (
          <div key={w.id} className="flex items-start gap-3 rounded-xl border border-slate-800 bg-slate-900/40 px-3 py-2">
            <div className="min-w-0 flex-1">
              <p className="truncate text-xs text-slate-200">
                <span className="font-semibold">{w.kind_label}</span> · {w.user_name} · {day(w.worked_at)}
              </p>
              <p className="truncate text-[11px] text-slate-500">
                {w.minutes} min{w.travel_km ? ` · ${w.travel_km} km (${w.distance_source === "map" ? "measured on the map" : "entered"})` : ""}
                {w.notes ? ` · ${w.notes}` : ""}
              </p>
            </div>
            <span className="shrink-0 text-xs font-semibold text-slate-100" title={`time ${money(w.labour_cost, cur)} · travel ${money(w.travel_cost, cur)} · other ${money(w.other_cost, cur)}`}>
              {money(w.total_cost, cur)}
            </span>
            {(w.user_id === userId || isAdmin) && (
              <button type="button" className="shrink-0 text-xs text-slate-500 hover:text-red-300" disabled={busy} title="Remove" onClick={() => act(() => leadApi.removeWork(w.id), "Removed")}>✕</button>
            )}
          </div>
        ))}
      </section>
    </div>
  );
}
