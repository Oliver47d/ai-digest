import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { getJwtWithoutRedirect, parseJwtPayload, redirectToLogin } from "./auth";

interface AuthState { loading: boolean; username: string | null }
const AuthContext = createContext<AuthState>({ loading: true, username: null });
export const useAuth = () => useContext(AuthContext);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ loading: true, username: null });
  const [failure, setFailure] = useState("");
  useEffect(() => {
    let cancelled = false;
    async function verify() {
      try {
        const token = await getJwtWithoutRedirect();
        if (cancelled) return;
        if (!token) {
          setFailure("请配置并登录你的 OIDC 身份提供方；公开源码不包含私人登录绑定。");
          return;
        }
        const claims = parseJwtPayload(token);
        if (!claims || typeof claims.sub !== "string") throw new Error("invalid_identity");
        // Only display identity here. The backend verifies signatures and roles.
        setState({ loading: false, username: claims.sub });
      } catch {
        if (!cancelled) setFailure("身份认证不可用，请检查你自己的 OIDC 配置。");
      }
    }
    verify();
    return () => { cancelled = true; };
  }, []);
  if (failure) return <main className="mx-auto max-w-xl p-8 text-fg"><h1>AI情报站</h1><p>{failure}</p>
    {window.aiDigestAuth && <button onClick={() => void redirectToLogin().catch(() => setFailure("登录不可用"))}>登录</button>}
  </main>;
  return <AuthContext.Provider value={state}>{children}</AuthContext.Provider>;
}
