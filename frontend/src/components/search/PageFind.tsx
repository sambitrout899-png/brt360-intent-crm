import { useCallback, useEffect, useRef, useState } from "react";

/** "Find on this page" - on every page, above its content. It narrows every table on the page (and every list of
 * rows) to the rows that match, highlights the matches in the text and steps through them. Pages need no change:
 * it works on what the page renders. `data-find="off"` keeps an element out.
 *
 *   acme north          rows with every word          "fibre cut"   a phrase        -closed   without the word
 *   status:open         the Status column has it       amount:>1000  a number column compared (>, <, >=, <=, a..b)
 *
 * It only sees rows the page has loaded; "Search all records" hands the words to the global search. */

const FIND_EVENT = "brt360:page-find";
const SEARCH_EVENT = "brt360:search";
const HIDE = "data-find-hide";

/** Ask the page now open to narrow to these words (the global search does this after it opens a page). */
export function requestPageFind(text: string) {
  window.setTimeout(() => window.dispatchEvent(new CustomEvent(FIND_EVENT, { detail: text })), 350);
}
/** Open the global search with these words. */
export function requestSearch(text: string) {
  window.dispatchEvent(new CustomEvent(SEARCH_EVENT, { detail: text }));
}
export function onSearchRequest(fn: (text: string) => void) {
  const h = (e: Event) => fn(String((e as CustomEvent).detail ?? ""));
  window.addEventListener(SEARCH_EVENT, h);
  return () => window.removeEventListener(SEARCH_EVENT, h);
}

type Term = { text: string; neg: boolean; col?: string; num?: [string, number, number?] };

export function parseFind(q: string): Term[] {
  const out: Term[] = [];
  // a column name with spaces is written with underscores: due_date:<2026-12-01
  for (const m of q.matchAll(/(-?)(?:([A-Za-z]\w*):)?(?:"([^"]*)"|(\S+))/g)) {
    const neg = m[1] === "-";
    const col = m[2]?.replace(/_/g, " ").toLowerCase();
    const text = (m[3] ?? m[4] ?? "").toLowerCase();
    if (!text) continue;
    const t: Term = { text, neg, col };
    const range = text.replace(/,/g, "").match(/^(-?\d+(?:\.\d+)?)\.\.(-?\d+(?:\.\d+)?)$/);
    const cmp = text.replace(/,/g, "").match(/^(>=|<=|>|<)(-?\d+(?:\.\d+)?)$/);
    if (col && range) t.num = ["..", Number(range[1]), Number(range[2])];
    else if (col && cmp) t.num = [cmp[1], Number(cmp[2])];
    out.push(t);
  }
  return out;
}

const numberIn = (s: string) => {
  const m = s.replace(/[,\s]/g, "").match(/-?\d+(?:\.\d+)?/);
  return m ? Number(m[0]) : NaN;
};

function termHits(t: Term, rowText: string, cells: Map<string, string>): boolean {
  if (t.col) {
    const key = [...cells.keys()].find((h) => h === t.col) ?? [...cells.keys()].find((h) => h.startsWith(t.col!)) ?? [...cells.keys()].find((h) => h.includes(t.col!));
    if (key === undefined) return rowText.includes(t.text); // no such column: match anywhere
    const cell = cells.get(key)!;
    if (t.num) {
      const n = numberIn(cell);
      if (Number.isNaN(n)) return false;
      const [op, a, b] = t.num;
      return op === ".." ? n >= a && n <= (b ?? a) : op === ">" ? n > a : op === "<" ? n < a : op === ">=" ? n >= a : n <= a;
    }
    return cell.includes(t.text);
  }
  return rowText.includes(t.text);
}

type RowSet = { rows: HTMLElement[]; headers: string[] };

