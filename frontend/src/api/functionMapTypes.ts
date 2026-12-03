/** Admin -> Functional Map (backend: orchestration/function_map.py). */

export interface MapLane {
  key: string;
  label: string;
}

export interface MapNode {
  code: string;
  label: string;
  default_label: string;
  icon: string;
  lane: string;
  default_lane: string;
  description: string;
  phrases?: string[];
  examples?: string[];
  target: string | null;
  segment: string | null;
  /** false when the tenant doesn't sell to this segment (B2B / B2C) */
  served?: boolean;
  active: boolean;
  kind: "builtin" | "custom";
  flow_id?: number | null;
  in_vanilla: boolean;
  x: number;
  /** offset from the top of its lane */
  dy: number;
}

/** A link's condition: field is entities.<input>, result.<output> or
 * record.<field> of the step the link leaves; "otherwise" = when none of that
 * step's other conditions holds. */
export interface MapCondition {
  field?: string;
  operator: string;
  value?: string;
}

export interface MapEdge {
  source: string;
  target: string;
  /** next = offered as the next step; auto = runs by itself (a Flow Studio automation) */
  kind: "next" | "auto";
  why?: string;
  /** offered / run only when this holds; none = always */
  when?: MapCondition | null;
  flow_id?: number;
  flow_name?: string;
  active?: boolean;
  /** an automation drawn on the map (others are changed in Flow Studio) */
  by_map?: boolean;
}

export interface MapProcess {
  key: string;
  label: string;
  steps: string[];
  /** the tenant's own sub-process (not one of BRT's) */
  tenant?: boolean;
  /** why a process of the tenant's own has no steps on the map */
  empty_reason?: string;
  /** the process's switches (B2C New Connect: the sales path) - set in a version, live when it is activated */
  option_specs?: Record<string, { label: string; default: string; values: Record<string, string> }>;
  options?: Record<string, string>;
  /** who receives the process's hand-overs (Presales, Sales Ops, CPMO ...): role -> position name, as it runs with this map */
  handoff_specs?: Record<string, { label: string; words: string; step: string }>;
  handoffs?: Record<string, string>;
  /** set in the editor: the hand-overs were changed in this draft (they go into the version) */
  handoffs_set?: boolean;
  /** the TM Forum eTOM process element each step stands for (the B2C processes) */
  etom?: Record<string, string>;
  /** what a step is called in this process when narrower than its intent's name (B2C mobile: Number feasibility) */
  step_labels?: Record<string, string>;
}

/** A version's change to a sub-process: BRT's (its key - steps, a new name, its switches) or the tenant's own. */
export interface MapProcessOverride {
  key: string;
  label?: string;
  steps: string[];
  options?: Record<string, string>;
  handoffs?: Record<string, string>;
}

/** Where the boxes sit: on the process map (key "__processes__") and on each sub-process map (its key). */
export type MapLayouts = Record<string, Record<string, { x: number; y: number }>>;

export interface MapDifference {
  kind: string;
  code: string;
  text: string;
}

export interface FunctionMap {
  lanes: MapLane[];
  nodes: MapNode[];
  edges: MapEdge[];
  processes: MapProcess[];
  process_overrides?: MapProcessOverride[];
  /** the organization's active positions - who a process's hand-overs can go to */
  org_positions?: string[];
  layouts?: MapLayouts;
  vanilla: boolean;
  saved_at?: string | null;
  saved_by?: string | null;
  customized?: boolean;
  differences?: MapDifference[];
  /** set when this is one of the tenant's versions */
  version?: MapVersion;
  /** what BRT released since the version was last saved, merged in */
  release_notes?: string[];
  /** processes designed in the Process Builder and put into this version - built when it is activated */
  builds?: MapBuild[];
}

export interface MapBuild {
  id: string;
  name: string;
  request: string;
  status: "pending" | "built";
  placement: { mode: "new" | "append" | "config"; label?: string; process_key?: string } | null;
  pieces: { engine: string; title: string }[];
  made: { kind: string; id: number | string; name: string; where: string }[];
}

export interface MapSimulation {
  ok: boolean;
  builds: { name: string; ok: boolean; message?: string; checks: { component: string; title: string; ok: boolean; message: string }[] }[];
  plan: MapPlan;
  impact: { headline?: string } | null;
}

/** One of the tenant's versions of the map: drafts are worked on, the active
 * one drives the business, retired ones are kept to activate again. */
export interface MapVersion {
  id: number;
  number: number;
  /** v3 = 0, v3.1 = 1 ... (Revise) */
  revision?: number;
  /** "v3" or "v3.1" */
  label?: string;
  parent_id?: number | null;
  /** made in an administrator's workspace - changed only there, live only with its release */
  workspace_id?: number | null;
  workspace?: string | null;
  workspace_status?: string | null;
  /** the administrator working on this draft - nobody else changes it meanwhile */
  locked_by?: { user_id: number; user: string | null; workspace: string | null; since: string } | null;
  name: string;
  notes: string;
  status: "draft" | "active" | "retired";
  based_on: string;
  created_at: string | null;
  created_by: string | null;
  updated_at: string | null;
  activated_at: string | null;
  activated_by: string | null;
}

export interface MapVersions {
  versions: MapVersion[];
  active_id: number | null;
  /** no version active - the tenant runs BRT's original map */
  on_original: boolean;
}

export interface MapChange {
  kind: string;
  engine: string;
  text: string;
  warning?: string | null;
  code?: string;
  source?: string;
  target?: string;
  /** a process the activation builds: its pieces */
  pieces?: string[];
}

export interface MapPlan {
  changes: MapChange[];
  problems: { text: string; code?: string; source?: string; target?: string }[];
  layout_only: boolean;
}

export interface MapDraft {
  nodes: Pick<MapNode, "code" | "label" | "lane" | "active" | "x" | "dy">[];
  edges: Pick<MapEdge, "source" | "target" | "kind" | "why" | "when">[];
  processes?: MapProcessOverride[];
  layouts?: MapLayouts;
}
