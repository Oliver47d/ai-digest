import { lazy, Suspense, type ReactNode } from "react";
import { Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth-context";
import TopBarShell from "./components/layout/TopBarShell";
import { Spinner } from "./components/ui/Spinner";
import { Toaster } from "./components/ui/Toaster";
import { ThemeProvider } from "./theme-context";
import SessionProvider from "./session-context";
import HomePage from "./pages/HomePage";
import NotFoundPage from "./pages/NotFoundPage";

const DiscoveriesPage = lazy(() => import("./pages/DiscoveriesPage"));
const DetailPage = lazy(() => import("./pages/DetailPage"));
const EditorialPage = lazy(() => import("./pages/EditorialPage"));

function AuthGate({ children }: { children: ReactNode }) {
  const { loading } = useAuth();
  if (loading) return <div className="grid min-h-dvh place-items-center bg-canvas" role="status"><Spinner /></div>;
  return <>{children}</>;
}

export default function App() {
  return <ThemeProvider><AuthProvider><AuthGate><SessionProvider><TopBarShell>
    <Suspense fallback={<div className="grid flex-1 place-items-center py-24"><Spinner /></div>}>
      <Routes>
        <Route path="/" element={<HomePage />} />
        <Route path="/discoveries" element={<DiscoveriesPage />} />
        <Route path="/items/:itemId" element={<DetailPage />} />
        <Route path="/admin" element={<EditorialPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  </TopBarShell></SessionProvider></AuthGate></AuthProvider><Toaster /></ThemeProvider>;
}
