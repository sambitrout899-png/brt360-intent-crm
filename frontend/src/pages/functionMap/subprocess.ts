/** Sub-process maps (Siebel workflow / sub-workflow style): the Functional
 * Map broken down into one small map per business process, and one process
 * map that joins them.
 *
 * - The process map: a box per sub-process, an arrow wherever a step of one
 *   hands off to a step of another (with how many hand-offs).
 * - A sub-process map: only that process's steps and the links between them;
 *   a link that leaves the process (or comes into it) ends on a connector box
 *   named after the other sub-process - click it to go there.
 *
 * A function point can be a step of several processes (fulfilment steps are
 * shared). Function points in no process are gathered in the "Not in a
 * sub-process" box so nothing is lost. */
import type { MapEdge, MapLayouts, MapNode, MapProcess } from "../../api/functionMapTypes";
import { H, W } from "./geometry";

export const LOOSE = "__loose__";
export const TOP = "__processes__";
export const PW = 236; // a sub-process box on the process map
export const PH = 96;
export const CW = 210; // a connector box on a sub-process map
export const CH = 56;

export type ProcLink = { from: string; to: string; edges: MapEdge[] };
export type Connector = { id: string; process: string; side: "in" | "out"; x: number; y: number; edges: MapEdge[] };
export type Spot = { x: number; y: number };

/** The processes plus the "not in a sub-process" box for function points in none. */
export function withLoose(processes: MapProcess[], nodes: MapNode[]): MapProcess[] {
  const inSome = new Set(processes.flatMap((p) => p.steps));
  const loose = nodes.filter((n) => !inSome.has(n.code)).map((n) => n.code);
  return loose.length ? [...processes, { key: LOOSE, label: "Not in a sub-process", steps: loose }] : processes;
}

export function membership(processes: MapProcess[]): Record<string, string[]> {
  const out: Record<string, string[]> = {};
  for (const p of processes) for (const s of p.steps) (out[s] ??= []).push(p.key);
  return out;
}

/** Which sub-process the other end of a link belongs to, seen from `here`:
 * the first one with that step that doesn't also hold this end. */
function otherEnd(member: Record<string, string[]>, here: string, other: string, thisEnd: string): string {
  const of = (member[other] ?? []).filter((k) => k !== here);
  return of.find((k) => !(member[thisEnd] ?? []).includes(k)) ?? of[0] ?? LOOSE;
}

/** The links of one sub-process map: inside it, out of it and into it. */
export function linksOf(proc: MapProcess, edges: MapEdge[], member: Record<string, string[]>) {
  const mine = new Set(proc.steps);
  const inside: MapEdge[] = [];
  const out: Record<string, MapEdge[]> = {};
  const into: Record<string, MapEdge[]> = {};
  for (const e of edges) {
    const a = mine.has(e.source);
    const b = mine.has(e.target);
    if (a && b) inside.push(e);
    else if (a) (out[otherEnd(member, proc.key, e.target, e.source)] ??= []).push(e);
    else if (b) (into[otherEnd(member, proc.key, e.source, e.target)] ??= []).push(e);
  }
  return { inside, out, into };
}

/** The arrows of the process map - exactly the connectors the sub-process maps show. */
export function processLinks(processes: MapProcess[], edges: MapEdge[]): ProcLink[] {
  const member = membership(processes);
  const links = new Map<string, ProcLink>();
  const add = (from: string, to: string, e: MapEdge) => {
    if (from === to) return;
    const key = `${from}>${to}`;
    const l = links.get(key) ?? { from, to, edges: [] };
    if (!l.edges.includes(e)) l.edges.push(e);
    links.set(key, l);
  };
  for (const p of processes) {
    const { out, into } = linksOf(p, edges, member);
    for (const [to, es] of Object.entries(out)) es.forEach((e) => add(p.key, to, e));
    for (const [from, es] of Object.entries(into)) es.forEach((e) => add(from, p.key, e));
  }
  return [...links.values()];
}

/** Columns by how far along the links a box comes (links closing a loop are
 * ignored), rows inside a column ordered to keep the arrows straight. */
function ranked(keys: string[], pairs: [string, string][]): Map<string, { col: number; row: number }> {
  const set = new Set(keys);
  const out = new Map<string, string[]>();
  const preds = new Map<string, string[]>();
  for (const [a, b] of pairs) {
    if (!set.has(a) || !set.has(b) || a === b) continue;
    (out.get(a) ?? out.set(a, []).get(a)!).push(b);
    (preds.get(b) ?? preds.set(b, []).get(b)!).push(a);
  }
  const seen = new Map<string, 1 | 2>();
  const back = new Set<string>();
  const order: string[] = [];
  const visit = (c: string) => {
    seen.set(c, 1);
    for (const t of out.get(c) ?? []) {
      const s = seen.get(t);
      if (s === 1) back.add(`${c}>${t}`);
      else if (!s) visit(t);
    }
    seen.set(c, 2);
    order.push(c);
  };
  for (const k of keys) if (!preds.has(k) && !seen.has(k)) visit(k);
  for (const k of keys) if (!seen.has(k)) visit(k);
  order.reverse();
  const rank = new Map<string, number>();
  for (const c of order) {
    const r = rank.get(c) ?? 0;
    rank.set(c, r);
    for (const t of out.get(c) ?? []) if (!back.has(`${c}>${t}`)) rank.set(t, Math.max(rank.get(t) ?? 0, r + 1));
  }
  const place = new Map<string, { col: number; row: number }>();
  const maxCol = Math.max(0, ...rank.values());
  const index = new Map(keys.map((k, i) => [k, i]));
  for (let col = 0; col <= maxCol; col++) {
    const here = keys.filter((k) => rank.get(k) === col);
    const weight = (k: string) => {
      const rows = (preds.get(k) ?? []).map((p) => place.get(p)?.row).filter((v): v is number => v !== undefined);
      return rows.length ? rows.reduce((s, v) => s + v, 0) / rows.length : (index.get(k) ?? 0) / 100;
    };
    here.sort((a, b) => weight(a) - weight(b) || (index.get(a) ?? 0) - (index.get(b) ?? 0)).forEach((k, row) => place.set(k, { col, row }));
  }
  return place;
}

