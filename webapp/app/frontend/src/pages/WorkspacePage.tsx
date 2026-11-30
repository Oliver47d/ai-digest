import { Inbox, MoreHorizontal, Plus, Search, SearchX, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Page, PageHeader } from "../components/layout/Page";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
} from "../components/ui/Dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "../components/ui/DropdownMenu";
import { EmptyState } from "../components/ui/Feedback";
import { Field } from "../components/ui/Field";
import { Input } from "../components/ui/Input";
import { Select } from "../components/ui/Select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "../components/ui/Table";
import { toast } from "../components/ui/Toaster";
import { Tooltip } from "../components/ui/Tooltip";
import { useLocale } from "../locale-context";

// Reference implementation of the standard list page. Replace the local
// state with api.ts calls (and add loading / error states) when building the real feature.

type ItemStatus = "active" | "pending" | "archived";

type Item = {
  id: string;
  name: string;
  status: ItemStatus;
  owner: string;
  updatedAt: string;
};

const statusTone = {
  active: "success",
  pending: "warning",
  archived: "neutral",
} as const satisfies Record<ItemStatus, "success" | "warning" | "neutral">;

const initialItems: Item[] = [];

export default function WorkspacePage() {
  const { t, locale } = useLocale();
  const [items, setItems] = useState(initialItems);
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<ItemStatus | "all">("all");
  const [dialogOpen, setDialogOpen] = useState(false);

  useEffect(() => {
    document.title = `${t.workspace.title} | ${t.app.name}`;
  }, [t]);

  const dateFormat = useMemo(
    () =>
      new Intl.DateTimeFormat(locale === "zh" ? "zh-CN" : "en", {
        dateStyle: "medium",
        timeStyle: "short",
      }),
    [locale],
  );

  const keyword = query.trim().toLowerCase();
  const visible = items.filter(
    (item) =>
      (status === "all" || item.status === status) &&
      (!keyword ||
        item.name.toLowerCase().includes(keyword) ||
        item.owner.toLowerCase().includes(keyword)),
  );
  const filtered = keyword !== "" || status !== "all";

  const statusOptions = [
    { value: "all", label: t.workspace.statusAll },
    ...(Object.keys(statusTone) as ItemStatus[]).map((value) => ({
      value,
      label: t.workspace.status[value],
    })),
  ];

  function remove(item: Item) {
    setItems((current) => current.filter((it) => it.id !== item.id));
    toast.success(t.workspace.deleted.replace("{name}", item.name), {
      action: {
        label: t.common.undo,
        onClick: () => setItems((current) => [...current, item]),
      },
    });
  }

  function create(item: Omit<Item, "id" | "updatedAt">) {
    setItems((current) => [
      { ...item, id: crypto.randomUUID(), updatedAt: new Date().toISOString() },
      ...current,
    ]);
    setDialogOpen(false);
    toast.success(t.workspace.created.replace("{name}", item.name));
  }

  return (
    <Page>
      <PageHeader
        actions={
          <Button onClick={() => setDialogOpen(true)} variant="primary">
            <Plus aria-hidden="true" size={16} />
            {t.workspace.create}
          </Button>
        }
        description={t.workspace.description}
        title={t.workspace.title}
      />

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input
          aria-label={t.workspace.searchPlaceholder}
          className="w-full sm:w-64"
          icon={<Search aria-hidden="true" size={14} />}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t.workspace.searchPlaceholder}
          type="search"
          value={query}
        />
        <Select
          aria-label={t.workspace.statusFilter}
          className="w-full sm:w-36"
          onValueChange={(value) => setStatus(value as ItemStatus | "all")}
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
              action={
                <Button onClick={() => setDialogOpen(true)} variant="primary">
                  <Plus aria-hidden="true" size={16} />
                  {t.workspace.create}
                </Button>
              }
              description={t.workspace.emptyDescription}
              icon={<Inbox aria-hidden="true" />}
              title={t.workspace.emptyTitle}
            />
          )}
        </div>
      ) : (
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>{t.workspace.columns.name}</TableHead>
              <TableHead className="w-28">{t.workspace.columns.status}</TableHead>
              <TableHead className="hidden w-40 sm:table-cell">{t.workspace.columns.owner}</TableHead>
              <TableHead className="hidden w-48 md:table-cell">{t.workspace.columns.updatedAt}</TableHead>
              <TableHead className="w-12">
                <span className="sr-only">{t.workspace.columns.actions}</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {visible.map((item) => (
              <TableRow key={item.id}>
                <TableCell className="max-w-0 truncate font-medium" title={item.name}>
                  {item.name}
                </TableCell>
                <TableCell>
                  <Badge dot tone={statusTone[item.status]}>
                    {t.workspace.status[item.status]}
                  </Badge>
                </TableCell>
                <TableCell className="hidden text-fg-muted sm:table-cell">{item.owner}</TableCell>
                <TableCell className="hidden whitespace-nowrap text-fg-subtle tabular-nums md:table-cell">
                  {dateFormat.format(new Date(item.updatedAt))}
                </TableCell>
                <TableCell className="text-right">
                  <DropdownMenu>
                    <Tooltip content={t.common.more}>
                      <DropdownMenuTrigger asChild>
                        <Button aria-label={t.common.more} size="icon-sm" variant="ghost">
                          <MoreHorizontal aria-hidden="true" size={16} />
                        </Button>
                      </DropdownMenuTrigger>
                    </Tooltip>
                    <DropdownMenuContent>
                      <DropdownMenuItem danger onSelect={() => remove(item)}>
                        <Trash2 aria-hidden="true" size={14} />
                        {t.common.delete}
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      <CreateItemDialog onCreate={create} onOpenChange={setDialogOpen} open={dialogOpen} />
    </Page>
  );
}

function CreateItemDialog({
  open,
  onOpenChange,
  onCreate,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreate: (item: Omit<Item, "id" | "updatedAt">) => void;
}) {
  const { t } = useLocale();
  const [name, setName] = useState("");
  const [owner, setOwner] = useState("");
  const [status, setStatus] = useState<ItemStatus>("pending");
  const [error, setError] = useState<string>();

  useEffect(() => {
    if (!open) return;
    setName("");
    setOwner("");
    setStatus("pending");
    setError(undefined);
  }, [open]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!name.trim()) {
      setError(t.workspace.nameRequired);
      return;
    }
    onCreate({ name: name.trim(), owner: owner.trim() || "-", status });
  }

  return (
    <Dialog onOpenChange={onOpenChange} open={open}>
      <DialogContent closeLabel={t.common.close}>
        <form className="contents" noValidate onSubmit={submit}>
          <DialogHeader title={t.workspace.dialogTitle} />
          <DialogBody className="flex flex-col gap-4">
            <Field error={error} htmlFor="item-name" label={t.workspace.nameLabel} required>
              <Input
                aria-describedby={error ? "item-name-desc" : undefined}
                aria-invalid={Boolean(error)}
                autoFocus
                id="item-name"
                onChange={(event) => {
                  setName(event.target.value);
                  setError(undefined);
                }}
                placeholder={t.workspace.namePlaceholder}
                value={name}
              />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field htmlFor="item-owner" label={t.workspace.ownerLabel}>
                <Input
                  id="item-owner"
                  onChange={(event) => setOwner(event.target.value)}
                  placeholder={t.workspace.ownerPlaceholder}
                  value={owner}
                />
              </Field>
              <Field htmlFor="item-status" label={t.workspace.statusLabel}>
                <Select
                  id="item-status"
                  onValueChange={(value) => setStatus(value as ItemStatus)}
                  options={(Object.keys(statusTone) as ItemStatus[]).map((value) => ({
                    value,
                    label: t.workspace.status[value],
                  }))}
                  value={status}
                />
              </Field>
            </div>
          </DialogBody>
          <DialogFooter>
            <Button onClick={() => onOpenChange(false)}>{t.common.cancel}</Button>
            <Button type="submit" variant="primary">
              {t.common.create}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
