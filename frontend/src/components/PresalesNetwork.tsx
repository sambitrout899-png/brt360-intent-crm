import { useCallback, useEffect, useMemo, useState } from "react";
import { invApi, omApi } from "../api/client";
import GeoMap, { type LonLat, type MapData } from "./map/GeoMap";
import { useIntentRefresh, useWorkspace } from "../workspace";
import { useRecordButtons } from "./useRecordButtons";

type Check = { resource_type: string; kept: boolean; available: boolean | null; free: number | null; candidate: string | null; detail: string };
type Hold = { id: number; identifier: string; type_code: string; type_name: string; lifecycle: string; location: string | null; order_id: number | null };
type View = {
  in_use: boolean; opportunity_id?: number; opportunity?: string; stage: string | null; product?: string | null; address: string;
  /** a B2C fixed-line order (its journey): where the site came from, and whether Presales has it now */
  order_id?: number; address_from?: string; awaiting_presales?: boolean;
  location?: string | null; location_name?: string | null; resources?: string[]; resources_from?: string; checks: Check[]; holds: Hold[]; feasible?: boolean;
  /** why nothing is free: the site's area isn't covered by the region's exchanges - and which areas they cover */
  coverage_hint?: string;
  /** the site on the map (backend gis_service.site_geo): its coordinates and, when the network is kept on the map, the zone,
   * the distance along the fibre to the nearest point and the build method */
  geo?: SiteGeo;
};
type SiteGeo = {
  located: boolean; map_in_use: boolean; detail: string; lat?: number; lon?: number; located_by?: string; feasible?: boolean | null;
  method_label?: string; build_m?: number | null; build_cost?: number | null; currency?: string;
  zone?: { name: string; kind: string; kind_label: string; polygon: LonLat[] } | null;
  nearest?: { point: { code: string; name: string; kind_label: string; lat: number; lon: number }; total_m: number; path: LonLat[]; measured: string } | null;
};

const ZONE_COLOR: Record<string, string> = { serviceable: "#10b981", build_on_demand: "#f59e0b", partner: "#8b5cf6", no_go: "#ef4444" };
const LOCATED_BY: Record<string, string> = { gis: "from your GIS", map: "placed on the map", import: "imported" };

/** Where the site is: coordinates, and - when the network is on the map - zone, distance and build method, with a small map. */
function SiteOnMap({ geo }: { geo: SiteGeo }) {
  const [show, setShow] = useState(false);
  const data = useMemo<MapData>(() => {
    if (!geo.located || geo.lat == null || geo.lon == null) return {};
    const n = geo.nearest;
    return {
      zones: geo.zone ? [{ id: "zone", polygon: geo.zone.polygon, color: ZONE_COLOR[geo.zone.kind] ?? "#64748b", label: `${geo.zone.kind_label}: ${geo.zone.name}` }] : [],
      lines: n?.path?.length ? [{ id: "path", points: n.path, color: "#0ea5e9", weight: 4, dashed: true, label: `${n.total_m} m ${n.measured}` }] : [],
      markers: [
        { id: "site", lat: geo.lat, lon: geo.lon, color: "#0ea5e9", shape: "pin", label: "The site", popup: ["The site", `${geo.lat.toFixed(6)}, ${geo.lon.toFixed(6)}`] },
        ...(n ? [{ id: "pt", lat: n.point.lat, lon: n.point.lon, color: "#10b981", shape: "square" as const, label: n.point.name || n.point.code, popup: [n.point.kind_label, n.point.code, n.point.name] }] : []),
      ],
    };
  }, [geo]);
  if (!geo.located || geo.lat == null || geo.lon == null) {
    return <p className="text-xs text-amber-300">{geo.detail || "The site isn't on the map yet"}</p>;
  }
  const coords = `${geo.lat.toFixed(6)}, ${geo.lon.toFixed(6)}`;
  return (
    <div>
      <p className="text-slate-200">
        <span className="font-mono">{coords}</span>
        {geo.located_by && <span className="ml-2 text-[11px] text-slate-500">{LOCATED_BY[geo.located_by] ?? geo.located_by}</span>}
        <button type="button" className="ml-2 text-[11px] text-sky-400 hover:underline" onClick={() => navigator.clipboard?.writeText(coords)}>copy</button>
        <button type="button" className="ml-2 text-[11px] text-sky-400 hover:underline" onClick={() => setShow(!show)}>{show ? "hide map" : "🗺 show on map"}</button>
      </p>
      {geo.map_in_use && (
        <p className={`mt-1 text-xs ${geo.feasible === false ? "text-red-300" : "text-slate-400"}`}>
          {geo.method_label && <b className={geo.feasible === false ? "text-red-300" : "text-emerald-300"}>{geo.method_label}</b>}
          {geo.zone && <> · {geo.zone.kind_label} zone “{geo.zone.name}”</>}
          {geo.build_m != null && <> · {geo.build_m} m to {geo.nearest?.point.name || geo.nearest?.point.code}</>}
          {geo.build_cost != null && geo.build_cost > 0 && <> · build about {geo.currency} {geo.build_cost.toLocaleString()}</>}
          {geo.detail && <span className="block text-[11px] text-slate-500">{geo.detail}</span>}
        </p>
      )}
      {show && <div className="mt-2"><GeoMap height={240} fitKey={coords} data={data} /></div>}
    </div>
  );
}

