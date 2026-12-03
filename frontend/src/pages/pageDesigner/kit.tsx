import { Component, useState, type ReactNode } from "react";
import {
  compilePageRule, deletePageRule, isElement, savePageRule, togglePageRule,
  type CatalogField, type DesignedPage, type PageForm, type PageLayout, type PageRule,
} from "../../api/client";
import { Drawer } from "../../components/ui/Overlay";

// ------------------------------------------------------------------ look & feel (the Page Designer studio)

export const INPUT = "w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-slate-100 outline-none transition focus:border-sky-500 focus:ring-1 focus:ring-sky-500/40";
export const LABEL = "mb-1 block text-[11px] font-medium uppercase tracking-wide text-slate-500";
export const GHOST = "rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:bg-slate-800 hover:text-white disabled:opacity-30 disabled:hover:bg-transparent";
export const PRIMARY = "rounded-md bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-sky-500 disabled:opacity-40";
export const OUTLINE = "rounded-md border border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-300 transition hover:border-sky-500 hover:text-sky-300 disabled:opacity-40";
export const TYPE: Record<string, { icon: string; label: string; mock: string }> = {
  text: { icon: "Aa", label: "Text", mock: "" },
  textarea: { icon: "¶", label: "Long text", mock: "" },
  number: { icon: "#", label: "Number", mock: "0" },
  boolean: { icon: "◐", label: "Yes / No", mock: "" },
  date: { icon: "▦", label: "Date", mock: "dd / mm / yyyy" },
  picklist: { icon: "▾", label: "Dropdown", mock: "Select…" },
  email: { icon: "@", label: "Email", mock: "name@company.com" },
  phone: { icon: "☏", label: "Phone", mock: "+91 …" },
  lookup: { icon: "🔗", label: "Link to a record", mock: "Search…" },
  joined: { icon: "⤴", label: "From a related record", mock: "" },
};
export const ENTITY_ICON: Record<string, string> = {
  party: "👤", lead: "🌱", opportunity: "💼", quote: "🧾", order: "📦", contact: "📇", billing_profile: "💳", address: "📍",
  premise: "🏢", ticket: "🎫", work_order: "🛠", asset: "📡", training_program: "🎓",
};
export const iconOf = (entity: string) => ENTITY_ICON[entity] ?? (entity.startsWith("x_") ? "🧩" : "📄");
export const clone = <T,>(v: T): T => JSON.parse(JSON.stringify(v)) as T;

/** A studio panel that fails shows what went wrong and a way back - it never takes the whole studio (and its draft) down. */
export class PanelGuard extends Component<{ name: string; resetKey?: unknown; children: ReactNode }, { error: Error | null; key: unknown }> {
  state: { error: Error | null; key: unknown } = { error: null, key: this.props.resetKey };
  static getDerivedStateFromProps(props: { resetKey?: unknown }, state: { error: Error | null; key: unknown }) {
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null;
  }
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidCatch(error: Error) {
    console.error(`[PageStudio] ${this.props.name} failed`, error);
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="m-3 space-y-2 rounded-lg border border-red-500/30 bg-red-500/5 p-3 text-xs text-red-200">
        <p className="font-semibold">The {this.props.name} hit a problem - your draft is safe.</p>
        <p className="break-words text-red-300/80">{String(this.state.error.message || this.state.error)}</p>
        <button type="button" onClick={() => this.setState({ error: null })} className="rounded-md border border-red-500/40 px-2.5 py-1 hover:bg-red-500/10">Try again</button>
      </div>
    );
  }
}
export const clean = (e: unknown) => String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1");

