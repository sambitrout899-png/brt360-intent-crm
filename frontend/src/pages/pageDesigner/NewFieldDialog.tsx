import { useMemo, useState } from "react";
import JoinedFieldPicker, { type JoinChoice } from "../../components/pages/JoinedFieldPicker";
import { Modal } from "../../components/ui/Overlay";
import type { Relation } from "./studioApi";
import { GHOST, INPUT, LABEL, PRIMARY, TYPE, TypeIcon } from "./kit";

type Kind = "typed" | "link" | "joined" | "list";

/** What the dialog asks the studio to make. */
export type NewFieldSpec =
  | { kind: "list"; relation: Relation; columns: string[] }
  | {
      kind: "field"; section: string; mandatory: boolean; readonly: boolean;
      body: {
        label: string; key?: string; data_type: string; values?: string[]; help?: string;
        max_length?: number; char_type?: string; min_value?: number; max_value?: number; via?: string[]; source_field?: string;
      };
    };

const KINDS: { kind: Kind; icon: string; title: string; text: string }[] = [
  { kind: "typed", icon: "Aa", title: "Typed in by users", text: "New data people enter: text, number, date, a dropdown, yes / no, email, phone…" },
  { kind: "link", icon: "🔗", title: "Link to a record", text: "Points to one record of another type (a contact, a site, a custom record) - users pick it." },
  { kind: "joined", icon: "⤴", title: "From a related record", text: "Shows a field of the parent, grandparent or great-grandparent - read-only, always current." },
  { kind: "list", icon: "☰", title: "List of related records", text: "A table of the record's children or linked records (its quotes, orders, contacts…)." },
];
const TYPED = ["text", "textarea", "number", "date", "picklist", "boolean", "email", "phone"] as const;
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 60);

