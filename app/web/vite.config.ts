import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 新版畫面：先放在 /new/，全部頁面換完再換成首頁
export default defineConfig({
  base: "/",
  plugins: [react(), tailwindcss()],
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  server: { proxy: { "/api": "http://10.0.2.77:8100" } },
  // manifest：伺服器靠它知道哪些檔是登入頁要的，其他頁面的程式在外面要登入後才給
  build: { outDir: "dist", emptyOutDir: true, chunkSizeWarningLimit: 900, manifest: true },
});
