import adapter from "@sveltejs/adapter-static";
import { sveltekit } from "@sveltejs/kit/vite";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

// Where the backend runs during development. In production it serves the built pages itself.
const backend = process.env.BACKEND ?? "http://127.0.0.1:8000";

// The service may run under a path, as in https://example.com/agent. The path is part of the build.
const { BASE_URL } = loadEnv("", "..", "BASE_URL");
const base = (BASE_URL ? new URL(BASE_URL).pathname.replace(/\/+$/, "") : "") as "" | `/${string}`;

export default defineConfig({
  plugins: [
    sveltekit({
      compilerOptions: {
        runes: ({ filename }) => (filename.split(/[/\\]/).includes("node_modules") ? undefined : true),
      },
      paths: { base },
      adapter: adapter({
        pages: "../hosted_agent/static",
        assets: "../hosted_agent/static",
        fallback: "index.html",
      }),
    }),
  ],
  build: {
    assetsInlineLimit: 0, // The content security policy allows no data: fonts.
    cssTarget: ["chrome123", "firefox120", "safari17.5"], // These know light-dark(), so it isn't replaced.
  },
  server: { port: 5173, strictPort: true, proxy: { [`${base}/api`]: backend, [`${base}/auth`]: backend } },
  test: { include: ["src/**/*.test.ts"] },
});
