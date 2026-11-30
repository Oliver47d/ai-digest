import { useEffect, useState } from "react";
import { api } from "../api/client.gen";
import { Page, PageHeader } from "../components/layout/Page";
import { Alert, EmptyState, Skeleton } from "../components/ui/Feedback";
import { Button } from "../components/ui/Button";
import { Tabs, TabsList, TabsTrigger } from "../components/ui/Tabs";
import { Dialog, DialogContent, DialogHeader, DialogBody, DialogFooter } from "../components/ui/Dialog";
import { Textarea, Input } from "../components/ui/Input";
import { Field } from "../components/ui/Field";
import { Badge } from "../components/ui/Badge";
import { toast } from "../components/ui/Toaster";
import { useLocale } from "../locale-context";
import { useSession } from "../session-context";

export default function EditorialPage() {
  const { t } = useLocale();
  const session = useSession();
  const [view, setView] = useState("candidates");
  const [records, setRecords] = useState<Record<string, unknown>[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [importOpen, setImportOpen] = useState(false);
  const [raw, setRaw] = useState("");
  const [review, setReview] = useState<Record<string, unknown> | null>(null);
  const [comment, setComment] = useState("");
  const [decision, setDecision] = useState("approved");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<Record<string, unknown>[]>([]);
  const [freezeOpen, setFreezeOpen] = useState(false);
  const [batchTitle, setBatchTitle] = useState("");
  const [batchKey, setBatchKey] = useState("");
  const [withdrawTarget, setWithdrawTarget] = useState<Record<string, unknown> | null>(null);
  const [reason, setReason] = useState("");
  const [hasMore, setHasMore] = useState(false);
  const [reviewLoading, setReviewLoading] = useState(false);
  const requestPage = (offset: number) => {
    const call = view === "candidates" ? api.candidates.list : view === "publications" ? api.publications.list : api.sourceHealth.list;
    return call({ offset, limit: 20 });
  };
  const loadMore = async () => {
    setLoading(true);
    try { const page = await requestPage(records.length); setRecords((rows) => [...rows, ...page.records]); setHasMore(page.has_more); }
    catch { setError(true); } finally { setLoading(false); }
  };
  const openReview = async (row: Record<string, unknown>) => {
    setReview(row); setComment(""); setDecision("approved"); setReviewLoading(true);
    try { const detail = await api.candidates.get(String(row._id)); setReview(detail.candidate); }
    catch { toast.error(t.intel.failed); setReview(null); } finally { setReviewLoading(false); }
  };
  const freeze = async () => {
    setBusy(true);
    try {
      await api.publications.create({ title: batchTitle, publication_key: batchKey,
        candidates: selected.map((row) => ({ candidate_id: row._id, revision: row.revision, payload_hash: row.payload_hash })) });
      toast.success(t.intel.saved); setSelected([]); setFreezeOpen(false); setAttempt((value) => value + 1);
    } catch { toast.error(t.intel.failed); } finally { setBusy(false); }
  };
  const withdraw = async () => {
    if (!withdrawTarget) return;
    setBusy(true);
    try {
      await api.publications.createWithdraw({ publication_id: withdrawTarget.publication_id, reason });
      toast.success(t.intel.saved); setWithdrawTarget(null); setAttempt((value) => value + 1);
    } catch { toast.error(t.intel.failed); } finally { setBusy(false); }
  };
  useEffect(() => { document.title = `${t.intel.admin} | ${t.app.name}`; }, [t]);
  useEffect(() => {
    let alive = true;
    if (session?.role !== "admin" || !session.storage_ready) return;
    setLoading(true); setError(false);
    requestPage(0).then((page) => { if (alive) { setRecords(page.records); setHasMore(page.has_more); } })
      .catch(() => { if (alive) setError(true); }).finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [view, attempt, session]);
  const importItems = async () => {
    setBusy(true);
    try {
      const payload = JSON.parse(raw);
      const items = Array.isArray(payload) ? payload : payload.items;
      await api.candidates.createImport({ run_id: `manual-${crypto.randomUUID()}`, items });
      toast.success(t.intel.saved); setImportOpen(false); setAttempt(attempt + 1);
    } catch { toast.error(t.intel.failed); } finally { setBusy(false); }
  };
  const submitReview = async () => {
    if (!review) return;
    setBusy(true);
    try {
      await api.candidates.createReview({ candidate_id: review._id, revision: review.revision,
        payload_hash: review.payload_hash, decision, comment });
      toast.success(t.intel.saved); setReview(null); setAttempt(attempt + 1);
    } catch { toast.error(t.intel.failed); } finally { setBusy(false); }
  };
  return <Page>
    <PageHeader title={t.intel.admin} description={t.intel.adminDescription}
      actions={session?.role === "admin" && <Button variant="primary" disabled={!session.storage_ready} onClick={() => setImportOpen(true)}>{t.intel.import}</Button>} />
    {session?.role !== "admin" ? <Alert tone="danger" title={t.intel.permission} /> : <>
      <Tabs value={view} onValueChange={setView}><TabsList><TabsTrigger value="candidates">{t.intel.candidates}</TabsTrigger>
        <TabsTrigger value="publications">{t.intel.publications}</TabsTrigger><TabsTrigger value="sources">{t.intel.sources}</TabsTrigger></TabsList></Tabs>
      {selected.length > 0 && <div className="my-4 flex justify-end"><Button onClick={() => { setBatchTitle(""); setBatchKey(`manual-${crypto.randomUUID()}`); setFreezeOpen(true); }}>{t.intel.freeze} · {selected.length}</Button></div>}
      {!session.storage_ready ? <EmptyState title={t.intel.storage} description={t.intel.storageDescription} /> :
        error ? <Alert tone="danger" title={t.intel.error} action={<Button onClick={() => setAttempt(attempt + 1)}>{t.intel.retry}</Button>} /> :
        loading ? <Skeleton className="mt-5 h-40" /> : !records.length ? <EmptyState title={t.intel.noCandidates} /> :
        <div className="divide-y">{records.map((row, index) => <div key={String(row._id ?? index)} className="flex flex-wrap items-center justify-between gap-3 py-4">
          <div className="min-w-0"><p className="font-medium">{String(row.title ?? row.publication_title ?? row.name ?? row.url ?? "—")}</p><p className="mt-1 text-xs text-fg-subtle">{String(row.date ?? row.published_at ?? row.checked_at ?? "—")}</p></div>
          <div className="flex items-center gap-2"><Badge>{String(row.status ?? row.health ?? "—")}</Badge>
            {view === "candidates" && row.status === "pending" && <Button onClick={() => openReview(row)}>{t.intel.comment}</Button>}
            {view === "candidates" && row.frozen === true && <Badge>{row.frozen_status === "withdrawn" ? t.intel.frozenWithdrawn : t.intel.published}</Badge>}
            {view === "candidates" && row.status === "approved" && row.frozen !== true && <Button onClick={() => setSelected((current) => current.some((value) => value._id === row._id) ? current.filter((value) => value._id !== row._id) : [...current, row])}>{selected.some((value) => value._id === row._id) ? t.intel.cancel : t.intel.select}</Button>}
            {view === "publications" && row.status === "published" && <Button onClick={() => { setWithdrawTarget(row); setReason(""); }}>{t.intel.withdraw}</Button>}
          </div>
        </div>)}</div>}
      {hasMore && <Button className="mt-4" loading={loading} onClick={loadMore}>{t.intel.loadMore}</Button>}
      <Dialog open={freezeOpen} onOpenChange={setFreezeOpen}><DialogContent closeLabel={t.common.close}><DialogHeader title={t.intel.freeze} description={t.intel.freezeWarning} />
        <DialogBody><Field htmlFor="batch-title" label={t.intel.batchTitle}><Input id="batch-title" value={batchTitle} onChange={(event) => setBatchTitle(event.target.value)} /></Field>
          <ul className="mt-4 list-disc space-y-2 pl-5 text-sm">{selected.map((row) => <li key={String(row._id)}>{String(row.title)}</li>)}</ul></DialogBody>
        <DialogFooter><Button onClick={() => setFreezeOpen(false)}>{t.intel.cancel}</Button><Button variant="primary" loading={busy} disabled={!batchTitle.trim()} onClick={freeze}>{t.intel.freeze}</Button></DialogFooter>
      </DialogContent></Dialog>
      <Dialog open={!!withdrawTarget} onOpenChange={(open) => !open && setWithdrawTarget(null)}><DialogContent closeLabel={t.common.close}><DialogHeader title={t.intel.withdraw} />
        <DialogBody><Field htmlFor="withdraw-reason" label={t.intel.reason}><Textarea id="withdraw-reason" value={reason} onChange={(event) => setReason(event.target.value)} /></Field></DialogBody>
        <DialogFooter><Button onClick={() => setWithdrawTarget(null)}>{t.intel.cancel}</Button><Button variant="danger" loading={busy} disabled={!reason.trim()} onClick={withdraw}>{t.intel.withdraw}</Button></DialogFooter>
      </DialogContent></Dialog>
      <Dialog open={importOpen} onOpenChange={setImportOpen}><DialogContent closeLabel={t.common.close}><DialogHeader title={t.intel.import} />
        <DialogBody><Field htmlFor="raw-json" label={t.intel.raw}><Textarea id="raw-json" aria-label={t.intel.raw} rows={10} value={raw} onChange={(event) => setRaw(event.target.value)} /></Field></DialogBody>
        <DialogFooter><Button onClick={() => setImportOpen(false)}>{t.intel.cancel}</Button><Button variant="primary" loading={busy} onClick={importItems}>{t.intel.submit}</Button></DialogFooter>
      </DialogContent></Dialog>
      <Dialog open={!!review} onOpenChange={(open) => !open && setReview(null)}><DialogContent closeLabel={t.common.close}><DialogHeader title={t.intel.comment} />
        <DialogBody><p className="mb-3 font-medium">{String(review?.title ?? "")}</p>
          {reviewLoading ? <Skeleton className="mb-4 h-24" /> : review?.payload && typeof review.payload === "object" ? <div className="mb-4 max-h-64 overflow-y-auto border-y py-4 text-sm leading-7">
            <p>{String((review.payload as Record<string, unknown>).summary ?? "")}</p>
            <a className="text-primary break-all" href={String((review.payload as Record<string, unknown>).url ?? "")} target="_blank" rel="noopener noreferrer">{t.intel.original}</a>
            {Array.isArray((review.payload as Record<string, unknown>).evidence) && ((review.payload as Record<string, unknown>).evidence as Record<string, unknown>[]).map((ev, i) => <blockquote className="mt-4 border-l-2 pl-3" key={i}><p>{String(ev.quote)}</p><p className="text-xs text-fg-subtle">{String(ev.locator)}</p><a className="text-primary" href={String(ev.url)} target="_blank" rel="noopener noreferrer">{t.intel.original}</a></blockquote>)}
          </div> : null}
          <div className="mb-4 flex gap-2"><Button onClick={() => setDecision("approved")} variant={decision === "approved" ? "primary" : "secondary"}>{t.intel.approve}</Button><Button onClick={() => setDecision("rejected")}>{t.intel.reject}</Button></div>
          <Field htmlFor="review-comment" label={t.intel.comment}><Textarea id="review-comment" aria-label={t.intel.comment} rows={4} value={comment} onChange={(event) => setComment(event.target.value)} /></Field></DialogBody>
        <DialogFooter><Button onClick={() => setReview(null)}>{t.intel.cancel}</Button><Button variant="primary" loading={busy} disabled={!comment.trim() || reviewLoading} onClick={submitReview}>{t.intel.submit}</Button></DialogFooter>
      </DialogContent></Dialog>
    </>}
  </Page>;
}