/** The tables and row lists in the page. */
function rowSets(scope: HTMLElement): RowSet[] {
  const sets: RowSet[] = [];
  scope.querySelectorAll("table").forEach((table) => {
    if (table.closest("[data-find=off], [role=dialog]")) return;
    const head = table.tHead?.rows[table.tHead.rows.length - 1];
    const headers = head ? Array.from(head.cells).map((c) => (c.textContent ?? "").trim().toLowerCase()) : [];
    const rows: HTMLElement[] = [];
    Array.from(table.tBodies).forEach((b) => rows.push(...(Array.from(b.rows) as HTMLElement[])));
    if (!table.tHead && rows.length && rows[0].querySelector("th")) rows.shift();
    if (rows.length) sets.push({ rows, headers });
  });
  // lists of four or more items, and ARIA grids that aren't tables
  scope.querySelectorAll<HTMLElement>("ul, ol, [role=list], [role=grid], [role=rowgroup]").forEach((list) => {
    if (list.closest("[data-find=off], [role=dialog], table, nav, [role=menu], [role=tablist]")) return;
    const items = Array.from(list.children).filter((c): c is HTMLElement => c instanceof HTMLElement && /^(LI|DIV|A|BUTTON)$/.test(c.tagName)) as HTMLElement[];
    if (items.length >= 4) sets.push({ rows: items, headers: [] });
  });
  return sets;
}

type HighlightApi = { highlights?: Map<string, unknown> };
type HighlightCtor = new (...ranges: Range[]) => unknown;
const canHighlight = () => typeof (globalThis as unknown as { Highlight?: unknown }).Highlight === "function" && !!(CSS as unknown as HighlightApi).highlights;

function paint(name: string, ranges: Range[]) {
  if (!canHighlight()) return;
  const reg = (CSS as unknown as HighlightApi).highlights!;
  if (!ranges.length) { reg.delete(name); return; }
  const Ctor = (globalThis as unknown as { Highlight: HighlightCtor }).Highlight;
  reg.set(name, new Ctor(...ranges));
}

