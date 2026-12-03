import { useCallback, useEffect, useState } from "react";
import { request } from "../../api/client";

/** A business customer's customer-portal sign-ins: the Account Manager issues one for a contact - its one-time
 * password is shown once, to hand over offline; the contact sets their own password at the first sign-in. */

type PortalSignIn = { id: number; email: string; name: string; is_active: boolean; must_change_password: boolean; last_login_at: string | null };

export default function PortalAccess({ partyId }: { partyId: number }) {
  const [rows, setRows] = useState<PortalSignIn[]>([]);
  const [form, setForm] = useState<{ email: string; name: string } | null>(null);
  const [issued, setIssued] = useState<{ email: string; password: string; path: string } | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => request<PortalSignIn[]>(`/api/portal-admin/parties/${partyId}`).then(setRows).catch(() => setRows([])), [partyId]);
  useEffect(() => { void load(); }, [load]);
  const issue = async (email: string, name: string) => {
    setError("");
    try {
      const out = await request<{ account: { email: string }; one_time_password: string; portal_path: string }>("/api/portal-admin/accounts",
        { method: "POST", body: JSON.stringify({ party_id: partyId, email, name }) });
      setIssued({ email: out.account.email, password: out.one_time_password, path: `${window.location.origin}${out.portal_path}` });
      setForm(null);
      void load();
    } catch (e) { setError(String((e as Error).message).replace(/^\d+ [^:]*: /, "").replace(/^\{"detail":"(.*)"\}$/, "$1")); }
  };
  return (
    <div className="space-y-2 text-sm">
      {rows.map((r) => (
        <div key={r.id} className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{r.name || r.email}</span><span className="text-xs opacity-70">{r.email}</span>
          <span className="text-xs opacity-70">{!r.is_active ? "disabled" : r.must_change_password ? "not signed in yet" : r.last_login_at ? `last in ${r.last_login_at.replace("T", " ")}` : "active"}</span>
          {r.is_active && <button type="button" className="account-button ml-auto" onClick={() => issue(r.email, r.name)}>Reset</button>}
          {r.is_active && <button type="button" className="account-button" onClick={() => request(`/api/portal-admin/accounts/${r.id}/disable`, { method: "POST" }).then(load)}>Disable</button>}
        </div>
      ))}
      {!rows.length && !form && <p className="opacity-70">No portal sign-in yet.</p>}
      {form ? (
        <div className="flex flex-wrap gap-2">
          <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Contact name" className="account-input" />
          <input value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} placeholder="Contact email" className="account-input" />
          <button type="button" className="account-button account-button-primary" disabled={!form.email.includes("@")} onClick={() => issue(form.email, form.name)}>Issue</button>
          <button type="button" className="account-button" onClick={() => setForm(null)}>Cancel</button>
        </div>
      ) : <button type="button" className="account-button" onClick={() => setForm({ email: "", name: "" })}>+ Portal sign-in</button>}
      {issued && (
        <div className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-3">
          <p className="font-semibold">Hand this over offline - it is shown only now</p>
          <p className="mt-1 font-mono text-xs">{issued.path}<br />{issued.email}<br />{issued.password}</p>
          <button type="button" className="account-button mt-2" onClick={() => setIssued(null)}>Done</button>
        </div>
      )}
      {error && <p className="text-red-400">{error}</p>}
    </div>
  );
}
