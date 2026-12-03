import { useEffect, useMemo, useRef, useState } from "react";
import { request } from "../api/client";

/** The AS-IS technical architecture, read from the running platform, with its version. */

type ArchNode = { id: string; layer: string; name: string; what: string; modules?: string[]; simulated?: boolean; active?: boolean };
type Arch = {
  version: string; release: string; since: string; fingerprint: string;
  layers: { id: string; label: string }[]; nodes: ArchNode[]; links: { from: string; to: string; how: string }[];
  modules: { name: string; uses: string[] }[]; stats: Record<string, number>;
  history: { version: string; at: string; changes: string[] }[];
};

const W = 156, H = 58, GAP = 18, BAND = 104, LEFT = 120;
const TONE: Record<string, string> = {
  channels: "#0ea5e9", edge: "#6366f1", services: "#10b981", workers: "#14b8a6", data: "#f59e0b", observability: "#a855f7", outside: "#ef4444",
};

export default function ArchitecturePage() {
  const [arch, setArch] = useState<Arch | null>(null);
  const [error, setError] = useState("");
  const [hover, setHover] = useState<string | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  useEffect(() => { request<Arch>("/api/admin/architecture").then(setArch).catch((e) => setError(String((e as Error).message))); }, []);

  const layout = useMemo(() => {
    if (!arch) return null;
    const bands = arch.layers.filter((l) => arch.nodes.some((n) => n.layer === l.id));
    const widest = Math.max(...bands.map((b) => arch.nodes.filter((n) => n.layer === b.id).length));
    const width = LEFT + widest * (W + GAP) + GAP;
    const pos: Record<string, { x: number; y: number }> = {};
    bands.forEach((b, row) => {
      const items = arch.nodes.filter((n) => n.layer === b.id);
      const span = items.length * (W + GAP) - GAP;
      const start = LEFT + (width - LEFT - span) / 2;
      items.forEach((n, i) => { pos[n.id] = { x: start + i * (W + GAP), y: 20 + row * BAND }; });
    });
    return { bands, width, height: 20 + bands.length * BAND, pos };
  }, [arch]);

  const download = () => {
    if (!svgRef.current || !arch) return;
    const blob = new Blob([new XMLSerializer().serializeToString(svgRef.current)], { type: "image/svg+xml" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `brt360-architecture-${arch.version}.svg`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  if (error) return <p className="text-sm text-red-300">{error}</p>;
  if (!arch || !layout) return <p className="text-sm text-slate-500">Reading the architecture…</p>;
  const lit = (l: { from: string; to: string }) => hover && (l.from === hover || l.to === hover);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-lg font-semibold text-slate-100">Architecture · AS-IS</h2>
        <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-sm font-semibold text-emerald-200">{arch.version}</span>
        <span className="text-xs text-slate-500">release {arch.release} · since {arch.since.replace("T", " ")}</span>
        <button type="button" onClick={download} className="ml-auto rounded-md border border-slate-600 px-2.5 py-1 text-xs font-semibold text-slate-200 hover:border-sky-500">⬇ SVG</button>
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        {Object.entries(arch.stats).map(([k, v]) => (
          <span key={k} className="rounded-md border border-slate-800 px-2 py-1 text-slate-300"><b className="text-slate-100">{v}</b> {k.replace(/_/g, " ")}</span>
        ))}
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-950/60">
        <svg ref={svgRef} xmlns="http://www.w3.org/2000/svg" width={layout.width} height={layout.height} role="img" aria-label={`BRT 360 architecture ${arch.version}`}
          style={{ fontFamily: "Inter, system-ui, sans-serif" }}>
          <rect width={layout.width} height={layout.height} fill="#0b1220" />
          {layout.bands.map((b, row) => (
            <g key={b.id}>
              <rect x={0} y={10 + row * BAND} width={layout.width} height={BAND - 8} fill={row % 2 ? "#0f172a" : "#0b1220"} />
              <text x={14} y={20 + row * BAND + H / 2 + 4} fill={TONE[b.id]} fontSize={12} fontWeight={700}>{b.label}</text>
            </g>
          ))}
          {arch.links.map((l, i) => {
            const a = layout.pos[l.from], b = layout.pos[l.to];
            if (!a || !b) return null;
            const ax = a.x + W / 2, bx = b.x + W / 2;
            const down = b.y >= a.y;
            const ay = down ? a.y + H : a.y, by = down ? b.y : b.y + H;
            const mid = (ay + by) / 2;
            const on = lit(l);
            return (
              <path key={i} d={a.y === b.y ? `M${ax},${ay + H} C${ax},${ay + H + 30} ${bx},${by + H + 30} ${bx},${by + H}` : `M${ax},${ay} C${ax},${mid} ${bx},${mid} ${bx},${by}`}
                fill="none" stroke={on ? "#38bdf8" : "#334155"} strokeWidth={on ? 1.8 : 0.8} opacity={hover && !on ? 0.25 : 0.9}>
                <title>{`${l.from} → ${l.to}: ${l.how}`}</title>
              </path>
            );
          })}
          {arch.nodes.map((n) => {
            const p = layout.pos[n.id];
            if (!p) return null;
            const tone = TONE[n.layer] ?? "#64748b";
            const dim = n.active === false;
            return (
              <g key={n.id} transform={`translate(${p.x},${p.y})`} onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)} style={{ cursor: "default" }}>
                <rect width={W} height={H} rx={8} fill="#111827" stroke={hover === n.id ? "#e2e8f0" : tone} strokeWidth={hover === n.id ? 2 : 1.2}
                  strokeDasharray={n.simulated ? "4 3" : undefined} opacity={dim ? 0.5 : 1} />
                <rect width={4} height={H} rx={2} fill={tone} />
                <text x={12} y={20} fill="#f1f5f9" fontSize={11.5} fontWeight={600}>{n.name.length > 22 ? `${n.name.slice(0, 21)}…` : n.name}</text>
                <text x={12} y={36} fill="#94a3b8" fontSize={9.5}>{(n.modules?.length ? n.modules.join(" · ") : n.what).slice(0, 30)}</text>
                {n.simulated && <text x={12} y={50} fill="#fca5a5" fontSize={9}>simulated</text>}
                <title>{`${n.name}\n${n.what}${n.modules?.length ? `\nModules: ${n.modules.join(", ")}` : ""}`}</title>
              </g>
            );
          })}
          <text x={layout.width - 10} y={layout.height - 6} textAnchor="end" fill="#475569" fontSize={10}>BRT 360 · AS-IS {arch.version} · {arch.fingerprint}</text>
        </svg>
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-800 p-4">
          <p className="mb-2 text-sm font-semibold text-slate-200">Versions</p>
          <ol className="space-y-2 text-xs">
            {arch.history.map((h) => (
              <li key={h.version}>
                <span className="font-semibold text-slate-100">{h.version}</span> <span className="text-slate-500">{h.at.replace("T", " ")}</span>
                <ul className="ml-4 list-disc text-slate-400">{h.changes.slice(0, 8).map((c) => <li key={c}>{c}</li>)}</ul>
              </li>
            ))}
          </ol>
        </section>
        <section className="rounded-xl border border-slate-800 p-4">
          <p className="mb-2 text-sm font-semibold text-slate-200">Business modules</p>
          <table className="w-full text-xs">
            <tbody>
              {arch.modules.map((m) => (
                <tr key={m.name} className="border-t border-slate-800">
                  <td className="py-1 pr-3 font-medium text-slate-100">{m.name}</td>
                  <td className="py-1 text-slate-400">{m.uses.length ? `uses ${m.uses.join(", ")}` : "self-contained"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
