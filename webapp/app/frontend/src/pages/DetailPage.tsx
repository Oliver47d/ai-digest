import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/client.gen";
import { Page, PageHeader } from "../components/layout/Page";
import { Alert, Skeleton } from "../components/ui/Feedback";
import { Button } from "../components/ui/Button";
import { useLocale } from "../locale-context";
import { detailItem, type IntelItem } from "../types";

export default function DetailPage() {
  const { itemId } = useParams();
  const [searchParams] = useSearchParams();
  const revision = searchParams.get("revision") ?? "";
  const { t } = useLocale();
  const [item, setItem] = useState<IntelItem | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let alive = true;
    setError(false); setItem(null);
    api.library.get(itemId ?? "", { revision }).then((result) => { if (alive) setItem(detailItem(result.item)); })
      .catch(() => { if (alive) setError(true); });
    return () => { alive = false; };
  }, [itemId, revision, attempt]);
  useEffect(() => { document.title = `${item?.title ?? t.intel.detail} | ${t.app.name}`; }, [item, t]);
  return <Page className="py-8 lg:py-10">
    <PageHeader editorial title={item?.title ?? t.intel.detail}
      breadcrumb={<Link className="text-primary" to="/">{t.intel.back}</Link>}
      description={item ? `${item.org_or_author} · ${item.date}` : undefined} />
    {error ? <Alert tone="danger" title={t.intel.error} action={<Button onClick={() => setAttempt(attempt + 1)}>{t.intel.retry}</Button>} /> :
      !item ? <div className="space-y-5"><Skeleton className="h-28" /><Skeleton className="h-40" /></div> :
      <article className="max-w-4xl">
        <p className="border-b py-5 text-base leading-8 text-fg-muted">{item.summary}</p>
        <section className="py-7"><h2 className="mb-4 text-base font-semibold">{t.intel.points}</h2>
          <ol className="list-decimal space-y-4 pl-5 text-sm leading-7">{item.key_points.map((point) => <li key={point}>{point}</li>)}</ol></section>
        <section className="border-t py-7"><h2 className="mb-3 text-base font-semibold">{t.intel.why}</h2><p className="text-sm leading-7 text-fg-muted">{item.why_it_matters}</p></section>
        <section className="border-t py-7"><h2 className="mb-4 text-base font-semibold">{t.intel.evidence}</h2>
          <details className="border-y py-4"><summary className="cursor-pointer text-sm text-primary">{t.intel.evidenceCount.replace("{count}", String(item.evidence.length))}</summary>
            <div className="space-y-6 pt-5">{item.evidence.map((evidence) => <blockquote className="border-l-2 pl-5" key={`${evidence.url}:${evidence.quote}`}>
              <p className="whitespace-pre-line font-editorial text-sm leading-8">{evidence.quote}</p><cite className="mt-2 block text-xs not-italic text-fg-subtle">{evidence.locator}</cite>
              <a href={evidence.url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-block break-all text-xs text-primary">{t.intel.original}</a>
            </blockquote>)}</div>
          </details>
          <Button asChild variant="link" className="mt-3 px-0"><a href={item.url} target="_blank" rel="noopener noreferrer">{t.intel.original}</a></Button>
        </section>
      </article>}
  </Page>;
}
