/**
 * Vite 构建配置 — 输出产物直接落盘至后端 src/gateplane/static 供 FastAPI 单端口托管
 */
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: path.resolve(__dirname, "../src/gateplane/static"),
    emptyOutDir: true,
    target: "es2020",
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8900",
      "/v1/proxy": "http://127.0.0.1:8900",
    },
  },
});
