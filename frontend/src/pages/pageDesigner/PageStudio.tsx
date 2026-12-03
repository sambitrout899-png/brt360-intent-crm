import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  addPageField, copyPage, createPage, getWorkspace, isElement, listPageRules, listPages, onWorkspaceChange, pageCatalog, resetPage, updatePageField,
  type CatalogField, type DesignedPage, type PageLayout, type PageRule, type PlacedField, type RecordAction,
} from "../../api/client";
import NewFieldDialog, { type NewFieldSpec } from "./NewFieldDialog";
import { DeleteFieldDialog, JoinPathDialog } from "./FieldDialogs";
import { PageFormView } from "../../components/pages/PageFields";
import { Modal, Workspace } from "../../components/ui/Overlay";
import AssistantPanel from "./AssistantPanel";
import {
  GHOST, Grip, INPUT, LABEL, MockControl, OUTLINE, PanelGuard, PRIMARY, RulesDrawer, Switch, TYPE, TypeIcon, clean, clone, iconOf, previewForm, ruleFields, useWidth,
} from "./kit";
import ModelPanel from "./ModelPanel";
import { studio, type JoinPathInfo, type Relation, type StudioState } from "./studioApi";
import VersionsPanel from "./VersionsPanel";

type Sel = { kind: "page" } | { kind: "section"; s: number } | { kind: "field"; s: number; f: number };
type Drag = { from: "palette"; key: string } | { from: "canvas"; s: number; f: number } | { from: "section"; s: number };
type Meta = {
  entities: Record<string, string>; segments: string[]; runnable: { code: string; label: string; flow: boolean }[];
  actions: Record<string, RecordAction[]>; roles: { id: number; name: string }[]; lookupTargets: { value: string; label: string }[];
};
const LAST = "brt.studio.last";

