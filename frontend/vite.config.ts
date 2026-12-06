import react from "@vitejs/plugin-react";
import { resolve } from "path";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://localhost:8000" } },
  build: {
    target: "es2020",
    chunkSizeWarningLimit: 600,
    rollupOptions: {
      input: { main: resolve(__dirname, "index.html"), admin: resolve(__dirname, "admin.html") },
      output: {
        manualChunks: (id) => {
          if (id.includes("node_modules/hls.js")) return "hls";
          if (id.includes("node_modules/dashjs")) return "dash";
          if (id.includes("node_modules/react")) return "react";
        },
      },
    },
  },
});
