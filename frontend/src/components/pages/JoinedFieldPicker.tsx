import { useEffect, useMemo, useState } from "react";
import { pageJoins, type JoinPath } from "../../api/client";

export interface JoinChoice {
  via: string[];
  field: string;
  label: string;
  path_label: string;
  data_type: string;
}

const INPUT = "w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 outline-none focus:border-sky-500";

/** Pick a field of the parent or grandparent record - through the record's links (its parent, link columns, lookups). */
export default function JoinedFieldPicker({ entityType, value, onChange }: {
  entityType: string; value: JoinChoice | null; onChange: (choice: JoinChoice) => void;
}) {
  const [paths, setPaths] = useState<JoinPath[] | null>(null);
  const [problem, setProblem] = useState("");
  const [q, setQ] = useState("");
  const [open, setOpen] = useState<string>("");

  useEffect(() => {
    setPaths(null);
    setProblem("");
    pageJoins(entityType)
      .then((r) => {
        setPaths(r.paths);
        setOpen(r.paths[0] ? r.paths[0].via.join(">") : "");
      })
      .catch((e) => setProblem(e instanceof Error ? e.message : "Could not read the record's relationships"));
  }, [entityType]);

  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const shown = useMemo(() => (paths ?? []).map((p) => ({
    ...p,
    fields: p.fields.filter((f) => words.every((w) => `${p.path_label} ${p.target_label} ${f.label} ${f.key}`.toLowerCase().includes(w))),
  })).filter((p) => p.fields.length > 0), [paths, words.join(" ")]); // eslint-disable-line react-hooks/exhaustive-deps

  if (problem) return <p className="text-[11px] text-red-300">{problem}</p>;
  if (paths === null) return <p className="text-[11px] text-slate-500">Reading the record's relationships…</p>;
  if (paths.length === 0) return <p className="text-[11px] text-slate-500">This record has no parent or linked record to join from yet - give it a parent or a "Link to a record" field first.</p>;

  return (
    <div className="space-y-1.5">
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search, e.g. customer segment" aria-label="Search related fields" className={INPUT} />
      {value && (
        <p className="rounded border border-emerald-500/30 bg-emerald-500/5 px-2 py-1 text-[11px] text-emerald-200">
          ⤴ {value.path_label} → <b>{value.label.split(": ").slice(-1)[0]}</b>
          {paths.find((p) => p.via.join(">") === value.via.join(">"))?.note && (
            <span className="block text-amber-300">⚠ {paths.find((p) => p.via.join(">") === value.via.join(">"))?.note}</span>
          )}
        </p>
      )}
      <div className="max-h-56 space-y-1 overflow-y-auto pr-0.5">
        {shown.map((p) => {
          const id = p.via.join(">");
          const expanded = words.length > 0 || open === id;
          return (
            <div key={id} className="rounded-md border border-slate-800">
              <button type="button" onClick={() => setOpen(open === id ? "" : id)} className="flex w-full items-center gap-1.5 px-2 py-1 text-left">
                <span className={`rounded px-1 text-[9px] font-bold uppercase ${p.level === 1 ? "bg-sky-500/15 text-sky-300" : "bg-violet-500/15 text-violet-300"}`}>{p.level_word}</span>
                <span className="min-w-0 flex-1 truncate text-xs text-slate-200" title={p.note || p.path_label}>{p.path_label}</span>
                {(p.filled_by_users?.length ?? 0) > 0 && (
                  <span className="rounded bg-amber-500/15 px-1 text-[9px] text-amber-300" title={p.note}>⚠ filled by users</span>
                )}
                <span className="text-[10px] text-slate-500">{p.fields.length}</span>
              </button>
              {expanded && (
                <div className="border-t border-slate-800 p-1">
                  {p.note && <p className="px-1.5 pb-1 text-[10px] text-amber-300">⚠ {p.note} - pick a path without this mark to always get a value.</p>}
                  {p.fields.map((f) => {
                    const chosen = value?.via.join(">") === id && value.field === f.key;
                    return (
                      <button key={f.key} type="button"
                        onClick={() => onChange({ via: p.via, field: f.key, label: `${p.target_label}: ${f.label}`, path_label: p.path_label, data_type: f.data_type })}
                        className={`flex w-full items-center gap-2 rounded px-1.5 py-0.5 text-left text-xs ${chosen ? "bg-emerald-500/15 text-emerald-200" : "text-slate-300 hover:bg-slate-800"}`}>
                        <span className="min-w-0 flex-1 truncate">{f.label}</span>
                        <span className="text-[9px] text-slate-500">{f.data_type}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
        {shown.length === 0 && <p className="text-[11px] text-slate-500">No related field matches.</p>}
      </div>
      <p className="text-[10px] text-slate-500">Read-only on the page and always current - change it on the record it comes from.</p>
    </div>
  );
}