/** The Page Designer studio - the whole screen, a page at a time, always on its draft (users keep the published page). */
export default function PageStudio({ initialKey, onClose }: { initialKey?: string | null; onClose: () => void }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [pages, setPages] = useState<DesignedPage[]>([]);
  const [key, setKey] = useState<string | null>(null);
  const [state, setState] = useState<StudioState | null>(null);
  const [layout, setLayout] = useState<PageLayout | null>(null);
  const [info, setInfo] = useState<{ name: string; description: string; is_active: boolean }>({ name: "", description: "", is_active: true });
  const [saved, setSaved] = useState("");
  const [past, setPast] = useState<PageLayout[]>([]);
  const [future, setFuture] = useState<PageLayout[]>([]);
  const [catalog, setCatalog] = useState<CatalogField[]>([]);
  const [relations, setRelations] = useState<Relation[]>([]);
  const [rules, setRules] = useState<PageRule[]>([]);
  const [flows, setFlows] = useState<{ id: number; name: string; is_active: boolean }[]>([]);
  const [sel, setSel] = useState<Sel>({ kind: "page" });
  const [drag, setDrag] = useState<Drag | null>(null);
  const [dropAt, setDropAt] = useState<{ s: number; f: number } | null>(null);
  const [left, setLeft] = useState<"pages" | "fields" | "model">("fields");
  const [right, setRight] = useState<"inspect" | "assist" | "versions">("inspect");
  const [showLeft, setShowLeft] = useState(true);
  const [showRight, setShowRight] = useState(true);
  const [mode, setMode] = useState<"design" | "preview">("design");
  const [device, setDevice] = useState<"desktop" | "tablet" | "phone">("desktop");
  const [tabFilter, setTabFilter] = useState<string>("");
  const [q, setQ] = useState("");
  const [pageQ, setPageQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [toast, setToast] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  const [newField, setNewField] = useState(false);
  const [deleting, setDeleting] = useState<CatalogField | null>(null);
  const [repathing, setRepathing] = useState<CatalogField | null>(null);
  const [newPage, setNewPage] = useState<{ entity_type: string; segment: string; name: string; instruction: string } | null>(null);
  const [publishing, setPublishing] = useState<{ note: string } | null>(null);
  const [rulesFor, setRulesFor] = useState<string | null>(null);
  const [sample, setSample] = useState<Record<string, unknown>>({});
  const [workspace, setWs] = useState<number | null>(getWorkspace());
  const [leftW, dragLeft] = useWidth("left", 300, 240, 520);
  const [rightW, dragRight] = useWidth("right", 380, 300, 640);
  const toastTimer = useRef<number | undefined>(undefined);
  useEffect(() => onWorkspaceChange(setWs), []);

  const notify = useCallback((tone: "ok" | "err", text: string) => {
    setToast({ tone, text });
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), tone === "ok" ? 3500 : 7000);
  }, []);

  // ------------------------------------------------------------------ loading
  const loadMeta = useCallback(async () => {
    const r = await listPages();
    setPages(r.pages);
    setMeta({
      entities: Object.fromEntries(r.entities.map((e) => [e.key, e.label])), segments: r.segments, runnable: r.runnable ?? [],
      actions: r.actions ?? {}, roles: r.roles ?? [], lookupTargets: r.lookup_targets ?? [],
    });
    return r.pages;
  }, []);
  const loadRules = useCallback(() => {
    listPageRules().then((r) => (setRules(r.rules), setFlows(r.flows))).catch(() => null);
  }, []);

  const adopt = useCallback((s: StudioState) => {
    const shown = s.draft ?? s.page;
    setState(s);
    setLayout(clone(shown.layout));
    setInfo({ name: shown.name, description: shown.description ?? "", is_active: shown.is_active });
    setSaved(JSON.stringify({ layout: shown.layout, name: shown.name, description: shown.description ?? "", is_active: shown.is_active }));
  }, []);

  const open = useCallback(async (pageKey: string, list?: DesignedPage[]) => {
    const p = (list ?? pages).find((x) => x.page_key === pageKey);
    if (!p) return;
    setKey(pageKey);
    setSel({ kind: "page" });
    setPast([]);
    setFuture([]);
    setTabFilter("");
    setSample({});
    try { localStorage.setItem(LAST, pageKey); } catch { /* not remembered */ }
    try {
      const [s, cat, rels] = await Promise.all([studio.state(pageKey), pageCatalog(p.entity_type, p.segment), studio.relations(p.entity_type).catch(() => [])]);
      setCatalog(cat);
      setRelations(rels);
      adopt(s);
    } catch (e) {
      notify("err", clean(e));
    }
  }, [pages, adopt, notify]);

  useEffect(() => {
    loadRules();
    loadMeta().then((list) => {
      let last: string | null = null;
      try { last = localStorage.getItem(LAST); } catch { /* none */ }
      const target = [initialKey, last].find((k) => k && list.some((p) => p.page_key === k)) ?? list[0]?.page_key;
      if (target) open(target, list);
    }).catch((e) => notify("err", clean(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const current = useMemo(() => pages.find((p) => p.page_key === key) ?? null, [pages, key]);
  const snapshot = layout ? JSON.stringify({ layout, ...info }) : "";
  const dirty = !!layout && snapshot !== saved;

  // ------------------------------------------------------------------ editing
  const change = useCallback((fn: (l: PageLayout) => void) => {
    if (!layout) return;
    const next = clone(layout);
    fn(next);
    setPast((p) => [...p.slice(-79), layout]);
    setFuture([]);
    setLayout(next);
  }, [layout]);
  const undo = useCallback(() => {
    if (!past.length || !layout) return;
    setFuture((f) => [layout, ...f]);
    setLayout(past[past.length - 1]);
    setPast(past.slice(0, -1));
  }, [past, layout]);
  const redo = useCallback(() => {
    if (!future.length || !layout) return;
    setPast((p) => [...p, layout]);
    setLayout(future[0]);
    setFuture(future.slice(1));
  }, [future, layout]);

  const saveDraft = useCallback(async (quiet = false): Promise<boolean> => {
    if (!key || !layout) return false;
    setSaving("saving");
    try {
      const s = await studio.saveDraft(key, { layout, ...info });
      setState(s);
      setSaved(JSON.stringify({ layout, ...info }));
      setSaving("saved");
      if (!quiet) notify("ok", "Draft saved - users still get the published page");
      return true;
    } catch (e) {
      setSaving("error");
      notify("err", clean(e));
      return false;
    }
  }, [key, layout, info, notify]);

  // the draft saves itself a moment after each change - it is never live, so nothing is lost and nothing leaks
  useEffect(() => {
    if (!dirty) return;
    const t = window.setTimeout(() => saveDraft(true), 1500);
    return () => window.clearTimeout(t);
  }, [snapshot, dirty, saveDraft]);

  const switchTo = async (pageKey: string) => {
    if (pageKey === key) return;
    if (dirty && !(await saveDraft(true))) return;
    open(pageKey);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = (e.target as HTMLElement)?.closest("input, textarea, select, [contenteditable]");
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        saveDraft();
      } else if (!typing && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
      } else if (!typing && (e.key === "Delete" || e.key === "Backspace") && sel.kind === "field") {
        e.preventDefault();
        change((l) => l.sections[sel.s].fields.splice(sel.f, 1));
        setSel({ kind: "section", s: sel.s });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [saveDraft, undo, redo, sel, change]);

  const byKey = useMemo(() => Object.fromEntries(catalog.map((f) => [f.key, f])), [catalog]);
  const placed = useMemo(() => new Set((layout?.sections ?? []).flatMap((s) => s.fields.filter((f) => !isElement(f)).map((f) => f.key))), [layout]);
  const placedRelations = useMemo(() => (layout?.sections ?? []).flatMap((s) => s.fields.filter((f) => f.kind === "related").map((f) => f.relation ?? "")), [layout]);
  const tabs = useMemo(() => [...new Set((layout?.sections ?? []).map((s) => s.tab).filter(Boolean) as string[])], [layout]);
  const pageRules = rules.filter((r) => current && r.entity_type === current.entity_type && (!r.segment || !current.segment || r.segment === current.segment));

  const targetSection = () => (sel.kind !== "page" ? sel.s : Math.max(0, (layout?.sections.length ?? 1) - 1));

  const place = (itemKey: string, s: number, f: number | null, extra: Partial<PlacedField> = {}) => {
    if (!layout) return;
    change((l) => {
      if (!l.sections.length) l.sections.push({ title: "Details", columns: 2, fields: [] });
      const list = l.sections[Math.min(s, l.sections.length - 1)].fields;
      const id = `${itemKey.replace(/[^a-z0-9]/gi, "_").slice(0, 20)}_${Date.now().toString(36)}`;
      let item: PlacedField;
      if (itemKey === "__button") item = { key: `button:${id}`, kind: "button", id, label: "New button", intent: meta?.runnable.find((r) => r.flow)?.code ?? meta?.runnable[0]?.code, style: "default" };
      else if (itemKey === "__text") item = { key: `text:${id}`, kind: "text", id, text: "Write a note, heading or instruction…" };
      else if (itemKey.startsWith("__related:")) {
        const rel = relations.find((r) => r.key === itemKey.slice(10));
        item = { key: `related:${id}`, kind: "related", id, relation: rel?.key, title: rel?.label ?? "Related", limit: 10,
                 columns: extra.columns ?? rel?.fields.filter((x) => !["brt_id", "number"].includes(x.key)).slice(0, 3).map((x) => x.key) };
      } else item = { key: itemKey, mandatory: false, hidden: false, readonly: !!byKey[itemKey]?.locked, ...extra };
      list.splice(f ?? list.length, 0, item);
      l.excluded = (l.excluded ?? []).filter((k) => k !== itemKey);
    });
    setSel({ kind: "field", s, f: f ?? (layout.sections[s]?.fields.length ?? 0) });
  };

  const onDrop = (s: number, f: number | null) => {
    if (!drag) return;
    if (drag.from === "palette") place(drag.key, s, f);
    else if (drag.from === "canvas") {
      change((l) => {
        const [item] = l.sections[drag.s].fields.splice(drag.f, 1);
        let at = f ?? l.sections[s].fields.length;
        if (drag.s === s && f !== null && drag.f < f) at -= 1;
        l.sections[s].fields.splice(at, 0, item);
      });
      setSel({ kind: "page" });
    } else if (drag.from === "section" && drag.s !== s) {
      change((l) => l.sections.splice(s, 0, ...l.sections.splice(drag.s, 1)));
      setSel({ kind: "section", s });
    }
    setDrag(null);
    setDropAt(null);
  };

  const addRelational = async (body: Parameters<typeof addPageField>[0], extra: Partial<PlacedField> = {}) => {
    if (!current || !layout) return;
    setBusy(true);
    try {
      const created = await addPageField(body);
      setCatalog((c) => [...c.filter((x) => x.key !== created.key), created]);
      const s = targetSection();
      change((l) => {
        if (!l.sections.length) l.sections.push({ title: "Details", columns: 2, fields: [] });
        l.sections[Math.min(s, l.sections.length - 1)].fields.push({ key: created.key, mandatory: false, hidden: false, readonly: !!created.locked, ...extra });
      });
      notify("ok", `"${created.label}" is on the page`);
    } catch (e) {
      notify("err", clean(e));
    } finally {
      setBusy(false);
    }
  };

  const onJoin = (p: JoinPathInfo, f: { key: string; label: string }) => {
    if (!current) return;
    addRelational({ entity_type: current.entity_type, label: `${p.target_label}: ${f.label}`, data_type: "joined", via: p.via, source_field: f.key,
                    section: layout?.sections[targetSection()]?.title }, { readonly: true });
  };
  const onLink = (target: string, label: string) => {
    if (!current) return;
    addRelational({ entity_type: current.entity_type, label, data_type: "lookup", values: [target], section: layout?.sections[targetSection()]?.title });
  };
  const onList = (r: Relation, columns: string[]) => {
    if (!layout) return;
    const at = layout.sections.findIndex((s) => s.fields.some((f) => f.kind === "related" && f.relation === r.key));
    if (at >= 0) {
      change((l) => {
        const f = l.sections[at].fields.find((x) => x.kind === "related" && x.relation === r.key);
        if (f) f.columns = columns;
      });
      notify("ok", `${r.label}: columns updated`);
      return;
    }
    change((l) => l.sections.push({ title: r.label, columns: 1, fields: [] }));
    place(`__related:${r.key}`, layout.sections.length, null, { columns });
  };

  /** The New field dialog's choice: the field is created (shared by the record's pages) and placed in the chosen section of the draft. */
  const createFromDialog = async (spec: NewFieldSpec): Promise<string | null> => {
    if (!current || !layout) return "No page is open";
    if (spec.kind === "list") {
      onList(spec.relation, spec.columns);
      setNewField(false);
      return null;
    }
    try {
      const created = await addPageField({ entity_type: current.entity_type, section: spec.section, ...spec.body });
      setCatalog((c) => [...c.filter((x) => x.key !== created.key), created]);
      change((l) => {
        let s = l.sections.find((x) => x.title.toLowerCase() === spec.section.toLowerCase());
        if (!s) {
          s = { title: spec.section, columns: 2, fields: [] };
          l.sections.push(s);
        }
        if (!s.fields.some((f) => f.key === created.key)) {
          s.fields.push({ key: created.key, mandatory: spec.mandatory, hidden: false, readonly: spec.readonly || !!created.locked });
        }
        l.excluded = (l.excluded ?? []).filter((k) => k !== created.key);
      });
      setNewField(false);
      notify("ok", `"${created.label}" is in ${spec.section} - publish to give it to users`);
      return null;
    } catch (e) {
      return clean(e);
    }
  };

  /** Delete a custom field: the draft is saved first (the server takes the field off it and off the live pages). */
  const askDelete = async (f: CatalogField) => {
    if (dirty && !(await saveDraft(true))) return;
    setDeleting(f);
  };
  const afterDelete = async (label: string, pagesTouched: number) => {
    setDeleting(null);
    setSel({ kind: "page" });
    if (!key || !current) return;
    try {
      const [s, cat, rels] = await Promise.all([studio.state(key), pageCatalog(current.entity_type, current.segment), studio.relations(current.entity_type).catch(() => relations)]);
      setCatalog(cat);
      setRelations(rels);
      setPast([]);
      setFuture([]);
      adopt(s);
      loadRules();
      notify("ok", `"${label}" deleted${pagesTouched ? ` - taken off ${pagesTouched} page${pagesTouched > 1 ? "s" : ""}` : ""}`);
    } catch (e) {
      notify("err", clean(e));
    }
  };

  const publish = async () => {
    if (!key || !publishing) return;
    setBusy(true);
    try {
      if (dirty && !(await saveDraft(true))) return;
      const before = state?.live_version ?? null;
      const out = await studio.publish(key, publishing.note, workspace);
      setPublishing(null);
      // read it back from the server: what is live now is what users get
      const fresh = await studio.state(key).catch(() => out.state);
      adopt(fresh);
      await loadMeta();
      if (out.target === "workspace") notify("ok", "Saved into your workspace - it goes live with the workspace's release (not published yet)");
      else if (fresh.live_version === before || fresh.has_draft) {
        notify("err", `The server answered, but the page is still at v${fresh.live_version ?? "?"}${fresh.has_draft ? " with a draft" : ""} - nothing went live. Try Publish again; if it repeats, tell your administrator.`);
      } else notify("ok", `Published v${fresh.live_version} - users get it now${out.warning ? `. ${out.warning}` : ""}`);
    } catch (e) {
      notify("err", clean(e));
    } finally {
      setBusy(false);
    }
  };

  const discard = async () => {
    if (!key || !window.confirm("Throw away the draft? The page goes back to what is live.")) return;
    try {
      adopt(await studio.discard(key));
      notify("ok", "Draft discarded");
    } catch (e) {
      notify("err", clean(e));
    }
  };

  const makePage = async () => {
    if (!newPage) return;
    setBusy(true);
    try {
      const made = await createPage({ entity_type: newPage.entity_type, segment: newPage.segment || null, name: newPage.name, instruction: newPage.instruction });
      setNewPage(null);
      const list = await loadMeta();
      await open(made.page_key, list);
      notify("ok", `Created "${made.name}"`);
    } catch (e) {
      notify("err", clean(e));
    } finally {
      setBusy(false);
    }
  };

  if (!meta || !current || !layout || !state) {
    return (
      <Workspace onClose={onClose} label="Page Designer">
        <div className="flex h-12 items-center gap-2 border-b border-slate-800 px-4">
          <span className="text-sm font-semibold">Page Designer</span><span className="flex-1" />
          <button type="button" className={GHOST} onClick={onClose}>Close</button>
        </div>
        <p className="p-6 text-sm text-slate-500">Loading the page…</p>
      </Workspace>
    );
  }

  // ------------------------------------------------------------------ palette data
  const words = q.trim().toLowerCase();
  const available = catalog.filter((f) => f.is_active && !placed.has(f.key) && (!words || `${f.label} ${f.key}`.toLowerCase().includes(words)));
  const groups: [string, CatalogField[]][] = [
    ["Core", available.filter((f) => f.core && !f.extra)],
    ["Standard", available.filter((f) => !f.core && f.system)],
    ["Links & joined", available.filter((f) => !f.core && !f.system && (f.joined || f.data_type === "lookup"))],
    ["Custom", available.filter((f) => !f.core && !f.system && !f.joined && f.data_type !== "lookup")],
    ["More record fields", available.filter((f) => f.core && f.extra)],
  ];
  const recordActions = meta.actions[current.entity_type] ?? [];
  const selField = sel.kind === "field" ? layout.sections[sel.s]?.fields[sel.f] : null;
  const selDef = selField && !isElement(selField) ? byKey[selField.key] : null;
  const setField = (patch: Partial<PlacedField>) => {
    if (sel.kind !== "field") return;
    change((l) => {
      const f = l.sections[sel.s].fields[sel.f];
      Object.assign(f, patch);
      if (patch.hidden) f.mandatory = false;
      if (patch.mandatory) f.hidden = false;
      for (const k of Object.keys(f) as (keyof PlacedField)[]) if ((f[k] === undefined || f[k] === "") && !(isElement(f) && (k === "label" || k === "text" || k === "title"))) delete f[k];
    });
  };
  const visibleSections = layout.sections.map((s, i) => [s, i] as const).filter(([s]) => !tabFilter || (tabFilter === "—" ? !s.tab : s.tab === tabFilter));
  const form = previewForm({ ...current, name: info.name }, layout, catalog, rules);
  const width = { desktop: "max-w-5xl", tablet: "max-w-[768px]", phone: "max-w-[390px]" }[device];
  const status = state.has_draft || dirty ? "draft" : "live";
  const firstSection = layout.sections[0]?.title ?? "Basics";
  const suggestions = [
    ...relations.slice(0, 2).map((r) => `List the related ${r.label.toLowerCase()}`),
    "What can I show from related records?", `Add a section Customer Info with a field Customer No showing the customer's number`,
    `Put the ${firstSection} section on a Main tab`, `Lay out ${firstSection} in 3 columns`, "Publish",
  ];

  // ------------------------------------------------------------------ render
  return (
    <Workspace onClose={onClose} label="Page Designer">
      {/* ---------------- top bar */}
      <header className="flex h-12 shrink-0 items-center gap-2 border-b border-slate-800 bg-slate-900/80 px-3">
        <button type="button" className={GHOST} onClick={() => setShowLeft(!showLeft)} title="Show / hide the left panel">☰</button>
        <span className="text-lg">{iconOf(current.entity_type)}</span>
        <div className="min-w-0">
          <input value={info.name} onChange={(e) => setInfo({ ...info, name: e.target.value })} aria-label="Page name"
            className="w-64 max-w-[40vw] truncate rounded bg-transparent px-1 text-sm font-semibold text-slate-100 outline-none hover:bg-slate-800 focus:bg-slate-800" />
          <p className="truncate px-1 text-[10px] text-slate-500">{meta.entities[current.entity_type]}{current.segment ? ` · ${current.segment}` : ""} · {current.page_key}</p>
        </div>
        <span className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${status === "draft" ? "bg-amber-500/15 text-amber-300" : "bg-emerald-500/15 text-emerald-300"}`}>
          {status === "draft" ? "Draft" : "Live"}
        </span>
        <span className="text-[10px] text-slate-500">
          {state.live_version ? `live v${state.live_version}` : "never published from here"}
          {saving === "saving" ? " · saving…" : saving === "saved" && !dirty ? " · draft saved" : saving === "error" ? " · not saved" : ""}
        </span>
        {state.lock && <span className="rounded bg-violet-500/15 px-1.5 text-[10px] text-violet-300" title="Change control">🔒 in {state.lock.user ?? "a"}'s workspace</span>}
        {workspace && <span className="rounded bg-sky-500/15 px-1.5 text-[10px] text-sky-300">Working in workspace #{workspace}</span>}
        <span className="flex-1" />
        <div className="flex items-center rounded-md border border-slate-700 p-0.5">
          {(["design", "preview"] as const).map((m) => (
            <button key={m} type="button" onClick={() => setMode(m)} className={`rounded px-2.5 py-1 text-xs font-semibold capitalize ${mode === m ? "bg-slate-700 text-white" : "text-slate-400"}`}>{m}</button>
          ))}
        </div>
        {mode === "preview" && (
          <div className="flex items-center rounded-md border border-slate-700 p-0.5">
            {([["desktop", "🖥"], ["tablet", "▭"], ["phone", "📱"]] as const).map(([d, icon]) => (
              <button key={d} type="button" title={d} onClick={() => setDevice(d)} className={`rounded px-2 py-1 text-xs ${device === d ? "bg-slate-700 text-white" : "text-slate-400"}`}>{icon}</button>
            ))}
          </div>
        )}
        <button type="button" className={GHOST} disabled={!past.length} onClick={undo} title="Undo (Ctrl+Z)">↶</button>
        <button type="button" className={GHOST} disabled={!future.length} onClick={redo} title="Redo (Ctrl+Shift+Z)">↷</button>
        <button type="button" className={GHOST} onClick={() => setRulesFor("")}>Rules <span className="ml-0.5 rounded-full bg-slate-800 px-1.5 text-[10px]">{pageRules.length}</span></button>
        {state.has_draft && <button type="button" className={GHOST} onClick={discard}>Discard draft</button>}
        <button type="button" className={OUTLINE} disabled={!dirty || saving === "saving"} onClick={() => saveDraft()}>Save draft</button>
        <button type="button" className={PRIMARY} disabled={busy || (!dirty && !state.has_draft)} onClick={() => setPublishing({ note: "" })}>
          {workspace ? "Save to workspace" : "Publish"}
        </button>
        <button type="button" className={GHOST} onClick={() => setShowRight(!showRight)} title="Show / hide the right panel">◧</button>
        <button type="button" className={GHOST} onClick={async () => { if (dirty) await saveDraft(true); onClose(); }} title="Close the studio">✕</button>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* ---------------- left: pages / fields / model */}
        {showLeft && (
          <aside className="relative flex shrink-0 flex-col border-r border-slate-800 bg-slate-900/40" style={{ width: leftW }}>
            <Grip side="right" onPointerDown={(e) => dragLeft(e, 1)} />
            <div className="flex shrink-0 border-b border-slate-800 text-xs">
              {([["pages", "Pages"], ["fields", "Fields"], ["model", "Model (ER)"]] as const).map(([t, l]) => (
                <button key={t} type="button" onClick={() => setLeft(t)} className={`flex-1 border-b-2 py-2 font-semibold ${left === t ? "border-sky-500 text-sky-200" : "border-transparent text-slate-400 hover:text-slate-200"}`}>{l}</button>
              ))}
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {left === "pages" && (
                <div className="space-y-3 p-3">
                  <input value={pageQ} onChange={(e) => setPageQ(e.target.value)} placeholder="Find a page…" className={INPUT} />
                  {Object.entries(meta.entities).map(([entity, label]) => {
                    const list = pages.filter((p) => p.entity_type === entity && (!pageQ.trim() || `${p.name} ${label}`.toLowerCase().includes(pageQ.trim().toLowerCase())));
                    if (!list.length) return null;
                    return (
                      <div key={entity}>
                        <p className="mb-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">{iconOf(entity)} {label}</p>
                        {list.map((p) => (
                          <button key={p.page_key} type="button" onClick={() => switchTo(p.page_key)}
                            className={`flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm ${p.page_key === key ? "bg-sky-500/15 text-sky-200" : "text-slate-300 hover:bg-slate-800"}`}>
                            <span className="min-w-0 flex-1 truncate">{p.is_default ? (p.segment ? `${p.segment} page` : "Standard page") : p.name}</span>
                            {!p.is_active && <span className="rounded bg-slate-800 px-1 text-[9px] text-slate-400">off</span>}
                            {(p.role_ids ?? []).length > 0 && <span className="text-[10px] text-violet-300" title="Given to roles">👥</span>}
                            {p.customized && <span className="h-1.5 w-1.5 rounded-full bg-sky-400" title="Customized" />}
                          </button>
                        ))}
                      </div>
                    );
                  })}
                  <button type="button" className={`${OUTLINE} w-full`} onClick={() => setNewPage({ entity_type: current.entity_type, segment: current.segment ?? "", name: "", instruction: "" })}>+ New page</button>
                </div>
              )}
              {left === "fields" && (
                <div className="space-y-4 p-3">
                  <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search fields…" className={INPUT} />
                  <div>
                    <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-500">Elements</p>
                    <div className="grid grid-cols-2 gap-1">
                      {([["__button", "▶", "Button", "Runs an intent or a Flow Studio flow"], ["__text", "¶", "Text", "A note, heading or instruction"]] as const).map(([k, icon, label, hint]) => (
                        <div key={k} draggable onDragStart={() => setDrag({ from: "palette", key: k })} onDragEnd={() => (setDrag(null), setDropAt(null))}
                          onDoubleClick={() => place(k, targetSection(), null)} title={`${hint} - drag onto the page, or double-click`}
                          className="flex cursor-grab items-center gap-1.5 rounded-md border border-violet-500/30 bg-violet-500/[0.06] px-2 py-1.5 text-sm text-violet-200 hover:border-violet-400">
                          <span className="inline-flex h-6 w-6 items-center justify-center rounded bg-violet-500/20 font-mono text-[11px]">{icon}</span>{label}
                        </div>
                      ))}
                    </div>
                  </div>
                  {relations.length > 0 && (
                    <div>
                      <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-500">Related lists · {relations.length}</p>
                      <div className="space-y-1">
                        {relations.filter((r) => !words || r.label.toLowerCase().includes(words)).map((r) => (
                          <div key={r.key} draggable onDragStart={() => setDrag({ from: "palette", key: `__related:${r.key}` })} onDragEnd={() => (setDrag(null), setDropAt(null))}
                            onDoubleClick={() => onList(r, r.fields.filter((x) => !["brt_id", "number"].includes(x.key)).slice(0, 3).map((x) => x.key))}
                            title={`A table of the related ${r.label} - drag onto the page, or double-click`}
                            className={`flex cursor-grab items-center gap-2 rounded-md border px-2 py-1.5 text-sm ${placedRelations.includes(r.key) ? "border-slate-800 text-slate-500" : "border-emerald-500/30 bg-emerald-500/[0.05] text-emerald-200 hover:border-emerald-400"}`}>
                            <span className="inline-flex h-6 w-6 items-center justify-center rounded bg-emerald-500/15 text-[11px]">☰</span>
                            <span className="min-w-0 flex-1 truncate">{r.label}</span>
                            <span className="text-[9px] text-slate-500">{r.cardinality}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                  {groups.map(([title, list]) => list.length ? (
                    <div key={title}>
                      <p className="mb-1.5 text-[10px] font-bold uppercase tracking-wider text-slate-500">{title} <span className="text-slate-600">· {list.length}</span></p>
                      <div className="space-y-1">
                        {list.map((f) => (
                          <div key={f.key} draggable onDragStart={() => setDrag({ from: "palette", key: f.key })} onDragEnd={() => (setDrag(null), setDropAt(null))}
                            onDoubleClick={() => place(f.key, targetSection(), null)} title={`${f.locked ? "Read-only. " : ""}Drag onto the page, or double-click`}
                            className="flex cursor-grab items-center gap-2 rounded-md border border-slate-800 bg-slate-900 px-2 py-1.5 text-sm text-slate-300 hover:border-slate-600 hover:text-white">
                            <TypeIcon type={f.joined ? "joined" : f.data_type} />
                            <span className="min-w-0 flex-1 truncate">{f.label}</span>
                            {f.joined && <span className="truncate text-[9px] text-violet-300" title={f.joined.path_label}>⤴ {f.joined.path_label}</span>}
                            {f.locked && !f.joined && <span className="text-[9px] text-slate-500">🔒</span>}
                            {f.segment && <span className="text-[9px] font-semibold text-sky-400">{f.segment}</span>}
                            {!!f.id && !f.core && !f.system && (
                              <button type="button" title="Delete this field (shows what it is used by first)" aria-label={`Delete ${f.label}`}
                                onClick={(e) => (e.stopPropagation(), askDelete(f))} onDoubleClick={(e) => e.stopPropagation()}
                                className="rounded px-1 text-[11px] text-slate-600 hover:bg-red-500/15 hover:text-red-400">🗑</button>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null)}
                  {available.length === 0 && <p className="text-xs text-slate-500">{words ? "No field matches." : "Every field is on the page."}</p>}
                  <button type="button" onClick={() => setNewField(true)} className="w-full rounded-md border border-dashed border-slate-700 py-2 text-sm text-slate-400 hover:border-sky-500 hover:text-sky-300">+ New field</button>
                </div>
              )}
              {left === "model" && (
                <ModelPanel entityType={current.entity_type} onJoin={onJoin} onList={onList} onLink={onLink} linkTargets={meta.lookupTargets} placedRelations={placedRelations} />
              )}
            </div>
          </aside>
        )}

        {/* ---------------- canvas */}
        <main className="min-w-0 flex-1 overflow-y-auto bg-[radial-gradient(circle_at_1px_1px,rgb(51_65_85/0.35)_1px,transparent_0)] bg-[length:18px_18px]" onClick={() => setSel({ kind: "page" })}>
          {mode === "preview" ? (
            <div className="px-4 py-8">
              <div className={`mx-auto ${width} rounded-2xl border border-slate-700 bg-slate-900 p-6 shadow-2xl transition-all`}>
                <p className="mb-1 text-[11px] uppercase tracking-wider text-slate-500">{meta.entities[current.entity_type]}{current.segment ? ` · ${current.segment}` : ""}</p>
                <h3 className="mb-5 text-lg font-semibold text-slate-100">{info.name}</h3>
                <PageFormView form={form} values={sample} record={null} onChange={(k, v) => setSample((s) => ({ ...s, [k]: v }))} />
                <p className="mt-4 text-center text-[11px] text-slate-500">The {status === "draft" ? "draft" : "live page"} as users will get it - mandatory fields and rules are checked as you type.</p>
              </div>
            </div>
          ) : (
            <div className="mx-auto max-w-6xl space-y-4 p-6">
              <div className="rounded-xl border border-slate-800 bg-slate-900/70 px-4 py-3" onClick={(e) => (e.stopPropagation(), setSel({ kind: "page" }))}>
                <p className="text-[11px] uppercase tracking-wider text-slate-500">{meta.entities[current.entity_type]}{current.segment ? ` · ${current.segment}` : ""}</p>
                <p className="text-lg font-semibold text-slate-100">{info.name}</p>
                {info.description && <p className="mt-0.5 whitespace-pre-line text-xs text-slate-400">{info.description}</p>}
              </div>
              {tabs.length > 0 && (
                <div className="flex flex-wrap items-center gap-1" onClick={(e) => e.stopPropagation()}>
                  <span className="text-[10px] uppercase tracking-wider text-slate-500">Tabs:</span>
                  {[["", "All"], ["—", "Not on a tab"], ...tabs.map((t) => [t, t])].map(([v, l]) => (
                    <button key={v} type="button" onClick={() => setTabFilter(v)} className={`rounded-full border px-2 py-0.5 text-[11px] ${tabFilter === v ? "border-sky-500 bg-sky-500/15 text-sky-200" : "border-slate-700 text-slate-400"}`}>{l}</button>
                  ))}
                </div>
              )}
              {visibleSections.map(([s, si]) => {
                const cols = s.columns ?? 2;
                const grid = cols === 1 ? "" : cols === 3 ? "md:grid-cols-2 xl:grid-cols-3" : "md:grid-cols-2";
                const full = cols === 1 ? "" : cols === 3 ? "md:col-span-2 xl:col-span-3" : "md:col-span-2";
                return (
                  <section key={si}
                    onClick={(e) => (e.stopPropagation(), setSel({ kind: "section", s: si }))}
                    onDragOver={(e) => (e.preventDefault(), dropAt?.s !== si || dropAt.f !== -1 ? setDropAt({ s: si, f: -1 }) : null)}
                    onDrop={(e) => (e.preventDefault(), onDrop(si, null))}
                    className={`rounded-xl border bg-slate-900 shadow-sm transition ${sel.kind === "section" && sel.s === si ? "border-sky-500 ring-2 ring-sky-500/20" : "border-slate-800 hover:border-slate-700"}`}>
                    <header className="flex items-center gap-2 border-b border-slate-800 px-4 py-2.5">
                      <span draggable onDragStart={(e) => (e.stopPropagation(), setDrag({ from: "section", s: si }))} onDragEnd={() => (setDrag(null), setDropAt(null))}
                        className="cursor-grab text-slate-600 hover:text-slate-300" title="Drag the section">⠿</span>
                      <h4 className="flex-1 text-xs font-bold uppercase tracking-wider text-slate-300">{s.title}</h4>
                      {s.tab && <span className="rounded bg-sky-500/15 px-1.5 text-[10px] text-sky-300">tab: {s.tab}</span>}
                      {s.collapsed && <span className="rounded bg-slate-800 px-1.5 text-[10px] text-slate-400">starts closed</span>}
                      <span className="text-[11px] text-slate-500">{s.fields.length} · {cols} col</span>
                    </header>
                    <div className={`grid gap-x-4 gap-y-3 p-4 ${grid}`}>
                      {s.fields.map((f, fi) => {
                        const selected = sel.kind === "field" && sel.s === si && sel.f === fi;
                        const marker = dropAt && dropAt.s === si && dropAt.f === fi;
                        const common = {
                          draggable: true,
                          onDragStart: (e: React.DragEvent) => (e.stopPropagation(), setDrag({ from: "canvas", s: si, f: fi })),
                          onDragEnd: () => (setDrag(null), setDropAt(null)),
                          onDragOver: (e: React.DragEvent) => (e.preventDefault(), e.stopPropagation(), !marker && setDropAt({ s: si, f: fi })),
                          onDrop: (e: React.DragEvent) => (e.preventDefault(), e.stopPropagation(), onDrop(si, fi)),
                          onClick: (e: React.MouseEvent) => (e.stopPropagation(), setSel({ kind: "field", s: si, f: fi })),
                        };
                        if (f.kind === "related") {
                          const rel = relations.find((r) => r.key === f.relation);
                          return (
                            <div key={`related:${f.relation}:${fi}`} {...common} className={`relative cursor-pointer rounded-lg border p-2.5 ${full} ${selected ? "border-emerald-500 bg-emerald-500/[0.06] ring-2 ring-emerald-500/20" : "border-slate-800 hover:border-slate-700"}`}>
                              {marker && drag && <span className="absolute -top-2 left-0 right-0 h-0.5 rounded bg-sky-400" />}
                              <div className="flex items-center gap-2 text-xs"><span className="text-emerald-300">☰</span><span className="font-semibold text-slate-200">{f.title}</span><span className="text-[10px] text-slate-500">{rel ? `${rel.entity_label} · ${rel.cardinality}` : f.relation} · up to {f.limit ?? 10}</span></div>
                              <div className="mt-1.5 grid gap-1 text-[10px] text-slate-500" style={{ gridTemplateColumns: `repeat(${(f.columns?.length ?? 0) + 1}, minmax(0,1fr))` }}>
                                <span className="truncate rounded bg-slate-800/60 px-1">{rel?.entity_label ?? "Record"}</span>
                                {(f.columns ?? []).map((c) => <span key={c} className="truncate rounded bg-slate-800/60 px-1">{rel?.fields.find((x) => x.key === c)?.label ?? c}</span>)}
                              </div>
                            </div>
                          );
                        }
                        if (isElement(f)) {
                          const runs = meta.runnable.find((r) => r.code === f.intent);
                          return (
                            <div key={f.key || `${f.kind}:${f.id}`} {...common} className={`relative cursor-pointer rounded-lg border p-2.5 ${full} ${selected ? "border-violet-500 bg-violet-500/[0.06] ring-2 ring-violet-500/20" : "border-transparent hover:border-slate-700 hover:bg-slate-800/30"}`}>
                              {marker && drag && <span className="absolute -top-2 left-0 right-0 h-0.5 rounded bg-sky-400" />}
                              {f.kind === "button" ? (
                                <div className="flex items-center gap-2">
                                  <span className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${f.style === "primary" ? "bg-sky-600 text-white" : f.style === "danger" ? "border border-red-500/50 text-red-300" : "border border-slate-600 text-slate-200"}`}>{f.label || "Button"}</span>
                                  <span className="truncate text-[11px] text-violet-300">▶ {runs ? `${runs.flow ? "Flow: " : ""}${runs.label}` : f.intent || "choose what it runs"}</span>
                                </div>
                              ) : <p className="whitespace-pre-line rounded bg-slate-800/40 px-3 py-2 text-xs text-slate-300">{f.text}</p>}
                            </div>
                          );
                        }
                        const def = byKey[f.key];
                        if (!def) return null;
                        return (
                          <div key={f.key} {...common}
                            className={`group relative cursor-pointer rounded-lg border p-2.5 ${(f.span ?? (def.data_type === "textarea" ? "full" : null)) === "full" ? full : ""} ${selected ? "border-sky-500 bg-sky-500/[0.06] ring-2 ring-sky-500/20" : "border-transparent hover:border-slate-700 hover:bg-slate-800/30"} ${f.hidden ? "opacity-40" : ""}`}>
                            {marker && drag && <span className="absolute -top-2 left-0 right-0 h-0.5 rounded bg-sky-400" />}
                            <div className="mb-1.5 flex items-center gap-1.5">
                              <span className="truncate text-xs font-medium text-slate-300">{f.label || def.label}</span>
                              {f.mandatory && <span className="text-sky-400">*</span>}
                              {(f.readonly || def.locked) && <span className="text-[10px] text-amber-400" title="Read-only">🔒</span>}
                              {def.joined && <span className="text-[10px] text-violet-300" title={`From ${def.joined.path_label}`}>⤴</span>}
                              {def.data_type === "lookup" && <span className="text-[10px] text-sky-300" title="Link to a record">🔗</span>}
                              {f.hidden && <span className="rounded bg-slate-800 px-1 text-[9px] text-slate-400">hidden</span>}
                              {pageRules.some((r) => ruleFields(r).includes(f.key)) && <span className="text-[10px] text-violet-300" title="Has validation rules">ƒ</span>}
                              <span className="ml-auto cursor-grab text-slate-600 opacity-0 transition group-hover:opacity-100">⠿</span>
                            </div>
                            <MockControl field={def} />
                          </div>
                        );
                      })}
                      {s.fields.length === 0 && <div className={`rounded-lg border border-dashed border-slate-700 py-6 text-center text-xs text-slate-500 ${full}`}>Drop fields, lists or buttons here</div>}
                      {dropAt && dropAt.s === si && dropAt.f === -1 && drag && s.fields.length > 0 && <span className={`h-0.5 rounded bg-sky-400 ${full}`} />}
                    </div>
                  </section>
                );
              })}
              <button type="button" onClick={(e) => (e.stopPropagation(), change((l) => l.sections.push({ title: "New section", columns: 2, fields: [], ...(tabFilter && tabFilter !== "—" ? { tab: tabFilter } : {}) })), setSel({ kind: "section", s: layout.sections.length }))}
                className="w-full rounded-xl border border-dashed border-slate-700 py-3 text-sm text-slate-400 hover:border-sky-500 hover:text-sky-300">+ Add section</button>
            </div>
          )}
        </main>

        {/* ---------------- right: inspector / assistant / versions */}
        {showRight && (
          <aside className="relative flex shrink-0 flex-col border-l border-slate-800 bg-slate-900/40" style={{ width: rightW }}>
            <Grip side="left" onPointerDown={(e) => dragRight(e, -1)} />
            <div className="flex shrink-0 border-b border-slate-800 text-xs">
              {([["inspect", "Properties"], ["assist", "✨ Assistant"], ["versions", `Versions${state.versions.length ? ` · ${state.versions.length}` : ""}`]] as const).map(([t, l]) => (
                <button key={t} type="button" onClick={() => setRight(t)} className={`flex-1 border-b-2 py-2 font-semibold ${right === t ? "border-sky-500 text-sky-200" : "border-transparent text-slate-400 hover:text-slate-200"}`}>{l}</button>
              ))}
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {right === "assist" && (
                <PanelGuard name="assistant" resetKey={current.page_key}>
                  <AssistantPanel pageKey={current.page_key} layout={layout} dirty={dirty} saveFirst={() => saveDraft(true)} suggestions={suggestions}
                    onApplied={async (s) => {
                      // the new fields first, then the layout that places them
                      const cat = await pageCatalog(current.entity_type, current.segment).catch(() => catalog);
                      setCatalog(cat);
                      adopt(s);
                      loadMeta();
                    }} />
                </PanelGuard>
              )}
              {right === "versions" && <VersionsPanel pageKey={current.page_key} state={state} onRestored={(s) => (adopt(s), notify("ok", "The version is in the draft - publish it to make it live again"))} />}
              {right === "inspect" && (
                <Inspector
                  sel={sel} setSel={setSel} layout={layout} change={change} setField={setField} selField={selField} selDef={selDef} byKey={byKey}
                  relations={relations} meta={meta} current={current} info={info} setInfo={setInfo} tabs={tabs} pageRules={pageRules}
                  recordActions={recordActions} onRule={(t) => setRulesFor(t)} notify={notify}
                  onDefinition={(f) => setCatalog((c) => c.map((x) => (x.key === f.key ? f : x)))}
                  onDelete={askDelete} onRepath={setRepathing}
                  onCopy={async (name) => { try { const made = await copyPage(current.page_key, name); const list = await loadMeta(); open(made.page_key, list); notify("ok", `"${made.name}" created - switched off until you activate it`); } catch (e) { notify("err", clean(e)); } }}
                  onReset={async () => {
                    if (!window.confirm(current.is_default ? "Put the standard layout back live now?" : "Delete this page?")) return;
                    try { await resetPage(current.page_key); const list = await loadMeta(); open(current.is_default ? current.page_key : list[0]?.page_key, list); notify("ok", current.is_default ? "Back to the standard layout" : "Page deleted"); } catch (e) { notify("err", clean(e)); }
                  }}
                />
              )}
            </div>
          </aside>
        )}
      </div>

      {deleting && (
        <DeleteFieldDialog field={deleting} onCancel={() => setDeleting(null)}
          onDeleted={(imp) => afterDelete(imp.field.label, imp.pages.length)} />
      )}
      {repathing && (
        <JoinPathDialog field={repathing} entityType={current.entity_type} onCancel={() => setRepathing(null)}
          onSaved={(f) => {
            setCatalog((c) => c.map((x) => (x.key === f.key ? f : x)));
            setRepathing(null);
            notify("ok", `"${f.label}" now comes from ${f.joined?.path_label ?? "the new path"} - on every page of this record`);
          }} />
      )}
      {newField && (
        <NewFieldDialog entityType={current.entity_type} entityLabel={meta.entities[current.entity_type] ?? current.entity_type}
          sections={layout.sections.map((s) => s.title)} defaultSection={layout.sections[targetSection()]?.title ?? ""}
          lookupTargets={meta.lookupTargets} relations={relations} onCancel={() => setNewField(false)} onCreate={createFromDialog} />
      )}
      {publishing && (
        <PublishDialog pageKey={current.page_key} workspace={workspace} note={publishing.note} busy={busy} hasDraft={state.has_draft || dirty}
          onNote={(note) => setPublishing({ note })} onCancel={() => setPublishing(null)} onPublish={publish} saveFirst={() => (dirty ? saveDraft(true) : Promise.resolve(true))} />
      )}
      {newPage && (
        <Modal size="md" title="New page" onClose={() => setNewPage(null)} stacked
          footer={<><button type="button" className={GHOST} onClick={() => setNewPage(null)}>Cancel</button><button type="button" className={PRIMARY} disabled={!newPage.name.trim() || busy} onClick={makePage}>Create page</button></>}>
          <div className="space-y-3">
            <div className="grid grid-cols-2 gap-3">
              <div><label className={LABEL}>Record type</label>
                <select value={newPage.entity_type} onChange={(e) => setNewPage({ ...newPage, entity_type: e.target.value })} className={INPUT}>
                  {Object.entries(meta.entities).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                </select></div>
              <div><label className={LABEL}>Segment</label>
                <select value={newPage.segment} onChange={(e) => setNewPage({ ...newPage, segment: e.target.value })} className={INPUT}>
                  <option value="">Both</option>{meta.segments.map((s) => <option key={s}>{s}</option>)}
                </select></div>
            </div>
            <div><label className={LABEL}>Name</label><input autoFocus value={newPage.name} onChange={(e) => setNewPage({ ...newPage, name: e.target.value })} placeholder="e.g. Enterprise onboarding" className={INPUT} /></div>
            <div><label className={LABEL}>✨ What should it ask for? (optional)</label>
              <textarea rows={3} value={newPage.instruction} onChange={(e) => setNewPage({ ...newPage, instruction: e.target.value })} className={`${INPUT} resize-none`}
                placeholder="e.g. make GSTIN and PAN mandatory; list the related orders; show the customer's segment" /></div>
            <p className="text-[11px] text-slate-500">A new page starts switched off - give it to roles and publish it when it is ready.</p>
          </div>
        </Modal>
      )}
      {rulesFor !== null && <RulesDrawer page={current} rules={rules} flows={flows} sample={sample} initial={rulesFor} onClose={() => setRulesFor(null)} reload={loadRules} />}
      {toast && (
        <div className={`fixed bottom-6 left-1/2 z-[95] -translate-x-1/2 rounded-lg px-4 py-2 text-sm shadow-2xl ${toast.tone === "ok" ? "bg-emerald-600 text-white" : "bg-red-600 text-white"}`}>{toast.text}</div>
      )}
    </Workspace>
  );
}

