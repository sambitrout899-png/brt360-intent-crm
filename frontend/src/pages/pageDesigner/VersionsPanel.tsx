import { useEffect, useState } from "react";
import { GHOST, LABEL, OUTLINE, clean } from "./kit";
import { studio, type DiffLine, type StudioState } from "./studioApi";

const KIND_TONE: Record<string, string> = { added: "text-emerald-300", removed: "text-red-300", changed: "text-amber-200", moved: "text-sky-300", section: "text-violet-300", page: "text-slate-300" };
const SOURCE: Record<string, string> = { designer: "Page Designer", ai: "Assistant", intent: "Intent (INT-103)", release: "Release", promotion: "Promotion", baseline: "Before versions", restore: "Restored" };

/** The page's history: every published version (newest first), compared with the live page or the draft, and put
 * back into the draft to publish again. */
export default function VersionsPanel({ pageKey, state, onRestored }: { pageKey: string; state: StudioState; onRestored: (s: StudioState) => void }) {
  const [compare, setCompare] = useState<{ before: string; after: string }>({ before: "live", after: state.has_draft ? "draft" : "live" });
  const [lines, setLines] = useState<DiffLine[] | null>(null);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  const options = [...(state.has_draft ? [["draft", "Draft (unpublished)"]] : []), ["live", `Live${state.live_version ? ` (v${state.live_version})` : ""}`],
    ...state.versions.map((v) => [String(v.number), `v${v.number}${v.status === "published" ? " (live)" : ""}`])] as [string, string][];

  useEffect(() => {
    setLines(null);
    if (compare.before === compare.after) { setLines([]); return; }
    studio.diff(pageKey, compare.before, compare.after).then((d) => setLines(d.changes)).catch((e) => setProblem(clean(e)));
  }, [pageKey, compare.before, compare.after, state.has_draft, state.live_version]);

  const restore = async (n: number) => {
    setBusy(true);
    try {
      onRestored(await studio.restore(pageKey, n));
      setCompare({ before: "live", after: "draft" });
    } catch (e) {
      setProblem(clean(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 p-3">
      <section>
        <p className={LABEL}>Compare</p>
        <div className="flex items-center gap-1">
          <select className="min-w-0 flex-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200" value={compare.before}
            onChange={(e) => setCompare({ ...compare, before: e.target.value })} aria-label="Before">
            {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
          <span className="text-xs text-slate-500">→</span>
          <select className="min-w-0 flex-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200" value={compare.after}
            onChange={(e) => setCompare({ ...compare, after: e.target.value })} aria-label="After">
            {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </div>
        <div className="mt-2 rounded-md border border-slate-800 bg-slate-950/50 p-2">
          {problem ? <p className="text-xs text-red-300">{problem}</p> : lines === null ? <p className="text-xs text-slate-500">Comparing…</p> : lines.length === 0 ? (
            <p className="text-xs text-slate-500">No differences.</p>
          ) : (
            <ul className="max-h-72 space-y-0.5 overflow-y-auto text-xs">
              {lines.map((l, i) => <li key={i} className={KIND_TONE[l.kind] ?? "text-slate-300"}>• {l.text}</li>)}
            </ul>
          )}
        </div>
      </section>
      <section>
        <p className={LABEL}>Versions · {state.versions.length}</p>
        {state.versions.length === 0 && <p className="text-xs text-slate-500">Nothing published from the studio yet - the first publish keeps the page as it is today as v1, so it can always come back.</p>}
        <ol className="space-y-1.5">
          {state.versions.map((v) => (
            <li key={v.number} className={`rounded-md border p-2 ${v.status === "published" ? "border-emerald-500/40 bg-emerald-500/5" : "border-slate-800"}`}>
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs font-bold text-slate-100">v{v.number}</span>
                {v.status === "published" && <span className="rounded bg-emerald-500/20 px-1 text-[9px] font-bold uppercase text-emerald-300">live</span>}
                <span className="text-[10px] text-slate-500">{SOURCE[v.source] ?? v.source}</span>
                <span className="flex-1" />
                <span className="text-[10px] text-slate-500">{v.published_at ? new Date(v.published_at).toLocaleString() : ""}</span>
              </div>
              <p className="mt-0.5 text-[11px] text-slate-300">{v.note || "—"}</p>
              <div className="mt-1 flex gap-1">
                <button type="button" className={GHOST} onClick={() => setCompare({ before: String(v.number), after: state.has_draft ? "draft" : "live" })}>Compare</button>
                {v.status !== "published" && <button type="button" className={OUTLINE} disabled={busy} onClick={() => restore(v.number)}>Restore to draft</button>}
              </div>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}
