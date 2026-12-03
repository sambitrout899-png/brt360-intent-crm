import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

/** The application's pop-ups: one look and behaviour everywhere.
 *
 * - Rendered on <body>: a "fixed" overlay inside a blurred or transformed pane
 *   (the workspace panes, the header) would be boxed into that pane and cut off.
 * - The header (title, close) and the action bar stay put; only the body scrolls,
 *   and the whole thing always fits the screen.
 * - Esc and a click on the backdrop close it (unless `busy`); the page behind doesn't scroll. */

const SIZES = { sm: "max-w-md", md: "max-w-xl", lg: "max-w-3xl", xl: "max-w-5xl", full: "max-w-[min(96rem,100%)]" } as const;
type Size = keyof typeof SIZES;

let openCount = 0;
const stack: object[] = []; // open pop-ups, the top one last - Esc closes only that one

function useOverlay(onClose: () => void, busy: boolean) {
  const close = useRef(onClose);
  close.current = onClose;
  const me = useRef({});
  useEffect(() => {
    const self = me.current;
    stack.push(self);
    return () => {
      stack.splice(stack.indexOf(self), 1);
    };
  }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || stack[stack.length - 1] !== me.current) return;
      e.stopPropagation();
      if (!busy) close.current();
    };
    // capture: Esc closes the pop-up only - not also whatever the page behind does with Esc
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [busy]);
  useEffect(() => {
    openCount += 1;
    const before = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      openCount -= 1;
      if (openCount === 0) document.body.style.overflow = before;
    };
  }, []);
}

/** Pop-ups and side panels can be resized by dragging their edges; the size is remembered per pop-up (by its
 * `resizeKey`, else its title) in this browser, and a double-click on an edge puts it back. */
const SIZE_STORE = "brt.overlay.";
type Box = { w?: number; h?: number };
function useOverlaySize(key: string | null) {
  const read = (): Box => {
    if (!key) return {};
    try { return JSON.parse(localStorage.getItem(SIZE_STORE + key) || "{}") as Box; } catch { return {}; }
  };
  const [box, setBox] = useState<Box>(read);
  const save = (next: Box) => {
    setBox(next);
    if (!key) return;
    try {
      if (next.w || next.h) localStorage.setItem(SIZE_STORE + key, JSON.stringify(next));
      else localStorage.removeItem(SIZE_STORE + key);
    } catch { /* not remembered */ }
  };
  return [box, save] as const;
}
const keyFor = (resizeKey: string | undefined, title: ReactNode, kind: string) =>
  // numbers left out, so "Order #12" and "Order #13" share one size
  resizeKey ?? (typeof title === "string" && title ? `${kind}:${title.replace(/[\d.,]+/g, "#").slice(0, 60)}` : null);

/** Drag an edge of `panel`: dx/dy change width/height by `fx`/`fy` times the pointer's movement
 * (a centred dialog grows on both sides, so it follows the pointer at 2x). */
function edgeDrag(e: React.PointerEvent, panel: HTMLElement | null, fx: number, fy: number, cursor: string, done: (b: Box) => void) {
  if (e.button !== 0 || !panel) return;
  e.preventDefault();
  e.stopPropagation();
  const handle = e.currentTarget as HTMLElement;
  handle.setPointerCapture(e.pointerId);
  const r = panel.getBoundingClientRect();
  const x0 = e.clientX, y0 = e.clientY;
  let w = r.width, h = r.height;
  document.body.style.cursor = cursor;
  const move = (ev: PointerEvent) => {
    if (fx) { w = Math.min(window.innerWidth - 16, Math.max(320, r.width + (ev.clientX - x0) * fx)); panel.style.width = `${w}px`; panel.style.maxWidth = "100%"; }
    if (fy) { h = Math.min(window.innerHeight - 16, Math.max(200, r.height + (ev.clientY - y0) * fy)); panel.style.height = `${h}px`; }
  };
  const up = () => {
    handle.removeEventListener("pointermove", move);
    handle.removeEventListener("pointerup", up);
    handle.removeEventListener("pointercancel", up);
    document.body.style.cursor = "";
    done({ ...(fx ? { w } : {}), ...(fy ? { h } : {}) });
  };
  handle.addEventListener("pointermove", move);
  handle.addEventListener("pointerup", up);
  handle.addEventListener("pointercancel", up);
}

