import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MapEdge, MapLayouts, MapNode, MapProcess } from "../../api/functionMapTypes";
import { H, W, conditionText, edgeKey, midpoint, path, snap } from "./geometry";
import { CH, CW, LOOSE, PH, PW, TOP, connectors, linksOf, membership, processSpots, stepSpots, type ProcLink, type Spot } from "./subprocess";

export type ProcSelection = { node: string } | { edge: string } | { process: string } | { link: string } | null;
type View = { x: number; y: number; k: number };
type Box = { id: string; x: number; y: number; w: number; h: number };

const MIN_K = 0.25;
const MAX_K = 1.8;
const clampK = (k: number) => Math.min(MAX_K, Math.max(MIN_K, k));

/** The Functional Map as Siebel-style workflows: the process map (one box per
 * sub-process, joined where they hand off to each other) and, drilled into,
 * one sub-process map with its own steps only - links that leave it end on a
 * connector named after the other sub-process; click it to go there. */
export default function ProcessCanvas({
  processes,
  links,
  nodes,
  edges,
  layouts,
  editable,
  drill,
  focus,
  processColor,
  selection,
  hits,
  heightCls,
  onSelect,
  onDrill,
  onMove,
  onAddEdge,
}: {
  processes: MapProcess[];
  links: ProcLink[];
  nodes: Record<string, MapNode>;
  edges: MapEdge[];
  layouts: MapLayouts;
  editable: boolean;
  drill: string | null;
  /** a step to bring into view once the sub-process map opens */
  focus?: string | null;
  processColor: Record<string, string>;
  selection: ProcSelection;
  hits: Set<string>;
  heightCls: string;
  onSelect: (s: ProcSelection) => void;
  onDrill: (key: string | null, focus?: string) => void;
  onMove: (layoutKey: string, id: string, spot: Spot) => void;
  onAddEdge: (source: string, target: string) => void;
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const [view, setView] = useState<View>({ x: 40, y: 40, k: 0.8 });
  const [hover, setHover] = useState<string | null>(null);
  const [drag, setDrag] = useState<{ id: string; dx: number; dy: number; x: number; y: number; moved: boolean } | null>(null);
  const [link, setLink] = useState<{ from: string; x: number; y: number } | null>(null);
  const pan = useRef<{ sx: number; sy: number; x: number; y: number; z: number; moved: boolean } | null>(null);
  const fitted = useRef<string>("");

  const proc = drill ? processes.find((p) => p.key === drill) : undefined;
  const member = useMemo(() => membership(processes), [processes]);
  const color = (key: string) => (key === LOOSE ? "#64748b" : processColor[key] ?? "#64748b");
  const labelOf = (key: string) => processes.find((p) => p.key === key)?.label ?? key;

  // ---------- what is on this level ----------
  const top = useMemo(() => (proc ? null : processSpots(processes, links, layouts)), [proc, processes, links, layouts]);
  const sub = useMemo(() => {
    if (!proc) return null;
    const l = linksOf(proc, edges, member);
    const spots = stepSpots(proc, l.inside, layouts);
    return { ...l, spots, conns: connectors(l.into, l.out, spots) };
  }, [proc, edges, member, layouts]);
  const layoutKey = proc ? proc.key : TOP;

  const spotOf = useCallback(
    (id: string): Spot | undefined => (drag?.id === id && drag.moved ? { x: drag.x, y: drag.y } : (top ?? sub?.spots ?? {})[id]),
    [drag, top, sub],
  );

  const boxes: Box[] = useMemo(() => {
    if (top) return processes.filter((p) => top[p.key]).map((p) => ({ id: p.key, x: top[p.key].x, y: top[p.key].y, w: PW, h: PH }));
    if (!sub || !proc) return [];
    return [
      ...proc.steps.filter((c) => sub.spots[c] && nodes[c]).map((c) => ({ id: c, x: sub.spots[c].x, y: sub.spots[c].y, w: W, h: H })),
      ...sub.conns.map((c) => ({ id: c.id, x: c.x, y: c.y, w: CW, h: CH })),
    ];
  }, [top, sub, proc, processes, nodes]);

  // ---------- view ----------
  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const fit = useCallback(
    (only?: Box[]) => {
      const list = only ?? boxes;
      if (!list.length || !size.w) return;
      const x0 = Math.min(...list.map((b) => b.x)) - 40;
      const y0 = Math.min(...list.map((b) => b.y)) - 50;
      const x1 = Math.max(...list.map((b) => b.x + b.w)) + 40;
      const y1 = Math.max(...list.map((b) => b.y + b.h)) + 40;
      const k = clampK(Math.min(1.1, (size.w - 32) / (x1 - x0), (size.h - 32) / (y1 - y0)));
      setView({ k, x: (size.w - (x1 - x0) * k) / 2 - x0 * k, y: Math.max(16, (size.h - (y1 - y0) * k) / 2) - y0 * k });
    },
    [boxes, size],
  );

  // a new level: frame it (or the step asked for)
  useEffect(() => {
    const key = `${drill ?? TOP}|${focus ?? ""}`;
    if (!size.w || !boxes.length || fitted.current === key) return;
    fitted.current = key;
    const at = focus ? boxes.find((b) => b.id === focus) : undefined;
    if (at) {
      const k = 0.95;
      setView({ k, x: size.w / 2 - (at.x + at.w / 2) * k, y: size.h / 2 - (at.y + at.h / 2) * k });
    } else fit();
  }, [drill, focus, size.w, boxes, fit]);

  function zoomBy(f: number) {
    setView((v) => {
      const k = clampK(v.k * f);
      const cx = size.w / 2;
      const cy = size.h / 2;
      return { k, x: cx - ((cx - v.x) * k) / v.k, y: cy - ((cy - v.y) * k) / v.k };
    });
  }

  useEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const unit = e.deltaMode === 1 ? 16 : 1;
      const r = el.getBoundingClientRect();
      const z = r.width / el.offsetWidth || 1;
      const px = (e.clientX - r.left) / z;
      const py = (e.clientY - r.top) / z;
      if (e.ctrlKey || e.metaKey) {
        setView((v) => {
          const k = clampK(v.k * Math.exp(-e.deltaY * unit * 0.0015));
          return { k, x: px - ((px - v.x) * k) / v.k, y: py - ((py - v.y) * k) / v.k };
        });
      } else {
        const dx = (e.shiftKey ? e.deltaY : e.deltaX) * unit;
        const dy = (e.shiftKey ? 0 : e.deltaY) * unit;
        setView((v) => ({ ...v, x: v.x - dx, y: v.y - dy }));
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);

  const toWorld = useCallback(
    (e: { clientX: number; clientY: number }) => {
      const el = viewport.current!;
      const r = el.getBoundingClientRect();
      const z = r.width / el.offsetWidth || 1;
      return { x: ((e.clientX - r.left) / z - view.x) / view.k, y: ((e.clientY - r.top) / z - view.y) / view.k };
    },
    [view],
  );

  // ---------- pointer: pan, move a box, draw a link ----------
  useEffect(() => {
    function move(e: PointerEvent) {
      const p = pan.current;
      if (drag) {
        const w = toWorld(e);
        const x = w.x - drag.dx;
        const y = w.y - drag.dy;
        const at = spotOf(drag.id);
        if (drag.moved || !at || Math.abs(x - at.x) + Math.abs(y - at.y) > 4) setDrag({ ...drag, x, y, moved: true });
      } else if (link) {
        const w = toWorld(e);
        setLink({ ...link, x: w.x, y: w.y });
      } else if (p) {
        const dx = (e.clientX - p.sx) / p.z;
        const dy = (e.clientY - p.sy) / p.z;
        if (Math.abs(dx) + Math.abs(dy) > 3) p.moved = true;
        if (p.moved) setView((v) => ({ ...v, x: p.x + dx, y: p.y + dy }));
      }
    }
    function up(e: PointerEvent) {
      const p = pan.current;
      if (drag) {
        if (drag.moved) onMove(layoutKey, drag.id, { x: snap(drag.x), y: snap(drag.y) });
        setDrag(null);
      } else if (link) {
        const w = toWorld(e);
        const target = boxes.find((b) => nodes[b.id] && w.x >= b.x && w.x <= b.x + b.w && w.y >= b.y && w.y <= b.y + b.h);
        if (target && target.id !== link.from) onAddEdge(link.from, target.id);
        setLink(null);
      } else if (p) {
        pan.current = null;
        if (!p.moved) onSelect(null);
      }
    }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
  });

  function startPan(e: React.PointerEvent) {
    if ((e.button !== 0 && e.button !== 1) || (e.target as Element).closest("[data-pc-box],[data-pc-edge],[data-pc-ui]")) return;
    const el = viewport.current!;
    pan.current = { sx: e.clientX, sy: e.clientY, x: view.x, y: view.y, z: el.getBoundingClientRect().width / el.offsetWidth || 1, moved: false };
    e.preventDefault();
  }

  function startBox(e: React.PointerEvent, id: string, select: ProcSelection) {
    e.stopPropagation();
    onSelect(select);
    if (!editable || e.button !== 0) return;
    const w = toWorld(e);
    const at = spotOf(id);
    if (!at) return;
    setDrag({ id, dx: w.x - at.x, dy: w.y - at.y, x: at.x, y: at.y, moved: false });
  }

  // ---------- render helpers ----------
  const sel = selection;
  const selNode = sel && "node" in sel ? sel.node : null;
  const selEdge = sel && "edge" in sel ? sel.edge : null;
  const selProc = sel && "process" in sel ? sel.process : null;
  const selLink = sel && "link" in sel ? sel.link : null;
  const focusId = selNode ?? selProc ?? hover;

  const markers = (
    <defs>
      {[
        ["next", "#64748b"],
        ["hot", "#38bdf8"],
        ["auto", "#fbbf24"],
      ].map(([id, c]) => (
        <marker key={id} id={`pc-${id}`} viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" fill={c} />
        </marker>
      ))}
    </defs>
  );

  function stepEdge(e: MapEdge, a: Box, b: Box, key: string) {
    const selected = selEdge === edgeKey(e);
    const near = !!focusId && (e.source === focusId || e.target === focusId);
    const dim = !!focusId && !near && !selected;
    const sx = a.x + a.w;
    const sy = a.y + a.h / 2;
    const tx = b.x;
    const ty = b.y + b.h / 2;
    const d = path(sx, sy, tx, ty);
    const stroke = e.kind === "auto" ? "#fbbf24" : selected || near ? "#38bdf8" : "#64748b";
    return (
      <g key={key} opacity={dim ? 0.15 : 1}>
        <path
          d={d}
          fill="none"
          stroke="transparent"
          strokeWidth={12}
          data-pc-edge=""
          className="pointer-events-auto cursor-pointer"
          onPointerDown={(ev) => {
            ev.stopPropagation();
            onSelect({ edge: edgeKey(e) });
          }}
        >
          <title>
            {nodes[e.source]?.label} → {nodes[e.target]?.label}
            {e.why ? ` - ${e.why}` : ""}
          </title>
        </path>
        <path
          d={d}
          fill="none"
          stroke={stroke}
          strokeWidth={selected ? 3 : near || e.kind === "auto" ? 2.2 : 1.6}
          strokeDasharray={e.kind === "auto" ? "7 4" : undefined}
          markerEnd={`url(#pc-${e.kind === "auto" ? "auto" : selected || near ? "hot" : "next"})`}
        />
        {(() => {
          const m = midpoint(sx, sy, tx, ty);
          if (e.when) {
            const full = conditionText(e.when);
            const text = full.length > 28 ? `${full.slice(0, 27)}…` : full;
            const otherwise = e.when.operator === "otherwise";
            const w = (otherwise ? 9 : text.length + 3) * 6.3 + 14;
            return (
              <g
                data-pc-edge=""
                className="pointer-events-auto cursor-pointer"
                onPointerDown={(ev) => {
                  ev.stopPropagation();
                  onSelect({ edge: edgeKey(e) });
                }}
              >
                <title>{otherwise ? "Otherwise - when none of the other conditions holds" : `Only when ${full}`}</title>
                <rect x={m.x - w / 2} y={m.y - 10} width={w} height={20} rx={10} fill={otherwise ? "#1e293b" : "#2e1065"} stroke="#a78bfa" strokeWidth={1.2} />
                <text x={m.x} y={m.y + 4} fill="#ddd6fe" fontSize="11" textAnchor="middle" fontStyle={otherwise ? "italic" : undefined}>
                  {otherwise ? "otherwise" : `if ${text}`}
                </text>
                {e.kind === "auto" && (
                  <text x={m.x} y={m.y - 14} fill="#fbbf24" fontSize="13" textAnchor="middle">
                    ⚡
                  </text>
                )}
              </g>
            );
          }
          return e.kind === "auto" ? (
            <text x={m.x} y={m.y - 6} fill="#fbbf24" fontSize="13" textAnchor="middle">
              ⚡
            </text>
          ) : null;
        })()}
      </g>
    );
  }

  const boxOf = Object.fromEntries(boxes.map((b) => [b.id, { ...b, ...(spotOf(b.id) ?? {}) }]));
  const ctrl = "rounded border border-slate-700 bg-slate-950/90 px-2 py-1 text-xs text-slate-400 hover:text-slate-200";

  return (
    <div
      ref={viewport}
      onPointerDown={startPan}
      className={`relative min-w-0 flex-1 overflow-hidden rounded-xl border border-slate-800 bg-slate-950 ${heightCls} ${pan.current?.moved ? "cursor-grabbing" : "cursor-grab"}`}
      style={{
        touchAction: "none",
        backgroundImage: "radial-gradient(circle, rgba(100,116,139,0.18) 1px, transparent 1px)",
        backgroundSize: `${22 * view.k}px ${22 * view.k}px`,
        backgroundPosition: `${view.x}px ${view.y}px`,
      }}
    >
      <div className="absolute left-0 top-0 origin-top-left select-none" style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.k})` }}>
        {/* ---------- the process map ---------- */}
        {top && (
          <>
            <svg className="pointer-events-none absolute left-0 top-0 overflow-visible" width={1} height={1}>
              {markers}
              {links.map((l) => {
                const a = boxOf[l.from];
                const b = boxOf[l.to];
                if (!a || !b) return null;
                const key = `${l.from}>${l.to}`;
                const selected = selLink === key;
                const near = !!focusId && (l.from === focusId || l.to === focusId);
                const dim = !!focusId && !near && !selected;
                const sx = a.x + a.w;
                const sy = a.y + a.h / 2;
                const tx = b.x;
                const ty = b.y + b.h / 2;
                const d = path(sx, sy, tx, ty);
                const m = midpoint(sx, sy, tx, ty);
                const autos = l.edges.filter((e) => e.kind === "auto").length;
                return (
                  <g key={key} opacity={dim ? 0.12 : 1}>
                    <path
                      d={d}
                      fill="none"
                      stroke="transparent"
                      strokeWidth={14}
                      data-pc-edge=""
                      className="pointer-events-auto cursor-pointer"
                      onPointerDown={(ev) => {
                        ev.stopPropagation();
                        onSelect({ link: key });
                      }}
                    >
                      <title>
                        {labelOf(l.from)} → {labelOf(l.to)}:{"\n"}
                        {l.edges
                          .slice(0, 8)
                          .map((e) => `${nodes[e.source]?.label ?? e.source} → ${nodes[e.target]?.label ?? e.target}`)
                          .join("\n")}
                      </title>
                    </path>
                    <path
                      d={d}
                      fill="none"
                      stroke={selected || near ? "#38bdf8" : "#64748b"}
                      strokeWidth={Math.min(5, 1.4 + l.edges.length * 0.4) + (selected ? 1 : 0)}
                      markerEnd={`url(#pc-${selected || near ? "hot" : "next"})`}
                    />
                    <g
                      data-pc-edge=""
                      className="pointer-events-auto cursor-pointer"
                      onPointerDown={(ev) => {
                        ev.stopPropagation();
                        onSelect({ link: key });
                      }}
                    >
                      <rect x={m.x - 15} y={m.y - 10} width={30} height={20} rx={10} fill="#0f172a" stroke={selected || near ? "#38bdf8" : "#334155"} />
                      <text x={m.x} y={m.y + 4} fontSize="11" fill="#cbd5e1" textAnchor="middle">
                        {l.edges.length}
                        {autos ? "⚡" : ""}
                      </text>
                    </g>
                  </g>
                );
              })}
            </svg>
            {processes.map((p) => {
              const b = boxOf[p.key];
              if (!b) return null;
              const into = links.filter((l) => l.to === p.key).length;
              const out = links.filter((l) => l.from === p.key).length;
              const off = p.steps.filter((c) => nodes[c] && !nodes[c].active).length;
              const found = p.steps.filter((c) => hits.has(c)).length;
              const selected = selProc === p.key;
              const dim = !!focusId && focusId !== p.key && !links.some((l) => (l.from === focusId && l.to === p.key) || (l.to === focusId && l.from === p.key));
              const first = nodes[p.steps[0]];
              const last = nodes[p.steps[p.steps.length - 1]];
              return (
                <div
                  key={p.key}
                  data-pc-box=""
                  onPointerDown={(e) => startBox(e, p.key, { process: p.key })}
                  onPointerEnter={() => setHover(p.key)}
                  onPointerLeave={() => setHover((h) => (h === p.key ? null : h))}
                  onDoubleClick={() => onDrill(p.key)}
                  title={`${p.label} - ${p.steps.length} steps\nDouble-click to open its sub-process map`}
                  className={`absolute flex flex-col overflow-hidden rounded-xl border-2 bg-slate-900 shadow-lg shadow-black/30 transition-opacity ${
                    selected ? "border-sky-400 ring-2 ring-sky-400/30" : found ? "border-amber-400" : "border-slate-700 hover:border-slate-500"
                  } ${editable ? "cursor-grab active:cursor-grabbing" : "cursor-pointer"}`}
                  style={{ left: b.x, top: b.y, width: PW, height: PH, opacity: dim ? 0.3 : 1 }}
                >
                  <div className="h-1.5 shrink-0" style={{ background: color(p.key) }} />
                  <div className="flex min-h-0 flex-1 flex-col px-3 py-2">
                    <div className="flex items-center gap-1.5">
                      <span className="text-sm">{p.key === LOOSE ? "📦" : "⧉"}</span>
                      <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-slate-100">{p.label}</span>
                      {p.tenant && <span className="rounded bg-emerald-500/15 px-1 text-[10px] text-emerald-300">yours</span>}
                    </div>
                    <p className="mt-1 truncate text-[10.5px] text-slate-500">
                      {p.key === LOOSE ? "Function points no sub-process uses" : first && last ? `${first.label} → ${last.label}` : "No steps yet"}
                    </p>
                    <div className="mt-auto flex items-center gap-2 text-[10.5px] text-slate-400">
                      <span>{p.steps.length} steps</span>
                      {off > 0 && <span className="text-slate-600">{off} off</span>}
                      {found > 0 && <span className="text-amber-300">{found} found</span>}
                      <span className="text-slate-600" title="Sub-processes handing off to it / it hands off to">
                        ↘{into} ↗{out}
                      </span>
                      <button
                        onPointerDown={(e) => e.stopPropagation()}
                        onClick={() => onDrill(p.key)}
                        className="ml-auto rounded border border-slate-700 px-1.5 py-0.5 text-[10.5px] text-sky-300 hover:border-sky-500"
                      >
                        Open ▸
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </>
        )}

        {/* ---------- a sub-process map ---------- */}
        {proc && sub && (
          <>
            <svg className="pointer-events-none absolute left-0 top-0 overflow-visible" width={1} height={1}>
              {markers}
              {sub.inside.map((e) => (boxOf[e.source] && boxOf[e.target] ? stepEdge(e, boxOf[e.source], boxOf[e.target], edgeKey(e)) : null))}
              {sub.conns.flatMap((c) =>
                c.edges.map((e) => {
                  const step = boxOf[c.side === "in" ? e.target : e.source];
                  const conn = boxOf[c.id];
                  if (!step || !conn) return null;
                  return stepEdge(e, c.side === "in" ? conn : step, c.side === "in" ? step : conn, `${c.id}|${edgeKey(e)}`);
                }),
              )}
              {link && boxOf[link.from] && (
                <path
                  d={path(boxOf[link.from].x + W, boxOf[link.from].y + H / 2, link.x, link.y)}
                  fill="none"
                  stroke="#38bdf8"
                  strokeWidth={2}
                  strokeDasharray="4 4"
                />
              )}
            </svg>

            {sub.conns.map((c) => {
              const b = boxOf[c.id];
              const near = !!focusId && c.edges.some((e) => e.source === focusId || e.target === focusId);
              const focusStep = c.side === "in" ? c.edges[0]?.source : c.edges[0]?.target;
              return (
                <button
                  key={c.id}
                  data-pc-box=""
                  onPointerDown={(e) => e.stopPropagation()}
                  onClick={() => onDrill(c.process, focusStep)}
                  title={`${c.side === "in" ? "Comes from" : "Goes on to"} the sub-process “${labelOf(c.process)}”:\n${c.edges
                    .map((e) => `${nodes[e.source]?.label ?? e.source} → ${nodes[e.target]?.label ?? e.target}`)
                    .join("\n")}\nClick to open it`}
                  className={`absolute flex items-center gap-2 rounded-lg border-2 border-double bg-slate-900/90 px-2.5 text-left transition hover:border-sky-400 ${
                    near ? "border-sky-400/80" : "border-slate-600"
                  }`}
                  style={{ left: b.x, top: b.y, width: CW, height: CH, opacity: focusId && !near ? 0.4 : 1 }}
                >
                  <span className="h-full w-1 shrink-0 rounded" style={{ background: color(c.process) }} />
                  <span className="min-w-0 flex-1">
                    <span className="block text-[10px] uppercase tracking-wider text-slate-500">{c.side === "in" ? "◀ from sub-process" : "to sub-process ▶"}</span>
                    <span className="block truncate text-[12px] font-semibold text-slate-200">{labelOf(c.process)}</span>
                    <span className="block truncate text-[10px] text-slate-500">
                      {c.edges.length === 1
                        ? nodes[c.side === "in" ? c.edges[0].source : c.edges[0].target]?.label
                        : `${c.edges.length} hand-offs`}
                    </span>
                  </span>
                  <span className="text-slate-500">⧉</span>
                </button>
              );
            })}

            {proc.steps.map((code, i) => {
              const n = nodes[code];
              const b = boxOf[code];
              if (!n || !b) return null;
              const selected = selNode === code;
              const near = !focusId || focusId === code || edges.some((e) => (e.source === focusId && e.target === code) || (e.target === focusId && e.source === code));
              const shared = (member[code] ?? []).filter((k) => k !== proc.key && k !== LOOSE);
              return (
                <div
                  key={code}
                  data-pc-box=""
                  onPointerDown={(e) => startBox(e, code, { node: code })}
                  onPointerEnter={() => setHover(code)}
                  onPointerLeave={() => setHover((h) => (h === code ? null : h))}
                  title={`${code} · ${n.description}${shared.length ? `\nAlso a step of: ${shared.map(labelOf).join(", ")}` : ""}`}
                  className={`group absolute flex items-center gap-2 rounded-lg border px-2.5 transition-opacity ${n.active ? "bg-slate-900" : "border-dashed bg-slate-950"} ${
                    selected ? "border-sky-400 ring-2 ring-sky-400/30" : hits.has(code) ? "border-amber-400 ring-2 ring-amber-400/40" : "border-slate-700 hover:border-slate-400"
                  } ${editable ? "cursor-grab active:cursor-grabbing" : "cursor-pointer"}`}
                  style={{ left: b.x, top: b.y, width: W, height: H, opacity: near ? (n.active ? 1 : 0.55) : 0.25 }}
                >
                  {proc.key !== LOOSE && (
                    <span
                      className="absolute -left-2.5 -top-2.5 flex h-5 min-w-5 items-center justify-center rounded-full px-1 text-[10px] font-bold text-slate-950 shadow"
                      style={{ background: color(proc.key) }}
                    >
                      {i + 1}
                    </span>
                  )}
                  <span className="text-lg leading-none">{n.icon}</span>
                  <span className="min-w-0 flex-1">
                    <span className={`block truncate text-[12px] font-semibold ${n.active ? "text-slate-100" : "text-slate-500 line-through"}`}>{n.label}</span>
                    <span className="flex items-center gap-1 text-[10px] text-slate-500">
                      <span className="font-mono">{code}</span>
                      {n.segment && <span className="rounded bg-slate-800 px-1 text-slate-400">{n.segment}</span>}
                      {shared.length > 0 && (
                        <span className="ml-auto rounded bg-slate-800 px-1 text-slate-400" title={`Also in: ${shared.map(labelOf).join(", ")}`}>
                          ⧉{shared.length}
                        </span>
                      )}
                    </span>
                  </span>
                  {editable && (
                    <span
                      onPointerDown={(e) => {
                        e.stopPropagation();
                        e.preventDefault();
                        setLink({ from: code, x: b.x + W, y: b.y + H / 2 });
                      }}
                      title="Drag to another step to add a next step"
                      className="absolute -right-2 top-1/2 h-4 w-4 -translate-y-1/2 cursor-crosshair rounded-full border-2 border-slate-950 bg-sky-500 opacity-0 transition group-hover:opacity-100"
                    />
                  )}
                </div>
              );
            })}
            {proc.steps.length === 0 && (
              <p className="absolute left-0 top-0 w-80 rounded-lg border border-dashed border-slate-700 p-4 text-sm text-slate-500">
                No steps yet - add function points to this sub-process from the panel on the right.
              </p>
            )}
          </>
        )}
      </div>

      {/* ---------- controls ---------- */}
      <div data-pc-ui="" className="absolute right-3 top-3 z-10 flex items-center gap-1">
        <button onClick={() => zoomBy(1 / 1.2)} className={ctrl} title="Zoom out">
          −
        </button>
        <span className="w-11 text-center text-[11px] text-slate-500">{Math.round(view.k * 100)}%</span>
        <button onClick={() => zoomBy(1.2)} className={ctrl} title="Zoom in">
          +
        </button>
        <button onClick={() => fit()} className={ctrl} title="Fit to the screen">
          Fit
        </button>
      </div>
      <p data-pc-ui="" className="pointer-events-none absolute bottom-3 left-3 z-10 hidden rounded-md bg-slate-950/80 px-2 py-1 text-[10px] text-slate-500 lg:block">
        {proc
          ? `Steps of “${proc.label}” only · ⧉ boxes are other sub-processes - click to go there${editable ? " · drag the blue dot to link steps" : ""}`
          : `Each box is a sub-process · arrows = hand-offs between them (count) · double-click or Open ▸ to drill in${editable ? " · drag to arrange" : ""}`}
      </p>
    </div>
  );
}
