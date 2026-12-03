import { useEffect, useState } from "react";
import { kycApi, type KycLookup, type KycStatus } from "../../api/kyc";
import { useWorkspace } from "../../workspace";

/** "Fetch from KYC provider" on Add a prospect (INT-15) and Add a consumer (INT-41): one number and the customer's consent,
 * and the form fills itself from the provider's record (through the Integration Hub) - the customer is created KYC-verified. */

const clean = (e: unknown) => String((e as Error)?.message ?? e).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1");

/** Aadhaar shown in groups of four as it is typed; the others in capitals without spaces. */
function shape(key: string, raw: string): string {
  if (key === "aadhaar") return raw.replace(/\D/g, "").slice(0, 12).replace(/(\d{4})(?=\d)/g, "$1 ");
  return raw.replace(/\s/g, "").toUpperCase().slice(0, 21);
}

export default function KycFetch({ segment, fixedSegment, onApply, onUndo }: {
  /** the customer type chosen on the form (null: not yet - business and person numbers are both offered) */
  segment: string | null;
  /** the form is for this type only (Add a consumer: B2C) */
  fixedSegment?: "B2B" | "B2C";
  onApply: (found: KycLookup) => void;
  onUndo: () => void;
}) {
  const ws = useWorkspace();
  const [status, setStatus] = useState<KycStatus | null>(null);
  const [pick, setPick] = useState<{ seg: "B2B" | "B2C"; key: string } | null>(null);
  const [number, setNumber] = useState("");
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [found, setFound] = useState<KycLookup | null>(null);
  const [open, setOpen] = useState(true);

  useEffect(() => { kycApi.status().then(setStatus).catch(() => setStatus(null)); }, []);
  const seg = (fixedSegment ?? (segment && /^B2[BC]/i.test(segment) ? segment.slice(0, 3).toUpperCase() : null)) as "B2B" | "B2C" | null;
  // the chosen type changed: a number of the other kind no longer fits
  useEffect(() => { if (pick && seg && pick.seg !== seg) setPick(null); }, [seg]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!status) return null;
  const groups = (["B2B", "B2C"] as const).filter((g) => !seg || g === seg);
  const current = pick ?? { seg: groups[0], key: status.id_types[groups[0]][0].key };
  const type = status.id_types[current.seg].find((t) => t.key === current.key);

  const fetchNow = async () => {
    if (busy || !number.trim() || !consent) return;
    setBusy(true);
    setError("");
    try {
      const out = await kycApi.lookup({ id_type: current.key, id_number: number, segment: seg ?? current.seg, consent });
      setFound(out);
      onApply(out);
      setOpen(false);
    } catch (e) {
      setError(clean(e));
    } finally {
      setBusy(false);
    }
  };

  if (!status.connected) {
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-dashed border-slate-700 px-4 py-3">
        <span className="text-xl" aria-hidden>🪪</span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-slate-200">Fill this from a KYC lookup</p>
          <p className="text-xs text-slate-500">No KYC provider is connected yet{ws.role === "admin" ? "." : " - ask an administrator to connect one."}</p>
        </div>
        {ws.role === "admin" && (
          <button type="button" className="rounded-lg border border-sky-600/60 px-3 py-1.5 text-xs font-semibold text-sky-300 hover:bg-sky-500/10"
            onClick={() => kycApi.connectSimulated().then(setStatus).catch((e) => setError(clean(e)))}>
            Connect the simulated provider (demo)
          </button>
        )}
        {error && <p className="w-full text-xs text-red-400">{error}</p>}
      </div>
    );
  }

  if (found && !open) {
    const v = found.verified;
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-emerald-500/40 bg-emerald-500/[0.08] px-4 py-3">
        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-emerald-500/20 text-lg text-emerald-300" aria-hidden>✓</span>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-emerald-200">
            KYC verified · {v.fields} fields filled from {v.source || v.provider}
          </p>
          <p className="text-xs text-slate-400">
            {type?.label ?? v.id_type.toUpperCase()} {v.id_masked}
            {v.match_score != null && ` · match ${Math.round(v.match_score * 100)}%`}
            {v.reference && ` · ref ${v.reference}`} · the customer is saved as KYC-verified. Change anything below if it isn't right.
          </p>
        </div>
        <button type="button" className="rounded-lg px-2.5 py-1 text-xs font-semibold text-slate-300 hover:bg-slate-800" onClick={() => setOpen(true)}>Look up another</button>
        <button type="button" className="rounded-lg px-2.5 py-1 text-xs font-semibold text-amber-300 hover:bg-amber-500/10"
          onClick={() => { onUndo(); setFound(null); setOpen(true); }}>Undo</button>
      </div>
    );
  }

  return (
    <div className="space-y-3 rounded-xl border border-sky-500/30 bg-gradient-to-br from-sky-500/[0.07] to-violet-500/[0.05] p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-lg" aria-hidden>🪪</span>
        <p className="text-sm font-semibold text-slate-100">Fetch from KYC provider</p>
        <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-semibold text-slate-300" title="Through the Integration Hub">
          {status.provider}
        </span>
        <span className="ml-auto text-[11px] text-slate-500">One number fills the form - name, address, contact{seg !== "B2C" ? ", GSTIN / PAN / CIN" : ", date of birth, ID proof"}</span>
      </div>
      <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Look up by">
        {groups.map((g) => (
          <div key={g} className="flex flex-wrap items-center gap-1.5">
            {groups.length > 1 && <span className="text-[10px] font-bold uppercase tracking-wide text-slate-500">{g === "B2B" ? "Business" : "Person"}</span>}
            {status.id_types[g].map((t) => {
              const on = current.seg === g && current.key === t.key;
              return (
                <button key={`${g}-${t.key}`} type="button" role="radio" aria-checked={on}
                  onClick={() => { setPick({ seg: g, key: t.key }); setNumber(""); setError(""); }}
                  className={`rounded-full border px-3 py-1 text-xs font-semibold transition ${on ? "border-sky-500 bg-sky-500/20 text-sky-100" : "border-slate-700 text-slate-300 hover:border-slate-500"}`}>
                  {t.label}
                </button>
              );
            })}
            {groups.length > 1 && g === "B2B" && <span className="mx-1 h-4 w-px bg-slate-700" aria-hidden />}
          </div>
        ))}
      </div>
      <div className="flex flex-wrap items-stretch gap-2">
        <input value={number} onChange={(e) => setNumber(shape(current.key, e.target.value))} placeholder={type?.hint ?? ""} aria-label={`${type?.label} number`}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); void fetchNow(); } }}
          className="min-w-[14rem] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm tracking-wider text-slate-100 outline-none focus:border-sky-500" />
        <button type="button" disabled={busy || !number.trim() || !consent} onClick={() => void fetchNow()}
          className="rounded-lg bg-sky-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-sky-500 disabled:opacity-40">
          {busy ? "Fetching…" : "Fetch details"}
        </button>
      </div>
      <label className="flex items-start gap-2 text-xs text-slate-300">
        <input type="checkbox" className="mt-0.5" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
        <span>The customer agreed to this KYC lookup <span className="text-slate-500">- their consent is recorded with the check.</span></span>
      </label>
      {error && <p className="text-xs text-red-400" role="alert">{error}</p>}
      {found && <button type="button" className="text-xs text-slate-400 hover:text-slate-200" onClick={() => setOpen(false)}>Keep the details already fetched</button>}
    </div>
  );
}
