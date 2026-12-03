import { useState } from "react";
import { useWorkspace } from "../../workspace";
import { BTN, Chip, Panel } from "../fieldservice/ui";
import { money } from "../fieldservice/style";
import type { TreeNode } from "./types";

const CLASS_LABEL: Record<string, string> = {
  customer: "Customer", billing_aggregator: "Billing aggregator", billing: "Billing account",
  service_aggregator: "Service aggregator", service: "Service account",
};
const CLASS_TONE: Record<string, "sky" | "emerald" | "violet" | "amber" | "slate"> = {
  customer: "sky", service: "emerald", billing: "violet", service_aggregator: "emerald", billing_aggregator: "violet",
};
const CLASS_ICON: Record<string, string> = { customer: "🏢", billing_aggregator: "🗂️", billing: "🧾", service_aggregator: "🗃️", service: "📍" };
const ADD_LABEL: Record<string, string> = {
  customer: "Subsidiary", billing_aggregator: "Billing aggregator", billing: "Billing account", service_aggregator: "Service aggregator", service: "Service account",
};

const METHOD: Record<string, string> = { credit_card: "card", auto_debit: "auto-debit", bill_me: "invoice" };

function Node({ node, current, depth, open, toggle, customerId }: {
  node: TreeNode; current: number; depth: number; open: Set<number>; toggle: (id: number) => void; customerId: number;
}) {
  const { runIntent, canRun, openRecord } = useWorkspace();
  const expanded = open.has(node.party_id);
  const profiles = node.billing_profiles ?? [];
  const services = node.service_list ?? [];
  const hasDetail = profiles.length > 0 || services.length > 0 || node.account_class === "billing" || node.account_class === "service";
  const isBilling = node.account_class === "billing" || (node.account_class === "customer" && profiles.length > 0);
  const link = "text-[11px] text-sky-400 hover:text-sky-300";

  return (
    <li>
      <div
        className={`group flex flex-wrap items-center gap-2 rounded-lg px-2 py-1.5 ${node.party_id === current ? "bg-sky-500/10" : "hover:bg-slate-800/40"}`}
        style={{ marginLeft: depth * 18 }}
      >
        <button
          type="button"
          className="w-4 text-center text-xs text-slate-500 disabled:opacity-30"
          onClick={() => toggle(node.party_id)}
          disabled={!hasDetail && node.children.length === 0}
          aria-label={expanded ? `Collapse ${node.name}` : `Expand ${node.name}`}
          aria-expanded={expanded}
        >
          {node.children.length === 0 && !hasDetail ? "·" : expanded ? "▾" : "▸"}
        </button>
        <span aria-hidden>{CLASS_ICON[node.account_class] ?? "•"}</span>
        {node.party_id === current ? (
          <span className="text-sm font-semibold text-sky-200">{node.name}</span>
        ) : (
          <button type="button" className="text-sm text-slate-200 hover:text-sky-300" onClick={() => openRecord("party", node.party_id)}>
            {node.name}
          </button>
        )}
        <Chip tone={CLASS_TONE[node.account_class] ?? "slate"}>{CLASS_LABEL[node.account_class] ?? node.account_class}</Chip>
        {!node.good_standing && <Chip tone="red">blocked{node.block_reason ? `: ${node.block_reason}` : ""}</Chip>}
        {node.site && <span className="text-[11px] text-slate-500">{node.site}</span>}
        <span className="ml-auto flex flex-wrap items-center gap-3 text-[11px] text-slate-500">
          {node.billing_account && <span title="Balance of this billing account">{money(node.billing_account.balance)}</span>}
          {(node.services_billed_here ?? 0) > 0 && <span title="Services this account pays for">pays for {node.services_billed_here}</span>}
          <span title="Services installed on this account and the accounts under it">
            {node.rollup_services} service{node.rollup_services === 1 ? "" : "s"}
          </span>
        </span>
      </div>

      {expanded && (
        <div className="mb-1 space-y-1.5 border-l border-slate-800 py-1 pl-3 text-xs" style={{ marginLeft: depth * 18 + 26 }}>
          {isBilling && (
            <div>
              <p className="font-semibold text-slate-400">Billing profiles</p>
              {profiles.length === 0 ? (
                <p className="text-slate-500">None yet - services billed here use the default profile made on the first bill.</p>
              ) : (
                <ul className="mt-0.5 space-y-0.5">
                  {profiles.map((p) => (
                    <li key={p.id} className="flex flex-wrap items-center gap-1.5 text-slate-300">
                      <span>{p.name}</span>
                      {p.primary && <Chip tone="sky">primary</Chip>}
                      <span className="text-slate-500">
                        {p.frequency} · {METHOD[p.payment_method] ?? p.payment_method} · {p.bill_media}
                      </span>
                      {p.status === "red" && <Chip tone="red">blocked</Chip>}
                      {p.status === "yellow" && <Chip tone="amber">in collections</Chip>}
                    </li>
                  ))}
                </ul>
              )}
              {canRun("INT-74") && (
                <button type="button" className={link} onClick={() => runIntent("INT-74", { party_id: node.party_id, new: true })}>
                  + Billing profile
                </button>
              )}
            </div>
          )}
          {(services.length > 0 || node.account_class === "service") && (
            <div>
              <p className="font-semibold text-slate-400">Services installed here</p>
              {services.length === 0 ? (
                <p className="text-slate-500">No services yet.</p>
              ) : (
                <ul className="mt-0.5 space-y-0.5">
                  {services.map((s) => (
                    <li key={s.asset_id} className="flex flex-wrap items-center gap-1.5 text-slate-300">
                      <span>{s.name}</span>
                      <Chip tone={s.status === "active" ? "emerald" : "amber"}>{s.status}</Chip>
                      <span className="text-slate-500">
                        billed to {s.billed_to || "—"}
                        {s.billing_profile ? ` · ${s.billing_profile}` : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {canRun("INT-106") && (node.account_class === "service" || node.account_class === "customer") && (
                <button
                  type="button"
                  className={link}
                  onClick={() => runIntent("INT-106", { party_id: customerId, service_account_party_id: node.party_id })}
                >
                  + Order a service here
                </button>
              )}
            </div>
          )}
          {canRun("INT-72") && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 pt-0.5">
              {(node.allowed_children ?? []).map((cls) => (
                <button key={cls} type="button" className={link} onClick={() => runIntent("INT-72", { parent_id: node.party_id, account_class: cls })}>
                  + {ADD_LABEL[cls] ?? cls}
                </button>
              ))}
              <button type="button" className={link} onClick={() => runIntent("INT-72", { party_id: node.party_id })}>
                Move / reclassify
              </button>
            </div>
          )}
        </div>
      )}

      {expanded && node.children.length > 0 && (
        <ul>
          {node.children.map((c) => (
            <Node key={c.party_id} node={c} current={current} depth={depth + 1} open={open} toggle={toggle} customerId={customerId} />
          ))}
        </ul>
      )}
    </li>
  );
}

function ids(node: TreeNode, out: number[] = []): number[] {
  out.push(node.party_id);
  node.children.forEach((c) => ids(c, out));
  return out;
}

function pathTo(node: TreeNode, target: number): number[] | null {
  if (node.party_id === target) return [node.party_id];
  for (const c of node.children) {
    const hit = pathTo(c, target);
    if (hit) return [node.party_id, ...hit];
  }
  return null;
}

/** Customer 360 > Hierarchy: the account hierarchy, Siebel style - customer, billing / service aggregators,
 * billing accounts with their billing profiles, service accounts with their services and who pays for them. */
export default function AccountHierarchy({ tree, current }: { tree: TreeNode; current: number }) {
  const { runIntent, canRun } = useWorkspace();
  // open: the path to the account being viewed and that account itself
  const [open, setOpen] = useState<Set<number>>(() => new Set(pathTo(tree, current) ?? [tree.party_id]));
  const toggle = (id: number) => setOpen((s) => {
    const next = new Set(s);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    return next;
  });
  const flat = tree.children.length === 0;
  const all = ids(tree);

  return (
    <Panel
      title="Account hierarchy"
      className="lg:col-span-2"
      action={
        <span className="flex flex-wrap gap-2">
          <button type="button" className={BTN} onClick={() => setOpen(new Set(all))}>Expand all</button>
          <button type="button" className={BTN} onClick={() => setOpen(new Set([tree.party_id]))}>Collapse</button>
          {canRun("INT-72") ? (
            <button type="button" className={BTN} onClick={() => runIntent("INT-72", { parent_id: current, account_class: "service" })}>+ Child account</button>
          ) : null}
        </span>
      }
    >
      {flat && (
        <p className="mb-2 rounded-lg border border-slate-800 bg-slate-900/40 p-2 text-xs text-slate-400">
          This customer has no child accounts - it is its own billing and service account. Add billing accounts (who pays, with their billing
          profiles) and service accounts (where services are installed) to bill centrally or per site.
        </p>
      )}
      <ul className="space-y-0.5">
        <Node node={tree} current={current} depth={0} open={open} toggle={toggle} customerId={tree.party_id} />
      </ul>
      <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
        {Object.entries(CLASS_LABEL).map(([k, v]) => (
          <span key={k}>
            {CLASS_ICON[k]} {v}
          </span>
        ))}
      </p>
    </Panel>
  );
}