function findRanges(scope: HTMLElement, words: string[]): Range[] {
  if (!words.length) return [];
  const re = new RegExp(words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|"), "gi");
  const out: Range[] = [];
  const walker = document.createTreeWalker(scope, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => {
      const el = n.parentElement;
      if (!el || !n.nodeValue?.trim()) return NodeFilter.FILTER_REJECT;
      if (el.closest(`[${HIDE}], [data-find=off], [data-page-find], script, style, [role=dialog], option, select`)) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  for (let node = walker.nextNode(); node && out.length < 2000; node = walker.nextNode()) {
    const text = node.nodeValue ?? "";
    re.lastIndex = 0;
    for (let m = re.exec(text); m; m = re.exec(text)) {
      if (!m[0]) break;
      const r = document.createRange();
      r.setStart(node, m.index);
      r.setEnd(node, m.index + m[0].length);
      out.push(r);
    }
  }
  return out;
}

export default function PageFind({ page }: { page: string }) {
  const [q, setQ] = useState("");
  const [stats, setStats] = useState<{ shown: number; total: number; matches: number } | null>(null);
  const [current, setCurrent] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const ranges = useRef<Range[]>([]);

  const scope = useCallback(() => box.current?.closest<HTMLElement>("[data-page]") ?? null, []);

  const apply = useCallback((text: string) => {
    const root = scope();
    if (!root) return;
    const terms = parseFind(text.trim());
    let shown = 0;
    let total = 0;
    for (const set of rowSets(root)) {
      for (const row of set.rows) {
        if (row.closest("[data-page-find]")) continue;
        total += 1;
        let ok = true;
        if (terms.length) {
          const rowText = (row.textContent ?? "").toLowerCase();
          const cells = new Map<string, string>();
          if (row instanceof HTMLTableRowElement) set.headers.forEach((h, i) => h && cells.set(h, (row.cells[i]?.textContent ?? "").toLowerCase()));
          ok = terms.every((t) => termHits(t, rowText, cells) !== t.neg);
        }
        if (ok) { shown += 1; if (row.hasAttribute(HIDE)) row.removeAttribute(HIDE); }
        else if (!row.hasAttribute(HIDE)) row.setAttribute(HIDE, "");
      }
    }
    const words = terms.filter((t) => !t.neg && !t.num).map((t) => t.text).filter((w) => w.length > 0);
    ranges.current = text.trim() ? findRanges(root, words) : [];
    paint("brt-find", ranges.current);
    setStats(text.trim() ? { shown, total, matches: ranges.current.length } : null);
  }, [scope]);

  const clear = useCallback(() => {
    scope()?.querySelectorAll(`[${HIDE}]`).forEach((el) => el.removeAttribute(HIDE));
    ranges.current = [];
    paint("brt-find", []);
    paint("brt-find-current", []);
    setStats(null);
  }, [scope]);

  // re-run as the page renders more rows, debounced; our own attributes don't count as changes
  useEffect(() => {
    if (!q.trim()) { clear(); return; }
    const t = window.setTimeout(() => { apply(q); setCurrent(0); }, 120);
    const root = scope();
    let timer = 0;
    const mo = root ? new MutationObserver((records) => {
      if (records.every((r) => r.type === "attributes")) return;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => apply(q), 250);
    }) : null;
    if (root && mo) mo.observe(root, { childList: true, subtree: true, characterData: true });
    return () => { window.clearTimeout(t); window.clearTimeout(timer); mo?.disconnect(); };
  }, [q, apply, clear, scope]);

  // leaving the page (or this box unmounting) shows every row again
  useEffect(() => () => clear(), [page, clear]);
  useEffect(() => { setQ(""); }, [page]);

  // the global search lands here with a record's number; Ctrl+Shift+F jumps to the box
  useEffect(() => {
    const onFind = (e: Event) => { setQ(String((e as CustomEvent).detail ?? "")); input.current?.focus(); };
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "f" && box.current?.offsetParent) { e.preventDefault(); input.current?.focus(); input.current?.select(); }
    };
    window.addEventListener(FIND_EVENT, onFind);
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener(FIND_EVENT, onFind); window.removeEventListener("keydown", onKey); };
  }, []);

  const go = (dir: 1 | -1) => {
    const list = ranges.current;
    if (!list.length) return;
    const next = (current + dir + list.length) % list.length;
    setCurrent(next);
    const r = list[next];
    paint("brt-find-current", [r]);
    const el = r.startContainer.parentElement;
    el?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  const tip = 'Find on this page. Words must all match · "a phrase" · -word leaves out · column:value (e.g. status:open) · column:>1000 or 500..2000 · Enter / Shift+Enter: next / previous · Ctrl+Shift+F';
  return (
    <div ref={box} data-page-find data-find="off" className="flex min-w-0 items-center gap-1.5">
      <div className="relative">
        <svg viewBox="0 0 20 20" className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.5" /><path d="M13 13l4 4" /></svg>
        <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find on this page…" aria-label="Find on this page" title={tip} spellCheck={false}
          onKeyDown={(e) => {
            if (e.key === "Enter") { e.preventDefault(); go(e.shiftKey ? -1 : 1); }
            else if (e.key === "Escape" && q) { e.preventDefault(); e.stopPropagation(); setQ(""); }
          }}
          className={`h-8 rounded-md border bg-[var(--app-card)] pl-7 pr-2 text-xs text-slate-200 outline-none transition-[width] focus:border-sky-500 ${q ? "w-56 border-sky-500/60 sm:w-72" : "w-40 border-slate-700 focus:w-56 sm:focus:w-72"}`} />
      </div>
      {stats && <>
        <span className="whitespace-nowrap text-[11px] text-slate-400" aria-live="polite">
          {stats.total ? `${stats.shown} of ${stats.total} rows` : ""}{stats.total && stats.matches ? " · " : ""}{stats.matches ? `${ranges.current.length ? current + 1 : 0}/${stats.matches}` : !stats.total ? "no matches" : ""}
        </span>
        <button type="button" onClick={() => go(-1)} disabled={!stats.matches} className="rounded px-1 text-slate-400 hover:text-slate-100 disabled:opacity-30" title="Previous match (Shift+Enter)" aria-label="Previous match">↑</button>
        <button type="button" onClick={() => go(1)} disabled={!stats.matches} className="rounded px-1 text-slate-400 hover:text-slate-100 disabled:opacity-30" title="Next match (Enter)" aria-label="Next match">↓</button>
        <button type="button" onClick={() => setQ("")} className="rounded px-1 text-slate-400 hover:text-slate-100" title="Clear (Esc)" aria-label="Clear the find">✕</button>
        <button type="button" onClick={() => requestSearch(q)} className="whitespace-nowrap rounded px-1.5 text-[11px] text-sky-400 hover:underline" title="This page only shows the rows it has loaded - search every record">Search all records</button>
      </>}
    </div>
  );
}
