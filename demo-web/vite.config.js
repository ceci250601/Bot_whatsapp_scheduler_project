import { defineConfig } from "vite";
import { resolve } from "path";

export default defineConfig({
  build: {
    rollupOptions: {
      input: {
        main: resolve(__dirname, "index.html"),
        login: resolve(__dirname, "login.html"),
      },
    },
  },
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
