// Vite builds the portal and serves it in development.
// In development the proxy below forwards API calls, so the browser only ever
// talks to one origin and the API needs no CORS setup. nginx does the same job
// in the container (see nginx.conf). Keep both in sync.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = process.env.API_TARGET ?? "http://localhost:8000";
const assistant = process.env.ASSISTANT_TARGET ?? "http://localhost:8200";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: api, rewrite: (path) => path.replace(/^\/api/, "") },
      // Not "/assistant": that is the chat page's own route.
      "/assistant-api": {
        target: assistant,
        rewrite: (path) => path.replace(/^\/assistant-api/, ""),
      },
    },
  },
});
