// Supply an operator-owned OIDC adapter. Never persist bearer credentials here.
export interface AuthAdapter {
  getToken(): Promise<string | undefined>;
  login(): Promise<void>;
}

declare global { interface Window { aiDigestAuth?: AuthAdapter } }

export async function getJwt(): Promise<string> {
  return (await window.aiDigestAuth?.getToken()) ?? "";
}
export async function getJwtWithoutRedirect(): Promise<string | undefined> {
  return window.aiDigestAuth?.getToken();
}
export async function redirectToLogin(): Promise<void> {
  if (!window.aiDigestAuth) throw new Error("OIDC adapter not configured");
  await window.aiDigestAuth.login();
}
export function parseJwtPayload(jwt: string): Record<string, unknown> | null {
  try {
    const segment = jwt.split(".")[1];
    if (!segment) return null;
    return JSON.parse(atob(segment.replace(/-/g, "+").replace(/_/g, "/")));
  } catch { return null; }
}
