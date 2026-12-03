import { useState } from "react";
import type { MapEdge, MapNode, MapProcess } from "../../api/functionMapTypes";
import FunctionPointPicker from "./FunctionPointPicker";
import { LOOSE, type ProcLink } from "./subprocess";

const panel = "rounded-xl border border-slate-800 bg-slate-900/50 p-4";
const small = "rounded px-1 text-[11px] text-slate-500 hover:text-slate-200 disabled:opacity-30";

/** A sub-process in the inspector: its steps in order, the sub-processes it
 * comes from and goes on to - and, in a draft, its steps and name to change. */
export function ProcessPanel({
  proc,
  opened,
  editable,
  nodes,
  all,
  links,
  labelOf,
  color,
  onOpen,
  onStep,
  onProcess,
  onRename,
  onMoveStep,
  onRemoveStep,
  onAddStep,
  onDelete,
  onResetLayout,
  onOption,
  positions,
  onHandoff,
}: {
  proc: MapProcess;
  opened: boolean;
  editable: boolean;
  nodes: Record<string, MapNode>;
  all: MapNode[];
  links: ProcLink[];
  labelOf: (key: string) => string;
  color: (key: string) => string;
  onOpen: () => void;
  onStep: (code: string) => void;
  onProcess: (key: string) => void;
  onRename: (label: string) => void;
  onMoveStep: (code: string, by: -1 | 1) => void;
  onRemoveStep: (code: string) => void;
  onAddStep: (code: string) => void;
  onDelete?: () => void;
  onResetLayout?: () => void;
  /** a process switch (B2C sales path ...) changed in the draft */
  onOption?: (name: string, value: string) => void;
  /** the organization's positions, for the hand-overs */
  positions?: string[];
  /** who receives one of the process's hand-overs changed in the draft */
  onHandoff?: (role: string, position: string) => void;
}) {
  const [adding, setAdding] = useState("");
  const loose = proc.key === LOOSE;
  const can = editable && !loose;
  const from = links.filter((l) => l.to === proc.key);
  const to = links.filter((l) => l.from === proc.key);
  const conn = (l: ProcLink, other: string, arrow: string) => (
    <li key={`${l.from}>${l.to}`}>
      <button onClick={() => onProcess(other)} className="flex w-full items-center gap-2 rounded px-1.5 py-1 text-left text-xs text-slate-300 hover:bg-slate-800" title="Open this sub-process">
        <span className="text-slate-500">{arrow}</span>
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: color(other) }} />
        <span className="min-w-0 flex-1 truncate">{labelOf(other)}</span>
        <span className="text-[10px] text-slate-500">{l.edges.length}</span>
      </button>
    </li>
  );
  return (
    <div className={panel}>
      <div className="flex items-start gap-2">
        <span className="mt-1 h-3 w-3 shrink-0 rounded-full" style={{ background: color(proc.key) }} />
        <div className="min-w-0 flex-1">
          {can ? (
            <input
              value={proc.label}
              onChange={(e) => onRename(e.target.value)}
              className="w-full rounded-md border border-transparent bg-transparent px-1 py-0.5 text-sm font-semibold text-slate-100 hover:border-slate-700 focus:border-sky-500 focus:outline-none"
              title="Rename this sub-process"
            />
          ) : (
            <p className="text-sm font-semibold text-slate-100">{proc.label}</p>
          )}
          <p className="px-1 text-[11px] text-slate-500">
            Sub-process · {proc.steps.length} steps{proc.tenant ? " · yours" : loose ? "" : " · BRT"}
          </p>
        </div>
        {!opened && (
          <button onClick={onOpen} className="rounded-md bg-sky-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-sky-500">
            Open ▸
          </button>
        )}
      </div>
      {loose && <p className="mt-2 text-xs text-slate-400">Function points that are a step of no sub-process. Add one to a sub-process from that sub-process's panel.</p>}

      {proc.option_specs && Object.keys(proc.option_specs).length > 0 && (
        <div className="mt-4 space-y-2">
          {Object.entries(proc.option_specs).map(([name, spec]) => {
            const value = proc.options?.[name] ?? spec.default;
            return (
              <fieldset key={name} className="space-y-1.5">
                <legend className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">{spec.label}</legend>
                {Object.entries(spec.values).map(([v, words]) => (
                  <label key={v} className={`flex items-start gap-2 rounded-lg border p-2 text-xs ${value === v ? "border-sky-500 bg-sky-500/10 text-slate-100" : "border-slate-800 text-slate-400"} ${can && onOption ? "cursor-pointer hover:border-slate-600" : ""}`}>
                    <input type="radio" name={`${proc.key}-${name}`} className="mt-0.5" checked={value === v} disabled={!can || !onOption} onChange={() => onOption?.(name, v)} />
                    <span>
                      {words}
                      {v === spec.default && <span className="ml-1 text-[10px] text-slate-500">(BRT default)</span>}
                    </span>
                  </label>
                ))}
                {!can && <p className="text-[11px] text-slate-500">Change it in a draft version - it goes live when the version is activated.</p>}
              </fieldset>
            );
          })}
        </div>
      )}

      {proc.handoff_specs && Object.keys(proc.handoff_specs).length > 0 && (
        <div className="mt-4 space-y-2">
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Who receives the hand-overs</p>
          {Object.entries(proc.handoff_specs).map(([role, spec]) => {
            const value = proc.handoffs?.[role] ?? "";
            const choices = Array.from(new Set([...(positions ?? []), ...(value ? [value] : [])])).sort((a, b) => a.localeCompare(b));
            const missing = !!value && !!positions && !positions.includes(value);
            return (
              <div key={role} className="rounded-lg border border-slate-800 p-2">
                <div className="flex items-center justify-between gap-2">
                  <label htmlFor={`${proc.key}-handoff-${role}`} className="text-xs font-semibold text-slate-200">
                    {spec.label}
                  </label>
                  {nodes[spec.step] && (
                    <button onClick={() => onStep(spec.step)} className="truncate text-[10px] text-slate-500 hover:text-sky-300" title="The step that hands the record over">
                      at {nodes[spec.step].label}
                    </button>
                  )}
                </div>
                <p className="mt-0.5 text-[11px] text-slate-400">{spec.words}</p>
                <select
                  id={`${proc.key}-handoff-${role}`}
                  value={value}
                  disabled={!can || !onHandoff}
                  onChange={(e) => onHandoff?.(role, e.target.value)}
                  className="mt-1.5 w-full rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 disabled:opacity-70"
                >
                  {!value && <option value="">- nobody -</option>}
                  {choices.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))}
                </select>
                {missing && <p className="mt-1 text-[11px] text-amber-300">There is no position “{value}” - add it in Org Structure or pick another.</p>}
              </div>
            );
          })}
          <p className="text-[11px] text-slate-500">
            {can ? "Goes live when this version is activated. " : "Change it in a draft version - it goes live when the version is activated. "}
            Your assignment rules still come first.
          </p>
        </div>
      )}

      <p className="mt-4 text-[11px] font-semibold uppercase tracking-wider text-slate-500">Steps {loose ? "" : "in order"}</p>
      <ol className="mt-1 max-h-80 overflow-y-auto">
        {proc.steps.map((code, i) => {
          const n = nodes[code];
          return (
            <li key={code} className="group flex items-center rounded hover:bg-slate-800">
              <button onClick={() => onStep(code)} className={`flex min-w-0 flex-1 items-center gap-1.5 px-1.5 py-1 text-left text-xs ${n?.active === false ? "text-slate-500 line-through" : "text-slate-300"}`}>
                {!loose && <span className="w-4 shrink-0 text-right text-[10px] font-semibold text-slate-500">{i + 1}</span>}
                <span>{n?.icon ?? "•"}</span>
                <span className="min-w-0 flex-1 truncate" title={proc.step_labels?.[code] && n?.label ? n.label : undefined}>
                  {proc.step_labels?.[code] ?? n?.label ?? code}
                </span>
                {proc.etom?.[code] && (
                  <span className="hidden shrink-0 truncate text-[10px] text-slate-500 sm:inline sm:max-w-[45%]" title={`eTOM ${proc.etom[code]}`}>
                    {proc.etom[code]}
                  </span>
                )}
              </button>
              {can && (
                <span className="flex opacity-0 group-hover:opacity-100">
                  <button onClick={() => onMoveStep(code, -1)} disabled={i === 0} className={small} title="Earlier">
                    ▲
                  </button>
                  <button onClick={() => onMoveStep(code, 1)} disabled={i === proc.steps.length - 1} className={small} title="Later">
                    ▼
                  </button>
                  <button onClick={() => onRemoveStep(code)} className={`${small} hover:text-red-300`} title="Take it out of this sub-process (the function point stays)">
                    ✕
                  </button>
                </span>
              )}
            </li>
          );
        })}
      </ol>
      {can && (
        <div className="mt-2 rounded-lg border border-slate-800 bg-slate-950/50 p-2">
          <p className="text-[11px] text-slate-400">Add a step to this sub-process</p>
          <FunctionPointPicker nodes={all.filter((n) => !proc.steps.includes(n.code))} value={adding} onChange={setAdding} />
          <button
            disabled={!adding}
            onClick={() => {
              onAddStep(adding);
              setAdding("");
            }}
            className="mt-1.5 rounded-md bg-sky-600 px-3 py-1 text-xs font-semibold text-white disabled:opacity-40"
          >
            Add step
          </button>
        </div>
      )}

      <div className="mt-4 grid gap-3 border-t border-slate-800 pt-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Comes from ({from.length})</p>
          <ul className="mt-1">{from.map((l) => conn(l, l.from, "◀"))}</ul>
        </div>
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Goes on to ({to.length})</p>
          <ul className="mt-1">{to.map((l) => conn(l, l.to, "▶"))}</ul>
        </div>
      </div>
      {can && (onResetLayout || onDelete) && (
        <div className="mt-3 flex flex-wrap gap-3 border-t border-slate-800 pt-3 text-[11px]">
          {onResetLayout && (
            <button onClick={onResetLayout} className="text-slate-400 hover:text-slate-200" title="Forget where the boxes were dragged - lay them out along the hand-offs">
              ✨ Re-arrange its map
            </button>
          )}
          {onDelete && (
            <button onClick={onDelete} className="text-red-300 hover:text-red-200" title="The sub-process goes; its function points and links stay">
              Delete this sub-process
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** The hand-offs between two sub-processes (an arrow on the process map). */
export function LinkPanel({
  link,
  nodes,
  labelOf,
  color,
  onProcess,
  onEdge,
}: {
  link: ProcLink;
  nodes: Record<string, MapNode>;
  labelOf: (key: string) => string;
  color: (key: string) => string;
  onProcess: (key: string) => void;
  onEdge: (edge: MapEdge) => void;
}) {
  const name = (key: string) => (
    <button onClick={() => onProcess(key)} className="inline-flex items-center gap-1.5 hover:text-sky-300" title="Open this sub-process">
      <span className="h-2 w-2 rounded-full" style={{ background: color(key) }} />
      {labelOf(key)}
    </button>
  );
  return (
    <div className={panel}>
      <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Hand-offs between sub-processes</p>
      <p className="mt-1 text-sm text-slate-100">
        {name(link.from)} <span className="text-slate-500">→</span> {name(link.to)}
      </p>
      <ul className="mt-3 space-y-1">
        {link.edges.map((e) => (
          <li key={`${e.source}>${e.target}>${e.kind}`}>
            <button onClick={() => onEdge(e)} className="w-full rounded px-1.5 py-1 text-left text-xs text-slate-300 hover:bg-slate-800" title="Open this link on its sub-process map">
              {nodes[e.source]?.icon} {nodes[e.source]?.label ?? e.source} <span className="text-slate-500">→</span> {nodes[e.target]?.icon}{" "}
              {nodes[e.target]?.label ?? e.target}
              {e.kind === "auto" && <span className="ml-1 text-amber-300">⚡</span>}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
