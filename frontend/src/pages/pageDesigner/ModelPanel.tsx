import { useEffect, useMemo, useState } from "react";
import { iconOf, INPUT, LABEL, OUTLINE, PRIMARY, clean } from "./kit";
import { studio, type ErModel, type JoinPathInfo, type Relation } from "./studioApi";

/** The record's entity-relationship model, built from its relationships: what it comes from (its parents up to the
 * great-grandparent - their fields can be shown on the page, read live), its own links, and what it has (children and
 * linked records - listed on the page as related-record tables). */
export default function ModelPanel({ entityType, onJoin, onList, onLink, linkTargets, placedRelations }: {
  entityType: string;
  onJoin: (path: JoinPathInfo, field: { key: string; label: string }) => void;
  onList: (relation: Relation, columns: string[]) => void;
  onLink: (target: string, label: string) => void;
  linkTargets: { value: string; label: string }[];
  placedRelations: string[];
}) {
  const [model, setModel] = useState<ErModel | null>(null);
  const [depth, setDepth] = useState(2);
  const [problem, setProblem] = useState("");
  const [open, setOpen] = useState<string>("");
  const [q, setQ] = useState("");
  const [cols, setCols] = useState<Record<string, string[]>>({});
  const [link, setLink] = useState({ target: "", label: "" });

  useEffect(() => {
    setModel(null);
    setProblem("");
    studio.er(entityType, depth).then(setModel).catch((e) => setProblem(clean(e)));
  }, [entityType, depth]);

  const words = q.trim().toLowerCase();
  const joins = useMemo(() => (model?.joins ?? []).map((p) => ({ ...p, fields: p.fields.filter((f) => !words || `${p.path_label} ${f.label}`.toLowerCase().includes(words)) }))
    .filter((p) => p.fields.length), [model, words]);
  if (problem) return <p className="p-3 text-xs text-red-300">{problem}</p>;
  if (!model) return <p className="p-3 text-xs text-slate-500">Reading the model…</p>;
  const focal = model.nodes.find((n) => n.focal);
  const ups = model.edges.filter((e) => e.from === entityType && e.cardinality === "N:1");
  const nodeLabel = (t: string) => model.nodes.find((n) => n.entity_type === t)?.label ?? t;

  return (
    <div className="space-y-4 p-3">
      <div className="flex items-center gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search related fields…" className={INPUT} aria-label="Search related fields" />
        <select value={depth} onChange={(e) => setDepth(Number(e.target.value))} className={`${INPUT} w-24`} aria-label="How far out">
          {[1, 2, 3].map((d) => <option key={d} value={d}>{d} level{d > 1 ? "s" : ""}</option>)}
        </select>
      </div>

      {/* a small picture: parents above, the record, children below */}
      <div className="rounded-lg border border-slate-800 bg-slate-950/50 p-2">
        <div className="flex flex-wrap justify-center gap-1">
          {ups.map((e) => <span key={e.id} className="rounded border border-sky-500/40 bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-200" title={`${e.label} (N:1)`}>{iconOf(e.to)} {nodeLabel(e.to)}</span>)}
          {!ups.length && <span className="text-[10px] text-slate-600">no parent</span>}
        </div>
        <div className="my-1 text-center text-[10px] text-slate-600">▲ comes from</div>
        <div className="mx-auto w-fit rounded-md border border-violet-500/60 bg-violet-500/15 px-3 py-1 text-xs font-semibold text-violet-100">{iconOf(entityType)} {focal?.label}</div>
        <div className="my-1 text-center text-[10px] text-slate-600">▼ has</div>
        <div className="flex flex-wrap justify-center gap-1">
          {model.relations.map((r) => <span key={r.key} className={`rounded border px-1.5 py-0.5 text-[10px] ${r.cardinality === "N:N" ? "border-amber-500/40 bg-amber-500/10 text-amber-200" : "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"}`} title={r.cardinality}>{iconOf(r.entity_type)} {r.label}</span>)}
          {!model.relations.length && <span className="text-[10px] text-slate-600">nothing points here yet</span>}
        </div>
        <p className="mt-2 text-center text-[10px] text-slate-500">{model.nodes.length} record types · {model.edges.length} relationships within {depth} level{depth > 1 ? "s" : ""}</p>
      </div>

      <section>
        <p className={LABEL}>Show a field it comes from · read live, never typed in</p>
        {joins.length === 0 && <p className="text-[11px] text-slate-500">{words ? "No related field matches." : "This record has no parent or link to join from - add a link below."}</p>}
        <div className="space-y-1">
          {joins.map((p) => {
            const id = p.via.join(">");
            const shown = !!words || open === id;
            return (
              <div key={id} className="rounded-md border border-slate-800">
                <button type="button" onClick={() => setOpen(open === id ? "" : id)} className="flex w-full items-center gap-1.5 px-2 py-1 text-left">
                  <span className={`rounded px-1 text-[9px] font-bold uppercase ${p.level === 1 ? "bg-sky-500/15 text-sky-300" : p.level === 2 ? "bg-violet-500/15 text-violet-300" : "bg-fuchsia-500/15 text-fuchsia-300"}`}>{p.level_word}</span>
                  <span className="min-w-0 flex-1 truncate text-xs text-slate-200" title={p.path_label}>{p.path_label}</span>
                  <span className="text-[10px] text-slate-500">{p.fields.length}</span>
                </button>
                {shown && (
                  <div className="max-h-56 overflow-y-auto border-t border-slate-800 p-1">
                    {p.fields.map((f) => (
                      <button key={f.key} type="button" onClick={() => onJoin(p, f)} title={`Show ${f.label} from ${p.path_label} on the page`}
                        className="flex w-full items-center gap-2 rounded px-1.5 py-0.5 text-left text-xs text-slate-300 hover:bg-sky-500/10 hover:text-sky-200">
                        <span className="min-w-0 flex-1 truncate">{f.label}</span>
                        <span className="text-[9px] text-slate-500">{f.data_type}</span>
                        <span className="text-[10px] text-sky-400">+ show</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>

      <section>
        <p className={LABEL}>List what it has · a table of related records</p>
        {model.relations.length === 0 && <p className="text-[11px] text-slate-500">No record points to this one yet.</p>}
        <div className="space-y-1.5">
          {model.relations.map((r) => {
            const on = placedRelations.includes(r.key);
            const chosen = cols[r.key] ?? r.fields.filter((f) => !["brt_id", "number"].includes(f.key)).slice(0, 3).map((f) => f.key);
            return (
              <div key={r.key} className="rounded-md border border-slate-800 p-2">
                <div className="flex items-center gap-1.5">
                  <span className="text-xs">{iconOf(r.entity_type)}</span>
                  <span className="min-w-0 flex-1 truncate text-xs text-slate-200">{r.label}</span>
                  <span className="text-[9px] text-slate-500">{r.cardinality}{r.field_label ? ` · by ${r.field_label}` : ""}</span>
                </div>
                <details className="mt-1">
                  <summary className="cursor-pointer text-[10px] text-slate-500">Columns ({chosen.length})</summary>
                  <div className="mt-1 flex max-h-32 flex-wrap gap-1 overflow-y-auto">
                    {r.fields.map((f) => {
                      const picked = chosen.includes(f.key);
                      return (
                        <button key={f.key} type="button" onClick={() => setCols({ ...cols, [r.key]: picked ? chosen.filter((c) => c !== f.key) : [...chosen, f.key].slice(0, 8) })}
                          className={`rounded-full border px-1.5 py-0.5 text-[10px] ${picked ? "border-emerald-500 bg-emerald-500/15 text-emerald-200" : "border-slate-700 text-slate-400"}`}>
                          {f.label}
                        </button>
                      );
                    })}
                  </div>
                </details>
                <button type="button" className={`${OUTLINE} mt-1.5 w-full py-1`} onClick={() => onList(r, chosen)}>
                  {on ? "Update the list on the page" : "+ Add the list to the page"}
                </button>
              </div>
            );
          })}
        </div>
      </section>

      <section className="rounded-md border border-dashed border-slate-700 p-2">
        <p className={LABEL}>Link it to another record</p>
        <p className="mb-1.5 text-[10px] text-slate-500">A field that points to one record of another type (N:1) - then that record's fields can be shown here too.</p>
        <select value={link.target} onChange={(e) => setLink({ target: e.target.value, label: link.label || (linkTargets.find((t) => t.value === e.target.value)?.label ?? "") })}
          className={INPUT} aria-label="Links to">
          <option value="">Links to…</option>
          {linkTargets.filter((t) => t.value !== entityType).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
        </select>
        <input value={link.label} onChange={(e) => setLink({ ...link, label: e.target.value })} placeholder="Field name, e.g. Installer" className={`${INPUT} mt-1`} />
        <button type="button" className={`${PRIMARY} mt-1.5 w-full`} disabled={!link.target || !link.label.trim()} onClick={() => (onLink(link.target, link.label.trim()), setLink({ target: "", label: "" }))}>
          Add the link field
        </button>
      </section>
    </div>
  );
}
