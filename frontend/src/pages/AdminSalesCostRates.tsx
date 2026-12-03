import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { errText, leadApi, money, type CostRate } from "../api/leadTracking";
import { Modal } from "../components/ui/Overlay";
import { Field, INPUT } from "./fieldservice/ui";

const BTN = "rounded-md border border-slate-700 px-2.5 py-1 text-xs font-semibold text-slate-300 transition hover:border-sky-500 hover:text-sky-300 disabled:opacity-50";
const BTN_PRIMARY = "rounded-md bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:opacity-50";
const TH = "px-2.5 py-2 font-semibold whitespace-nowrap";
const TD = "px-2.5 py-2 whitespace-nowrap";
const COLUMNS = ["email", "name", "hourly_cost", "per_km", "base_label", "base_lat", "base_lon", "base_address"] as const;

type Rates = { default: CostRate; people: CostRate[] };
type Edit = Partial<CostRate> & { base_address?: string };

/** A CSV line split into cells ("quoted, with commas" and "" kept). */
function cells(line: string): string[] {
  const out: string[] = [];
  let cur = "", q = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (q) {
      if (c === '"' && line[i + 1] === '"') { cur += '"'; i++; } else if (c === '"') q = false; else cur += c;
    } else if (c === '"') q = true;
    else if (c === "," || c === ";" || c === "\t") { out.push(cur.trim()); cur = ""; } else cur += c;
  }
  out.push(cur.trim());
  return out;
}
const csvCell = (v: unknown) => {
  const s = v === null || v === undefined ? "" : String(v);
  return /[",\n;]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

/** Sales cost rates - an administrator's set-up job: the organisation's default hourly cost and rate per km, and each
 * salesperson's own (and their base, where a visit's distance is measured from). Set many people at once, put them back
 * on the default, or import / export a sheet. A logged call or visit is priced with the rates of the day it is logged. */
export default function AdminSalesCostRates() {
  const [rates, setRates] = useState<Rates | null>(null);
  const [problem, setProblem] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [edit, setEdit] = useState<Edit | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [find, setFind] = useState("");
  const [position, setPosition] = useState("");
  const [department, setDepartment] = useState("");
  const [only, setOnly] = useState<"" | "own" | "default">("");
  const [bulk, setBulk] = useState({ hourly_cost: "", per_km: "", base_label: "", base_address: "" });
  const [sheet, setSheet] = useState<{ name: string; items: Record<string, string>[] } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = useCallback(() => leadApi.rates().then(setRates).catch((e) => setProblem(errText(e))), []);
  useEffect(() => { void load(); }, [load]);

  const positions = useMemo(() => [...new Set((rates?.people ?? []).flatMap((p) => p.positions ?? []))].sort(), [rates]);
  const departments = useMemo(() => [...new Set((rates?.people ?? []).flatMap((p) => p.departments ?? []))].sort(), [rates]);
  const shown = useMemo(() => {
    const words = find.trim().toLowerCase();
    return (rates?.people ?? []).filter((p) =>
      (!words || `${p.user_name} ${p.email} ${(p.positions ?? []).join(" ")} ${(p.departments ?? []).join(" ")}`.toLowerCase().includes(words)) &&
      (!position || (p.positions ?? []).includes(position)) && (!department || (p.departments ?? []).includes(department)) &&
      (!only || (only === "own" ? p.set : !p.set)));
  }, [rates, find, position, department, only]);
  const allShown = shown.length > 0 && shown.every((p) => picked.has(p.user_id!));

  const done = (msg: string, out?: Rates) => {
    if (out) setRates(out);
    setNote(msg);
    setProblem("");
  };
  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setProblem("");
    setNote("");
    try {
      await fn();
    } catch (e) {
      setProblem(errText(e));
    } finally {
      setBusy(false);
    }
  };

  const saveOne = () => act(async () => {
    if (!edit) return;
    const body = { ...edit };
    if (body.base_address) { body.base_lat = undefined; body.base_lon = undefined; }
    await leadApi.saveRate(body);
    setEdit(null);
    await load();
    done("Saved.");
  });
  const applyBulk = () => act(async () => {
    const num = (v: string) => (v.trim() === "" ? null : Number(v));
    const out = await leadApi.ratesBulk({
      user_ids: [...picked], hourly_cost: num(bulk.hourly_cost), per_km: num(bulk.per_km),
      base_label: bulk.base_label.trim() || undefined, base_address: bulk.base_address.trim() || undefined,
    });
    done(`Set for ${out.changed} ${out.changed === 1 ? "person" : "people"}.`, out);
    setBulk({ hourly_cost: "", per_km: "", base_label: "", base_address: "" });
  });
  const resetBulk = () => act(async () => {
    const out = await leadApi.ratesBulk({ user_ids: [...picked], reset: true });
    done(`${out.changed} ${out.changed === 1 ? "person is" : "people are"} back on the default.`, out);
    setPicked(new Set());
  });
  const importSheet = () => act(async () => {
    if (!sheet) return;
    const out = await leadApi.ratesBulk({ items: sheet.items });
    done(`Imported ${out.changed} row${out.changed === 1 ? "" : "s"} from ${sheet.name}.`, out);
    setSheet(null);
  });

  const exportCsv = () => {
    if (!rates) return;
    const rows = [rates.default, ...rates.people].map((r) => [
      r.user_id === null ? "" : r.email ?? "", r.user_id === null ? "Default" : r.user_name ?? "",
      r.set ? r.hourly_cost : "", r.set ? r.per_km : "", r.base_label, r.base_lat ?? "", r.base_lon ?? "", "",
    ].map(csvCell).join(","));
    const blob = new Blob([`﻿${COLUMNS.join(",")}\n${rows.join("\n")}\n`], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `sales-cost-rates-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };
  const readFile = async (file: File) => {
    setProblem("");
    const text = (await file.text()).replace(/^﻿/, "");
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    if (lines.length < 2) return setProblem("The sheet has no rows - export first to get the columns.");
    const head = cells(lines[0]).map((h) => h.toLowerCase().replace(/[^a-z_]/g, "_").replace(/_+/g, "_").replace(/^_|_$/g, ""));
    const alias: Record<string, string> = { hourly: "hourly_cost", hourly_rate: "hourly_cost", rate_per_km: "per_km", per_km_rate: "per_km", km_rate: "per_km",
      user: "name", user_name: "name", e_mail: "email", base: "base_label", latitude: "base_lat", longitude: "base_lon", address: "base_address" };
    const keys = head.map((h) => alias[h] ?? h);
    if (!keys.includes("email") && !keys.includes("name")) return setProblem("The sheet needs an “email” or a “name” column.");
    const items = lines.slice(1).map((l) => {
      const vals = cells(l);
      const row: Record<string, string> = {};
      keys.forEach((k, i) => { if ((COLUMNS as readonly string[]).includes(k) && vals[i] !== undefined && vals[i] !== "") row[k] = vals[i]; });
      return row;
    }).filter((r) => Object.keys(r).length > 0);
    setSheet({ name: file.name, items });
  };

  if (!rates) return <p className="text-sm text-slate-400">{problem || "Loading…"}</p>;
  const d = rates.default;
  const cur = d.currency || "INR";

  return (
    <div className="space-y-4">
      <div>
        <h2 className="text-lg font-semibold text-slate-100">Sales cost rates</h2>
        <p className="mt-0.5 text-xs text-slate-400">
          What a salesperson's time and travel cost. A logged call, meeting or visit costs minutes × hourly cost + km × rate per km + expenses, priced on the
          day it is logged (changing a rate doesn't reprice old entries). A visit's km is measured on the map from the person's base to the lead's site - round
          trip, ×1.3 for roads - when it isn't typed in. Anyone without their own rates uses the default. Lead insights and the Performance Index read these costs.
        </p>
      </div>
      {problem && <p className="rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">{problem}</p>}
      {note && <p className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300">{note}</p>}

      {/* the default */}
      <div className="flex flex-wrap items-center gap-4 rounded-xl border border-slate-800 bg-slate-900/60 p-3">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">Default (everyone)</p>
          <p className="text-sm text-slate-200">
            <b>{money(d.hourly_cost, cur)}</b> an hour · <b>{money(d.per_km, cur)}</b> a km{d.base_label ? ` · base ${d.base_label}` : ""}
          </p>
        </div>
        <button type="button" className={BTN} onClick={() => setEdit({ user_id: null, hourly_cost: d.hourly_cost, per_km: d.per_km, base_label: d.base_label, base_lat: d.base_lat, base_lon: d.base_lon })}>Edit the default</button>
        <span className="flex-1" />
        <button type="button" className={BTN} onClick={exportCsv} title="Every person's rates as a sheet - also the template for an import">⬇ Export CSV</button>
        <button type="button" className={BTN} onClick={() => fileRef.current?.click()}>⬆ Import CSV</button>
        <input ref={fileRef} type="file" accept=".csv,text/csv,.txt" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) void readFile(f); e.target.value = ""; }} />
      </div>

      {sheet && (
        <div className="rounded-xl border border-sky-500/30 bg-sky-500/5 p-3 text-xs text-slate-300">
          <p><b>{sheet.name}</b>: {sheet.items.length} row{sheet.items.length === 1 ? "" : "s"}. People are found by e-mail (or exact name); a row named “Default” sets the
            default. Empty cells are left as they are. If any row names nobody, nothing is saved and the rows are listed.</p>
          <div className="thin-scroll mt-2 max-h-40 overflow-auto rounded border border-slate-800">
            <table className="w-full text-[11px]">
              <thead className="bg-slate-900 text-left text-slate-500"><tr>{COLUMNS.map((c) => <th key={c} className="px-2 py-1">{c}</th>)}</tr></thead>
              <tbody>{sheet.items.slice(0, 50).map((r, i) => <tr key={i} className="border-t border-slate-800">{COLUMNS.map((c) => <td key={c} className="px-2 py-1">{r[c] ?? ""}</td>)}</tr>)}</tbody>
            </table>
          </div>
          <div className="mt-2 flex gap-2">
            <button type="button" className={BTN_PRIMARY} disabled={busy} onClick={importSheet}>{busy ? "Importing…" : `Import ${sheet.items.length} rows`}</button>
            <button type="button" className={BTN} onClick={() => setSheet(null)}>Cancel</button>
          </div>
        </div>
      )}

      {/* choose people */}
      <div className="flex flex-wrap items-end gap-2">
        <Field label="Find"><input className={INPUT} value={find} onChange={(e) => setFind(e.target.value)} placeholder="name, e-mail, position" /></Field>
        <Field label="Position">
          <select className={INPUT} value={position} onChange={(e) => setPosition(e.target.value)}>
            <option value="">Any position</option>{positions.map((p) => <option key={p}>{p}</option>)}
          </select>
        </Field>
        <Field label="Department">
          <select className={INPUT} value={department} onChange={(e) => setDepartment(e.target.value)}>
            <option value="">Any department</option>{departments.map((p) => <option key={p}>{p}</option>)}
          </select>
        </Field>
        <Field label="Rates">
          <select className={INPUT} value={only} onChange={(e) => setOnly(e.target.value as typeof only)}>
            <option value="">Everyone</option><option value="own">Their own rates</option><option value="default">On the default</option>
          </select>
        </Field>
        <span className="pb-2 text-[11px] text-slate-500">{shown.length} of {rates.people.length} people · {picked.size} chosen</span>
      </div>

      {/* change everyone chosen */}
      {picked.size > 0 && (
        <div className="sticky top-0 z-10 rounded-xl border border-sky-500/40 bg-slate-950/95 p-3 shadow-lg">
          <p className="text-sm font-semibold text-slate-100">Change {picked.size} {picked.size === 1 ? "person" : "people"} at once</p>
          <p className="text-[11px] text-slate-500">Only what you fill in changes - leave a box empty to keep each person's own value.</p>
          <div className="mt-2 grid gap-2 sm:grid-cols-4">
            <Field label={`Hourly cost (${cur})`}><input type="number" min={0} className={INPUT} value={bulk.hourly_cost} onChange={(e) => setBulk({ ...bulk, hourly_cost: e.target.value })} placeholder="keep" /></Field>
            <Field label={`Per km (${cur})`}><input type="number" min={0} className={INPUT} value={bulk.per_km} onChange={(e) => setBulk({ ...bulk, per_km: e.target.value })} placeholder="keep" /></Field>
            <Field label="Base name"><input className={INPUT} value={bulk.base_label} onChange={(e) => setBulk({ ...bulk, base_label: e.target.value })} placeholder="keep" /></Field>
            <Field label="Base address" hint="found through your GIS"><input className={INPUT} value={bulk.base_address} onChange={(e) => setBulk({ ...bulk, base_address: e.target.value })} placeholder="keep" /></Field>
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" className={BTN_PRIMARY} disabled={busy || !Object.values(bulk).some((v) => v.trim())} onClick={applyBulk}>{busy ? "Saving…" : `Apply to ${picked.size}`}</button>
            <button type="button" className={BTN} disabled={busy} onClick={resetBulk} title="Remove their own rates - they use the default">Back to the default</button>
            <button type="button" className={BTN} onClick={() => setPicked(new Set())}>Clear the choice</button>
          </div>
        </div>
      )}

      <div className="thin-scroll overflow-x-auto rounded-xl border border-slate-800">
        <table className="w-full text-xs">
          <thead className="bg-slate-900/80 text-left text-[11px] uppercase tracking-wider text-slate-500">
            <tr>
              <th className={TH}>
                <input type="checkbox" checked={allShown} aria-label="Choose everyone shown"
                  onChange={() => setPicked((prev) => { const n = new Set(prev); shown.forEach((p) => (allShown ? n.delete(p.user_id!) : n.add(p.user_id!))); return n; })} />
              </th>
              {["Who", "Position", "Hourly cost", "Per km", "Base", ""].map((h) => <th key={h} className={TH}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.user_id} className={`border-t border-slate-800 text-slate-300 ${picked.has(r.user_id!) ? "bg-sky-500/5" : ""}`}>
                <td className={TD}>
                  <input type="checkbox" checked={picked.has(r.user_id!)} aria-label={`Choose ${r.user_name}`}
                    onChange={() => setPicked((prev) => { const n = new Set(prev); if (n.has(r.user_id!)) n.delete(r.user_id!); else n.add(r.user_id!); return n; })} />
                </td>
                <td className={TD}><span className="font-medium text-slate-100">{r.user_name}</span><span className="block text-[11px] text-slate-500">{r.email}</span></td>
                <td className={`${TD} max-w-[16rem] truncate`} title={[...(r.positions ?? []), ...(r.departments ?? [])].join(" · ")}>
                  {(r.positions ?? []).join(", ") || <span className="text-slate-500">{r.role === "admin" ? "administrator" : "—"}</span>}
                  {(r.departments ?? []).length > 0 && <span className="block text-[11px] text-slate-500">{(r.departments ?? []).join(", ")}</span>}
                </td>
                <td className={TD}>{r.set && r.hourly_cost ? money(r.hourly_cost, r.currency) : <span className="text-slate-500">default {money(d.hourly_cost, cur)}</span>}</td>
                <td className={TD}>{r.set && r.per_km ? money(r.per_km, r.currency) : <span className="text-slate-500">default {money(d.per_km, cur)}</span>}</td>
                <td className={`${TD} max-w-[14rem] truncate`}>{r.base_label || (r.base_lat != null ? `${r.base_lat.toFixed(4)}, ${r.base_lon?.toFixed(4)}` : <span className="text-slate-500">—</span>)}</td>
                <td className={TD}><button type="button" className={BTN} onClick={() => setEdit({ user_id: r.user_id, hourly_cost: r.hourly_cost, per_km: r.per_km, base_label: r.base_label, base_lat: r.base_lat, base_lon: r.base_lon })}>Edit</button></td>
              </tr>
            ))}
            {shown.length === 0 && <tr><td colSpan={7} className="px-3 py-6 text-center text-slate-500">Nobody matches.</td></tr>}
          </tbody>
        </table>
      </div>

      {edit && (
        <Modal onClose={() => setEdit(null)} busy={busy} size="md" icon="💰"
          title={edit.user_id === null ? "Default rates (everyone)" : `${rates.people.find((r) => r.user_id === edit.user_id)?.user_name ?? "Person"} - cost rates`}
          subtitle="Used for calls and visits logged from now on"
          footer={<><button type="button" className={BTN} onClick={() => setEdit(null)}>Cancel</button><button type="button" className={BTN_PRIMARY} disabled={busy} onClick={saveOne}>{busy ? "Saving…" : "Save"}</button></>}>
          {problem && <p className="mb-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">{problem}</p>}
          <div className="grid gap-2 sm:grid-cols-3">
            <Field label={`Hourly cost (${cur})`}><input type="number" min={0} className={INPUT} value={edit.hourly_cost ?? 0} onChange={(e) => setEdit({ ...edit, hourly_cost: Number(e.target.value) })} /></Field>
            <Field label={`Per km (${cur})`}><input type="number" min={0} className={INPUT} value={edit.per_km ?? 0} onChange={(e) => setEdit({ ...edit, per_km: Number(e.target.value) })} /></Field>
            <Field label="Base name"><input className={INPUT} value={edit.base_label ?? ""} onChange={(e) => setEdit({ ...edit, base_label: e.target.value })} placeholder="Koramangala office" /></Field>
            <Field label="Base address" hint="found through your GIS" className="sm:col-span-3">
              <input className={INPUT} value={edit.base_address ?? ""} onChange={(e) => setEdit({ ...edit, base_address: e.target.value })} placeholder="5th Block Koramangala, Bengaluru 560095" />
            </Field>
            <Field label="or latitude"><input type="number" className={INPUT} value={edit.base_lat ?? ""} onChange={(e) => setEdit({ ...edit, base_lat: e.target.value === "" ? null : Number(e.target.value) })} /></Field>
            <Field label="longitude"><input type="number" className={INPUT} value={edit.base_lon ?? ""} onChange={(e) => setEdit({ ...edit, base_lon: e.target.value === "" ? null : Number(e.target.value) })} /></Field>
          </div>
        </Modal>
      )}
    </div>
  );
}
