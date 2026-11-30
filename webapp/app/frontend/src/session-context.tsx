import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, type Session } from "./api/client.gen";
import { Alert } from "./components/ui/Feedback";
import { Button } from "./components/ui/Button";
import { Spinner } from "./components/ui/Spinner";
import { useLocale } from "./locale-context";

export const SessionContext = createContext<Session | null>(null);
export const useSession = () => useContext(SessionContext);

export default function SessionProvider({ children }: { children: ReactNode }) {
  const { t } = useLocale();
  const [session, setSession] = useState<Session | null>(null);
  const [error, setError] = useState<number | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setError(null);
    api.session.list().then((result) => {
      if (alive) setSession(result);
    }).catch((reason: unknown) => { if (alive) setError((reason as { status?: number })?.status ?? 500); });
    return () => { alive = false; };
  }, [attempt]);
  if (error) return <div className="mx-auto w-full max-w-3xl p-6"><Alert tone="danger" title={error === 403 ? t.intel.permission : error === 401 ? t.auth.signedOut : t.intel.error}
    action={<Button onClick={() => setAttempt((value) => value + 1)}>{t.intel.retry}</Button>} /></div>;
  if (!session) return <div className="grid min-h-dvh place-items-center"><Spinner /></div>;
  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>;
}
