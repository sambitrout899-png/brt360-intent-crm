import { useCallback, useEffect, useState } from "react";
import { listPages, type DesignedPage } from "../api/client";
import PageStudio from "./pageDesigner/PageStudio";
import { iconOf, PRIMARY } from "./pageDesigner/kit";

/** Admin -> Page Designer: the studio opens full screen (the whole window - the menu, header and admin panels out of the
 * way); closed, this lists every page so the studio can be reopened at any one of them. */
export default function AdminPageDesignerSection() {
  const [open, setOpen] = useState<string | null | undefined>(undefined); // undefined = closed; null = the last page
  const [pages, setPages] = useState<DesignedPage[] | null>(null);
  const [entities, setEntities] = useState<Record<string, string>>({});
  const [q, setQ] = useState("");

  const load = useCallback(() => {
    listPages().then((r) => (setPages(r.pages), setEntities(Object.fromEntries(r.entities.map((e) => [e.key, e.label]))))).catch(() => setPages([]));
  }, []);
  useEffect(() => {
    load();
    setOpen(null); // straight into the studio
  }, [load]);

  const words = q.trim().toLowerCase();
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-900/60 p-4">
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold text-slate-100">Page Designer</h2>
          <p className="text-xs text-slate-400">
            Design every record's pages in a full-screen studio: drafts users don't see until you publish, versions you can compare and roll back,
            fields from related records and lists of related records from the record's ER model, tabs and up to three columns - and an assistant that does it in words.
          </p>
        </div>
        <button type="button" className={PRIMARY} onClick={() => setOpen(null)}>Open the studio</button>
      </div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a page…"
        className="w-full max-w-sm rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 outline-none focus:border-sky-500" />
      {pages === null ? <p className="text-sm text-slate-500">Loading the pages…</p> : pages.length === 0 ? (
        <p className="text-sm text-slate-500">No page designs are available for the selected modules. Activate a functional module in Platform Admin.</p>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {Object.entries(entities).map(([entity, label]) => {
            const list = pages.filter((p) => p.entity_type === entity && (!words || `${p.name} ${label}`.toLowerCase().includes(words)));
            if (!list.length) return null;
            return (
              <div key={entity} className="rounded-xl border border-slate-800 bg-slate-900/40 p-3">
                <p className="mb-1.5 text-xs font-bold uppercase tracking-wider text-slate-400">{iconOf(entity)} {label}</p>
                <ul className="space-y-0.5">
                  {list.map((p) => (
                    <li key={p.page_key}>
                      <button type="button" onClick={() => setOpen(p.page_key)} className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm text-slate-300 hover:bg-slate-800 hover:text-white">
                        <span className="min-w-0 flex-1 truncate">{p.is_default ? (p.segment ? `${p.segment} page` : "Standard page") : p.name}</span>
                        {!p.is_active && <span className="rounded bg-slate-800 px-1 text-[9px] text-slate-400">off</span>}
                        {(p.role_ids ?? []).length > 0 && <span className="text-[10px] text-violet-300" title="Given to roles">👥</span>}
                        {p.customized ? <span className="text-[10px] text-sky-300">customized</span> : <span className="text-[10px] text-slate-600">standard</span>}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
      {open !== undefined && <PageStudio initialKey={open} onClose={() => (setOpen(undefined), load())} />}
    </div>
  );
}
