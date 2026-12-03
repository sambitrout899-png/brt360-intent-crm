import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { request } from "../../api/client";

/** A real map - streets or satellite under the operator's layers - for every page that shows where things are
 * (Map & coverage, lead locations, the field geo-fence, lead insights). Built on Leaflet.
 *
 * The base map comes from the provider the administrator chose in Map & coverage -> Settings (backend gis_service.BASEMAPS):
 * OpenStreetMap by default, Google Maps (Map Tiles API, the tenant's browser key), the operator's own tile server, or none.
 * Only the map squares for the area on screen are asked of that provider; zones, routes, sites, leads and customers are
 * drawn here, in the browser, and never sent to it. */

export type LonLat = [number, number];
export interface MapZone { id: string | number; polygon: LonLat[]; color: string; fillOpacity?: number; dashed?: boolean; label?: string }
export interface MapLine { id: string | number; points: LonLat[]; color: string; weight?: number; dashed?: boolean; label?: string }
export interface MapMarker {
  id: string | number; lat: number; lon: number; color: string;
  shape?: "pin" | "dot" | "square" | "ring"; size?: number; text?: string; label?: string; popup?: string[]; onClick?: () => void;
}
export interface MapCircle { id: string | number; lat: number; lon: number; radius_m: number; color: string; label?: string }
export interface MapData { zones?: MapZone[]; lines?: MapLine[]; markers?: MapMarker[]; circles?: MapCircle[] }

export interface Basemap { basemap: string; basemap_key: string; basemap_url: string; basemap_attribution: string; basemaps: Record<string, string> }

let basemapCache: Promise<Basemap> | null = null;
/** The tenant's base map setting, read once per page load (refreshed after an administrator changes it). */
export function loadBasemap(fresh = false): Promise<Basemap> {
  if (!basemapCache || fresh) {
    basemapCache = request<Basemap>("/api/gis/basemap").catch(() => ({ basemap: "osm", basemap_key: "", basemap_url: "", basemap_attribution: "", basemaps: {} }));
  }
  return basemapCache;
}

const OSM = { url: "https://tile.openstreetmap.org/{z}/{x}/{y}.png", attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', maxZoom: 19 };
const GOOGLE_TYPES: Record<string, { mapType: string; layerTypes?: string[]; label: string }> = {
  google_roadmap: { mapType: "roadmap", label: "Map" },
  google_satellite: { mapType: "satellite", label: "Satellite" },
  google_hybrid: { mapType: "satellite", layerTypes: ["layerRoadmap"], label: "Satellite + labels" },
  google_terrain: { mapType: "terrain", layerTypes: ["layerRoadmap"], label: "Terrain" },
};

/** A Google Map Tiles API session for one map type (the official way to draw Google tiles in a third-party map). */
async function googleLayer(kind: string, key: string): Promise<L.TileLayer> {
  const t = GOOGLE_TYPES[kind];
  const res = await fetch(`https://tile.googleapis.com/v1/createSession?key=${encodeURIComponent(key)}`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mapType: t.mapType, language: navigator.language || "en-IN", region: "IN", ...(t.layerTypes ? { layerTypes: t.layerTypes } : {}) }),
  });
  if (!res.ok) throw new Error(`Google Maps refused the key (${res.status}) - check that the Map Tiles API is enabled and the key allows this site`);
  const s = (await res.json()) as { session: string };
  return L.tileLayer(`https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?session=${encodeURIComponent(s.session)}&key=${encodeURIComponent(key)}`, {
    maxZoom: 22, attribution: "Map data &copy; Google",
  });
}

/** The base layers to offer: the chosen one first, plus its siblings (Google map / satellite) to switch between. */
async function baseLayers(b: Basemap): Promise<{ layers: [string, L.TileLayer][]; warning?: string }> {
  if (b.basemap === "none") return { layers: [] };
  if (b.basemap === "custom" && b.basemap_url) {
    return { layers: [["Map", L.tileLayer(b.basemap_url, { maxZoom: 20, attribution: b.basemap_attribution || "Your tile server" })]] };
  }
  if (b.basemap.startsWith("google_") && b.basemap_key) {
    try {
      const order = [b.basemap, ...Object.keys(GOOGLE_TYPES).filter((k) => k !== b.basemap)];
      const made = await Promise.all(order.map(async (k) => [GOOGLE_TYPES[k].label, await googleLayer(k, b.basemap_key)] as [string, L.TileLayer]));
      return { layers: made };
    } catch (e) {
      return { layers: [["Streets", L.tileLayer(OSM.url, OSM)]], warning: `${e instanceof Error ? e.message : "Google Maps couldn't be loaded"} - showing OpenStreetMap instead.` };
    }
  }
  return { layers: [["Streets", L.tileLayer(OSM.url, OSM)]] };
}

