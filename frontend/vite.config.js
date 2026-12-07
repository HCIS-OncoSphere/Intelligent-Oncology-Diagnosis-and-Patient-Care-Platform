import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
// API_URL lets you point the dev proxy at a backend on another port, e.g. API_URL=http://localhost:8001
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      events: "events",
    },
  },
  optimizeDeps: {
    exclude: ["@cornerstonejs/dicom-image-loader"],
    include: [
      "dicom-parser",
      "loglevel",
      "@cornerstonejs/codec-charls/decodewasmjs",
      "@cornerstonejs/codec-libjpeg-turbo-8bit/decodewasmjs",
      "@cornerstonejs/codec-libjxl/decodewasmjs",
      "@cornerstonejs/codec-openjpeg/decodewasmjs",
      "@cornerstonejs/codec-openjph/wasmjs",
    ],
  },
  worker: {
    format: "es",
  },
  server: {
    port: 5173,
    proxy: {
      "/api": process.env.API_URL || "http://127.0.0.1:8000",
      "/media": process.env.API_URL || "http://127.0.0.1:8000",
    },
  },
});