const LABEL: Record<string, string> = { ip_block: "IPv4 block", ipv6_prefix: "IPv6 prefix", vlan: "VLAN", ont: "ONT", cpe: "CPE", sim: "SIM", port: "Port", splitter_port: "Splitter port", fibre_strand: "Fibre strand", router: "Router", phone_number: "Phone number", sip_trunk: "SIP trunk", circuit_id: "Circuit id" };
const label = (t: string) => LABEL[t] ?? t.replace(/_/g, " ");
const BTN = "rounded-md border border-slate-700 px-3 py-1.5 text-xs font-semibold text-slate-300 transition hover:border-sky-500 hover:text-sky-300 disabled:opacity-40";
const PRIMARY = "rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:opacity-40";

function errorText(e: unknown, fallback: string) {
  if (!(e instanceof Error)) return fallback;
  const m = e.message.match(/^\d{3} [^:]*: (.*)$/s);
  if (m) {
    try {
      const detail = JSON.parse(m[1]).detail;
      if (typeof detail === "string") return detail;
    } catch {
      /* not JSON */
    }
  }
  return e.message || fallback;
}

/** Presales' network check for a deal, integrated in the pipeline: the site, the location serving it, each
 * resource the product needs and whether it's free there - from BRT 360 Network Inventory - what is held for the
 * deal, and the decision. Reserve holds the items (they move to the order the deal becomes); Feasible passes
 * feasibility (INT-18) - which keeps the hold, or takes it if nothing was reserved yet. */
