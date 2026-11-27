import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the UI calls /api and Vite forwards it to the FastAPI server.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": process.env.VITE_API_PROXY || "http://localhost:8000" } },
  test: { environment: "jsdom", globals: true, setupFiles: "./src/setupTests.js" },
});