function markerIcon(m: MapMarker): L.DivIcon {
  const s = m.size ?? (m.shape === "pin" ? 26 : 14);
  const el = document.createElement("div");
  el.className = "brt-map-marker";
  if (m.shape === "pin") {
    el.innerHTML = `<svg width="${s}" height="${s}" viewBox="0 0 24 24"><path d="M12 2C8 2 5 5 5 9c0 5.2 7 13 7 13s7-7.8 7-13c0-4-3-7-7-7z" fill="${m.color}" stroke="#0f172a" stroke-width="1.2"/><circle cx="12" cy="9" r="2.6" fill="#fff"/></svg>`;
    return L.divIcon({ html: el, className: "", iconSize: [s, s], iconAnchor: [s / 2, s], popupAnchor: [0, -s] });
  }
  const box = document.createElement("div");
  box.style.cssText = `width:${s}px;height:${s}px;background:${m.shape === "ring" ? "transparent" : m.color};border:${m.shape === "ring" ? `3px solid ${m.color}` : "2px solid #0f172a"};`
    + `border-radius:${m.shape === "square" ? "3px" : "50%"};box-shadow:0 1px 3px rgba(0,0,0,.4);`;
  el.appendChild(box);
  if (m.text) {
    const t = document.createElement("span");
    t.textContent = m.text; // text, never HTML - names and addresses are data
    t.style.cssText = "position:absolute;left:" + (s + 3) + "px;top:-2px;white-space:nowrap;font:600 11px system-ui;color:#0f172a;"
      + "text-shadow:0 0 3px #fff,0 0 3px #fff,0 0 3px #fff";
    el.style.position = "relative";
    el.appendChild(t);
  }
  return L.divIcon({ html: el, className: "", iconSize: [s, s], iconAnchor: [s / 2, s / 2] });
}

function popupOf(lines: string[]): HTMLElement {
  const box = document.createElement("div");
  box.style.cssText = "font:12px system-ui;line-height:1.4;max-width:260px";
  lines.forEach((line, i) => {
    const p = document.createElement(i ? "div" : "strong");
    p.textContent = line;
    if (!i) p.style.display = "block";
    box.appendChild(p);
  });
  return box;
}