export default function PresalesNetwork({ opportunityId, orderId, onChanged, decisions = true }: {
  /** a B2B deal (Presales) ... */
  opportunityId?: number;
  /** ... or a B2C fixed-line order on its journey: reserving runs "Reserve resources" (INT-162), Presales decides with INT-159 */
  orderId?: number;
  onChanged?: () => void;
  /** show Feasible / Not feasible here (false where the page already offers them, e.g. the record panel's actions) */
  decisions?: boolean;
}) {
  const { runIntent, canRun } = useWorkspace();
  // the feasibility decision is whoever's the deal is with (Presales) - not the Account Manager (CRM-BUG-022)
  const own = useRecordButtons(opportunityId ? [`opportunity:${opportunityId}`] : []);
  const mayDecide = orderId ? canRun("INT-159") : (own[`opportunity:${opportunityId}`] ?? []).some((b) => b.intent === "INT-18");
  const [view, setView] = useState<View | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);

  // Recheck asks the network again and says so - "checked at", and what changed (CRM-BUG-020)
  const load = useCallback(() => {
    setChecking(true);
    (orderId ? omApi<View>(`/orders/${orderId}/network`) : invApi<View>(`/opportunities/${opportunityId}`))
      .then((v) => { setView(v); setError(null); setCheckedAt(new Date()); })
      .catch((e) => setError(errorText(e, "Could not check the network")))
      .finally(() => setChecking(false));
  }, [opportunityId, orderId]);
  useEffect(load, [load]);
  useIntentRefresh(load);  // Feasible / Not feasible run as intents - show what they did

  async function act(path: "hold" | "release") {
    if (orderId) {  // an order reserves through its journey step - audited like every step
      if (path === "hold") runIntent("INT-162", { order_id: orderId });
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setView(await invApi<View>(`/opportunities/${opportunityId}/${path}`, "POST", path === "release" ? { note: "released by Presales" } : {}));
      onChanged?.();
    } catch (e) {
      setError(errorText(e, path === "hold" ? "Could not reserve" : "Could not release"));
    } finally {
      setBusy(false);
    }
  }

  if (!view) return <p className="text-sm text-slate-400">{error ?? "Checking the network…"}</p>;
  if (!view.in_use) {
    return <p className="text-sm text-slate-400">No network is recorded in BRT 360 Network Inventory yet - feasibility runs on the configured checks only.</p>;
  }
  const decided = orderId ? !view.awaiting_presales : view.stage !== "in_feasibility";
  // an order reserves at its journey's "reserve" step (after feasibility); a deal any time Presales has it
  const mayReserve = orderId ? view.stage === "reserve" : true;
  return (
    <div className="space-y-4 text-sm">
      <div className="rounded-xl border border-slate-800 bg-slate-950/50 p-3">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Site</p>
        <p className="text-slate-200">
          {view.address || <span className="text-amber-300">{orderId ? "No site address yet - give it at the feasibility check" : "No site address - the Account Manager sends it with the deal"}</span>}
          {view.address && view.address_from && <span className="ml-2 text-[11px] text-slate-500">from {view.address_from}</span>}
        </p>
        {view.address && view.geo && (
          <>
            <p className="mt-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">On the map</p>
            <SiteOnMap geo={view.geo} />
          </>
        )}
        <p className="mt-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Served from</p>
        <p className={view.location ? "text-slate-200" : "text-red-300"}>{view.location ? `${view.location} · ${view.location_name}` : "No location in Network Inventory serves this site"}</p>
        {view.coverage_hint && <p className="mt-2 text-xs text-amber-300">{view.coverage_hint}</p>}
      </div>

      <div>
        <p className="mb-1 text-xs text-slate-500">{view.product ?? "The product"} needs - from {view.resources_from}:</p>
        <ul className="divide-y divide-slate-800 rounded-xl border border-slate-800">
          {view.checks.map((c) => {
            const hold = view.holds.find((h) => h.type_code === c.resource_type);
            const ok = hold || c.available !== false;
            return (
              <li key={c.resource_type} className="flex items-center gap-3 px-3 py-2.5">
                <span className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${hold ? "bg-sky-500/15 text-sky-300" : ok ? "bg-emerald-500/15 text-emerald-300" : "bg-red-500/15 text-red-300"}`}>
                  {hold ? "●" : ok ? "✓" : "!"}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block font-semibold text-slate-200">{label(c.resource_type)}</span>
                  <span className="block truncate text-xs text-slate-500">{hold ? `Held for this deal: ${hold.identifier}${hold.location ? ` at ${hold.location}` : ""}` : c.detail}</span>
                </span>
                {!hold && c.candidate && <span className="shrink-0 font-mono text-[11px] text-slate-400" title="What a reservation would take">{c.candidate}</span>}
              </li>
            );
          })}
        </ul>
      </div>

      {error && <p className="rounded-md border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">{error}</p>}

      <div className="flex flex-wrap gap-2">
        {view.holds.length === 0 ? (
          mayReserve && (
            <button type="button" disabled={busy || !view.feasible} onClick={() => act("hold")} className={PRIMARY} title={view.feasible ? "" : "Something it needs isn't available at the site"}>
              Reserve these
            </button>
          )
        ) : (
          !orderId && <button type="button" disabled={busy || view.holds.some((h) => h.order_id)} onClick={() => act("release")} className={BTN}>Release the hold</button>
        )}
        {decisions && !decided && mayDecide && (orderId ? canRun("INT-159") : canRun("INT-18")) && (
          <>
            <button type="button" disabled={!view.feasible && view.holds.length === 0}
              onClick={() => (orderId ? runIntent("INT-159", { order_id: orderId, decision: "feasible" }) : runIntent("INT-18", { opportunity_id: opportunityId, decision: "feasible" }))}
              className="rounded-md bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-40">
              Feasible - pass
            </button>
            <button type="button"
              onClick={() => (orderId ? runIntent("INT-159", { order_id: orderId, decision: "not_feasible" }) : runIntent("INT-18", { opportunity_id: opportunityId, decision: "not_feasible" }))}
              className={BTN}>Not feasible</button>
          </>
        )}
        <span className="ml-auto self-center text-[11px] text-slate-500" aria-live="polite">
          {checking ? "Rechecking the network…" : checkedAt ? `Checked ${checkedAt.toLocaleTimeString()}` : ""}
        </span>
        <button type="button" onClick={load} disabled={checking} className={BTN}>{checking ? "Checking…" : "↻ Recheck"}</button>
      </div>
      <p className="text-[11px] text-slate-500">
        {orderId
          ? "Reserving holds these items for the order - the fixed-line fulfilment pattern uses exactly them at activation."
          : "A hold lasts 30 days and is renewed while the deal is open; it moves to the order when the PO is matched, and Fulfillment uses exactly these items. Not feasible - or a lost deal - gives them back."}
      </p>
    </div>
  );
}
