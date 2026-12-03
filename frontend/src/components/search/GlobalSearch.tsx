import { useEffect, useMemo, useRef, useState } from "react";
import { intentCatalog, searchEverything, type SearchHit, type SearchKind, type SearchResults } from "../../api/client";
import type { EntityType, IntentDef } from "../../api/types";
import { Modal } from "../ui/Overlay";
import { requestPageFind } from "./PageFind";

/** One search box for the whole application (top bar, or "/" anywhere): records of every kind the user's pages show,
 * the pages themselves and the actions they may run. Results are grouped by kind with counts; chips narrow to a
 * kind or a status; "Refine" builds the advanced query (field:value, created:, amount:, -exclude) for people who
 * don't want to type it; recent and saved searches are kept per user in this browser. */

const OPENS_IN_PANEL = new Set(["party", "lead", "opportunity", "quote", "order"]);

type Row =
  | { kind: "hit"; hit: SearchHit; group: string; icon: string }
  | { kind: "page"; id: string; label: string; group: string }
  | { kind: "action"; intent: IntentDef }
  | { kind: "ask" }
  | { kind: "recent"; q: string; saved: boolean };

function store<T>(key: string, fallback: T): T {
  try { return JSON.parse(localStorage.getItem(key) || "null") ?? fallback; } catch { return fallback; }
}
function keep(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* not remembered */ }
}

/** The words of the query worth highlighting (not the field:value parts). */
function highlightWords(q: string): string[] {
  const out: string[] = [];
  for (const m of q.matchAll(/"([^"]+)"|(\S+)/g)) {
    const t = m[1] ?? m[2];
    if (!t || t.startsWith("-") || /^[a-z_]+:/i.test(t) || t.startsWith("#")) continue;
    if (t.length > 1) out.push(t.toLowerCase());
  }
  return out;
}

export function Mark({ text, words }: { text: string; words: string[] }) {
  if (!words.length || !text) return <>{text}</>;
  const re = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "ig");
  const parts = text.split(re);
  return <>{parts.map((p, i) => (i % 2 ? <mark key={i} className="rounded-sm bg-amber-300/40 px-0.5 text-inherit">{p}</mark> : p))}</>;
}

const HELP: [string, string][] = [
  ["acme north", "every word must match"],
  ['"fibre cut"', "an exact phrase"],
  ["-cancelled", "leave out a word"],
  ["type:order,ticket", "only these kinds"],
  ["status:open|diagnosing", "one of these values"],
  ["email:@gmail.com", "a field of the record"],
  ["#42 · BRT-…", "a record number or BRT ID"],
  ["created:7d", "last 7 days (24h, 3m, >2026-11-01, a..b)"],
  ["amount:>1000", "a number (>, <, 500..2000)"],
];

const WITHIN = [["", "Any time"], ["24h", "Last 24 hours"], ["7d", "Last 7 days"], ["30d", "Last 30 days"], ["90d", "Last 90 days"], ["1y", "Last year"]] as const;

