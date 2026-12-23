import path from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// 資安中心（sechub/）的畫面：跟家庭中控共用元件，另外編成 dist-sec
export default defineConfig({
  plugins: [react(), tailwindcss()],
  publicDir: "public-sec",
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
  build: { outDir: "dist-sec", emptyOutDir: true, chunkSizeWarningLimit: 900, rollupOptions: { input: path.resolve(__dirname, "sec.html") } },
});
