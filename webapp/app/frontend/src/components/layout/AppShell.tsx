import { LayoutDashboard, LayoutGrid, ListChecks, Menu, User, type LucideIcon } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth } from "../../auth-context";
import { cn } from "../../lib/cn";
import { useLocale } from "../../locale-context";
import { UserAvatar } from "../../UserAvatar";
import LocaleToggle from "../LocaleToggle";
import ThemeToggle from "../ThemeToggle";
import { Button } from "../ui/Button";
import { Sheet, SheetContent } from "../ui/Sheet";

type NavItem = { to: string; icon: LucideIcon; label: string; end?: boolean };

function useNavItems(): NavItem[] {
  const { t } = useLocale();
  return [
    { to: "/", icon: LayoutDashboard, label: t.nav.home, end: true },
    { to: "/workspace", icon: ListChecks, label: t.nav.workspace },
    { to: "/board", icon: LayoutGrid, label: t.nav.board },
  ];
}

function BrandMark() {
  const { t } = useLocale();
  const initial = Array.from(t.app.name.trim())[0]?.toUpperCase() ?? "A";
  return (
    <NavLink className="flex min-w-0 items-center gap-2 no-underline" to="/">
      <span
        aria-hidden="true"
        className="grid size-6 shrink-0 place-items-center rounded-md bg-primary text-xs font-semibold text-primary-fg"
      >
        {initial}
      </span>
      <span className="truncate text-sm font-semibold text-fg">{t.app.name}</span>
    </NavLink>
  );
}

function SidebarNav() {
  const items = useNavItems();
  const { t } = useLocale();
  return (
    <nav aria-label={t.nav.label} className="flex flex-col gap-0.5 p-2">
      {items.map(({ to, icon: Icon, label, end }) => (
        <NavLink
          className={({ isActive }) =>
            cn(
              "flex h-8 items-center gap-2 rounded-md px-2.5 text-sm no-underline transition-colors",
              isActive
                ? "bg-primary-soft font-medium text-primary-soft-fg"
                : "text-fg-muted hover:bg-muted hover:text-fg",
            )
          }
          end={end}
          key={to}
          to={to}
        >
          <Icon aria-hidden="true" className="shrink-0" size={16} />
          <span className="truncate">{label}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const { username } = useAuth();
  const { t } = useLocale();
  const location = useLocation();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname]);

  return (
    <div className="flex min-h-dvh bg-surface text-fg">
      <aside className="sticky top-0 hidden h-dvh w-56 shrink-0 flex-col border-r bg-canvas lg:flex">
        <div className="flex h-12 shrink-0 items-center px-4">
          <BrandMark />
        </div>
        <SidebarNav />
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-12 shrink-0 items-center gap-2 border-b bg-surface px-3 sm:px-4">
          <Sheet onOpenChange={setMobileNavOpen} open={mobileNavOpen}>
            <Button
              aria-label={t.nav.open}
              className="lg:hidden"
              onClick={() => setMobileNavOpen(true)}
              size="icon"
              variant="ghost"
            >
              <Menu aria-hidden="true" size={18} />
            </Button>
            <SheetContent
              className="w-64 bg-canvas"
              closeLabel={t.common.close}
              hideTitle
              side="left"
              title={t.nav.label}
            >
              <div className="flex h-10 items-center px-4">
                <BrandMark />
              </div>
              <SidebarNav />
            </SheetContent>
          </Sheet>
          <div className="lg:hidden">
            <BrandMark />
          </div>

          <div className="ml-auto flex items-center gap-1">
            <LocaleToggle />
            <ThemeToggle />
            <span aria-hidden="true" className="mx-1.5 h-4 w-px bg-border" />
            {username ? (
              <UserAvatar username={username} />
            ) : (
              <span
                className="grid size-7 place-items-center rounded-full bg-muted text-fg-subtle"
                title={t.auth.signedOut}
              >
                <User aria-hidden="true" size={14} />
              </span>
            )}
          </div>
        </header>

        {children}
      </div>
    </div>
  );
}