export function Switch({ on, onChange, label, hint, disabled }: { on: boolean; onChange: (v: boolean) => void; label: string; hint?: string; disabled?: boolean }) {
  return (
    <button type="button" disabled={disabled} onClick={() => onChange(!on)} className="flex w-full items-center gap-3 rounded-md px-1 py-1.5 text-left hover:bg-slate-800/50 disabled:opacity-40">
      <span className={`relative h-5 w-9 shrink-0 rounded-full transition ${on ? "bg-sky-500" : "bg-slate-700"}`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-white shadow transition-all ${on ? "left-[18px]" : "left-0.5"}`} />
      </span>
      <span className="min-w-0">
        <span className="block text-sm text-slate-200">{label}</span>
        {hint && <span className="block text-[11px] text-slate-500">{hint}</span>}
      </span>
    </button>
  );
}

export function TypeIcon({ type }: { type: string }) {
  return <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded bg-slate-800 font-mono text-[11px] text-slate-300">{TYPE[type]?.icon ?? "?"}</span>;
}

/** What a field looks like on the canvas - the real control, inert. */
export function MockControl({ field }: { field: CatalogField }) {
  if (field.data_type === "boolean")
    return <div className="flex gap-1.5">{["Yes", "No"].map((v) => <span key={v} className="rounded-md border border-slate-700 px-3 py-1 text-xs text-slate-500">{v}</span>)}</div>;
  if (field.data_type === "picklist" && field.values.length <= 4)
    return <div className="flex flex-wrap gap-1.5">{field.values.map((v) => <span key={v} className="rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-500">{v}</span>)}</div>;
  return (
    <div className={`flex items-center justify-between rounded-md border border-slate-700/80 bg-slate-950/70 px-2.5 text-xs text-slate-600 ${field.data_type === "textarea" ? "h-14 items-start pt-1.5" : "h-8"}`}>
      <span>{field.joined ? `from ${field.joined.path_label}` : field.data_type === "picklist" ? `${field.values.length} choices…` : TYPE[field.data_type]?.mock}</span>
      {field.data_type === "picklist" && <span>▾</span>}
      {field.data_type === "date" && <span>▦</span>}
      {field.data_type === "lookup" && <span>🔗</span>}
    </div>
  );
}

/** The page as users will get it - built from the designer's layout, for the live preview. */
export function previewForm(page: DesignedPage, layout: PageLayout, catalog: CatalogField[], rules: PageRule[]): PageForm {
  const byKey = Object.fromEntries(catalog.map((f) => [f.key, f]));
  return {
    page_key: page.page_key, name: page.name, entity_type: page.entity_type, segment: page.segment,
    sections: layout.sections
      .map((s) => ({
        title: s.title, columns: s.columns ?? 2, tab: s.tab, collapsed: s.collapsed,
        fields: s.fields
          .filter((f) => isElement(f) || (!f.hidden && byKey[f.key]))
          .map((f) =>
            isElement(f)
              ? {
                  key: f.key, kind: f.kind, label: f.kind === "related" ? f.title ?? "" : f.label ?? "", type: "text" as const, values: [], mandatory: false,
                  readonly: true, help: "", core: false, value: null, intent: f.intent, style: f.style, text: f.text, span: "full" as const,
                  relation: f.relation, columns: f.columns, limit: f.limit,
                }
              : {
                  key: f.key, label: f.label || byKey[f.key].label, type: byKey[f.key].data_type, values: byKey[f.key].values, mandatory: !!f.mandatory,
                  readonly: !!f.readonly || !!byKey[f.key].locked, help: f.help || byKey[f.key].help, core: byKey[f.key].core, value: null,
                  span: f.span ?? (byKey[f.key].data_type === "textarea" ? "full" : null),
                }
          ),
      }))
      .filter((s) => s.fields.length),
    rules: rules
      .filter((r) => r.kind === "simple" && r.is_active && r.entity_type === page.entity_type && (!r.segment || !page.segment || r.segment === page.segment))
      .map((r) => ({ id: r.id, name: r.name, compiled: r.compiled, message: r.message })),
  };
}

export const ruleFields = (r: PageRule) => [
  ...(r.compiled.when ?? []).map((c) => c.field), ...(r.compiled.require ?? []), ...(r.compiled.check ?? []).map((c) => c.field),
];

// ------------------------------------------------------------------ rules drawer

export function RulesDrawer({ page, rules, flows, sample, initial, onClose, reload }: {
  page: DesignedPage; rules: PageRule[]; flows: { id: number; name: string; is_active: boolean }[]; sample: Record<string, unknown>;
  initial: string; onClose: () => void; reload: () => void;
}) {
  const [text, setText] = useState(initial);
  const [message, setMessage] = useState("");
  const [preview, setPreview] = useState<{ explanation: string; engine: string; test?: string[] } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [flowId, setFlowId] = useState("");
  const mine = rules.filter((r) => r.entity_type === page.entity_type && (!r.segment || !page.segment || r.segment === page.segment));
  const examples = page.entity_type === "party"
    ? ["GSTIN must be a valid GSTIN", "if Employees is 5000+ then PAN is mandatory", "PIN code must be 6 digits", "Date of birth must be in the past"]
    : ["if Budget is more than 100000 then Decision timeline is mandatory", "Expected close date must be in the future"];

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(clean(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Drawer onClose={onClose} width="max-w-md" title="Validation rules" subtitle="Checked as users type and again on every save" stacked>
      <div className="space-y-5">
        <section className="space-y-2">
          <label className={LABEL}>Describe a rule</label>
          <textarea rows={3} value={text} onChange={(e) => (setText(e.target.value), setPreview(null))} placeholder={`e.g. ${examples[0]}`} className={`${INPUT} resize-none`} />
          <div className="flex flex-wrap gap-1">
            {examples.map((x) => (
              <button key={x} type="button" onClick={() => (setText(x), setPreview(null))} className="rounded-full bg-slate-800 px-2.5 py-0.5 text-[11px] text-slate-400 hover:text-sky-300">{x}</button>
            ))}
          </div>
          <input value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Message users see (optional)" className={INPUT} />
          {preview && (
            <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
              <b>Understood{preview.engine === "ai" ? " by AI" : ""}:</b> {preview.explanation}
              {preview.test && <p className="mt-1 text-slate-300">On the preview's values: {preview.test.length ? <span className="text-amber-300">{preview.test.join("; ")}</span> : "passes"}</p>}
            </div>
          )}
          {error && <p className="text-xs text-red-400">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" disabled={!text.trim() || busy} className={GHOST}
              onClick={() => run(async () => setPreview(await compilePageRule({ entity_type: page.entity_type, segment: page.segment, text, values: sample })))}>Check</button>
            <button type="button" disabled={!text.trim() || busy} className={PRIMARY}
              onClick={() => run(async () => (await savePageRule({ entity_type: page.entity_type, segment: page.segment, text, message }), setText(""), setMessage(""), setPreview(null), reload()))}>Add rule</button>
          </div>
        </section>
        <section className="space-y-2 border-t border-slate-800 pt-4">
          <label className={LABEL}>Complex check · Flow Studio</label>
          <p className="text-xs text-slate-500">A flow with the <b>Validation</b> trigger - conditions, AI decisions and a Reject node whose message stops the save.</p>
          <div className="flex gap-2">
            <select value={flowId} onChange={(e) => setFlowId(e.target.value)} className={INPUT}>
              <option value="">{flows.length ? "Choose a validation flow…" : "No validation flows yet"}</option>
              {flows.map((f) => <option key={f.id} value={f.id}>{f.name}{f.is_active ? "" : " (off)"}</option>)}
            </select>
            <button type="button" disabled={!flowId || busy} className={PRIMARY}
              onClick={() => run(async () => (await savePageRule({ entity_type: page.entity_type, segment: page.segment, flow_id: Number(flowId), message }), setFlowId(""), reload()))}>Add</button>
          </div>
        </section>
        <section className="space-y-2 border-t border-slate-800 pt-4">
          <label className={LABEL}>On this page · {mine.length}</label>
          {mine.length === 0 && <p className="text-xs text-slate-500">No rules yet.</p>}
          {mine.map((r) => (
            <div key={r.id} className={`group rounded-md border border-slate-800 bg-slate-950/50 px-3 py-2 ${r.is_active ? "" : "opacity-50"}`}>
              <div className="flex items-start gap-2">
                <span className="mt-0.5 text-xs">{r.kind === "flow" ? "🔀" : "✓"}</span>
                <div className="min-w-0 flex-1">
                  <p className="text-xs text-slate-200">{r.explanation}</p>
                  <p className="mt-0.5 text-[10px] text-slate-500">{r.segment ? `${r.segment} only` : "All segments"}{r.message ? ` · "${r.message}"` : ""}</p>
                </div>
                <div className="flex shrink-0 gap-1 opacity-0 transition group-hover:opacity-100">
                  <button type="button" onClick={() => togglePageRule(r.id, !r.is_active).then(reload)} className="text-[10px] text-slate-400 hover:text-sky-300">{r.is_active ? "Off" : "On"}</button>
                  <button type="button" onClick={() => deletePageRule(r.id).then(reload)} className="text-[10px] text-slate-400 hover:text-red-400">Delete</button>
                </div>
              </div>
            </div>
          ))}
        </section>
      </div>
    </Drawer>
  );
}

/** A panel edge the user drags to make the panel wider or narrower - the width is remembered in this browser. */
export function useWidth(key: string, initial: number, min: number, max: number) {
  const store = `brt.studio.${key}`;
  const [w, setW] = useState<number>(() => {
    try { const v = Number(localStorage.getItem(store)); return v >= min && v <= max ? v : initial; } catch { return initial; }
  });
  const drag = (e: React.PointerEvent, direction: 1 | -1) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const handle = e.currentTarget as HTMLElement;
    handle.setPointerCapture(e.pointerId);
    const x0 = e.clientX, w0 = w;
    let next = w0;
    document.body.style.cursor = "col-resize";
    const move = (ev: PointerEvent) => { next = Math.min(max, Math.max(min, w0 + (ev.clientX - x0) * direction)); setW(next); };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      document.body.style.cursor = "";
      try { localStorage.setItem(store, String(next)); } catch { /* not remembered */ }
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
  };
  return [w, drag] as const;
}

export function Grip({ onPointerDown, side }: { onPointerDown: (e: React.PointerEvent) => void; side: "left" | "right" }) {
  return (
    <div role="separator" aria-orientation="vertical" title="Drag to resize"
      onPointerDown={onPointerDown}
      className={`absolute top-0 ${side === "right" ? "-right-1" : "-left-1"} z-10 h-full w-2 cursor-col-resize hover:bg-sky-500/30`} />
  );
}
