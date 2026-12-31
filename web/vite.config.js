import { defineConfig } from "vite";

const backend = "http://127.0.0.1:8000";

export default defineConfig({
  // Only for "npm run dev": the page runs on its own port and sends its requests to the backend.
  server: {
    host: "127.0.0.1",
    proxy: Object.fromEntries(["/chats", "/documents", "/passages", "/settings"].map((path) => [path, backend])),
  },
  build: { assetsInlineLimit: 0 },
});
