import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// El proxy evita CORS en desarrollo: /api/* se reenvía al backend (por defecto :8010, para no
// chocar con otros proyectos en :8000; BACKEND_URL permite usar otro puerto).
const backend = process.env.BACKEND_URL || "http://localhost:8010";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5180,
    strictPort: true,
    proxy: {
      "/api": {
        target: backend,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.js",
  },
});
