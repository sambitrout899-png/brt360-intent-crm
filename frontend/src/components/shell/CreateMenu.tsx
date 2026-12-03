import { useEffect, useRef, useState } from "react";
import NavIcon from "./NavIcon";

/** The top bar's "+ Create" menu: start the everyday "new record" actions in one click. Only the ones
 * this user may run are offered; each opens the action's form in the assistant drawer. */
const ITEMS: { code: string; label: string; hint: string; icon: string }[] = [
  { code: "INT-15", label: "Prospect", hint: "A company you're talking to", icon: "customer" },
  { code: "INT-41", label: "Consumer", hint: "A person buying for themselves", icon: "training_mine" },
  { code: "INT-04", label: "Qualified lead", hint: "A company ready for an opportunity", icon: "pipeline" },
  { code: "INT-05", label: "Quote", hint: "Price an opportunity", icon: "orders" },
  { code: "INT-10", label: "Complaint", hint: "Log a customer's problem as a ticket", icon: "tickets" },
];

export default function CreateMenu({ canRun, onRun, onAsk }: { canRun: (code: string) => boolean; onRun: (code: string) => void; onAsk: () => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const items = ITEMS.filter((i) => canRun(i.code));

  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("mousedown", away);
    window.addEventListener("keydown", esc);
    return () => {
      window.removeEventListener("mousedown", away);
      window.removeEventListener("keydown", esc);
    };
  }, [open]);

  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen((o) => !o)} aria-haspopup="menu" aria-expanded={open} className="shell-btn h-10 gap-1.5 px-3 text-sm font-semibold">
        <NavIcon name="plus" className="h-[18px] w-[18px]" />
        <span className="hidden sm:inline">Create</span>
        <NavIcon name="chevron" className={`h-3.5 w-3.5 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div role="menu" className="absolute left-0 top-12 z-50 w-72 overflow-hidden rounded-xl border border-slate-800 bg-[var(--app-card)] py-1.5 shadow-2xl shadow-slate-950/20">
          <p className="px-4 pb-1 pt-1.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-slate-500">Create new</p>
          {items.map((i) => (
            <button key={i.code} role="menuitem" type="button" onClick={() => { setOpen(false); onRun(i.code); }}
              className="flex w-full items-center gap-3 px-4 py-2 text-left hover:bg-sky-500/10">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-sky-500/10 text-sky-500">
                <NavIcon name={i.icon} className="h-4 w-4" />
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-semibold text-slate-200">{i.label}</span>
                <span className="block truncate text-xs text-slate-500">{i.hint}</span>
              </span>
            </button>
          ))}
          <div className="mx-3 my-1.5 h-px bg-slate-800" />
          <button role="menuitem" type="button" onClick={() => { setOpen(false); onAsk(); }}
            className="flex w-full items-center gap-3 px-4 py-2 text-left text-sm font-medium text-slate-300 hover:bg-sky-500/10">
            <NavIcon name="intent" className="h-4 w-4 text-sky-500" />
            Something else… <span className="ml-auto text-xs text-slate-500">Ctrl K</span>
          </button>
        </div>
      )}
    </div>
  );
}
