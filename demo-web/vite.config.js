import { defineConfig } from "vite";

export default defineConfig({
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/webhook": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
      "/calendar": "http://127.0.0.1:8000",
    },
  },
});