export default function GeoMap({
  data, onMapClick, onMapDblClick, onMove, fitKey, focus, height = 520, drawing = false, className = "",
}: {
  data: MapData;
  onMapClick?: (lat: number, lon: number) => void;
  onMapDblClick?: (lat: number, lon: number) => void;
  onMove?: (lat: number, lon: number) => void;
  /** change it to fit the map to everything drawn (e.g. after loading) */
  fitKey?: string | number;
  /** centre on a point */
  focus?: { lat: number; lon: number; zoom?: number } | null;
  height?: number | string;
  /** clicks add points: crosshair cursor, no double-click zoom */
  drawing?: boolean;
  className?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const overlay = useRef<L.LayerGroup | null>(null);
  const handlers = useRef({ onMapClick, onMapDblClick, onMove });
  handlers.current = { onMapClick, onMapDblClick, onMove };
  const [warning, setWarning] = useState<string | null>(null);
  const [noBase, setNoBase] = useState(false);

  // the map itself, once
  useEffect(() => {
    if (!box.current || map.current) return;
    const m = L.map(box.current, { center: [20.6, 78.9], zoom: 5, zoomControl: true, attributionControl: true, worldCopyJump: true });
    map.current = m;
    overlay.current = L.layerGroup().addTo(m);
    L.control.scale({ metric: true, imperial: false }).addTo(m);
    m.on("click", (e: L.LeafletMouseEvent) => handlers.current.onMapClick?.(e.latlng.lat, e.latlng.lng));
    m.on("dblclick", (e: L.LeafletMouseEvent) => handlers.current.onMapDblClick?.(e.latlng.lat, e.latlng.lng));
    m.on("mousemove", (e: L.LeafletMouseEvent) => handlers.current.onMove?.(e.latlng.lat, e.latlng.lng));
    let gone = false;
    void loadBasemap().then(async (b) => {
      const { layers, warning: w } = await baseLayers(b);
      if (gone) return;
      setWarning(w ?? null);
      setNoBase(layers.length === 0);
      if (layers.length) {
        layers[0][1].addTo(m);
        if (layers.length > 1) L.control.layers(Object.fromEntries(layers), undefined, { position: "topright" }).addTo(m);
      }
    });
    // a map shown inside a drawer or tab learns its size late
    const ro = new ResizeObserver(() => m.invalidateSize());
    ro.observe(box.current);
    return () => {
      gone = true;
      ro.disconnect();
      m.remove();
      map.current = null;
    };
  }, []);

  useEffect(() => {
    const m = map.current;
    if (!m) return;
    if (drawing) m.doubleClickZoom.disable();
    else m.doubleClickZoom.enable();
    m.getContainer().style.cursor = drawing ? "crosshair" : "";
  }, [drawing]);

  // what is drawn on it - redrawn when the data changes
  useEffect(() => {
    const g = overlay.current;
    if (!g) return;
    g.clearLayers();
    for (const z of data.zones ?? []) {
      if (z.polygon.length < 2) continue;
      const shape = L.polygon(z.polygon.map(([lon, lat]) => [lat, lon] as L.LatLngTuple),
        { color: z.color, weight: 2, fillColor: z.color, fillOpacity: z.fillOpacity ?? 0.18, dashArray: z.dashed ? "6 4" : undefined });
      if (z.label) shape.bindTooltip(z.label, { sticky: true });
      shape.addTo(g);
    }
    for (const c of data.circles ?? []) {
      const shape = L.circle([c.lat, c.lon], { radius: c.radius_m, color: c.color, weight: 2, fillOpacity: 0.08, dashArray: "4 4" });
      if (c.label) shape.bindTooltip(c.label);
      shape.addTo(g);
    }
    for (const ln of data.lines ?? []) {
      if (ln.points.length < 2) continue;
      const shape = L.polyline(ln.points.map(([lon, lat]) => [lat, lon] as L.LatLngTuple),
        { color: ln.color, weight: ln.weight ?? 4, opacity: 0.9, dashArray: ln.dashed ? "8 6" : undefined });
      if (ln.label) shape.bindTooltip(ln.label, { sticky: true });
      shape.addTo(g);
    }
    for (const mk of data.markers ?? []) {
      const marker = L.marker([mk.lat, mk.lon], { icon: markerIcon(mk), keyboard: false, riseOnHover: true });
      if (mk.label) marker.bindTooltip(mk.label, { direction: "top", offset: [0, -8] });
      if (mk.popup?.length) marker.bindPopup(popupOf(mk.popup));
      if (mk.onClick) marker.on("click", (e) => { L.DomEvent.stopPropagation(e); mk.onClick!(); });
      marker.addTo(g);
    }
  }, [data]);

  // fit to everything drawn
  useEffect(() => {
    const m = map.current;
    if (!m || fitKey === undefined) return;
    const pts: L.LatLngTuple[] = [];
    for (const z of data.zones ?? []) pts.push(...z.polygon.map(([lon, lat]) => [lat, lon] as L.LatLngTuple));
    for (const l of data.lines ?? []) pts.push(...l.points.map(([lon, lat]) => [lat, lon] as L.LatLngTuple));
    for (const mk of data.markers ?? []) pts.push([mk.lat, mk.lon]);
    for (const c of data.circles ?? []) pts.push([c.lat, c.lon]);
    if (pts.length === 1) m.setView(pts[0], 16);
    else if (pts.length) m.fitBounds(L.latLngBounds(pts), { padding: [30, 30], maxZoom: 17 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fitKey]);

  useEffect(() => {
    if (focus && map.current) map.current.setView([focus.lat, focus.lon], focus.zoom ?? Math.max(map.current.getZoom(), 15));
  }, [focus]);

  return (
    // isolate: Leaflet's panes stack at z-index 400+ - kept inside the map, under the app's menus and drawers
    <div className={`relative isolate overflow-hidden rounded-xl border border-slate-800 ${className}`}>
      <div ref={box} style={{ height, background: noBase ? "#e2e8f0" : undefined }} className="z-0 w-full" />
      {warning && <p className="absolute bottom-6 left-2 z-[500] max-w-[80%] rounded bg-amber-100 px-2 py-1 text-[11px] text-amber-900 shadow">{warning}</p>}
    </div>
  );
}
