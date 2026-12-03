import { useCallback, useEffect, useMemo, useState } from "react";
import { errText, gisApi, type GeoCheck, type GeoLayers, type LonLat } from "../api/gisPerformance";
import GeoMap, { loadBasemap, type MapData } from "../components/map/GeoMap";
import { BTN, BTN_DANGER, BTN_PRIMARY, Chip, Empty, Field, INPUT, Notice, Panel, Section, Stat } from "./fieldservice/ui";

/** Map & coverage (GIS): serviceable areas drawn, not guessed - on a real map (streets or satellite, the provider the
 * administrator chose). The operator's zones, fibre routes, PoPs and splice points, the sites placed on the map and their
 * geo-fences - and feasibility at any point: the zone it is in, the distance to the nearest PoP / splice point along the
 * fibre route, the build cost and how it would be served. Only the map squares on screen come from the map provider; the
 * layers and customers' sites are drawn in the browser. */

type Mode = "view" | "check" | "zone" | "route" | "point" | "site";
const ZONE_STYLE: Record<string, { color: string; tone: "emerald" | "sky" | "violet" | "red" }> = {
  serviceable: { color: "#10b981", tone: "emerald" },
  build_on_demand: { color: "#0ea5e9", tone: "sky" },
  partner: { color: "#8b5cf6", tone: "violet" },
  no_go: { color: "#ef4444", tone: "red" },
};

