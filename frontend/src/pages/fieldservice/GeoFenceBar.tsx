import { useCallback, useEffect, useMemo, useState } from "react";
import { errText, gisApi, phonePosition, type GeoStamp } from "../../api/gisPerformance";
import GeoMap, { type MapData } from "../../components/map/GeoMap";
import { BTN, BTN_GO, BTN_WARN, Chip } from "./ui";

const STAMP_COLOR: Record<string, string> = { en_route: "#94a3b8", arrived: "#10b981", departed: "#f59e0b" };

/** The engineer's en route / arrived / departed, stamped from the phone's location and checked against the site's
 * geo-fence (backend gis_service.stamp) - the evidence for SLAs and the field performance index (on-time arrival) -
 * and on the map: the site, its fence and where each stamp was taken. */
export default function GeoFenceBar({ activityId }: { activityId: number }) {
  const [stamps, setStamps] = useState<GeoStamp[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [showMap, setShowMap] = useState(false);
  const [site, setSite] = useState<{ located: boolean; lat?: number; lon?: number; address?: string; fence_m: number } | null>(null);

  const load = useCallback(() => {
    gisApi.stamps(activityId).then(setStamps).catch(() => setStamps([]));
  }, [activityId]);
  useEffect(load, [load]);
  useEffect(() => {
    if (showMap && site === null) gisApi.activitySite(activityId).then(setSite).catch(() => setSite({ located: false, fence_m: 150 }));
  }, [showMap, site, activityId]);

  const mapData = useMemo<MapData>(() => {
    const d: Required<MapData> = { zones: [], lines: [], markers: [], circles: [] };
    if (site?.located && site.lat != null && site.lon != null) {
      d.circles.push({ id: "fence", lat: site.lat, lon: site.lon, radius_m: site.fence_m, color: "#0ea5e9", label: `Site fence ${Math.round(site.fence_m)} m` });
      d.markers.push({ id: "site", lat: site.lat, lon: site.lon, color: "#0ea5e9", shape: "pin", label: site.address, popup: ["The site", site.address ?? ""] });
    }
    stamps.forEach((s, i) => d.markers.push({
      id: `st${s.id}`, lat: s.lat, lon: s.lon, color: STAMP_COLOR[s.event] ?? "#94a3b8", shape: "dot", size: 12, text: String(i + 1),
      label: `${i + 1}. ${s.event.replace("_", " ")} - ${s.verdict}`,
      popup: [`${i + 1}. ${s.event.replace("_", " ")}`, s.at ? new Date(`${s.at}Z`).toLocaleString() : "", s.verdict, `accuracy ±${Math.round(s.accuracy_m)} m`],
    }));
    return d;
  }, [site, stamps]);

  const stamp = async (event: "en_route" | "arrived" | "departed") => {
    setBusy(event);
    setProblem(null);
    try {
      const pos = await phonePosition();
      await gisApi.stamp(activityId, { event, lat: pos.lat, lon: pos.lon, accuracy_m: Math.round(pos.accuracy) });
      load();
    } catch (e) {
      setProblem(errText(e, e instanceof Error ? e.message : "The stamp couldn't be recorded"));
    } finally {
      setBusy(null);
    }
  };

  const last = stamps[stamps.length - 1];
  return (
    <div className="mb-3 rounded-xl border border-slate-800 bg-slate-900/60 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">📍 Geo-fence</span>
        <button type="button" className={BTN} disabled={!!busy} onClick={() => stamp("en_route")}>{busy === "en_route" ? "…" : "🚐 On my way"}</button>
        <button type="button" className={BTN_GO} disabled={!!busy} onClick={() => stamp("arrived")}>{busy === "arrived" ? "Locating…" : "✓ Arrived"}</button>
        <button type="button" className={BTN_WARN} disabled={!!busy} onClick={() => stamp("departed")}>{busy === "departed" ? "Locating…" : "⇥ Leaving site"}</button>
        {last && <Chip tone={last.inside === false ? "red" : last.inside ? "emerald" : "slate"}>{last.event.replace("_", " ")} · {last.verdict}</Chip>}
        <button type="button" className={`${BTN} ml-auto`} onClick={() => setShowMap(!showMap)}>{showMap ? "Hide map" : "🗺 Map"}</button>
      </div>
      {showMap && (
        <div className="mt-2">
          <GeoMap height={260} fitKey={`${site?.located ? 1 : 0}-${stamps.length}`} data={mapData} />
          {site && !site.located && <p className="mt-1 text-[11px] text-amber-300">The site isn't on the map yet - the stamps are shown; place the site in Map &amp; coverage to check the fence.</p>}
        </div>
      )}
      {problem && <p className="mt-1 text-xs text-red-300">{problem}</p>}
      {stamps.length > 1 && (
        <ul className="mt-2 space-y-0.5 text-[11px] text-slate-500">
          {stamps.map((s) => <li key={s.id}>{s.at ? new Date(`${s.at}Z`).toLocaleTimeString() : ""} · {s.event.replace("_", " ")} · {s.verdict}</li>)}
        </ul>
      )}
    </div>
  );
}