// ------------------------------------------------------------------ publish dialog: what goes live

function PublishDialog({ pageKey, workspace, note, busy, hasDraft, onNote, onCancel, onPublish, saveFirst }: {
  pageKey: string; workspace: number | null; note: string; busy: boolean; hasDraft: boolean;
  onNote: (n: string) => void; onCancel: () => void; onPublish: () => void; saveFirst: () => Promise<boolean>;
}) {
  const [lines, setLines] = useState<{ kind: string; text: string }[] | null>(null);
  useEffect(() => {
    saveFirst().then((ok) => {
      if (ok) studio.diff(pageKey, "live", "draft").then((d) => setLines(d.changes)).catch(() => setLines([]));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageKey]);
  return (
    <Modal size="md" stacked title={workspace ? "Save the page into your workspace" : "Publish the page"} onClose={onCancel} busy={busy}
      subtitle={workspace ? `It goes live with workspace #${workspace}'s release - the root administrator deploys it.` : "Users get it as soon as it is published. The version before is kept - you can restore it any time."}
      footer={<><button type="button" className={GHOST} onClick={onCancel}>Cancel</button><button type="button" className={PRIMARY} disabled={busy || !hasDraft} onClick={onPublish}>{workspace ? "Save to workspace" : "Publish now"}</button></>}>
      <div className="space-y-3">
        <div>
          <p className={LABEL}>What changes</p>
          <div className="max-h-56 overflow-y-auto rounded-md border border-slate-800 bg-slate-950/50 p-2 text-xs">
            {lines === null ? <p className="text-slate-500">Comparing with the live page…</p> : lines.length === 0 ? <p className="text-slate-500">Nothing differs from the live page.</p>
              : <ul className="space-y-0.5">{lines.map((l, i) => <li key={i} className="text-slate-300">• {l.text}</li>)}</ul>}
          </div>
        </div>
        <div>
          <label className={LABEL}>Note (optional)</label>
          <input autoFocus value={note} onChange={(e) => onNote(e.target.value)} placeholder="e.g. Commercials moved up front for the sales team" className={INPUT} />
        </div>
      </div>
    </Modal>
  );
}

// ------------------------------------------------------------------ the inspector

function Inspector({ sel, setSel, layout, change, setField, selField, selDef, relations, meta, current, info, setInfo, tabs, pageRules, recordActions,
  onRule, notify, onDefinition, onCopy, onReset, onDelete, onRepath }: {
  sel: Sel; setSel: (s: Sel) => void; layout: PageLayout; change: (fn: (l: PageLayout) => void) => void; setField: (p: Partial<PlacedField>) => void;
  selField: PlacedField | null; selDef: CatalogField | null; byKey: Record<string, CatalogField>; relations: Relation[]; meta: Meta; current: DesignedPage;
  info: { name: string; description: string; is_active: boolean }; setInfo: (i: { name: string; description: string; is_active: boolean }) => void;
  tabs: string[]; pageRules: PageRule[]; recordActions: RecordAction[]; onRule: (text: string) => void; notify: (t: "ok" | "err", m: string) => void;
  onDefinition: (f: CatalogField) => void; onCopy: (name: string) => void; onReset: () => void;
  onDelete: (f: CatalogField) => void; onRepath: (f: CatalogField) => void;
}) {
  const [copyName, setCopyName] = useState<string | null>(null);
  const [def, setDef] = useState<{ label: string; help: string; values: string } | null>(null);
  useEffect(() => setDef(selDef ? { label: selDef.label, help: selDef.help ?? "", values: selDef.values.join(", ") } : null), [selDef?.key, selDef?.label]); // eslint-disable-line react-hooks/exhaustive-deps
  const remove = () => (change((l) => l.sections[(sel as { s: number }).s].fields.splice((sel as { f: number }).f, 1)), setSel({ kind: "section", s: (sel as { s: number }).s }));
  const removeBtn = <button type="button" onClick={remove} className="w-full rounded-md border border-slate-700 py-1.5 text-xs text-slate-400 hover:border-red-500 hover:text-red-400">Remove from the page</button>;

  if (sel.kind === "field" && selField?.kind === "related") {
    const rel = relations.find((r) => r.key === selField.relation);
    return (
      <div className="space-y-4 p-4">
        <p className="text-sm font-semibold text-slate-100">☰ Related records</p>
        <div><label className={LABEL}>Title</label><input value={selField.title ?? ""} onChange={(e) => setField({ title: e.target.value })} className={INPUT} /></div>
        <div><label className={LABEL}>Which records</label>
          <select value={selField.relation ?? ""} onChange={(e) => setField({ relation: e.target.value, columns: [] })} className={INPUT}>
            {relations.map((r) => <option key={r.key} value={r.key}>{r.label} ({r.cardinality})</option>)}
          </select>
          {rel && <p className="mt-1 text-[11px] text-slate-500">{rel.entity_label} records {rel.kind === "link" ? "linked to this one" : rel.field_label ? `whose ${rel.field_label} is this record` : "hanging off this one"}.</p>}
        </div>
        <div><label className={LABEL}>Columns (up to 8)</label>
          <div className="flex flex-wrap gap-1">
            {(rel?.fields ?? []).map((f) => {
              const on = (selField.columns ?? []).includes(f.key);
              return <button key={f.key} type="button" onClick={() => setField({ columns: on ? (selField.columns ?? []).filter((c) => c !== f.key) : [...(selField.columns ?? []), f.key].slice(0, 8) })}
                className={`rounded-full border px-2 py-0.5 text-[11px] ${on ? "border-emerald-500 bg-emerald-500/15 text-emerald-200" : "border-slate-700 text-slate-400"}`}>{f.label}</button>;
            })}
          </div>
        </div>
        <div><label className={LABEL}>Rows shown</label><input type="number" min={1} max={25} value={selField.limit ?? 10} onChange={(e) => setField({ limit: Math.max(1, Math.min(25, Number(e.target.value) || 10)) })} className={INPUT} /></div>
        {removeBtn}
      </div>
    );
  }
  if (sel.kind === "field" && selField && (selField.kind === "button" || selField.kind === "text")) {
    return (
      <div className="space-y-4 p-4">
        <p className="text-sm font-semibold text-slate-100">{selField.kind === "button" ? "▶ Button" : "¶ Text"}</p>
        {selField.kind === "button" ? (
          <>
            <div><label className={LABEL}>Label</label><input value={selField.label ?? ""} onChange={(e) => setField({ label: e.target.value })} className={INPUT} /></div>
            <div><label className={LABEL}>Runs</label>
              <select value={selField.intent ?? ""} onChange={(e) => setField({ intent: e.target.value })} className={INPUT}>
                <option value="">Choose…</option>
                {recordActions.length > 0 && <optgroup label={`Acts on this ${(meta.entities[current.entity_type] ?? "record").toLowerCase()}`}>{recordActions.filter((a) => !a.generic).map((a) => <option key={`r-${a.code}`} value={a.code}>{a.label} ({a.code})</option>)}</optgroup>}
                <optgroup label="Flow Studio flows">{meta.runnable.filter((r) => r.flow).map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}</optgroup>
                <optgroup label="Intents">{meta.runnable.filter((r) => !r.flow).map((r) => <option key={r.code} value={r.code}>{r.label} ({r.code})</option>)}</optgroup>
              </select>
              <p className="mt-1 text-[11px] text-slate-500">Opens the intent prefilled with the record on the page - its own checks and permissions apply.</p></div>
            <div><label className={LABEL}>Style</label>
              <div className="grid grid-cols-3 gap-1">{(["primary", "default", "danger"] as const).map((st) => (
                <button key={st} type="button" onClick={() => setField({ style: st })} className={`rounded-md border px-2 py-1 text-xs capitalize ${(selField.style ?? "default") === st ? "border-sky-500 bg-sky-500/10 text-sky-200" : "border-slate-700 text-slate-400"}`}>{st}</button>
              ))}</div></div>
          </>
        ) : (
          <div><label className={LABEL}>Text</label><textarea rows={8} value={selField.text ?? ""} onChange={(e) => setField({ text: e.target.value })} className={`${INPUT} resize-y`} /></div>
        )}
        {removeBtn}
      </div>
    );
  }
  if (sel.kind === "field" && selField && selDef) {
    const saveDef = async () => {
      if (!def || !selDef.id) return;
      try {
        const out = await updatePageField(selDef.id, { label: def.label, help: def.help, ...(selDef.data_type === "picklist" ? { values: def.values.split(",").map((v) => v.trim()).filter(Boolean) } : {}) });
        onDefinition({ ...selDef, ...out });
        notify("ok", "Field updated - on every page of this record");
      } catch (e) {
        notify("err", clean(e));
      }
    };
    return (
      <div className="space-y-4 p-4">
        <div className="flex items-start gap-2">
          <TypeIcon type={selDef.joined ? "joined" : selDef.data_type} />
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold text-slate-100">{selField.label || selDef.label}</p>
            <p className="font-mono text-[10px] text-slate-500">{selDef.key} · {TYPE[selDef.joined ? "joined" : selDef.data_type]?.label ?? selDef.data_type} · {selDef.core ? "core" : selDef.system ? "standard" : "custom"}</p>
          </div>
        </div>
        {selDef.joined && (
          <div className="space-y-1.5 rounded-md border border-violet-500/30 bg-violet-500/5 px-2 py-1.5 text-[11px] text-violet-200">
            <p>⤴ From <b>{selDef.joined.path_label}</b> → {selDef.joined.source_label} - read live, always read-only here.</p>
            {!!selDef.id && <button type="button" onClick={() => onRepath(selDef)} className="text-sky-300 hover:text-sky-200">Change where it comes from…</button>}
          </div>
        )}
        <section className="space-y-2 rounded-lg border border-slate-800 p-2">
          <p className={LABEL}>On this page</p>
          <div><label className={LABEL}>Label</label><input value={selField.label ?? ""} placeholder={selDef.label} onChange={(e) => setField({ label: e.target.value || undefined })} className={INPUT} /></div>
          <div><label className={LABEL}>Help text</label><textarea rows={2} value={selField.help ?? ""} placeholder={selDef.help || "Shown under the field"} onChange={(e) => setField({ help: e.target.value || undefined })} className={`${INPUT} resize-y`} /></div>
          {selDef.locked && !selDef.joined && <p className="text-[11px] text-slate-400">🔒 Kept by the record's processes - always read-only here.</p>}
          <div className="space-y-0.5">
            {!selDef.locked && <Switch on={!!selField.mandatory} onChange={(v) => setField({ mandatory: v })} label="Mandatory" hint="Must be filled in to save" />}
            {!selDef.locked && <Switch on={!!selField.readonly} onChange={(v) => setField({ readonly: v })} label="Read-only" hint="Shown, not editable" />}
            <Switch on={!!selField.hidden} onChange={(v) => setField({ hidden: v })} label="Hidden" hint="Kept on the record, not shown" />
            {(layout.sections[(sel as { s: number }).s].columns ?? 2) > 1 && (
              <Switch on={(selField.span ?? (selDef.data_type === "textarea" ? "full" : undefined)) === "full"} onChange={(v) => setField({ span: v ? "full" : undefined })} label="Full width" hint="Spans the section's columns" />
            )}
          </div>
        </section>
        {def && selDef.id && !selDef.core && !selDef.locked && (
          <section className="space-y-2 rounded-lg border border-slate-800 p-2">
            <p className={LABEL}>The field itself · every page of this record</p>
            <div><label className={LABEL}>Name</label><input value={def.label} onChange={(e) => setDef({ ...def, label: e.target.value })} className={INPUT} /></div>
            <div><label className={LABEL}>Help</label><input value={def.help} onChange={(e) => setDef({ ...def, help: e.target.value })} className={INPUT} /></div>
            {selDef.data_type === "picklist" && <div><label className={LABEL}>Choices</label><textarea rows={3} value={def.values} onChange={(e) => setDef({ ...def, values: e.target.value })} className={`${INPUT} resize-y`} /></div>}
            <button type="button" className={`${OUTLINE} w-full`} onClick={saveDef}>Save the field</button>
            <p className="text-[10px] text-slate-500">Changes the field's definition straight away (fields are shared by every page of the record - not part of the page draft).</p>
          </section>
        )}
        <div>
          <label className={LABEL}>Rules on this field</label>
          {pageRules.filter((r) => ruleFields(r).includes(selField.key)).map((r) => <p key={r.id} className="mb-1 rounded bg-slate-800/60 px-2 py-1 text-xs text-slate-300">{r.explanation}</p>)}
          <button type="button" onClick={() => onRule(`${selField.label || selDef.label} must `)} className="text-xs text-sky-400 hover:text-sky-300">+ Add a rule for this field</button>
        </div>
        <div className="flex gap-2 border-t border-slate-800 pt-3">
          <select value={(sel as { s: number }).s} onChange={(e) => {
            const to = Number(e.target.value), from = (sel as { s: number; f: number });
            change((l) => { const [item] = l.sections[from.s].fields.splice(from.f, 1); l.sections[to].fields.push(item); });
            setSel({ kind: "field", s: to, f: layout.sections[to].fields.length });
          }} className={INPUT}>
            {layout.sections.map((s, i) => <option key={i} value={i}>Section: {s.title}</option>)}
          </select>
          <button type="button" onClick={remove} className="rounded-md border border-slate-700 px-2.5 text-xs text-slate-400 hover:border-red-500 hover:text-red-400">Remove</button>
        </div>
        {!!selDef.id && !selDef.core && !selDef.system && (
          <button type="button" onClick={() => onDelete(selDef)}
            className="w-full rounded-md border border-red-500/40 py-1.5 text-xs text-red-300 hover:bg-red-500/10">
            🗑 Delete the field everywhere…
          </button>
        )}
      </div>
    );
  }
  if (sel.kind === "section" && layout.sections[sel.s]) {
    const s = layout.sections[sel.s];
    const i = sel.s;
    return (
      <div className="space-y-4 p-4">
        <p className="text-sm font-semibold text-slate-100">Section</p>
        <div><label className={LABEL}>Title</label><input value={s.title} onChange={(e) => change((l) => (l.sections[i].title = e.target.value))} className={INPUT} /></div>
        <div><label className={LABEL}>Columns</label>
          <div className="grid grid-cols-3 gap-2">{[1, 2, 3].map((n) => (
            <button key={n} type="button" onClick={() => change((l) => (l.sections[i].columns = n))}
              className={`rounded-md border px-3 py-2 text-xs ${(s.columns ?? 2) === n ? "border-sky-500 bg-sky-500/10 text-sky-200" : "border-slate-700 text-slate-400 hover:border-slate-500"}`}>
              <span className="mb-1 flex gap-1">{Array.from({ length: n }).map((_, k) => <span key={k} className="h-3 flex-1 rounded-sm bg-current opacity-40" />)}</span>{n}
            </button>
          ))}</div></div>
        <div><label className={LABEL}>Tab</label>
          <input list="studio-tabs" value={s.tab ?? ""} placeholder="None - always shown" onChange={(e) => change((l) => { if (e.target.value) l.sections[i].tab = e.target.value; else delete l.sections[i].tab; })} className={INPUT} />
          <datalist id="studio-tabs">{tabs.map((t) => <option key={t} value={t} />)}</datalist>
          <p className="mt-1 text-[11px] text-slate-500">Sections with a tab are shown on that tab of the record - the others always show, above the tabs.</p></div>
        <Switch on={!!s.collapsed} onChange={(v) => change((l) => { if (v) l.sections[i].collapsed = true; else delete l.sections[i].collapsed; })} label="Starts closed" hint="Users open it when they need it" />
        <div className="flex gap-2">
          <button type="button" className={GHOST} disabled={i === 0} onClick={() => (change((l) => l.sections.splice(i - 1, 0, ...l.sections.splice(i, 1))), setSel({ kind: "section", s: i - 1 }))}>↑ Up</button>
          <button type="button" className={GHOST} disabled={i === layout.sections.length - 1} onClick={() => (change((l) => l.sections.splice(i + 1, 0, ...l.sections.splice(i, 1))), setSel({ kind: "section", s: i + 1 }))}>↓ Down</button>
          <button type="button" className={GHOST} onClick={() => change((l) => l.sections.splice(i + 1, 0, { ...clone(l.sections[i]), title: `${l.sections[i].title} (copy)`, fields: [] }))}>Duplicate</button>
        </div>
        <button type="button" onClick={() => (change((l) => l.sections.splice(i, 1)), setSel({ kind: "page" }))} className="w-full rounded-md border border-slate-700 py-1.5 text-xs text-slate-400 hover:border-red-500 hover:text-red-400">
          Delete section{s.fields.length ? ` (its ${s.fields.length} items go back to the palette)` : ""}
        </button>
      </div>
    );
  }
  // the page
  const stats = {
    fields: layout.sections.reduce((n, s) => n + s.fields.filter((f) => !f.hidden && !isElement(f)).length, 0),
    lists: layout.sections.reduce((n, s) => n + s.fields.filter((f) => f.kind === "related").length, 0),
    mandatory: layout.sections.reduce((n, s) => n + s.fields.filter((f) => f.mandatory).length, 0),
    hidden: layout.sections.reduce((n, s) => n + s.fields.filter((f) => f.hidden).length, 0),
  };
  return (
    <div className="space-y-4 p-4">
      <p className="text-sm font-semibold text-slate-100">Page</p>
      <div className="grid grid-cols-4 gap-1.5 text-center">
        {([["Fields", stats.fields], ["Lists", stats.lists], ["Mandatory", stats.mandatory], ["Hidden", stats.hidden]] as const).map(([l, n]) => (
          <div key={l} className="rounded-lg border border-slate-800 bg-slate-900 py-2"><p className="text-lg font-semibold text-slate-100">{n}</p><p className="text-[9px] uppercase tracking-wide text-slate-500">{l}</p></div>
        ))}
      </div>
      <div><label className={LABEL}>Name</label><input value={info.name} onChange={(e) => setInfo({ ...info, name: e.target.value })} className={INPUT} /></div>
      <div><label className={LABEL}>Description · what it is for, who uses it</label>
        <textarea rows={5} value={info.description} onChange={(e) => setInfo({ ...info, description: e.target.value })} className={`${INPUT} resize-y`}
          placeholder="e.g. The onboarding page the Enterprise Sales team uses for new B2B accounts - KYC first, then commercials." /></div>
      <dl className="space-y-1 text-xs">
        {[["Record type", meta.entities[current.entity_type]], ["Segment", current.segment ?? "Both"], ["Key", current.page_key], ["Rules", `${pageRules.length} active`], ["BRT_ID", current.brt_id ?? "—"]].map(([k, v]) => (
          <div key={k} className="flex justify-between gap-2"><dt className="text-slate-500">{k}</dt><dd className="truncate text-slate-300">{v}</dd></div>
        ))}
      </dl>
      <Switch on={info.is_active} onChange={(v) => setInfo({ ...info, is_active: v })} label={info.is_active ? "On when published" : "Off when published"} hint="Switching on or off goes live with the next publish" />
      <div>
        <label className={LABEL}>Given to roles</label>
        <div className="flex flex-wrap gap-1">
          {meta.roles.map((r) => {
            const on = (layout.role_ids ?? []).includes(r.id);
            return <button key={r.id} type="button" onClick={() => change((l) => (l.role_ids = on ? (l.role_ids ?? []).filter((x) => x !== r.id) : [...(l.role_ids ?? []), r.id]))}
              className={`rounded-full border px-2 py-0.5 text-[11px] ${on ? "border-sky-500 bg-sky-500/15 text-sky-200" : "border-slate-700 text-slate-400 hover:border-slate-500"}`}>{r.name}</button>;
          })}
          {meta.roles.length === 0 && <span className="text-[11px] text-slate-500">No roles yet (Admin → Roles &amp; Access).</span>}
        </div>
        <p className="mt-1 text-[11px] text-slate-500">{(layout.role_ids ?? []).length ? "Only these roles get this page instead of the standard one." : "None picked = everyone gets it."}</p>
      </div>
      {recordActions.filter((a) => !a.generic).length > 0 && (
        <div>
          <label className={LABEL}>Record buttons shown on the record</label>
          <div className="max-h-56 space-y-0.5 overflow-y-auto rounded-lg border border-slate-800 p-1">
            {recordActions.filter((a) => !a.generic && (!a.segment || !current.segment || a.segment === current.segment)).map((a) => {
              const hidden = (layout.hidden_actions ?? []).includes(a.code);
              return <Switch key={a.code} on={!hidden} label={a.label} hint={a.code} onChange={(v) => change((l) => { const set = new Set(l.hidden_actions ?? []); if (v) set.delete(a.code); else set.add(a.code); l.hidden_actions = [...set].sort(); })} />;
            })}
          </div>
        </div>
      )}
      <div className="space-y-2">
        <label className={LABEL}>Page events · start a Flow Studio flow</label>
        {([["on_open", "When opened"], ["after_save", "After saving"]] as const).map(([event, label]) => (
          <div key={event} className="flex items-center gap-2">
            <span className="w-24 shrink-0 text-xs text-slate-400">{label}</span>
            <select value={layout.events?.[event] ?? ""} className={INPUT} onChange={(e) => change((l) => { const events = { ...(l.events ?? {}) }; if (e.target.value) events[event] = e.target.value; else delete events[event]; l.events = events; })}>
              <option value="">Nothing</option>
              {meta.runnable.filter((r) => r.flow).map((r) => <option key={r.code} value={r.code}>{r.label}</option>)}
            </select>
          </div>
        ))}
      </div>
      {copyName === null ? (
        <button type="button" onClick={() => setCopyName(`${info.name} (copy)`)} className={`${OUTLINE} w-full`}>⧉ Copy as a new page</button>
      ) : (
        <div className="flex gap-1">
          <input autoFocus value={copyName} onChange={(e) => setCopyName(e.target.value)} className={INPUT} />
          <button type="button" className={PRIMARY} disabled={!copyName.trim()} onClick={() => (onCopy(copyName.trim()), setCopyName(null))}>Copy</button>
        </div>
      )}
      {current.customized && (
        <button type="button" onClick={onReset} className="w-full rounded-md border border-slate-700 py-1.5 text-xs text-slate-400 hover:border-red-500 hover:text-red-400">
          {current.is_default ? "Reset to the standard layout (live now)" : "Delete this page"}
        </button>
      )}
      <p className="rounded-lg bg-slate-800/40 p-3 text-xs leading-relaxed text-slate-400">
        Everything you change goes into the page's <b>draft</b> (saved as you go) - users keep the published page until you <b>Publish</b>.
        Use <b>Model (ER)</b> on the left to bring in fields from related records and lists of related records, and the <b>✨ Assistant</b> to do it in words.
        <b> Ctrl+S</b> saves, <b>Ctrl+Z</b> undoes.
      </p>
    </div>
  );
}