export default function GlobalSearch({ onClose, userId, initial = "", pages, onOpenTab, openRecord, openCustomer360, requestIntent, runIntent, canRun }: {
  onClose: () => void;
  userId: number;
  initial?: string;
  pages: { id: string; label: string; group: string }[];
  onOpenTab: (id: string) => void;
  openRecord: (t: EntityType, id: number) => void;
  openCustomer360?: (partyId: number) => void;
  requestIntent: (text: string) => void;
  runIntent: (code: string) => void;
  canRun: (code: string) => boolean;
}) {
  const recentKey = `brt360.search.recent.${userId}`;
  const savedKey = `brt360.search.saved.${userId}`;
  const [q, setQ] = useState(initial);
  const [kind, setKind] = useState<string>("");
  const [res, setRes] = useState<SearchResults | null>(null);
  const [kinds, setKinds] = useState<SearchKind[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [active, setActive] = useState(0);
  const [refine, setRefine] = useState(false);
  const [recent, setRecent] = useState<string[]>(() => store(recentKey, []));
  const [saved, setSaved] = useState<string[]>(() => store(savedKey, []));
  const [intents, setIntents] = useState<IntentDef[]>([]);
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => { input.current?.focus(); input.current?.select(); }, []);
  useEffect(() => { intentCatalog().then((c) => setIntents(c.intents)).catch(() => setIntents([])); }, []);
  // what can be searched (the kinds this user's pages show)
  useEffect(() => { searchEverything("").then((r) => setKinds(r.kinds)).catch(() => undefined); }, []);

  useEffect(() => {
    const text = q.trim();
    if (!text) { setRes(null); setError(""); return; }
    const ctl = new AbortController();
    const timer = window.setTimeout(() => {
      setBusy(true);
      searchEverything(text, { kinds: kind ? [kind] : undefined, limit: kind ? 25 : 6, signal: ctl.signal })
        .then((r) => { setRes(r); setError(""); setActive(0); })
        .catch((e) => { if (!ctl.signal.aborted) setError(e instanceof Error ? e.message : "Search failed"); })
        .finally(() => { if (!ctl.signal.aborted) setBusy(false); });
    }, 180);
    return () => { ctl.abort(); window.clearTimeout(timer); };
  }, [q, kind]);

  const words = useMemo(() => highlightWords(q), [q]);
  const plain = q.trim().toLowerCase();
  const pageHits = useMemo(() => !plain || plain.includes(":") ? [] : pages.filter((p) => p.label.toLowerCase().includes(plain) || p.group.toLowerCase().includes(plain)).slice(0, 4), [pages, plain]);
  const actionHits = useMemo(() => {
    if (!plain || plain.includes(":") || plain.length < 2) return [];
    const ws = plain.split(/\s+/);
    return intents.filter((i) => canRun(i.code) && ws.every((w) => `${i.label} ${i.description} ${i.code}`.toLowerCase().includes(w))).slice(0, 4);
  }, [intents, plain, canRun]);

  const rows: Row[] = useMemo(() => {
    if (!plain) return [...saved.map((s) => ({ kind: "recent", q: s, saved: true }) as Row), ...recent.filter((r) => !saved.includes(r)).map((r) => ({ kind: "recent", q: r, saved: false }) as Row)];
    const out: Row[] = [];
    for (const g of res?.groups ?? []) for (const hit of g.items) out.push({ kind: "hit", hit, group: g.label, icon: g.icon });
    if (!kind) {
      pageHits.forEach((p) => out.push({ kind: "page", id: p.id, label: p.label, group: p.group }));
      actionHits.forEach((intent) => out.push({ kind: "action", intent }));
    }
    out.push({ kind: "ask" });
    return out;
  }, [plain, res, kind, pageHits, actionHits, recent, saved]);

  useEffect(() => { list.current?.querySelector(`[data-row="${active}"]`)?.scrollIntoView({ block: "nearest" }); }, [active]);

  const remember = () => {
    const text = q.trim();
    if (!text) return;
    const next = [text, ...recent.filter((r) => r !== text)].slice(0, 8);
    setRecent(next);
    keep(recentKey, next);
  };
  const toggleSaved = (text: string) => {
    const next = saved.includes(text) ? saved.filter((s) => s !== text) : [text, ...saved].slice(0, 12);
    setSaved(next);
    keep(savedKey, next);
  };

  const openHit = (hit: SearchHit, how: "default" | "c360" = "default") => {
    remember();
    onClose();
    if (how === "c360" && hit.party_id && openCustomer360) return openCustomer360(hit.party_id);
    if (hit.entity_type && OPENS_IN_PANEL.has(hit.entity_type)) return openRecord(hit.entity_type as EntityType, hit.id);
    onOpenTab(hit.page);
    // land on the page with its rows narrowed to this record
    const key = hit.title.split(" · ")[0].replace(/^(Bill|Ticket|Work order|Line)\s+/i, "");
    requestPageFind(key);
  };
  const choose = (row: Row | undefined) => {
    if (!row) return;
    if (row.kind === "hit") return openHit(row.hit);
    if (row.kind === "recent") { setQ(row.q); input.current?.focus(); return; }
    remember();
    onClose();
    if (row.kind === "page") onOpenTab(row.id);
    else if (row.kind === "action") runIntent(row.intent.code);
    else requestIntent(q.trim());
  };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(rows.length - 1, a + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(0, a - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); const row = rows[active]; if (row?.kind === "hit" && e.altKey) openHit(row.hit, "c360"); else choose(row); }
    else if (e.key === "Tab" && kinds.length) {
      e.preventDefault();
      const order = ["", ...kinds.map((k) => k.key)];
      const i = order.indexOf(kind);
      setKind(order[(i + (e.shiftKey ? -1 : 1) + order.length) % order.length]);
    }
  };

  const add = (token: string) => {
    const t = token.trim();
    if (!t) return;
    setQ((cur) => (cur.trim() ? `${cur.trim()} ${t}` : t));
    input.current?.focus();
  };
  const counts = new Map((res?.groups ?? []).map((g) => [g.kind, g.total]));
  const selected = res?.groups.find((g) => g.kind === kind) ?? (res?.groups.length === 1 ? res.groups[0] : undefined);

  const rowClass = (i: number) => `flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm ${i === active ? "bg-sky-500/15 ring-1 ring-sky-500/40" : "hover:bg-slate-800/60"}`;

  return (
    <Modal onClose={onClose} size="xl" flush title="Search" icon="🔎"
      subtitle={<>Customers, contacts, deals, orders, tickets, outages, bills, lines, services, premises, products, pages and actions · <kbd className="font-sans">↑↓</kbd> move · <kbd className="font-sans">Enter</kbd> open · <kbd className="font-sans">Alt+Enter</kbd> Customer 360 · <kbd className="font-sans">Tab</kbd> next kind</>}>
      <div className="sticky top-0 z-10 border-b border-slate-800 bg-slate-900 px-5 pb-3 pt-4">
        <div className="flex items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <input ref={input} value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={onKey} aria-label="Search everything" spellCheck={false}
              placeholder='Try: acme · #42 · status:open type:ticket · "fibre cut" created:7d'
              className="h-11 w-full rounded-lg border border-slate-700 bg-slate-950/40 pl-3 pr-20 text-[15px] text-slate-100 outline-none focus:border-sky-500" />
            <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-xs text-slate-500">{busy ? "Searching…" : res ? `${res.total.toLocaleString()} found` : ""}</span>
          </div>
          {q.trim() && (
            <button type="button" onClick={() => toggleSaved(q.trim())} title={saved.includes(q.trim()) ? "Remove from saved searches" : "Save this search"}
              className={`h-11 rounded-lg border px-3 text-sm ${saved.includes(q.trim()) ? "border-amber-500/50 text-amber-400" : "border-slate-700 text-slate-400 hover:text-slate-200"}`}>
              {saved.includes(q.trim()) ? "★" : "☆"}
            </button>
          )}
          <button type="button" onClick={() => setRefine((r) => !r)} aria-expanded={refine}
            className={`h-11 rounded-lg border px-3 text-sm font-medium ${refine ? "border-sky-500 text-sky-400" : "border-slate-700 text-slate-300 hover:border-slate-500"}`}>
            Refine
          </button>
        </div>

        {/* narrow to one kind */}
        {kinds.length > 0 && (
          <div className="mt-2.5 flex flex-wrap gap-1.5" role="tablist" aria-label="Kind of record">
            {[{ key: "", label: "All", icon: "" } as SearchKind, ...kinds].map((k) => {
              const n = k.key ? counts.get(k.key) : res?.total;
              const on = kind === k.key;
              if (k.key && plain && !on && !n && res) return null;
              return (
                <button key={k.key || "all"} type="button" role="tab" aria-selected={on} onClick={() => { setKind(k.key); input.current?.focus(); }}
                  className={`rounded-full border px-2.5 py-1 text-xs font-medium ${on ? "border-sky-500 bg-sky-500/15 text-sky-300" : "border-slate-700 text-slate-400 hover:text-slate-200"}`}>
                  {k.icon && <span className="mr-1">{k.icon}</span>}{k.label}{n !== undefined && plain ? <span className="ml-1 text-slate-500">{n}</span> : null}
                </button>
              );
            })}
          </div>
        )}

        {/* how the query was read, and status chips for the kind in view */}
        {res && (res.understood.length > 0 || res.notes.length > 0 || (selected?.facets.length ?? 0) > 0) && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
            {res.understood.length > 0 && <span className="text-slate-500">Searching for:</span>}
            {res.understood.map((u) => <span key={u} className="rounded bg-slate-800 px-1.5 py-0.5 text-slate-300">{u}</span>)}
            {res.notes.map((n) => <span key={n} className="rounded bg-amber-500/10 px-1.5 py-0.5 text-amber-400">⚠ {n}</span>)}
            {selected && selected.facets.length > 1 && <>
              <span className="ml-2 text-slate-500">{selected.label} by status:</span>
              {selected.facets.map((f) => (
                <button key={f.value} type="button" onClick={() => { setKind(selected.kind); add(`status:${f.value.toLowerCase().replace(/\s+/g, "_")}`); }}
                  className="rounded-full border border-slate-700 px-2 py-0.5 text-slate-300 hover:border-sky-500">{f.value.replace(/_/g, " ")} <span className="text-slate-500">{f.count}</span></button>
              ))}
            </>}
          </div>
        )}

        {refine && <Refine kinds={kinds} kind={kind} onKind={setKind} onAdd={add} />}
      </div>

      <div ref={list} className="min-h-[40vh] space-y-3 px-3 py-3">
        {error && <p className="px-2 text-sm text-red-400">{error}</p>}

        {!plain && (
          <div className="grid gap-4 px-2 md:grid-cols-[1fr_1fr]">
            <div>
              <p className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">{saved.length ? "Saved and recent" : "Recent searches"}</p>
              {rows.length === 0 && <p className="text-sm text-slate-500">Your searches will show here.</p>}
              {rows.map((row, i) => row.kind === "recent" && (
                <div key={row.q} data-row={i} className={rowClass(i)}>
                  <button type="button" className="min-w-0 flex-1 truncate text-left text-slate-300" onClick={() => choose(row)}>{row.saved ? "★ " : "↺ "}{row.q}</button>
                  <button type="button" className="text-xs text-slate-500 hover:text-slate-200" title={row.saved ? "Unsave" : "Save"} onClick={() => toggleSaved(row.q)}>{row.saved ? "Unsave" : "Save"}</button>
                </div>
              ))}
            </div>
            <div>
              <p className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">How to search</p>
              <dl className="space-y-1 text-xs">
                {HELP.map(([ex, what]) => (
                  <div key={ex} className="flex gap-2">
                    <dt><button type="button" onClick={() => add(ex.split(" · ")[0])} className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-sky-300 hover:bg-slate-700">{ex}</button></dt>
                    <dd className="text-slate-400">{what}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        )}

        {plain && (res?.groups ?? []).map((g) => (
          <section key={g.kind} aria-label={g.label}>
            <div className="flex items-center gap-2 px-2 pb-1">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">{g.icon} {g.label}</span>
              <span className="text-[11px] text-slate-600">{g.total > g.items.length ? `${g.items.length} of ${g.total.toLocaleString()}` : g.total}</span>
              {g.total > g.items.length && kind !== g.kind && (
                <button type="button" onClick={() => setKind(g.kind)} className="ml-auto text-xs text-sky-400 hover:underline">Show all {g.label.toLowerCase()} →</button>
              )}
            </div>
            {g.items.map((hit) => {
              const i = rows.findIndex((r) => r.kind === "hit" && r.hit === hit);
              return (
                <div key={hit.id} data-row={i} className={rowClass(i)} onMouseEnter={() => setActive(i)}>
                  <button type="button" onClick={() => openHit(hit)} className="flex min-w-0 flex-1 items-center gap-3 text-left">
                    <span className="w-6 shrink-0 text-center">{g.icon}</span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium text-slate-100"><Mark text={hit.title} words={words} /></span>
                      <span className="block truncate text-xs text-slate-400"><Mark text={hit.hint} words={words} />{hit.brt_id ? <span className="ml-2 text-slate-600">{hit.brt_id}</span> : null}</span>
                    </span>
                    {hit.status && <span className="shrink-0 rounded-full bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">{hit.status.replace(/_/g, " ")}</span>}
                  </button>
                  {hit.party_id && openCustomer360 && (
                    <button type="button" onClick={() => openHit(hit, "c360")} title="Open the customer in Customer 360 (Alt+Enter)" className="shrink-0 rounded-md px-2 py-1 text-xs text-slate-400 hover:bg-slate-800 hover:text-sky-300">360</button>
                  )}
                </div>
              );
            })}
          </section>
        ))}

        {plain && res && res.groups.length === 0 && !busy && (
          <p className="px-3 py-2 text-sm text-slate-400">No records match{kind ? ` in ${kinds.find((k) => k.key === kind)?.label.toLowerCase()}` : ""}. Try fewer words, another kind, or ask below.</p>
        )}

        {plain && rows.some((r) => r.kind === "page" || r.kind === "action") && (
          <section aria-label="Pages and actions">
            <p className="px-2 pb-1 text-[11px] font-bold uppercase tracking-wider text-slate-500">Pages and actions</p>
            {rows.map((row, i) => (row.kind === "page" || row.kind === "action") && (
              <button key={row.kind === "page" ? row.id : row.intent.code} type="button" data-row={i} className={rowClass(i)} onMouseEnter={() => setActive(i)} onClick={() => choose(row)}>
                <span className="w-6 shrink-0 text-center">{row.kind === "page" ? "📄" : row.intent.icon || "⚡"}</span>
                <span className="min-w-0 flex-1 truncate">
                  {row.kind === "page" ? <>Go to <b className="text-slate-100"><Mark text={row.label} words={words} /></b> <span className="text-xs text-slate-500">{row.group}</span></>
                    : <><b className="text-slate-100"><Mark text={row.intent.label} words={words} /></b> <span className="text-xs text-slate-500">{row.intent.code}</span></>}
                </span>
              </button>
            ))}
          </section>
        )}

        {plain && rows.map((row, i) => row.kind === "ask" && (
          <button key="ask" type="button" data-row={i} className={rowClass(i)} onMouseEnter={() => setActive(i)} onClick={() => choose(row)}>
            <span className="w-6 shrink-0 text-center">✨</span>
            <span className="min-w-0 flex-1 truncate">Ask BRT 360: <span className="text-slate-100">“{q.trim()}”</span> <span className="text-xs text-slate-500">questions, totals, trends, or run it as an action</span></span>
          </button>
        ))}
      </div>
    </Modal>
  );
}

/** The advanced search without the syntax: pick a field and a value, a time window, an amount, words to leave out. */
function Refine({ kinds, kind, onKind, onAdd }: { kinds: SearchKind[]; kind: string; onKind: (k: string) => void; onAdd: (token: string) => void }) {
  const fields = useMemo(() => {
    const pool = kind ? kinds.filter((k) => k.key === kind) : kinds;
    return [...new Set(pool.flatMap((k) => k.fields))].filter((f) => f !== "created" && f !== "amount").sort();
  }, [kinds, kind]);
  const [field, setField] = useState("");
  const [value, setValue] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [min, setMin] = useState("");
  const [max, setMax] = useState("");
  const [without, setWithout] = useState("");
  const quote = (v: string) => (/\s/.test(v) ? `"${v}"` : v);
  const cls = "h-8 rounded-md border border-slate-700 bg-slate-950/40 px-2 text-xs text-slate-200";
  return (
    <div className="mt-3 grid gap-2 rounded-lg border border-slate-800 bg-slate-950/30 p-3 text-xs sm:grid-cols-2">
      <label className="flex items-center gap-2"><span className="w-16 shrink-0 text-slate-400">Kind</span>
        <select className={`${cls} flex-1`} value={kind} onChange={(e) => onKind(e.target.value)}>
          <option value="">Everything</option>
          {kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
        </select>
      </label>
      <div className="flex items-center gap-2"><span className="w-16 shrink-0 text-slate-400">Field</span>
        <select className={`${cls} w-28`} value={field} onChange={(e) => setField(e.target.value)} aria-label="Field">
          <option value="">choose…</option>
          {fields.map((f) => <option key={f} value={f}>{f}</option>)}
        </select>
        <input className={`${cls} min-w-0 flex-1`} value={value} onChange={(e) => setValue(e.target.value)} placeholder="contains… (a|b for either)" aria-label="Value"
          onKeyDown={(e) => { if (e.key === "Enter" && field && value) { onAdd(`${field}:${quote(value)}`); setValue(""); } }} />
        <button type="button" disabled={!field || !value} onClick={() => { onAdd(`${field}:${quote(value)}`); setValue(""); }} className="rounded-md bg-sky-600 px-2 py-1 font-medium text-white disabled:opacity-40">Add</button>
      </div>
      <div className="flex items-center gap-2"><span className="w-16 shrink-0 text-slate-400">Created</span>
        <select className={cls} defaultValue="" onChange={(e) => e.target.value && onAdd(`created:${e.target.value}`)} aria-label="Created within">
          {WITHIN.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <input type="date" className={cls} value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From" />
        <span className="text-slate-500">to</span>
        <input type="date" className={cls} value={to} onChange={(e) => setTo(e.target.value)} aria-label="To" />
        <button type="button" disabled={!from && !to} onClick={() => { onAdd(`created:${from}..${to}`); setFrom(""); setTo(""); }} className="rounded-md border border-slate-700 px-2 py-1 disabled:opacity-40">Add</button>
      </div>
      <div className="flex items-center gap-2"><span className="w-16 shrink-0 text-slate-400">Amount</span>
        <input className={`${cls} w-24`} value={min} onChange={(e) => setMin(e.target.value)} placeholder="min" inputMode="decimal" aria-label="Minimum amount" />
        <span className="text-slate-500">to</span>
        <input className={`${cls} w-24`} value={max} onChange={(e) => setMax(e.target.value)} placeholder="max" inputMode="decimal" aria-label="Maximum amount" />
        <button type="button" disabled={!min && !max} onClick={() => { onAdd(min && max ? `amount:${min}..${max}` : min ? `amount:>=${min}` : `amount:<=${max}`); setMin(""); setMax(""); }}
          className="rounded-md border border-slate-700 px-2 py-1 disabled:opacity-40">Add</button>
      </div>
      <div className="flex items-center gap-2 sm:col-span-2"><span className="w-16 shrink-0 text-slate-400">Without</span>
        <input className={`${cls} min-w-0 flex-1`} value={without} onChange={(e) => setWithout(e.target.value)} placeholder="words to leave out" aria-label="Words to leave out"
          onKeyDown={(e) => { if (e.key === "Enter" && without.trim()) { onAdd(without.trim().split(/\s+/).map((w) => `-${w}`).join(" ")); setWithout(""); } }} />
        <button type="button" disabled={!without.trim()} onClick={() => { onAdd(without.trim().split(/\s+/).map((w) => `-${w}`).join(" ")); setWithout(""); }} className="rounded-md border border-slate-700 px-2 py-1 disabled:opacity-40">Add</button>
      </div>
    </div>
  );
}