/** + New field: first what kind of field (typed in, a link, from a related record, a list), then its type and rules. */
export default function NewFieldDialog({ entityLabel, sections, defaultSection, lookupTargets, relations, entityType, onCancel, onCreate }: {
  entityLabel: string; sections: string[]; defaultSection: string; lookupTargets: { value: string; label: string }[];
  relations: Relation[]; entityType: string; onCancel: () => void; onCreate: (spec: NewFieldSpec) => Promise<string | null>;
}) {
  const [kind, setKind] = useState<Kind | null>(null);
  const [label, setLabel] = useState("");
  const [labelTouched, setLabelTouched] = useState(false);
  const [dataType, setDataType] = useState<string>("text");
  const [choices, setChoices] = useState("");
  const [maxLength, setMaxLength] = useState("");
  const [charType, setCharType] = useState("");
  const [minValue, setMinValue] = useState("");
  const [maxValue, setMaxValue] = useState("");
  const [target, setTarget] = useState("");
  const [join, setJoin] = useState<JoinChoice | null>(null);
  const [relation, setRelation] = useState<string>("");
  const [columns, setColumns] = useState<string[]>([]);
  const [section, setSection] = useState(defaultSection || sections[0] || "Details");
  const [newSection, setNewSection] = useState("");
  const [mandatory, setMandatory] = useState(false);
  const [readonly, setReadonly] = useState(false);
  const [help, setHelp] = useState("");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const rel = useMemo(() => relations.find((r) => r.key === relation) ?? null, [relations, relation]);
  const placeIn = section === "__new" ? newSection.trim() : section;
  const ready = kind === "list" ? !!rel
    : !!label.trim() && !!placeIn && (kind !== "typed" || dataType !== "picklist" || !!choices.trim()) && (kind !== "link" || !!target) && (kind !== "joined" || !!join);

  const submit = async () => {
    if (!kind || !ready) return;
    setBusy(true);
    setProblem("");
    const num = (v: string) => (v.trim() === "" || Number.isNaN(Number(v)) ? undefined : Number(v));
    let spec: NewFieldSpec;
    if (kind === "list") spec = { kind: "list", relation: rel!, columns };
    else {
      const body: Extract<NewFieldSpec, { kind: "field" }>["body"] = { label: label.trim(), key: slug(label), data_type: "text", help: help.trim() || undefined };
      if (kind === "typed") {
        body.data_type = dataType;
        if (dataType === "picklist") body.values = choices.split(",").map((v) => v.trim()).filter(Boolean);
        if (["text", "textarea"].includes(dataType)) Object.assign(body, { max_length: num(maxLength), char_type: charType || undefined });
        if (dataType === "number") Object.assign(body, { min_value: num(minValue), max_value: num(maxValue) });
      } else if (kind === "link") Object.assign(body, { data_type: "lookup", values: [target] });
      else Object.assign(body, { data_type: "joined", via: join!.via, source_field: join!.field });
      spec = { kind: "field", section: placeIn, mandatory: kind !== "joined" && mandatory, readonly: kind === "joined" || readonly, body };
    }
    const err = await onCreate(spec);
    setBusy(false);
    if (err) setProblem(err);
  };

  const footer = (
    <>
      {kind && <button type="button" className={`${GHOST} mr-auto`} onClick={() => (setKind(null), setProblem(""))}>← Kind of field</button>}
      <button type="button" className={GHOST} onClick={onCancel}>Cancel</button>
      <button type="button" className={PRIMARY} disabled={!kind || !ready || busy} onClick={submit}>
        {busy ? "Creating…" : kind === "list" ? "Add the list" : "Create the field"}
      </button>
    </>
  );

  return (
    <Modal size="lg" stacked title="New field" subtitle={`On the ${entityLabel} - fields are shared by every page of the record; where it sits is part of this page's draft.`}
      onClose={onCancel} busy={busy} footer={footer}>
      {!kind ? (
        <div className="grid gap-2 sm:grid-cols-2">
          {KINDS.map((k) => (
            <button key={k.kind} type="button" onClick={() => setKind(k.kind)} disabled={k.kind === "list" && relations.length === 0}
              className="flex items-start gap-3 rounded-xl border border-slate-700 p-3 text-left hover:border-sky-500 hover:bg-sky-500/5 disabled:opacity-40">
              <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-800 text-base">{k.icon}</span>
              <span><span className="block text-sm font-semibold text-slate-100">{k.title}</span><span className="block text-xs text-slate-400">{k.text}</span></span>
            </button>
          ))}
        </div>
      ) : (
        <div className="space-y-3">
          {kind === "typed" && (
            <div>
              <label className={LABEL}>Data type</label>
              <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-4">
                {TYPED.map((t) => (
                  <button key={t} type="button" onClick={() => setDataType(t)}
                    className={`flex items-center gap-2 rounded-lg border px-2 py-1.5 text-xs ${dataType === t ? "border-sky-500 bg-sky-500/10 text-sky-200" : "border-slate-700 text-slate-300 hover:border-slate-500"}`}>
                    <TypeIcon type={t} />{TYPE[t]?.label ?? t}
                  </button>
                ))}
              </div>
            </div>
          )}
          {kind === "link" && (
            <div>
              <label className={LABEL}>Points to</label>
              <select value={target} onChange={(e) => (setTarget(e.target.value), !labelTouched && setLabel(lookupTargets.find((t) => t.value === e.target.value)?.label ?? ""))} className={INPUT}>
                <option value="">Choose the record type…</option>
                {lookupTargets.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
              </select>
              <p className="mt-1 text-[11px] text-slate-500">Users pick the record on each {entityLabel.toLowerCase()} - fields joined through this link are empty until they do.</p>
            </div>
          )}
          {kind === "joined" && (
            <div>
              <label className={LABEL}>Which related record, and which of its fields</label>
              <JoinedFieldPicker entityType={entityType} value={join} onChange={(j) => (setJoin(j), !labelTouched && setLabel(j.label))} />
            </div>
          )}
          {kind === "list" && (
            <div className="space-y-2">
              <div>
                <label className={LABEL}>Related records</label>
                <select value={relation} onChange={(e) => {
                  setRelation(e.target.value);
                  const r = relations.find((x) => x.key === e.target.value);
                  setColumns(r ? r.fields.filter((x) => !["brt_id", "number"].includes(x.key)).slice(0, 3).map((x) => x.key) : []);
                }} className={INPUT}>
                  <option value="">Choose…</option>
                  {relations.map((r) => <option key={r.key} value={r.key}>{r.label} ({r.cardinality})</option>)}
                </select>
              </div>
              {rel && (
                <div>
                  <label className={LABEL}>Columns</label>
                  <div className="grid max-h-48 grid-cols-2 gap-1 overflow-y-auto sm:grid-cols-3">
                    {rel.fields.map((f) => (
                      <label key={f.key} className="flex items-center gap-1.5 text-xs text-slate-300">
                        <input type="checkbox" checked={columns.includes(f.key)}
                          onChange={(e) => setColumns((c) => (e.target.checked ? [...c, f.key] : c.filter((x) => x !== f.key)))} />{f.label}
                      </label>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {kind !== "list" && (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <div>
                  <label className={LABEL}>Field name</label>
                  <input autoFocus={kind === "typed"} value={label} onChange={(e) => (setLabel(e.target.value), setLabelTouched(!!e.target.value.trim()))} className={INPUT} placeholder="e.g. Customer No" />
                  {label.trim() && <p className="mt-0.5 text-[10px] text-slate-500">key: <span className="font-mono">{slug(label)}</span></p>}
                </div>
                <div>
                  <label className={LABEL}>Section</label>
                  <select value={section} onChange={(e) => setSection(e.target.value)} className={INPUT}>
                    {sections.map((s) => <option key={s} value={s}>{s}</option>)}
                    <option value="__new">+ A new section…</option>
                  </select>
                  {section === "__new" && <input value={newSection} onChange={(e) => setNewSection(e.target.value)} placeholder="New section name" className={`${INPUT} mt-1`} />}
                </div>
              </div>
              {kind === "typed" && dataType === "picklist" && (
                <div><label className={LABEL}>Choices</label><input value={choices} onChange={(e) => setChoices(e.target.value)} placeholder="Gold, Silver, Bronze" className={INPUT} /></div>
              )}
              {kind === "typed" && ["text", "textarea"].includes(dataType) && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div><label className={LABEL}>Longest allowed (characters)</label><input value={maxLength} onChange={(e) => setMaxLength(e.target.value.replace(/\D/g, ""))} placeholder="no limit" className={INPUT} /></div>
                  <div>
                    <label className={LABEL}>Characters allowed</label>
                    <select value={charType} onChange={(e) => setCharType(e.target.value)} className={INPUT}>
                      <option value="">Anything</option><option value="letters">Letters only</option><option value="digits">Digits only</option><option value="alphanumeric">Letters and digits</option>
                    </select>
                  </div>
                </div>
              )}
              {kind === "typed" && dataType === "number" && (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div><label className={LABEL}>At least</label><input value={minValue} onChange={(e) => setMinValue(e.target.value)} placeholder="no minimum" className={INPUT} /></div>
                  <div><label className={LABEL}>At most</label><input value={maxValue} onChange={(e) => setMaxValue(e.target.value)} placeholder="no maximum" className={INPUT} /></div>
                </div>
              )}
              <div><label className={LABEL}>Help text</label><input value={help} onChange={(e) => setHelp(e.target.value)} placeholder="Shown under the field" className={INPUT} /></div>
              {kind !== "joined" ? (
                <div className="flex flex-wrap gap-4 text-xs text-slate-300">
                  <label className="flex items-center gap-2"><input type="checkbox" checked={mandatory} onChange={(e) => setMandatory(e.target.checked)} /> Mandatory on this page</label>
                  <label className="flex items-center gap-2"><input type="checkbox" checked={readonly} onChange={(e) => setReadonly(e.target.checked)} /> Read-only on this page</label>
                </div>
              ) : <p className="text-[11px] text-slate-500">Read-only: its value is the related record's, read live each time.</p>}
            </>
          )}
          {problem && <p className="rounded-md border border-red-500/40 bg-red-500/10 px-2.5 py-1.5 text-xs text-red-300">{problem}</p>}
        </div>
      )}
    </Modal>
  );
}
