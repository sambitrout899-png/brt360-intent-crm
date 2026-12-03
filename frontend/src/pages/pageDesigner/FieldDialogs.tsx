import { useEffect, useState } from "react";
import { deletePageField, pageFieldImpact, updatePageField, type CatalogField, type FieldImpact } from "../../api/client";
import JoinedFieldPicker, { type JoinChoice } from "../../components/pages/JoinedFieldPicker";
import { Modal } from "../../components/ui/Overlay";
import { GHOST, PRIMARY } from "./kit";

const clean = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Delete a custom field: first what it takes with it (pages, lists, joined fields, values, rules, flows), then the
 *  admin agrees - only then is it deleted and taken off everywhere. */
export function DeleteFieldDialog({ field, onCancel, onDeleted }: {
  field: CatalogField; onCancel: () => void; onDeleted: (impact: FieldImpact) => void;
}) {
  const [impact, setImpact] = useState<FieldImpact | null>(null);
  const [problem, setProblem] = useState("");
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!field.id) return;
    pageFieldImpact(field.id).then(setImpact).catch((e) => setProblem(clean(e)));
  }, [field.id]);

  const remove = async () => {
    if (!field.id || !agree) return;
    setBusy(true);
    setProblem("");
    try {
      onDeleted(await deletePageField(field.id));
    } catch (e) {
      setProblem(clean(e));
      setBusy(false);
    }
  };

  const footer = (
    <>
      <button type="button" className={GHOST} onClick={onCancel}>Keep the field</button>
      <button type="button" disabled={!impact || !!impact.blocked || !agree || busy} onClick={remove}
        className="rounded-md bg-red-600 px-3 py-1.5 text-sm font-semibold text-white hover:bg-red-500 disabled:opacity-40">
        {busy ? "Deleting…" : "Delete the field"}
      </button>
    </>
  );

  return (
    <Modal size="md" stacked title={`Delete "${field.label}"?`} subtitle="Fields are shared by every page of the record - this goes everywhere it is used."
      onClose={onCancel} busy={busy} footer={footer}>
      {!impact && !problem && <p className="text-sm text-slate-400">Checking where the field is used…</p>}
      {impact?.blocked && <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-sm text-amber-200">{impact.blocked}</p>}
      {impact && !impact.blocked && (
        <div className="space-y-3 text-sm">
          <div className="rounded-md border border-red-500/40 bg-red-500/10 px-3 py-2 text-red-200">
            <p className="font-semibold">⚠ This can't be undone.</p>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs">
              {impact.warnings.length ? impact.warnings.map((w) => <li key={w}>{w}</li>) : <li>It is not used on any page, rule or record yet.</li>}
            </ul>
          </div>
          {impact.pages.length > 0 && (
            <div>
              <p className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-500">Taken off these pages</p>
              <ul className="space-y-1">
                {impact.pages.map((p) => (
                  <li key={`${p.page_key}-${p.where}`} className="rounded border border-slate-800 px-2 py-1 text-xs text-slate-300">
                    <b className="text-slate-100">{p.name}</b>
                    <span className={`ml-1.5 rounded px-1 text-[9px] uppercase ${p.where === "live" ? "bg-emerald-500/15 text-emerald-300" : "bg-slate-700 text-slate-300"}`}>{p.where}</span>
                    <span className="block text-slate-500">{[...new Set(p.removed)].join(", ")}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <label className="flex items-start gap-2 rounded-md border border-slate-700 px-3 py-2 text-xs text-slate-200">
            <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5" />
            <span>I understand: delete <b>{impact.field.label}</b>{impact.joined.length ? ` and the ${impact.joined.length} field(s) shown from it` : ""}, its values, and take it off the pages above.</span>
          </label>
        </div>
      )}
      {problem && <p className="mt-2 text-xs text-red-300">{problem}</p>}
    </Modal>
  );
}

/** Change where a joined field comes from - pick another parent / grandparent path or field; every page shows the new value. */
export function JoinPathDialog({ field, entityType, onCancel, onSaved }: {
  field: CatalogField; entityType: string; onCancel: () => void; onSaved: (f: CatalogField) => void;
}) {
  const [choice, setChoice] = useState<JoinChoice | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const save = async () => {
    if (!field.id || !choice) return;
    setBusy(true);
    setProblem("");
    try {
      onSaved(await updatePageField(field.id, { via: choice.via, source_field: choice.field }));
    } catch (e) {
      setProblem(clean(e));
      setBusy(false);
    }
  };

  return (
    <Modal size="md" stacked title={`Where "${field.label}" comes from`} onClose={onCancel} busy={busy}
      subtitle={`Now: ${field.joined?.path_label ?? "?"} → ${field.joined?.source_label ?? "?"}. Pick the record and field to show instead.`}
      footer={<>
        <button type="button" className={GHOST} onClick={onCancel}>Cancel</button>
        <button type="button" className={PRIMARY} disabled={!choice || busy} onClick={save}>{busy ? "Saving…" : "Use this"}</button>
      </>}>
      <JoinedFieldPicker entityType={entityType} value={choice} onChange={setChoice} />
      {problem && <p className="mt-2 text-xs text-red-300">{problem}</p>}
    </Modal>
  );
}
