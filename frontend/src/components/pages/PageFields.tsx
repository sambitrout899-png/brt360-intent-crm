import { useEffect, useMemo, useState } from "react";
import { pageForm, relatedRows, type FormField, type PageForm, type RelatedRows } from "../../api/client";
import type { PageProblems } from "../../api/types";
import { useWorkspace } from "../../workspace";
import { INPUT_CLS } from "../intent/intentUi";
import { checkForm } from "./pageRules";

/** One field of a designed page. */
export function PageFieldControl({ field, value, onChange, problems }: { field: FormField; value: unknown; onChange: (v: unknown) => void; problems?: string[] }) {
  const text = value === null || value === undefined ? "" : String(value);
  const bad = problems && problems.length > 0;
  const cls = `${INPUT_CLS} ${bad ? "!border-red-500/70" : ""}`;
  let control;
  if (field.type === "picklist") {
    control =
      field.values.length <= 4 ? (
        <div className="flex flex-wrap gap-1.5">
          {field.values.map((v) => (
            <button
              key={v}
              type="button"
              disabled={field.readonly}
              onClick={() => onChange(text === v && !field.mandatory ? "" : v)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-semibold ${text === v ? "border-sky-500 bg-sky-500/20 text-sky-200" : "border-slate-700 text-slate-300 hover:border-slate-500"}`}
            >
              {v}
            </button>
          ))}
        </div>
      ) : (
        <select disabled={field.readonly} value={text} onChange={(e) => onChange(e.target.value)} className={cls}>
          <option value="">Choose…</option>
          {field.values.map((v) => (
            <option key={v} value={v}>
              {v}
            </option>
          ))}
        </select>
      );
  } else if (field.type === "boolean") {
    control = (
      <div className="flex gap-1.5">
        {["true", "false"].map((v) => (
          <button
            key={v}
            type="button"
            disabled={field.readonly}
            onClick={() => onChange(text === v ? "" : v)}
            className={`rounded-lg border px-3 py-1 text-xs font-semibold ${text === v ? "border-sky-500 bg-sky-500/20 text-sky-200" : "border-slate-700 text-slate-300"}`}
          >
            {v === "true" ? "Yes" : "No"}
          </button>
        ))}
      </div>
    );
  } else if (field.type === "textarea") {
    control = <textarea rows={2} readOnly={field.readonly} value={text} onChange={(e) => onChange(e.target.value)} className={`${cls} resize-y`} />;
  } else {
    const type = field.type === "date" ? "date" : field.type === "number" ? "number" : field.type === "email" ? "email" : field.type === "phone" ? "tel" : "text";
    control = <input type={type} readOnly={field.readonly} value={text} onChange={(e) => onChange(e.target.value)} className={cls} />;
  }
  return (
    <label className="block space-y-1">
      <span className="text-xs font-semibold text-slate-300">
        {field.label}
        {field.mandatory && <span className="text-sky-400"> *</span>}
        {field.readonly && <span className="ml-1 text-[10px] text-slate-500">read-only</span>}
      </span>
      {control}
      {bad ? <span className="block text-[11px] text-red-400">{problems!.join(" · ")}</span> : field.help && <span className="block text-[11px] text-slate-500">{field.help}</span>}
    </label>
  );
}

const BUTTON_STYLE: Record<string, string> = {
  primary: "bg-sky-600 text-white hover:bg-sky-500",
  danger: "border border-red-500/50 text-red-300 hover:bg-red-500/10",
  default: "border border-slate-600 text-slate-200 hover:border-sky-500 hover:text-sky-300",
};

/** A button the Page Designer put on the page: opens its intent (or Flow
 * Studio flow) prefilled with the record - hidden when the user may not run it. */
export function PageButton({ field, record }: { field: FormField; record?: { entityType: string; id: number } | null }) {
  const { runIntent, canRun } = useWorkspace();
  if (!field.intent || !canRun(field.intent)) return null;
  const entities = record ? { entity_type: record.entityType, entity_id: record.id, [`${record.entityType}_id`]: record.id } : {};
  return (
    <button type="button" onClick={() => runIntent(field.intent!, entities)}
      className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${BUTTON_STYLE[field.style ?? "default"] ?? BUTTON_STYLE.default}`}>
      {field.label}
    </button>
  );
}

/** A designed page rendered as a form: its sections, mandatory marks and
 * live checks, plus its buttons and text. `skip` = fields the surrounding
 * form already asks for; `record` = the record the page shows (buttons act on it). */
export function PageFormView({
  form,
  values,
  onChange,
  skip = [],
  record,
  extra,
}: {
  form: PageForm;
  values: Record<string, unknown>;
  onChange: (key: string, value: unknown) => void;
  skip?: string[];
  record?: { entityType: string; id: number } | null;
  /** what the server found (the form's pre-check, a refused save) - placed under the field it is about */
  extra?: PageProblems;
}) {
  const problems = useMemo(() => placeProblems(form, checkForm(form, values), extra, skip), [form, values, extra, skip]);
  const general = problems[""] ?? [];
  // sections given a tab are shown on that tab; the others always show, above the tabs
  const tabs = useMemo(() => [...new Set(form.sections.map((s) => s.tab).filter(Boolean) as string[])], [form.sections]);
  const [tab, setTab] = useState<string>("");
  const current = tabs.includes(tab) ? tab : tabs[0] ?? "";
  // a tab holding a field with a problem shows that it does
  const tabWithProblem = (t: string) => form.sections.some((s) => s.tab === t && s.fields.some((f) => (problems[f.key]?.length ?? 0) > 0));
  const section = (s: PageForm["sections"][number]) => {
    const fields = s.fields.filter((f) => !skip.includes(f.key));
    if (!fields.length) return null;
    const buttons = fields.filter((f) => f.kind === "button");
    const cols = s.columns === 1 ? "" : s.columns === 3 ? "sm:grid-cols-2 lg:grid-cols-3" : "sm:grid-cols-2";
    const full = s.columns === 1 ? "" : s.columns === 3 ? "sm:col-span-2 lg:col-span-3" : "sm:col-span-2";
    const body = (
      <div className={`grid gap-3 ${cols}`}>
        {fields.filter((f) => f.kind !== "button").map((f) =>
          f.kind === "text" ? (
            <p key={f.key} className={`whitespace-pre-line rounded-lg bg-slate-800/40 px-3 py-2 text-xs text-slate-300 ${full}`}>{f.text}</p>
          ) : f.kind === "related" ? (
            <div key={f.key} className={full}><RelatedList field={f} record={record ?? null} /></div>
          ) : (
            <div key={f.key} className={f.span === "full" ? full : ""} data-problem={problems[f.key]?.length ? "true" : undefined}>
              <PageFieldControl field={f} value={values[f.key]} problems={problems[f.key]} onChange={(v) => onChange(f.key, v)} />
            </div>
          )
        )}
        {buttons.length > 0 && record !== undefined && (
          <div className={`flex flex-wrap gap-2 ${full}`}>
            {buttons.map((b) => <PageButton key={b.key} field={b} record={record} />)}
          </div>
        )}
      </div>
    );
    if (s.collapsed) {
      return (
        <details key={s.title} className="rounded-xl border border-slate-800 bg-slate-950/40 p-3">
          <summary className="cursor-pointer text-[11px] font-bold uppercase tracking-wide text-slate-400">{s.title}</summary>
          <div className="mt-3">{body}</div>
        </details>
      );
    }
    return (
      <fieldset key={s.title} className="rounded-xl border border-slate-800 bg-slate-950/40 p-3">
        <legend className="px-1 text-[11px] font-bold uppercase tracking-wide text-slate-400">{s.title}</legend>
        {body}
      </fieldset>
    );
  };
  return (
    <div className="space-y-3">
      {general.length > 0 && (
        <div className="rounded-lg border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300" role="alert" data-problem="true">
          {general.map((p) => <p key={p}>⚠ {p}</p>)}
        </div>
      )}
      {form.sections.filter((s) => !s.tab).map(section)}
      {tabs.length > 0 && (
        <div className="space-y-3">
          <div className="thin-scroll flex gap-1 overflow-x-auto border-b border-slate-800" role="tablist">
            {tabs.map((t) => (
              <button key={t} type="button" role="tab" aria-selected={t === current} onClick={() => setTab(t)}
                className={`-mb-px shrink-0 border-b-2 px-3 py-1.5 text-xs font-semibold ${t === current ? "border-sky-500 text-sky-200" : "border-transparent text-slate-400 hover:text-slate-200"}`}>
                {t}{tabWithProblem(t) && <span className="ml-1 text-red-400">•</span>}
              </button>
            ))}
          </div>
          {form.sections.filter((s) => s.tab === current).map(section)}
        </div>
      )}
    </div>
  );
}

function shownValue(f: FormField): string {
  const v = f.value;
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean" || v === "true" || v === "false") return String(v) === "true" ? "Yes" : "No";
  if (Array.isArray(v)) return v.join(", ") || "—";
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

/** A record shown as its published page - the sections, names, order, tabs and columns the Page Designer set, fields
 * from related records (joined) with their live values, related-record lists and notes. Read-only. */
export function PageReadView({ form, record }: { form: PageForm; record: { entityType: string; id: number } }) {
  const tabs = useMemo(() => [...new Set(form.sections.map((s) => s.tab).filter(Boolean) as string[])], [form.sections]);
  const [tab, setTab] = useState("");
  const current = tabs.includes(tab) ? tab : tabs[0] ?? "";
  const section = (s: PageForm["sections"][number]) => {
    const fields = s.fields.filter((f) => f.kind !== "button");
    if (!fields.length) return null;
    const cols = s.columns === 1 ? "" : s.columns === 3 ? "sm:grid-cols-2 lg:grid-cols-3" : "sm:grid-cols-2";
    const full = s.columns === 1 ? "" : s.columns === 3 ? "sm:col-span-2 lg:col-span-3" : "sm:col-span-2";
    const body = (
      <div className={`grid gap-x-4 gap-y-2 ${cols}`}>
        {fields.map((f) =>
          f.kind === "text" ? (
            <p key={f.key} className={`whitespace-pre-line rounded-lg bg-slate-800/40 px-3 py-2 text-xs text-slate-300 ${full}`}>{f.text}</p>
          ) : f.kind === "related" ? (
            <div key={f.key} className={full}><RelatedList field={f} record={record} /></div>
          ) : (
            <div key={f.key} className={`min-w-0 ${f.span === "full" ? full : ""}`}>
              <p className="text-[11px] text-slate-500" title={f.help || undefined}>{f.label}</p>
              <p className={`break-words text-sm ${shownValue(f) === "—" ? "text-slate-600" : "text-slate-200"}`}>{shownValue(f)}</p>
            </div>
          ),
        )}
      </div>
    );
    return s.collapsed ? (
      <details key={s.title} className="rounded-lg border border-slate-800 p-3">
        <summary className="cursor-pointer text-[11px] font-bold uppercase tracking-wide text-slate-400">{s.title}</summary>
        <div className="mt-2">{body}</div>
      </details>
    ) : (
      <section key={s.title} className="rounded-lg border border-slate-800 p-3">
        <h4 className="mb-2 text-[11px] font-bold uppercase tracking-wide text-slate-400">{s.title}</h4>
        {body}
      </section>
    );
  };
  return (
    <div className="space-y-2">
      {form.sections.filter((s) => !s.tab).map(section)}
      {tabs.length > 0 && (
        <div className="space-y-2">
          <div className="thin-scroll flex gap-1 overflow-x-auto border-b border-slate-800" role="tablist">
            {tabs.map((t) => (
              <button key={t} type="button" role="tab" aria-selected={t === current} onClick={() => setTab(t)}
                className={`-mb-px shrink-0 border-b-2 px-3 py-1.5 text-xs font-semibold ${t === current ? "border-sky-500 text-sky-200" : "border-transparent text-slate-400 hover:text-slate-200"}`}>{t}</button>
            ))}
          </div>
          {form.sections.filter((s) => s.tab === current).map(section)}
        </div>
      )}
    </div>
  );
}

/** A list of related records on a record's page (a customer's orders, a site's surveys) - read when the record is open. */
export function RelatedList({ field, record }: { field: FormField; record: { entityType: string; id: number } | null }) {
  const [data, setData] = useState<RelatedRows | null>(null);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    if (!record || !field.relation) return;
    let live = true;
    relatedRows(record.entityType, record.id, field.relation, field.columns ?? [], field.limit ?? 10)
      .then((d) => live && setData(d))
      .catch(() => live && setProblem("Could not read the related records"));
    return () => {
      live = false;
    };
  }, [record?.entityType, record?.id, field.relation, (field.columns ?? []).join(","), field.limit]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="rounded-lg border border-slate-800">
      <div className="flex items-center gap-2 border-b border-slate-800 px-3 py-1.5">
        <span className="text-xs font-semibold text-slate-200">{field.label || data?.label || "Related records"}</span>
        {data && <span className="rounded-full bg-slate-800 px-1.5 text-[10px] text-slate-400">{data.total}</span>}
      </div>
      {!record ? (
        <p className="px-3 py-2 text-[11px] text-slate-500">The related records show here when a record is open{field.columns?.length ? ` - columns: ${field.columns.join(", ")}` : ""}.</p>
      ) : problem ? (
        <p className="px-3 py-2 text-[11px] text-red-300">{problem}</p>
      ) : !data ? (
        <p className="px-3 py-2 text-[11px] text-slate-500">Loading…</p>
      ) : data.rows.length === 0 ? (
        <p className="px-3 py-2 text-[11px] text-slate-500">None yet.</p>
      ) : (
        <div className="thin-scroll overflow-x-auto">
          <table className="w-full min-w-[420px] text-left text-xs">
            <thead className="text-[10px] uppercase tracking-wider text-slate-500">
              <tr><th className="px-3 py-1">{data.entity_label}</th>{data.columns.map((c) => <th key={c.key} className="px-2 py-1">{c.label}</th>)}</tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {data.rows.map((r) => (
                <tr key={r.id}>
                  <td className="px-3 py-1.5 text-slate-200">{r.title}</td>
                  {data.columns.map((c) => <td key={c.key} className="px-2 py-1.5 text-slate-300">{r.values[c.key] === null || r.values[c.key] === undefined ? "—" : String(r.values[c.key])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
          {data.total > data.rows.length && <p className="px-3 py-1 text-[10px] text-slate-500">{data.rows.length} of {data.total} shown</p>}
        </div>
      )}
    </div>
  );
}

/** The page's own checks per field, plus what the server found: by field key, or - a message such as "ID proof
 * number must be 12 digits" - under the field whose label it names. A field the page already flags keeps the page's
 * words (the server's would say the same twice). What names no field shows at the top of the page, not the bottom. */
function placeProblems(form: PageForm, own: Record<string, string[]>, extra: PageProblems | undefined, skip: string[]): Record<string, string[]> {
  const out: Record<string, string[]> = { ...own };
  const fields = form.sections.flatMap((s) => s.fields).filter((f) => f.kind !== "button" && f.kind !== "text" && f.kind !== "related" && !skip.includes(f.key));
  const keys = new Set(fields.map((f) => f.key));
  const add = (key: string, msg: string) => {
    if (key && (own[key]?.length ?? 0) > 0) return;
    if (!(out[key] ?? []).includes(msg)) out[key] = [...(out[key] ?? []), msg];
  };
  for (const [key, messages] of Object.entries(extra?.byKey ?? {})) for (const m of messages) add(keys.has(key) ? key : "", m);
  // longest label first: "ID proof number" before "ID proof"
  const byLabel = [...fields].sort((a, b) => b.label.length - a.label.length);
  for (const m of extra?.loose ?? []) {
    const lower = m.toLowerCase();
    const hit = byLabel.find((f) => f.label && lower.includes(f.label.toLowerCase()));
    add(hit ? hit.key : "", m);
  }
  return out;
}

/** The "details" field of an intent form: the page the Page Designer set up
 * for this record type and segment. Its value is {field: value}. */
export default function PageDetailsInput({
  entity,
  segment,
  partyId,
  value,
  outer,
  onChange,
  problems,
  hide = [],
}: {
  entity: string;
  segment: string | null;
  partyId?: number | null;
  value: unknown;
  outer: Record<string, unknown>;
  onChange: (v: Record<string, unknown>) => void;
  /** the server's problems with the page's fields - each shown under its field */
  problems?: PageProblems;
  /** fields of the page left off here - they don't apply (e.g. installation details for a mobile-only order) */
  hide?: string[];
}) {
  const [form, setForm] = useState<PageForm | null>(null);
  const [error, setError] = useState("");
  const details = (value && typeof value === "object" && !Array.isArray(value) ? value : {}) as Record<string, unknown>;

  useEffect(() => {
    let live = true;
    pageForm(entity, { segment, partyId })
      .then((f) => live && (setForm(f), setError("")))
      .catch(() => live && setError("Could not load the page."));
    return () => {
      live = false;
    };
  }, [entity, segment, partyId]);

  // A page given to the user's role: the server checks the values against that page, and runs its after-save flow.
  const pageKey = form && !form.is_default ? form.page_key : null;
  useEffect(() => {
    if (pageKey && details._page_key !== pageKey) onChange({ ...details, _page_key: pageKey });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageKey]);

  if (error) return <p className="text-xs text-red-400">{error}</p>;
  if (!form) return <p className="text-xs text-slate-500">Loading the {segment ?? ""} page…</p>;
  // name / email / phone / segment / source / region are asked by the form itself
  const asked = Object.keys(outer).filter((k) => k !== "details");
  const merged = { ...details, ...Object.fromEntries(asked.map((k) => [k, outer[k]])) };
  return (
    <div className="space-y-2">
      <p className="text-[11px] text-slate-500">
        {form.name}
        {form.segment || entity !== "party" ? "" : " - pick the type above to see its own fields"}
      </p>
      <PageFormView
        form={form}
        values={merged}
        skip={[...asked, ...hide]}
        extra={problems}
        onChange={(key, v) => {
          const next = { ...details };
          if (v === "" || v === null) delete next[key];
          else next[key] = v;
          onChange(next);
        }}
      />
    </div>
  );
}
