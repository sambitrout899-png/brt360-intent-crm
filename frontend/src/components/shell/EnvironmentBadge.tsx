import { useEffect, useState } from "react";
import { environmentStatus, type EnvironmentStatus } from "../../api/promotion";

/** Which server this is - so nobody mistakes staging for the live system, and administrators know production takes
 * customizations only by promotion (backend app/governance.py). Business users see it on staging only. */
export default function EnvironmentBadge({ admin }: { admin: boolean }) {
  const [env, setEnv] = useState<EnvironmentStatus | null>(null);
  useEffect(() => {
    environmentStatus().then(setEnv).catch(() => setEnv(null));
  }, []);
  if (!env || env.environment === "development" || (env.environment === "production" && !admin)) return null;
  const staging = env.environment === "staging";
  return (
    <span
      title={staging
        ? "Staging: make and test customizations here, then approve and deploy them (Admin → Promote to production). Data here isn't live."
        : "Production: the live system. Customizations arrive only from staging (Admin → Promote to production)."}
      className={`hidden shrink-0 rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-widest sm:inline ${
        staging ? "border-amber-500/50 bg-amber-500/10 text-amber-300" : "border-rose-500/40 bg-rose-500/10 text-rose-300"}`}
    >
      {env.environment}
    </span>
  );
}
