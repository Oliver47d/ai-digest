import { Inbox, Search, SearchX } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Page, PageHeader } from "../components/layout/Page";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { EmptyState } from "../components/ui/Feedback";
import { Input } from "../components/ui/Input";
import { Select } from "../components/ui/Select";
import { useLocale } from "../locale-context";

// Reference implementation of the card grid page. Replace the local
// data with api.ts calls (and add loading / error states) when building the real feature.

type Status = "active" | "pending" | "archived";

type Project = {
  id: string;
  name: string;
  description: string;
  status: Status;
  owner: string;
  updatedAt: string;
};

const statusTone = {
  active: "success",
  pending: "warning",
  archived: "neutral",
} as const satisfies Record<Status, "success" | "warning" | "neutral">;

export default function BoardPage() {
  const { t, locale } = useLocale();
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<Status | "all">("all");

  useEffect(() => {
    document.title = `${t.board.title} | ${t.app.name}`;
  }, [t]);

  const dateFormat = useMemo(
    () =>
      new Intl.DateTimeFormat(locale === "zh" ? "zh-CN" : "en", {
        dateStyle: "medium",
      }),
    [locale],
  );

  const projects: Project[] = [];

  const keyword = query.trim().toLowerCase();
  const visible = projects.filter(
    (p) =>
      (status === "all" || p.status === status) &&
      (!keyword ||
        p.name.toLowerCase().includes(keyword) ||
        p.description.toLowerCase().includes(keyword)),
  );
  const filtered = keyword !== "" || status !== "all";

  const statusOptions = [
    { value: "all", label: t.workspace.statusAll },
    ...(Object.keys(statusTone) as Status[]).map((value) => ({
      value,
      label: t.workspace.status[value],
    })),
  ];

  return (
    <Page>
      <PageHeader description={t.board.description} title={t.board.title} />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input
          aria-label={t.board.searchPlaceholder}
          className="w-full sm:w-64"
          icon={<Search aria-hidden="true" size={14} />}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t.board.searchPlaceholder}
          type="search"
          value={query}
        />
        <Select
          aria-label={t.workspace.statusFilter}
          className="w-full sm:w-36"
          onValueChange={(v) => setStatus(v as Status | "all")}
          options={statusOptions}
          value={status}
        />
        <span className="ml-auto text-xs text-fg-subtle tabular-nums" aria-live="polite">
          {t.workspace.total.replace("{count}", String(visible.length))}
        </span>
      </div>

      {visible.length === 0 ? (
        <div className="rounded-lg border">
          {filtered ? (
            <EmptyState
              action={
                <Button
                  onClick={() => {
                    setQuery("");
                    setStatus("all");
                  }}
                >
                  {t.workspace.clearFilters}
                </Button>
              }
              description={t.workspace.noResultsDescription}
              icon={<SearchX aria-hidden="true" />}
              title={t.workspace.noResultsTitle}
            />
          ) : (
            <EmptyState
              description={t.board.emptyDescription}
              icon={<Inbox aria-hidden="true" />}
              title={t.board.emptyTitle}
            />
          )}
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {visible.map((p) => (
            <div className="flex flex-col rounded-lg border p-4" key={p.id}>
              <div className="flex items-start justify-between gap-2">
                <h3
                  className="min-w-0 truncate text-sm font-medium text-fg"
                  title={p.name}
                >
                  {p.name}
                </h3>
                <Badge dot tone={statusTone[p.status]}>
                  {t.workspace.status[p.status]}
                </Badge>
              </div>
              <p className="mt-1.5 line-clamp-2 text-xs text-fg-subtle">
                {p.description}
              </p>
              <div className="mt-auto flex items-center gap-3 pt-3 text-xs text-fg-placeholder">
                <span>{p.owner}</span>
                <span className="tabular-nums">
                  {dateFormat.format(new Date(p.updatedAt))}
                </span>
              </div>
            </div>
          ))}
        </div>
      )}
    </Page>
  );
}