type Common = {
  /** Remember this pop-up's size under this name (default: its title). */
  resizeKey?: string;
  onClose: () => void;
  title?: ReactNode;
  subtitle?: ReactNode;
  icon?: ReactNode;
  /** Buttons pinned at the bottom. */
  footer?: ReactNode;
  /** While true, Esc and the backdrop don't close it. */
  busy?: boolean;
  /** Body without padding (for content that brings its own). */
  flush?: boolean;
  children: ReactNode;
  /** Above another pop-up. */
  stacked?: boolean;
  /** "portal": the customer portal's own look (pages/portal/portal.css) - same behaviour. */
  skin?: "app" | "portal";
};

function PortalHeader({ id, title, subtitle, icon, onClose, busy }: { id: string } & Pick<Common, "title" | "subtitle" | "icon" | "onClose" | "busy">) {
  return (
    <div className="pc-sheet-head">
      {icon && <span className="pc-sheet-icon">{icon}</span>}
      <div className="pc-sheet-titles">
        {title && <h2 id={id}>{title}</h2>}
        {subtitle && <div className="pc-sheet-sub">{subtitle}</div>}
      </div>
      <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="pc-sheet-close">×</button>
    </div>
  );
}

function Header({ id, title, subtitle, icon, onClose, busy }: { id: string } & Pick<Common, "title" | "subtitle" | "icon" | "onClose" | "busy">) {
  return (
    <div className="flex shrink-0 items-start gap-3 border-b border-slate-800 px-5 py-3.5">
      {icon && <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-800 text-lg">{icon}</span>}
      <div className="min-w-0 flex-1">
        {title && <h2 id={id} className="truncate text-base font-semibold text-slate-100">{title}</h2>}
        {subtitle && <div className="mt-0.5 text-xs leading-relaxed text-slate-400">{subtitle}</div>}
      </div>
      <button type="button" onClick={onClose} disabled={busy} aria-label="Close"
        className="-mr-1 rounded-md px-2 py-1 text-lg leading-none text-slate-500 hover:bg-slate-800 hover:text-slate-200 disabled:opacity-40">
        ×
      </button>
    </div>
  );
}

/** The right and bottom edges and the corner of a dialog. */
function ResizeEdges({ panel, centred, onSize, onReset }: {
  panel: React.RefObject<HTMLDivElement | null>; centred?: boolean; onSize: (b: Box) => void; onReset: (axis: "w" | "h" | "both") => void;
}) {
  const f = centred ? 2 : 1;
  const tip = "Drag to resize · double-click to reset";
  return <>
    <div role="separator" aria-orientation="vertical" aria-label="Resize width" title={tip} className="ov-edge ov-edge-right"
      onDoubleClick={() => onReset("w")} onPointerDown={(e) => edgeDrag(e, panel.current, f, 0, "col-resize", onSize)} />
    <div role="separator" aria-orientation="horizontal" aria-label="Resize height" title={tip} className="ov-edge ov-edge-bottom"
      onDoubleClick={() => onReset("h")} onPointerDown={(e) => edgeDrag(e, panel.current, 0, f, "row-resize", onSize)} />
    <div aria-hidden="true" title={tip} className="ov-edge ov-edge-corner"
      onDoubleClick={() => onReset("both")} onPointerDown={(e) => edgeDrag(e, panel.current, f, f, "nwse-resize", onSize)} />
  </>;
}

/** A full-screen working surface over the application (the Page Designer studio): the whole window, its own top bar
 * inside, the app behind untouched. Esc closes it only when `escToClose` (an editor would lose its place); pop-ups opened
 * from it stack above it as usual. */
export function Workspace({ onClose, escToClose = false, label, children }: {
  onClose: () => void; escToClose?: boolean; label: string; children: ReactNode;
}) {
  useOverlay(() => { if (escToClose) onClose(); }, false);
  return createPortal(
    <div role="dialog" aria-modal="true" aria-label={label} className="fixed inset-0 z-[70] flex flex-col bg-[var(--app-bg,#020617)] text-slate-100">
      {children}
    </div>,
    document.body
  );
}

/** A centred dialog. */
export function Modal({ onClose, title, subtitle, icon, footer, busy = false, flush = false, size = "lg", stacked = false, skin = "app", resizeKey, children }: Common & { size?: Size }) {
  const id = useId();
  useOverlay(onClose, busy);
  const panel = useRef<HTMLDivElement>(null);
  const [box, setBox] = useOverlaySize(keyFor(resizeKey, title, `modal-${size}`));
  if (skin === "portal") {
    return createPortal(
      <div className={`pc-skin pc-backdrop ${stacked ? "z-[90]" : "z-[80]"}`} onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
        <div role="dialog" aria-modal="true" aria-labelledby={title ? id : undefined} className={`pc-sheet pc-modal ${SIZES[size]}`}>
          {(title || icon) && <PortalHeader id={id} title={title} subtitle={subtitle} icon={icon} onClose={onClose} busy={busy} />}
          <div className={`pc-sheet-body ${flush ? "pc-flush" : ""}`}>{children}</div>
          {footer && <div className="pc-sheet-foot">{footer}</div>}
        </div>
      </div>,
      document.body
    );
  }
  return createPortal(
    <div className={`fixed inset-0 ${stacked ? "z-[90]" : "z-[80]"} flex items-center justify-center bg-slate-950/70 p-3 backdrop-blur-sm sm:p-6`}
      onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div ref={panel} role="dialog" aria-modal="true" aria-labelledby={title ? id : undefined}
        style={{ ...(box.w ? { width: box.w, maxWidth: "100%" } : {}), ...(box.h ? { height: box.h } : {}) }}
        className={`relative flex max-h-full w-full ${SIZES[size]} flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl shadow-black/40`}>
        {(title || icon) && <Header id={id} title={title} subtitle={subtitle} icon={icon} onClose={onClose} busy={busy} />}
        <div className={`min-h-0 flex-1 overflow-y-auto overscroll-contain ${flush ? "" : "px-5 py-4"}`}>{children}</div>
        {footer && <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-slate-800 bg-slate-900 px-5 py-3">{footer}</div>}
        <ResizeEdges panel={panel} centred onSize={(b) => setBox({ ...box, ...b })} onReset={(axis) => setBox(axis === "w" ? { h: box.h } : axis === "h" ? { w: box.w } : {})} />
      </div>
    </div>,
    document.body
  );
}

/** A panel sliding in from the right, full height. */
export function Drawer({ onClose, title, subtitle, icon, footer, busy = false, flush = false, width = "max-w-2xl", stacked = false, skin = "app", resizeKey, children }:
  Common & { width?: string }) {
  const id = useId();
  useOverlay(onClose, busy);
  const panel = useRef<HTMLDivElement>(null);
  const [box, setBox] = useOverlaySize(keyFor(resizeKey, title, "drawer"));
  if (skin === "portal") {
    return createPortal(
      <div className={`pc-skin pc-backdrop pc-backdrop-side ${stacked ? "z-[90]" : "z-[80]"}`} onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
        <div role="dialog" aria-modal="true" aria-labelledby={title ? id : undefined} className={`pc-sheet pc-drawer ${width}`}>
          {(title || icon) && <PortalHeader id={id} title={title} subtitle={subtitle} icon={icon} onClose={onClose} busy={busy} />}
          <div className={`pc-sheet-body ${flush ? "pc-flush" : ""}`}>{children}</div>
          {footer && <div className="pc-sheet-foot">{footer}</div>}
        </div>
      </div>,
      document.body
    );
  }
  return createPortal(
    <div className={`fixed inset-0 ${stacked ? "z-[90]" : "z-[80]"} flex justify-end bg-slate-950/60 backdrop-blur-[1px]`}
      onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div ref={panel} role="dialog" aria-modal="true" aria-labelledby={title ? id : undefined}
        style={box.w ? { width: box.w, maxWidth: "100%" } : undefined}
        className={`relative flex h-full w-full ${width} flex-col border-l border-slate-800 bg-[var(--app-panel)] shadow-2xl shadow-black/40`}>
        {(title || icon) && <Header id={id} title={title} subtitle={subtitle} icon={icon} onClose={onClose} busy={busy} />}
        <div className={`min-h-0 flex-1 overflow-y-auto overscroll-contain ${flush ? "" : "px-5 py-4"}`}>{children}</div>
        {footer && <div className="flex shrink-0 flex-wrap items-center justify-end gap-2 border-t border-slate-800 px-5 py-3">{footer}</div>}
        <div role="separator" aria-orientation="vertical" aria-label="Resize the panel" title="Drag to resize · double-click to reset"
          className="ov-edge ov-edge-left" onDoubleClick={() => setBox({})}
          onPointerDown={(e) => edgeDrag(e, panel.current, -1, 0, "col-resize", (b) => setBox(b))} />
      </div>
    </div>,
    document.body
  );
}
