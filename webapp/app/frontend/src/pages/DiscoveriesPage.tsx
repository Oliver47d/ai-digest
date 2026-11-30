import { Inbox } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client.gen";
import { Page, PageHeader } from "../components/layout/Page";
import { EmptyState, Alert, Skeleton } from "../components/ui/Feedback";
import { Button } from "../components/ui/Button";
import { useLocale } from "../locale-context";
import { useSession } from "../session-context";
import { type IntelItem } from "../types";

type Snapshot = { state: string; date: string; timezone: string; item?: IntelItem };

export default function DiscoveriesPage() {
  const { t } = useLocale();
  const session = useSession();
  const [snapshots, setSnapshots] = useState<Record<string, Snapshot> | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => { document.title = `${t.intel.discoveries} | ${t.app.name}`; }, [t]);
  useEffect(() => {
    let alive = true;
    if (!session?.storage_ready) return;
    setError(false);
    api.rankings.list().then((result) => { if (alive) setSnapshots(result as unknown as Record<string, Snapshot>); })
      .catch(() => { if (alive) setError(true); });
    return () => { alive = false; };
  }, [attempt, session?.storage_ready]);
  return <Page className="py-8 lg:py-10">
    <PageHeader editorial title={t.intel.discoveries} description={t.intel.rankingsDescription} />
    {error && <Alert tone="danger" title={t.intel.rankingsError} action={<Button onClick={() => setAttempt(attempt + 1)}>{t.intel.retry}</Button>} />}
    <div className="grid gap-8 lg:grid-cols-2">
      {(["github", "producthunt"] as const).map((name) => <section key={name} className="min-w-0 border-t border-fg pt-5">
        <h2 className="font-editorial text-xl font-semibold">{t.intel[name]}</h2>
        <p className="mt-2 text-xs text-fg-subtle">{name === "github" ? t.intel.githubScope : t.intel.phScope}</p>
        {snapshots?.[name] && <p className="mt-2 text-xs text-fg-subtle">{snapshots[name].date} · {snapshots[name].timezone}</p>}
        {!session?.storage_ready || snapshots && !snapshots[name]?.item ? <EmptyState icon={<Inbox />} title={snapshots?.[name]?.state === "scores_hidden" ? t.intel.scoresHidden : snapshots?.[name]?.state === "success_empty" ? t.intel.boardNoEntries : snapshots && ["restricted", "transient_failure", "partial", "invalid", "ranking_unavailable"].includes(snapshots[name]?.state ?? "") ? t.intel.boardUnavailable : t.intel.rankingsEmpty} /> :
          !snapshots ? <Skeleton className="mt-5 h-40" /> :
          <ol className="mt-5">{snapshots[name]?.item?.ranking?.map((row) => <li className="flex gap-4 border-b py-4" key={row.url}>
            <span className="w-7 shrink-0 text-base tabular-nums text-fg-subtle">{row.rank}</span>
            <div className="min-w-0 flex-1"><a className="font-medium text-primary break-words" href={row.url} target="_blank" rel="noopener noreferrer">{row.name}</a>
              <p className="mt-1 break-words text-sm leading-6 text-fg-muted">{row.desc}</p><p className="mt-2 text-xs tabular-nums text-fg-subtle">{row.score ?? "—"} {row.unit ?? ""}</p></div>
          </li>)}</ol>}
      </section>)}
    </div>
  </Page>;
}
