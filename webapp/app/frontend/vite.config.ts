import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";

const serverEnabled = String("true") !== "false";

export default defineConfig({
  root: fileURLToPath(new URL(".", import.meta.url)),
  base: process.env.PUBLIC_BASE_PATH ?? "/",
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      ...(serverEnabled ? { "/api": "http://127.0.0.1:3000" } : {}),
      ...(serverEnabled ? { "/openapi": "http://127.0.0.1:3000" } : {}),
      ...(serverEnabled ? { "/v1": "http://127.0.0.1:3000" } : {}),
      ...(serverEnabled ? { "/mcp": "http://127.0.0.1:3000" } : {}),
    },
  },
  build: {
    outDir: "dist",
    // 分享页与普通页共用构建资源；仅代码资源公开，不得在前端打包秘密或私有数据。
    assetsDir: "share/assets",
    sourcemap: true,
  },
});