/** Where each sub-process box sits on the process map: as arranged, else laid out along the arrows. */
export function processSpots(processes: MapProcess[], links: ProcLink[], layouts?: MapLayouts): Record<string, Spot> {
  const kept = layouts?.[TOP] ?? {};
  const linked = new Set(links.flatMap((l) => [l.from, l.to]));
  const keys = processes.map((p) => p.key);
  const flow = keys.filter((k) => linked.has(k));
  const auto = ranked(flow, links.map((l) => [l.from, l.to]));
  const rows = Math.max(0, ...[...auto.values()].map((p) => p.row + 1));
  const out: Record<string, Spot> = {};
  for (const k of flow) {
    const p = auto.get(k)!;
    out[k] = { x: p.col * (PW + 90), y: p.row * (PH + 50) };
  }
  // processes with no hand-offs to others: a neat row under the flow
  keys
    .filter((k) => !linked.has(k))
    .forEach((k, i) => (out[k] = { x: (i % 5) * (PW + 90), y: (rows + 0.4 + Math.floor(i / 5)) * (PH + 50) }));
  for (const k of keys) if (kept[k]) out[k] = kept[k];
  return out;
}

/** Where each step sits on its sub-process map: as arranged, else along the hand-offs. */
export function stepSpots(proc: MapProcess, inside: MapEdge[], layouts?: MapLayouts): Record<string, Spot> {
  const kept = layouts?.[proc.key] ?? {};
  const linked = new Set(inside.flatMap((e) => [e.source, e.target]));
  const flow = proc.steps.filter((c) => linked.has(c));
  const auto = ranked(flow, inside.map((e) => [e.source, e.target]));
  const depth = Math.max(0, ...[...auto.values()].map((p) => p.row + 1));
  const COLW = W + 74;
  const ROWH = H + 34;
  // a long flow wraps onto the next band, like reading a page, so the map stays about as wide as the screen
  const WRAP = 6;
  const bandH = depth * ROWH + 60;
  const out: Record<string, Spot> = {};
  for (const c of flow) {
    const p = auto.get(c)!;
    out[c] = { x: (p.col % WRAP) * COLW, y: Math.floor(p.col / WRAP) * bandH + p.row * ROWH };
  }
  const cols = Math.max(0, ...[...auto.values()].map((p) => p.col + 1));
  const rows = flow.length ? (Math.ceil(cols / WRAP) * bandH - 60) / ROWH : 0;
  const per = Math.max(3, Math.min(5, cols));
  proc.steps
    .filter((c) => !linked.has(c))
    .forEach((c, i) => (out[c] = { x: (i % per) * COLW, y: (rows + (rows ? 0.5 : 0) + Math.floor(i / per)) * ROWH }));
  for (const c of proc.steps) if (kept[c]) out[c] = kept[c];
  return out;
}

/** The connector boxes of a sub-process map: other sub-processes coming in on
 * the left, going out on the right, each level with the steps it joins. */
export function connectors(
  into: Record<string, MapEdge[]>,
  out: Record<string, MapEdge[]>,
  spots: Record<string, Spot>,
): Connector[] {
  const xs = Object.values(spots).map((s) => s.x);
  const minX = xs.length ? Math.min(...xs) : 0;
  const maxX = xs.length ? Math.max(...xs) : 0;
  const column = (groups: Record<string, MapEdge[]>, side: "in" | "out", x: number) => {
    const want = Object.entries(groups).map(([process, edges]) => {
      const ys = edges.map((e) => spots[side === "in" ? e.target : e.source]?.y).filter((v): v is number => v !== undefined);
      return { process, edges, y: ys.length ? ys.reduce((s, v) => s + v, 0) / ys.length : 0 };
    });
    want.sort((a, b) => a.y - b.y || a.process.localeCompare(b.process));
    let floor = -Infinity;
    return want.map((w) => {
      const y = Math.max(w.y, floor);
      floor = y + CH + 22;
      return { id: `${side}:${w.process}`, process: w.process, side, x, y, edges: w.edges };
    });
  };
  return [...column(into, "in", minX - CW - 120), ...column(out, "out", maxX + W + 120)];
}
