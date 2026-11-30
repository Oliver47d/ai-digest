import { Menu, User } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { useAuth } from "../../auth-context";
import { useSession } from "../../session-context";
import { cn } from "../../lib/cn";
import { useLocale } from "../../locale-context";
import { UserAvatar } from "../../UserAvatar";
import LocaleToggle from "../LocaleToggle";
import ThemeToggle from "../ThemeToggle";
import { Button } from "../ui/Button";
import { Sheet, SheetContent, SheetTrigger } from "../ui/Sheet";

// Top-bar layout for reports, tools, and single-page apps.
// Use instead of AppShell when the app has few pages or needs full-width content.

type NavItem = { to: string; label: string; end?: boolean };

function useNavItems(): NavItem[] {
  const { t } = useLocale();
  const session = useSession();
  return [
    { to: "/", label: t.intel.library, end: true },
    { to: "/discoveries", label: t.intel.discoveries },
    ...(session?.role === "admin" ? [{ to: "/admin", label: t.intel.admin }] : []),
  ];
}

function BrandMark() {
  const { t } = useLocale();
  const initial = Array.from(t.app.name.trim())[0]?.toUpperCase() ?? "A";
  return (
    <NavLink className="flex min-w-0 items-center gap-2 no-underline" to="/">
      <span
        aria-hidden="true"
        className="grid size-9 shrink-0 place-items-center border border-fg font-editorial text-lg font-semibold text-fg"
      >
        {initial}
      </span>
      <span className="min-w-0"><span className="block truncate font-editorial text-xl font-semibold text-fg">{t.app.name}</span><span className="hidden text-xs text-fg-subtle sm:block">{t.intel.tagline}</span></span>
    </NavLink>
  );
}

export default function TopBarShell({ children }: { children: ReactNode }) {
  const { username } = useAuth();
  const { t } = useLocale();
  const items = useNavItems();
  const location = useLocation();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname]);

  return (
    <div className="flex min-h-dvh flex-col bg-canvas text-fg">
      <header className="sticky top-0 z-30 border-b bg-canvas">
        <div className="mx-auto flex min-h-20 max-w-[1344px] items-center gap-4 px-4 sm:px-6 lg:px-8">
          <Sheet onOpenChange={setMobileNavOpen} open={mobileNavOpen}>
            <SheetTrigger asChild>
              <Button
                aria-label={t.nav.open}
                className="shrink-0 md:hidden"
                size="icon"
                variant="ghost"
              >
                <Menu aria-hidden="true" size={18} />
              </Button>
            </SheetTrigger>
            <SheetContent
              className="w-64"
              closeLabel={t.common.close}
              hideTitle
              side="left"
              title={t.nav.label}
            >
              <div className="flex h-10 items-center px-4">
                <BrandMark />
              </div>
              <nav aria-label={t.nav.label} className="flex flex-col gap-0.5 p-2">
                {items.map(({ to, label, end }) => (
                  <NavLink
                    className={({ isActive }) =>
                      cn(
                        "flex h-8 items-center rounded-md px-2.5 text-sm no-underline transition-colors",
                        isActive
                          ? "font-medium text-fg"
                          : "text-fg-muted hover:bg-muted hover:text-fg",
                      )
                    }
                    end={end}
                    key={to}
                    to={to}
                  >
                    {label}
                  </NavLink>
                ))}
              </nav>
            </SheetContent>
          </Sheet>

          <BrandMark />

          <nav aria-label={t.nav.label} className="hidden items-center gap-0.5 md:flex">
            {items.map(({ to, label, end }) => (
              <NavLink
                className={({ isActive }) =>
                  cn(
                    "rounded-md px-2.5 py-1.5 text-sm no-underline transition-colors",
                    isActive ? "font-medium text-fg" : "text-fg-muted hover:text-fg",
                  )
                }
                end={end}
                key={to}
                to={to}
              >
                {label}
              </NavLink>
            ))}
          </nav>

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
        </div>
      </header>

      {children}
    </div>
  );
}
