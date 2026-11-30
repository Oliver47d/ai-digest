import { getJwt } from "./auth";
import { isShareAPI } from "./share-path";

async function request<T>(
  url: string,
  init?: RequestInit,
): Promise<T> {
  // 分享 API 不自动取用户 JWT 或拉起登录；调用方显式传入的业务 Header 保留。
  const jwt = isShareAPI(url) ? "" : await getJwt();
  const headers = new Headers(init?.headers);
  if (jwt && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${jwt}`);
  }
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }

  const res = await fetch(url, { ...init, headers });
  if (!res.ok) {
    const error = new Error(`${init?.method ?? "GET"} ${url} failed: HTTP ${res.status}`);
    Object.assign(error, { status: res.status });
    throw error;
  }
  const json = await res.json();
  return (json && typeof json === 'object' && 'data' in json ? json.data : json) as T;
}

type HealthResponse = {
  status: "ok";
  service: string;
  version: string;
  timestamp: string;
};

export async function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return request<HealthResponse>("/api/health", { signal });
}

export { request };
