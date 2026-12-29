import adapter from "@sveltejs/adapter-static";
import { sveltekit } from "@sveltejs/kit/vite";
import { defineConfig } from "vitest/config";

// Where the backend runs during development. In production it serves the built pages itself.
const backend = process.env.BACKEND ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [
    sveltekit({
      compilerOptions: {
        runes: ({ filename }) => (filename.split(/[/\\]/).includes("node_modules") ? undefined : true),
      },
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
  server: { port: 5173, strictPort: true, proxy: { "/api": backend, "/auth": backend } },
  test: { include: ["src/**/*.test.ts"] },
});
