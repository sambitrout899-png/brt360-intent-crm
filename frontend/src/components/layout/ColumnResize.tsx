import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

/** Every table's columns can be widened or narrowed: point at a column heading's right edge and drag; double-click
 * puts the table back. Widths are remembered per page and table (by its headings) in this browser. Pages need no
 * change; `data-cols="off"` on a table keeps it out. */

const STORE = "brt.cols.";
const SIZED = "data-cols-sized";

const pageOf = (el: Element) => el.closest<HTMLElement>("[data-page]")?.dataset.page ?? "app";
function headerRow(table: HTMLTableElement): HTMLTableRowElement | null {
  const head = table.tHead?.rows;
  if (head?.length) return head[head.length - 1];
  const first = table.rows[0];
  return first && first.querySelector("th") ? first : null;
}
function signature(table: HTMLTableElement): string | null {
  const row = headerRow(table);
  if (!row || row.cells.length < 2) return null;
  return Array.from(row.cells).map((c) => (c.textContent ?? "").replace(/[\d.,₹%]+/g, "").trim().slice(0, 24)).join("|");
}
function keyOf(table: HTMLTableElement): string | null {
  const sig = signature(table);
  return sig ? `${STORE}${pageOf(table)}::${sig}` : null;
}
function load(key: string): number[] | null {
  try { const v = JSON.parse(localStorage.getItem(key) || "null"); return Array.isArray(v) ? v : null; } catch { return null; }
}
function save(key: string, widths: number[] | null) {
  try { if (widths) localStorage.setItem(key, JSON.stringify(widths.map(Math.round))); else localStorage.removeItem(key); } catch { /* not remembered */ }
}

/** Fix the table's layout to explicit column widths (its current ones, or the given ones). */
function freeze(table: HTMLTableElement, widths?: number[]) {
  const row = headerRow(table);
  if (!row) return;
  const cells = Array.from(row.cells);
  const zoom = Number(getComputedStyle(document.documentElement).getPropertyValue("--app-zoom")) || 1;
  const w = widths && widths.length === cells.length ? widths : cells.map((c) => c.getBoundingClientRect().width / zoom);
  cells.forEach((c, i) => { c.style.width = `${Math.max(40, w[i])}px`; });
  table.style.tableLayout = "fixed";
  table.style.width = `${w.reduce((a, b) => a + Math.max(40, b), 0)}px`;
  table.style.minWidth = "0";
  table.setAttribute(SIZED, "");
}
function unfreeze(table: HTMLTableElement) {
  const row = headerRow(table);
  if (row) Array.from(row.cells).forEach((c) => { c.style.width = ""; });
  table.style.tableLayout = "";
  table.style.width = "";
  table.style.minWidth = "";
  table.removeAttribute(SIZED);
}
function widthsOf(table: HTMLTableElement): number[] {
  const row = headerRow(table);
  return row ? Array.from(row.cells).map((c) => parseFloat(c.style.width) || c.getBoundingClientRect().width) : [];
}

export default function ColumnResize() {
  const [cell, setCell] = useState<HTMLTableCellElement | null>(null);
  const [rect, setRect] = useState<DOMRect | null>(null);
  const dragging = useRef(false);

  // which heading the pointer is on
  useEffect(() => {
    let frame = 0;
    const onMove = (e: PointerEvent) => {
      if (dragging.current || e.pointerType === "touch") return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        const target = e.target as Element | null;
        if (target?.closest?.("[data-col-grip]")) return;
        const th = target?.closest?.("th") as HTMLTableCellElement | null;
        const table = th?.closest("table") as HTMLTableElement | null;
        if (th && table && !table.closest("[data-cols=off]") && headerRow(table) === th.parentElement && th.cellIndex < (th.parentElement as HTMLTableRowElement).cells.length) {
          setCell(th);
          setRect(th.getBoundingClientRect());
        } else {
          setCell(null);
        }
      });
    };
    const onScroll = () => setCell(null);
    document.addEventListener("pointermove", onMove, { passive: true });
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    return () => { document.removeEventListener("pointermove", onMove); window.removeEventListener("scroll", onScroll, { capture: true }); cancelAnimationFrame(frame); };
  }, []);

  // put remembered widths back as tables render
  useEffect(() => {
    let timer = 0;
    const run = () => {
      document.querySelectorAll<HTMLTableElement>("table:not([data-cols-sized])").forEach((t) => {
        const key = keyOf(t);
        const saved = key ? load(key) : null;
        if (saved) freeze(t, saved);
      });
    };
    const mo = new MutationObserver(() => { window.clearTimeout(timer); timer = window.setTimeout(run, 300); });
    mo.observe(document.body, { childList: true, subtree: true });
    run();
    return () => { mo.disconnect(); window.clearTimeout(timer); };
  }, []);

  if (!cell || !rect) return null;
  const table = cell.closest("table") as HTMLTableElement;

  const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    const handle = e.currentTarget;
    handle.setPointerCapture(e.pointerId);
    dragging.current = true;
    if (!table.hasAttribute(SIZED)) freeze(table);
    const zoom = Number(getComputedStyle(document.documentElement).getPropertyValue("--app-zoom")) || 1;
    const x0 = e.clientX;
    const w0 = parseFloat(cell.style.width) || cell.getBoundingClientRect().width / zoom;
    const t0 = parseFloat(table.style.width) || table.getBoundingClientRect().width / zoom;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    const move = (ev: PointerEvent) => {
      const w = Math.max(40, w0 + (ev.clientX - x0) / zoom);
      cell.style.width = `${w}px`;
      table.style.width = `${t0 + (w - w0)}px`;
      setRect(cell.getBoundingClientRect());
    };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
      dragging.current = false;
      const key = keyOf(table);
      if (key) save(key, widthsOf(table));
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  };
  const reset = () => {
    unfreeze(table);
    const key = keyOf(table);
    if (key) save(key, null);
    setRect(cell.getBoundingClientRect());
  };

  return createPortal(
    <div data-col-grip role="separator" aria-orientation="vertical" aria-label="Resize column"
      title="Drag to resize the column · double-click to reset the table's columns"
      onPointerDown={onDown} onDoubleClick={reset}
      className="col-grip" style={{ top: rect.top, left: rect.right - 5, height: rect.height }} />,
    document.body,
  );
}