export default function GisPage({ isAdmin = false }: { isAdmin?: boolean }) {
  const [layers, setLayers] = useState<GeoLayers | null>(null);
  const [fitKey, setFitKey] = useState(0);
  const [focus, setFocus] = useState<{ lat: number; lon: number; zoom?: number } | null>(null);
  const [mode, setMode] = useState<Mode>("check");
  const [draft, setDraft] = useState<LonLat[]>([]);
  const [check, setCheck] = useState<GeoCheck | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", kind: "serviceable", reason: "", partner_name: "", code: "", address: "" });
  const [hover, setHover] = useState<LonLat | null>(null);
  const [fences, setFences] = useState(false);
  const [mapKey, setMapKey] = useState(0); // a new base map chosen: the map is built again

  const reload = useCallback(async (refit = false) => {
    try {
      const l = await gisApi.layers();
      setLayers(l);
      if (refit) setFitKey((k) => k + 1);
    } catch (e) {
      setProblem(errText(e));
    }
  }, []);
  useEffect(() => { void reload(true); }, [reload]);
  // a feasibility answer with a position: show it
  useEffect(() => { if (check?.lat !== undefined && check?.lon !== undefined) setFocus({ lat: check.lat, lon: check.lon }); }, [check]);

  const run = async (what: () => Promise<unknown>, done?: string) => {
    setProblem(null);
    try {
      await what();
      if (done) setNote(done);
      await reload();
      return true;
    } catch (e) {
      setProblem(errText(e));
      return false;
    }
  };

  const click = async (latRaw: number, lonRaw: number) => {
    const [lon, lat] = [lonRaw, latRaw].map((v) => Math.round(v * 1e6) / 1e6) as LonLat;
    if (mode === "view") return;
    if (mode === "check") {
      try { setCheck(await gisApi.check({ lat, lon })); } catch (err) { setProblem(errText(err)); }
    } else if (mode === "zone" || mode === "route") {
      setDraft((d) => [...d, [lon, lat]]);
    } else if (mode === "point") {
      if (!form.code.trim() && !form.name.trim()) return setProblem("Give the point a code or a name first");
      await run(() => gisApi.savePoint({ kind: form.kind, code: form.code, name: form.name, lat, lon }), `${form.code || form.name} placed`);
    } else if (mode === "site") {
      if (form.address.trim().length < 3) return setProblem("Type the site's address first, then click where it is");
      if (await run(() => gisApi.placeSite({ address: form.address, lat, lon }), "Site placed - feasibility now finds it")) {
        setCheck(await gisApi.check({ address: form.address }).catch(() => null));
      }
    }
  };

  const checkSite = async (address: string) => {
    try { setCheck(await gisApi.check({ address })); } catch (err) { setProblem(errText(err)); }
  };

  const finishDraft = async () => {
    if (mode === "zone") {
      if (draft.length < 3) return setProblem("A zone needs at least three corners");
      if (await run(() => gisApi.saveZone({ name: form.name, kind: form.kind, reason: form.reason, partner_name: form.partner_name, polygon: draft }), "Zone saved")) setDraft([]);
    } else if (mode === "route") {
      if (draft.length < 2) return setProblem("A route needs at least two points");
      if (await run(() => gisApi.saveRoute({ name: form.name, kind: form.kind === "duct" || form.kind === "proposed" ? form.kind : "fibre", points: draft }), "Route saved")) setDraft([]);
    }
  };

  const importFile = async (file: File) => {
    try {
      const fc = JSON.parse(await file.text());
      await run(async () => {
        const c = await gisApi.importGeojson(fc);
        setNote(`Imported: ${c.zones} zones, ${c.points} points, ${c.routes} routes added; ${c.updated} updated; ${c.switched_off} switched off; ${c.skipped} skipped`);
      });
      await reload(true);
    } catch (e) {
      setProblem(e instanceof SyntaxError ? "That file isn't GeoJSON" : errText(e));
    }
  };

  const modes: { id: Mode; label: string; admin?: boolean }[] = [
    { id: "check", label: "🔎 Check a point" }, { id: "site", label: "📍 Place a site" }, { id: "view", label: "✋ Pan" },
    { id: "zone", label: "⬠ Draw a zone", admin: true }, { id: "route", label: "〰 Draw a route", admin: true }, { id: "point", label: "● Add PoP / splice", admin: true },
  ];
  const kindOptions = mode === "zone" ? layers?.zone_kinds ?? {} : mode === "point" ? layers?.point_kinds ?? {} : mode === "route" ? layers?.route_kinds ?? {} : {};

  // everything on the map, drawn over the base map
  const mapData = useMemo<MapData>(() => {
    const fence = layers?.settings.fence_radius_m ?? 150;
    const d: Required<MapData> = { zones: [], lines: [], markers: [], circles: [] };
    for (const z of layers?.zones.filter((x) => x.active) ?? []) {
      d.zones.push({ id: `z${z.id}`, polygon: z.polygon, color: ZONE_STYLE[z.kind]?.color ?? "#64748b", fillOpacity: z.kind === "no_go" ? 0.25 : 0.16,
        label: `${z.name} - ${z.kind_label}${z.reason ? ` (${z.reason})` : ""}${z.partner_name ? ` - ${z.partner_name}` : ""}` });
    }
    for (const r of layers?.routes.filter((x) => x.active) ?? []) {
      d.lines.push({ id: `r${r.id}`, points: r.points, color: r.kind === "proposed" ? "#64748b" : r.kind === "duct" ? "#a16207" : "#f59e0b",
        weight: 4, dashed: r.kind === "proposed", label: `${r.name || "Route"} - ${r.kind_label}, ${r.length_m} m` });
    }
    if (check?.nearest) d.lines.push({ id: "nearest", points: check.nearest.path, color: "#0284c7", weight: 5, dashed: true, label: `${check.nearest.total_m} m ${check.nearest.measured}` });
    for (const p of layers?.points.filter((x) => x.active) ?? []) {
      d.markers.push({ id: `p${p.id}`, lat: p.lat, lon: p.lon, color: p.kind === "pop" ? "#fbbf24" : "#f8fafc", shape: p.kind === "pop" ? "square" : "dot",
        size: p.kind === "pop" ? 14 : 11, text: p.code || p.name, label: `${p.kind_label} ${p.code} ${p.name}`.trim(),
        popup: [`${p.kind_label} ${p.code}`.trim(), p.name, p.inventory_ref ? `Inventory: ${p.inventory_ref}` : "", `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`].filter(Boolean) });
    }
    for (const s of layers?.sites ?? []) {
      d.markers.push({ id: `s${s.id}`, lat: s.lat, lon: s.lon, color: "#0ea5e9", shape: "pin", label: `${s.address} - click to check`,
        onClick: () => { if (mode === "check" || mode === "view") void checkSite(s.address); } });
      if (fences) d.circles.push({ id: `f${s.id}`, lat: s.lat, lon: s.lon, radius_m: fence, color: "#0ea5e9", label: `Geo-fence ${fence} m - ${s.address}` });
    }
    if (check && check.lat !== undefined && check.lon !== undefined) {
      d.markers.push({ id: "check", lat: check.lat, lon: check.lon, color: check.feasible ? "#10b981" : "#ef4444", shape: "ring", size: 20,
        label: check.method_label ?? check.detail });
    }
    if (draft.length) {
      if (mode === "zone" && draft.length >= 3) d.zones.push({ id: "draft", polygon: draft, color: "#38bdf8", dashed: true, fillOpacity: 0.12 });
      else d.lines.push({ id: "draft", points: draft, color: "#38bdf8", weight: 3, dashed: true });
      draft.forEach(([lon, lat], i) => d.markers.push({ id: `d${i}`, lat, lon, color: "#38bdf8", shape: "dot", size: 9 }));
    }
    return d;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layers, check, draft, mode, fences]);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-bold text-slate-100">🗺️ Map & coverage</h1>
        <p className="text-sm text-slate-400">Serviceable areas drawn, not guessed: the zone a site is in and its distance along the fibre route to the nearest PoP or splice point decide own fibre, own build, partner last mile or RF - and the build cost. Presales feasibility uses it once your network is on the map.</p>
      </div>
      <Notice text={problem} onClose={() => setProblem(null)} />
      <Notice text={note} tone="emerald" onClose={() => setNote(null)} />
      {layers && !layers.zones.length && !layers.points.length && (
        <Panel title="Getting started">
          <p className="text-sm text-slate-300">Draw your serviceable areas and fibre routes, import them from your GIS (GeoJSON) - or start from the Bangalore sample.</p>
          {isAdmin && (
            <button type="button" className={`${BTN_PRIMARY} mt-3`} onClick={async () => {
              const ok = await run(async () => {
                const s = await gisApi.sample();
                setNote(`Bangalore sample loaded: ${s.zones} zones, ${s.points} PoPs / splice points, ${s.routes} fibre routes, ${s.sites} customer sites - click a site or anywhere with “Check a point”.`);
              });
              if (ok) await reload(true);
            }}>Load the Bangalore sample map</button>
          )}
          {isAdmin && <p className="mt-2 text-[11px] text-slate-500">The Inventory sample network's exchanges, cabinet and cell site at their places in Koramangala and Indiranagar, splice points, fibre routes, a build-on-demand zone, a partner zone (Whitefield), a no-go zone (HAL airport) and seven customer sites - placeholder positions.</p>}
        </Panel>
      )}
      <div className="grid gap-3 sm:grid-cols-4">
        <Stat label="Zones" value={layers?.zones.filter((z) => z.active).length ?? 0} sub={`${layers?.zones.filter((z) => z.kind === "no_go" && z.active).length ?? 0} no-go`} />
        <Stat label="Fibre routes" value={layers?.routes.filter((r) => r.active).length ?? 0} sub={`${Math.round((layers?.routes.filter((r) => r.active).reduce((s, r) => s + r.length_m, 0) ?? 0) / 100) / 10} km`} />
        <Stat label="PoPs & splice points" value={layers?.points.filter((p) => p.active).length ?? 0} />
        <Stat label="Sites on the map" value={layers?.sites.length ?? 0} sub={`fence ${layers?.settings.fence_radius_m ?? 150} m`} />
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <Panel>
          <div className="mb-2 flex flex-wrap items-center gap-2">
            {modes.filter((m) => !m.admin || isAdmin).map((m) => (
              <button key={m.id} type="button" className={mode === m.id ? BTN_PRIMARY : BTN} onClick={() => { setMode(m.id); setDraft([]); }}>{m.label}</button>
            ))}
            <span className="ml-auto flex items-center gap-2">
              <label className="flex cursor-pointer items-center gap-1 text-[11px] text-slate-400" title="The circle around each site within which a field engineer counts as arrived">
                <input type="checkbox" checked={fences} onChange={(e) => setFences(e.target.checked)} className="accent-sky-500" /> Site geo-fences
              </label>
              <button type="button" className={BTN} onClick={() => setFitKey((k) => k + 1)} title="Fit everything">⤢ Fit</button>
            </span>
          </div>
          {(mode === "zone" || mode === "route" || mode === "point") && (
            <div className="mb-2 grid gap-2 sm:grid-cols-4">
              <Field label="Kind">
                <select className={INPUT} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>
                  {Object.entries(kindOptions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select>
              </Field>
              {mode === "point" && <Field label="Code"><input className={INPUT} value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} placeholder="POP-HJW" /></Field>}
              <Field label="Name"><input className={INPUT} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
              {mode === "zone" && form.kind === "no_go" && <Field label="Why no-go"><input className={INPUT} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} placeholder="RoW, defence, heritage" /></Field>}
              {mode === "zone" && form.kind === "partner" && <Field label="Partner"><input className={INPUT} value={form.partner_name} onChange={(e) => setForm({ ...form, partner_name: e.target.value })} /></Field>}
              {mode !== "point" && (
                <div className="flex items-end gap-2">
                  <button type="button" className={BTN_PRIMARY} disabled={draft.length < (mode === "zone" ? 3 : 2)} onClick={finishDraft}>Save ({draft.length} pts)</button>
                  <button type="button" className={BTN} onClick={() => setDraft([])}>Clear</button>
                </div>
              )}
            </div>
          )}
          {mode === "site" && (
            <div className="mb-2"><Field label="Site address - then click where it is" hint="Positions are kept by address; feasibility and the field geo-fence find the site by it">
              <input className={INPUT} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })} placeholder="Acme Pharma, Plot 4, Hinjawadi Phase 1, Pune 411057" />
            </Field></div>
          )}
          <GeoMap key={mapKey} data={mapData} fitKey={fitKey} focus={focus} height={560} drawing={mode !== "view"}
            onMapClick={(lat, lon) => void click(lat, lon)}
            onMapDblClick={() => { if (mode === "zone" || mode === "route") void finishDraft(); }}
            onMove={(lat, lon) => setHover([lon, lat])} />
          <div className="mt-2 flex flex-wrap gap-2 text-[11px] text-slate-400">
            {hover && <span className="tabular-nums text-slate-500">{hover[1].toFixed(5)}, {hover[0].toFixed(5)}</span>}
            {Object.entries(layers?.zone_kinds ?? {}).map(([k, v]) => <Chip key={k} tone={ZONE_STYLE[k]?.tone ?? "slate"}>{v}</Chip>)}
            <Chip tone="amber">━ fibre route · ■ PoP · ● splice point</Chip><Chip tone="sky">📍 site · ┅ route to the site</Chip>
          </div>
        </Panel>

        <div className="space-y-4">
          <Section title="Feasibility here">
            {!check ? <Empty>Click the map in “Check a point”, or check an address.</Empty> : (
              <div className="space-y-2 text-sm">
                {check.located === false ? <p className="text-amber-300">{check.detail}</p> : (
                  <>
                    {check.address && <p className="text-xs font-semibold text-slate-200">📍 {check.address}</p>}
                    <p className={`text-base font-bold ${check.feasible ? "text-emerald-300" : "text-red-300"}`}>{check.feasible ? "✓" : "✕"} {check.method_label}</p>
                    {check.zone && <p className="text-xs text-slate-400">Zone: {check.zone.name} ({check.zone.kind_label})</p>}
                    {check.nearest && (
                      <p className="text-xs text-slate-300">
                        {check.nearest.point.code || check.nearest.point.name}: {check.nearest.total_m} m {check.nearest.measured}
                        {check.nearest.measured.startsWith("along") ? ` (drop ${check.nearest.drop_m} m + ${check.nearest.along_m} m on the route)` : ""}
                      </p>
                    )}
                    {check.build_cost != null && <p className="text-xs text-slate-300">Build cost about {check.currency} {check.build_cost.toLocaleString()}</p>}
                    <p className="text-xs text-slate-400">{check.detail}</p>
                  </>
                )}
              </div>
            )}
            <AddressCheck onResult={setCheck} onError={setProblem} />
          </Section>

          {!!layers?.sites.length && (
            <Section title="Sites on the map" count={layers.sites.length}>
              <ul className="max-h-56 space-y-1 overflow-y-auto text-xs">
                {layers.sites.map((s) => (
                  <li key={s.id} className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate text-slate-200" title={s.address}>{s.address}</span>
                    <button type="button" className={BTN} onClick={() => checkSite(s.address)}>Check</button>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          {isAdmin && layers && <SettingsBox layers={layers} run={run} onImport={importFile} onBasemap={() => { void loadBasemap(true).then(() => setMapKey((k) => k + 1)); setFitKey((k) => k + 1); }} />}

          <Section title="On the map" count={(layers?.zones.length ?? 0) + (layers?.routes.length ?? 0) + (layers?.points.length ?? 0)}>
            <ul className="max-h-72 space-y-1 overflow-y-auto text-xs">
              {layers?.zones.map((z) => (
                <li key={`z${z.id}`} className="flex items-center gap-2">
                  <Chip tone={ZONE_STYLE[z.kind]?.tone ?? "slate"}>{z.kind_label}</Chip>
                  <span className={`truncate ${z.active ? "text-slate-200" : "text-slate-500 line-through"}`}>{z.name}</span>
                  {isAdmin && <button type="button" className={`${BTN_DANGER} ml-auto`} onClick={() => run(() => gisApi.remove("zones", z.id), "Zone removed")}>✕</button>}
                </li>
              ))}
              {layers?.routes.map((r) => (
                <li key={`r${r.id}`} className="flex items-center gap-2">
                  <Chip tone="amber">{r.kind_label}</Chip><span className="truncate text-slate-200">{r.name || `Route #${r.id}`} · {r.length_m} m</span>
                  {isAdmin && <button type="button" className={`${BTN_DANGER} ml-auto`} onClick={() => run(() => gisApi.remove("routes", r.id), "Route removed")}>✕</button>}
                </li>
              ))}
              {layers?.points.map((p) => (
                <li key={`p${p.id}`} className="flex items-center gap-2">
                  <Chip>{p.kind_label}</Chip><span className="truncate text-slate-200">{p.code} {p.name}</span>
                  {isAdmin && <button type="button" className={`${BTN_DANGER} ml-auto`} onClick={() => run(() => gisApi.remove("points", p.id), "Point removed")}>✕</button>}
                </li>
              ))}
            </ul>
          </Section>
        </div>
      </div>
    </div>
  );
}

function AddressCheck({ onResult, onError }: { onResult: (c: GeoCheck) => void; onError: (m: string) => void }) {
  const [address, setAddress] = useState("");
  return (
    <form className="mt-3 flex gap-2" onSubmit={async (e) => {
      e.preventDefault();
      try { onResult(await gisApi.check({ address })); } catch (err) { onError(errText(err)); }
    }}>
      <input className={INPUT} value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Check an address" />
      <button type="submit" className={BTN} disabled={address.trim().length < 3}>Check</button>
    </form>
  );
}

function SettingsBox({ layers, run, onImport, onBasemap }: {
  layers: GeoLayers; run: (w: () => Promise<unknown>, d?: string) => Promise<boolean>; onImport: (f: File) => void; onBasemap: () => void;
}) {
  const [s, setS] = useState(layers.settings);
  useEffect(() => setS(layers.settings), [layers.settings]);
  const num = (k: keyof typeof s) => (e: React.ChangeEvent<HTMLInputElement>) => setS({ ...s, [k]: Number(e.target.value) });
  const google = s.basemap.startsWith("google_");
  return (
    <>
    <Section title="Base map">
      <Field label="Streets / satellite from" hint="Only the map squares for the area on screen are asked of the provider - your zones, routes, sites and customers are drawn in the browser and never sent to it.">
        <select className={INPUT} value={s.basemap} onChange={(e) => setS({ ...s, basemap: e.target.value })}>
          {Object.entries(s.basemaps).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </Field>
      {s.basemap === "osm" && <p className="mt-1 text-[11px] text-slate-500">OpenStreetMap's free servers suit light use; for many users move to your own tile server or a paid provider.</p>}
      {google && (
        <Field label="Google Maps API key" className="mt-2" hint="Enable the Map Tiles API in Google Cloud and restrict the key to this site's address (HTTP referrer) - it is used in users' browsers.">
          <input className={INPUT} value={s.basemap_key} onChange={(e) => setS({ ...s, basemap_key: e.target.value })} placeholder="AIza…" autoComplete="off" />
        </Field>
      )}
      {s.basemap === "custom" && (
        <>
          <Field label="Tile server address" className="mt-2" hint="An XYZ tile URL with {z}, {x} and {y} - e.g. your own OpenStreetMap tile server">
            <input className={INPUT} value={s.basemap_url} onChange={(e) => setS({ ...s, basemap_url: e.target.value })} placeholder="https://tiles.example.in/{z}/{x}/{y}.png" />
          </Field>
          <Field label="Credit shown on the map" className="mt-2">
            <input className={INPUT} value={s.basemap_attribution} onChange={(e) => setS({ ...s, basemap_attribution: e.target.value })} placeholder="© OpenStreetMap contributors" />
          </Field>
        </>
      )}
      <button type="button" className={`${BTN_PRIMARY} mt-2`} onClick={async () => {
        if (await run(() => gisApi.saveSettings({ basemap: s.basemap, basemap_key: s.basemap_key, basemap_url: s.basemap_url, basemap_attribution: s.basemap_attribution }), "Base map saved - every map in the app now uses it")) onBasemap();
      }}>Use this base map</button>
    </Section>
    <Section title="Settings & your GIS">
      <div className="grid grid-cols-2 gap-2">
        <Field label="Site fence (m)"><input type="number" className={INPUT} value={s.fence_radius_m} onChange={num("fence_radius_m")} /></Field>
        <Field label={`Build cost / m (${s.currency})`}><input type="number" className={INPUT} value={s.build_cost_per_m} onChange={num("build_cost_per_m")} /></Field>
        <Field label="Own build up to (m)"><input type="number" className={INPUT} value={s.max_own_build_m} onChange={num("max_own_build_m")} /></Field>
        <Field label="RF reach (km)"><input type="number" className={INPUT} value={s.max_rf_km} onChange={num("max_rf_km")} /></Field>
      </div>
      <Field label="Your GIS (WFS / REST)" hint="Synced through the Integration Hub operation “GIS_FEATURES”; addresses are geocoded by “GIS_GEOCODE” - only to your own GIS" className="mt-2">
        <input className={INPUT} value={s.gis_url} onChange={(e) => setS({ ...s, gis_url: e.target.value })} placeholder="https://gis.example.in/wfs?..." />
      </Field>
      <div className="mt-2 flex flex-wrap gap-2">
        <button type="button" className={BTN_PRIMARY} onClick={() => run(() => gisApi.saveSettings({ fence_radius_m: s.fence_radius_m, build_cost_per_m: s.build_cost_per_m,
          max_own_build_m: s.max_own_build_m, max_rf_km: s.max_rf_km, gis_url: s.gis_url }), "Settings saved")}>Save</button>
        <button type="button" className={BTN} title="Integration Hub -> Simulated systems: a GIS that geocodes Bangalore addresses and serves the network as GeoJSON"
          onClick={() => run(async () => {
            const c = await gisApi.connectSimulated();
            setS({ ...s, gis_url: `${c.base_url}/wfs` });
          }, "Simulated GIS connected (Integration Hub) - Sync reads its network; addresses not on the map are geocoded by it")}>🔌 Connect the simulated GIS</button>
        <button type="button" className={BTN} onClick={() => run(async () => {
          const c = await gisApi.sync();
          return c;
        }, "Synced from your GIS - see Integration Hub -> Messages for the exchange")}>⟳ Sync from GIS</button>
        <label className={`${BTN} cursor-pointer`}>⬆ Import GeoJSON
          <input type="file" accept=".geojson,.json,application/geo+json,application/json" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) onImport(f); e.target.value = ""; }} />
        </label>
      </div>
      {s.sync_note && <p className="mt-2 text-[11px] text-slate-500">{s.last_sync_at ? `Last sync ${new Date(s.last_sync_at).toLocaleString()}: ` : ""}{s.sync_note}</p>}
    </Section>
    </>
  );
}
