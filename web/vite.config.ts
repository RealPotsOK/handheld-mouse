import react from "@vitejs/plugin-react";
import {defineConfig} from "vite";

// Built files are served by the Python service at /static/app/.
// `npm run dev` proxies API and video requests to a running service on port 8000.
const service = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  base: "/static/app/",
  build: {outDir: "../src/gesture_game/static/app", emptyOutDir: true},
  server: {
    port: 5173,
    proxy: {"/api": service, "/video.mjpg": service, "/static/studio.html": service, "/game": service},
  },
});
