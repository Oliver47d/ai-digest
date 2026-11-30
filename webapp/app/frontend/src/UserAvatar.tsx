import { Tooltip } from "./components/ui/Tooltip";

export function UserAvatar({ username, size = 28 }: { username: string; size?: number }) {
  const normalized = username.trim();
  if (!normalized) return null;
  return <Tooltip content={normalized} side="bottom"><div className="flex min-w-0 items-center gap-2">
    <div className="flex shrink-0 items-center justify-center rounded-full bg-muted font-medium text-fg-muted"
      style={{ width: size, height: size, fontSize: size * 0.4 }}>{normalized[0]?.toUpperCase()}</div>
    <span className="hidden truncate text-sm text-fg-muted sm:inline">{normalized}</span>
  </div></Tooltip>;
}
