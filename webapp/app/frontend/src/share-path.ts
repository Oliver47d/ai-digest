export function isSharePage(path: string): boolean {
  return path === "/share" || path.startsWith("/share/");
}

export function isShareAPI(url: string): boolean {
  return url === "/api/share" || url.startsWith("/api/share/") ||
    url.startsWith("/api/share?") || url.startsWith("/api/share#");
}
