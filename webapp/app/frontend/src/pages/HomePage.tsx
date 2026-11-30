import { ArrowRight, Inbox, Search, AlignLeft, List } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type IntelSummary } from "../api/client.gen";
import { Page, PageHeader } from "../components/layout/Page";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { Alert, EmptyState, Skeleton } from "../components/ui/Feedback";
import { Tabs, TabsList, TabsTrigger, Segmented, SegmentedItem } from "../components/ui/Tabs";
import { Tooltip } from "../components/ui/Tooltip";
import { useLocale } from "../locale-context";
import { useSession } from "../session-context";
import { slices, libraryItems, type IntelSlice } from "../types";

export default function HomePage() {
  const { t, locale } = useLocale();
  const session = useSession();
  const [slice, setSlice] = useState<IntelSlice>("all");
  const [range, setRange] = useState("3d");
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [compact, setCompact] = useState(false);
  const [items, setItems] = useState<IntelSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [publishedAt, setPublishedAt] = useState("");
  const [historyPreview, setHistoryPreview] = useState<IntelSummary | null>(null);
  const [historyError, setHistoryError] = useState(false);
  useEffect(() => { document.title = `${t.intel.title} | ${t.app.name}`; }, [t]);
  useEffect(() => { const timer = setTimeout(() => setDebounced(query), 400); return () => clearTimeout(timer); }, [query]);
  useEffect(() => {
    let alive = true;
    if (!session?.storage_ready) return;
    setLoading(true); setError(false); setItems([]); setHistoryPreview(null); setHistoryError(false);
    const load = async () => {
      try {
        const page = await api.library.list({ range, slice, view: "editorial", query: debounced, limit: 20 });
        if (!alive) return;
        const current = libraryItems(page);
        setItems(current); setTotal(page.total); setHasMore(page.has_more); setPublishedAt(page.latest_published_at);
        // A dated historical preview is separate from this period's items/count.
        // Query it only when a selected section is empty; never replace the range.
        if (!current.length && slice !== "all" && range !== "all" && !debounced.trim()) {
          try {
            const history = await api.library.list({ range: "all", slice, view: "editorial", limit: 1 });
            if (alive) setHistoryPreview(libraryItems(history)[0] ?? null);
          } catch { if (alive) setHistoryError(true); }
        }
      } catch { if (alive) setError(true); }
      finally { if (alive) setLoading(false); }
    };
    void load();
    return () => { alive = false; };
  }, [range, slice, debounced, attempt, session?.storage_ready]);
  const reset = () => { setSlice("all"); setRange("3d"); setQuery(""); };
  const loadMore = async () => {
    setLoading(true);
    try {
      const page = await api.library.list({ range, slice, view: "editorial", query: debounced, limit: 20, offset: items.length });
      setItems((existing) => [...existing, ...libraryItems(page)]); setHasMore(page.has_more);
    } catch { setError(true); } finally { setLoading(false); }
  };
  const lead = items[0];
  const selectedPeriod = range === "3d" ? t.intel.threeDays : t.intel.sevenDays;
  const sectionPeriodEmpty = slice !== "all" && range !== "all" && !debounced.trim();
  return <Page className="max-w-[1344px] py-8 lg:py-10">
    <PageHeader editorial title={t.intel.title} description={t.intel.description} />
    <Tabs value={slice} onValueChange={(value) => setSlice(value as IntelSlice)}>
      <TabsList aria-label={t.nav.label}>{slices.map((key) => <TabsTrigger key={key} value={key}>{t.intel[key]}</TabsTrigger>)}</TabsList>
    </Tabs>
    <div className="flex flex-wrap items-center justify-between gap-3 border-b py-4">
      <Tabs value={range} onValueChange={setRange}><Segmented aria-label={t.intel.range}>
        <SegmentedItem value="3d">{t.intel.threeDays}</SegmentedItem><SegmentedItem value="7d">{t.intel.sevenDays}</SegmentedItem><SegmentedItem value="all">{t.intel.allTime}</SegmentedItem>
      </Segmented></Tabs>
      <div className="flex w-full items-center gap-2 sm:w-auto">
        <Input className="sm:w-64" icon={<Search size={14} />} aria-label={t.intel.search} placeholder={t.intel.search} value={query} onChange={(event) => setQuery(event.target.value)} />
        <Tooltip content={compact ? t.intel.comfortable : t.intel.compact}><Button size="icon" variant="ghost" aria-label={t.intel.density} onClick={() => setCompact(!compact)}>{compact ? <AlignLeft size={16} /> : <List size={16} />}</Button></Tooltip>
      </div>
    </div>
    <div className="grid gap-8 py-6 lg:grid-cols-[minmax(0,1fr)_220px] lg:gap-12">
      <section className="min-w-0">
        {!session?.storage_ready ? <EmptyState icon={<Inbox />} title={t.intel.storage} description={t.intel.storageDescription} /> :
        error ? <Alert tone="danger" title={t.intel.error} action={<Button onClick={() => setAttempt(attempt + 1)}>{t.intel.retry}</Button>} /> :
        loading && !items.length ? <div className="space-y-6"><Skeleton className="h-8 w-3/4" /><Skeleton className="h-28" /><Skeleton className="h-20" /></div> :
        !items.length ? <>
          <EmptyState icon={<Inbox />}
            title={debounced.trim() ? t.intel.noResults : sectionPeriodEmpty ? t.intel.periodEmpty.replace("{range}", selectedPeriod) : slice !== "all" ? t.intel.sliceEmpty : t.intel.empty}
            description={debounced.trim() ? t.intel.noResultsDescription : sectionPeriodEmpty ? t.intel.periodEmptyDescription : slice !== "all" ? t.intel.sliceEmptyDescription : t.intel.emptyDescription}
            action={<Button onClick={sectionPeriodEmpty ? () => setRange("all") : reset}>{sectionPeriodEmpty ? t.intel.viewHistory : t.intel.clear}</Button>} />
          {historyError && <p className="pb-5 text-sm text-fg-subtle" role="status">{t.intel.historyError}</p>}
          {historyPreview && <section className="border-t py-5" aria-label={t.intel.historyPreview}>
            <h2 className="mb-4 text-sm font-semibold">{t.intel.historyPreview}</h2>
            <article>
              <p className="text-xs text-fg-subtle">{historyPreview.org_or_author} · {historyPreview.date}</p>
              <h3 className="my-2 break-words text-base font-medium leading-7"><Link className="hover:text-primary" to={`/items/${historyPreview.item_id}?revision=${encodeURIComponent(historyPreview.revision)}`}>{historyPreview.title}</Link></h3>
              <p className="text-sm leading-7 text-fg-muted">{historyPreview.summary}</p>
            </article>
          </section>}
        </> : <>
          <div className="mb-5 flex justify-between text-xs text-fg-subtle"><span>{t.intel.focus}</span><span>{t.intel.count.replace("{count}", String(total))}</span></div>
          {lead && <article className="mb-6 border-b border-fg pb-7">
            <div className="text-xs text-fg-subtle">{lead.org_or_author} · {lead.date}</div>
            <h2 className="my-3 font-editorial text-2xl font-semibold leading-relaxed"><Link className="hover:text-primary" to={`/items/${lead.item_id}?revision=${encodeURIComponent(lead.revision)}`}>{lead.title}</Link></h2>
            {!compact && <p className="max-w-3xl text-sm leading-7 text-fg-muted">{lead.summary}</p>}
            <Button asChild variant="link" className="mt-4 px-0"><Link to={`/items/${lead.item_id}?revision=${encodeURIComponent(lead.revision)}`}>{t.intel.read}<ArrowRight size={14} /></Link></Button>
          </article>}
          <h2 className="border-b pb-3 text-sm font-semibold">{t.intel.brief}</h2>
          {items.slice(1).map((item) => <article key={`${item.item_id}:${item.revision}`} className="border-b py-5">
            <div className="text-xs text-fg-subtle">{item.org_or_author} · {item.date}</div>
            <h3 className="my-2 text-base font-medium leading-7"><Link className="hover:text-primary" to={`/items/${item.item_id}?revision=${encodeURIComponent(item.revision)}`}>{item.title}</Link></h3>
            {!compact && <p className="line-clamp-2 text-sm leading-7 text-fg-muted">{item.summary}</p>}
          </article>)}
          {hasMore && <Button className="mt-5" loading={loading} onClick={loadMore}>{t.intel.loadMore}</Button>}
        </>}
      </section>
      <aside className="hidden border-l pl-6 lg:block">
        <h2 className="mb-4 text-sm font-semibold">{t.intel.topicMap}</h2>
        {slices.slice(1).map((key) => <Button className="mb-1 w-full justify-start" key={key} variant="ghost" onClick={() => setSlice(key)}>{t.intel[key]}</Button>)}
        <div className="mt-6 border-t pt-5"><h2 className="text-sm font-semibold">{t.intel.status}</h2><p className="mt-2 text-xs leading-6 text-fg-subtle">{publishedAt ? `${t.intel.updated} · ${new Intl.DateTimeFormat(locale === "zh" ? "zh-CN" : "en-US", { dateStyle: "short", timeStyle: "short" }).format(new Date(publishedAt))}` : t.intel.notUpdated}</p></div>
      </aside>
    </div>
    <footer className="border-t border-fg py-5 text-xs text-fg-subtle">{t.intel.footer}</footer>
  </Page>;
}
