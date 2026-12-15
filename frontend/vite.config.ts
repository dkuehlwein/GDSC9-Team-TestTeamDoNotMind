import { fileURLToPath } from "node:url";
import { defineConfig, type Connect, type Plugin } from "vite";
import { mockApi } from "./mock/server";

// VITE_MOCK=1 serves contract-shaped fixtures (mock/) instead of the backend.
// Otherwise the dev server proxies the API and tiles to a local backend.
const mock = process.env.VITE_MOCK === "1";
const backend = process.env.VITE_API_TARGET ?? "http://127.0.0.1:8000";

const V2_PAGE_TARGET: Record<string, string> = {
  priorities: "/plan",
  plan: "/plan",
  agents: "/research",
  research: "/research",
  data: "/data",
  map: "/map",
};

const SPA_ROUTES = new Set(["/map", "/plan", "/research", "/data", "/play", "/methods"]);

const appRoutes: Connect.NextHandleFunction = (req, res, next) => {
  const [rawPath, rawQuery = ""] = (req.url ?? "").split("?");
  const path = rawPath || "/";

  if (path === "/v1") {
    res.statusCode = 301;
    res.setHeader("Location", `/v1/${rawQuery ? `?${rawQuery}` : ""}`);
    res.end();
    return;
  }

  if (path === "/v2" || path.startsWith("/v2/")) {
    const p = new URLSearchParams(rawQuery);
    const page = p.get("page") ?? "map";
    p.delete("page");
    let target = V2_PAGE_TARGET[page] ?? "/map";
    const sub = path.slice(3).replace(/^\/+|\/+$/g, "");
    if (!p.size && sub && V2_PAGE_TARGET[sub]) target = V2_PAGE_TARGET[sub];
    const view = p.get("view");
    if (target === "/research" && view?.startsWith("brief:")) {
      p.delete("view");
      p.set("brief", view.slice(6));
    }
    const qs = p.toString().replace(/%3A/gi, ":").replace(/%2C/gi, ",");
    res.statusCode = 302;
    res.setHeader("Location", `${target}${qs ? `?${qs}` : ""}`);
    res.end();
    return;
  }

  const trimmed = path.length > 1 ? path.replace(/\/+$/, "") : path;
  if (SPA_ROUTES.has(trimmed)) {
    req.url = `/index.html${rawQuery ? `?${rawQuery}` : ""}`;
  }
  next();
};

const spaPlugin: Plugin = {
  name: "app-routes",
  configureServer: (server) => void server.middlewares.use(appRoutes),
  configurePreviewServer: (server) => void server.middlewares.use(appRoutes),
};

const proxy = mock
  ? undefined
  : Object.fromEntries(
      ["/api", "/tiles", "/health", "/stac", "/mcp", "/.well-known", "/llms.txt", "/evidence"].map((p) => [
        p,
        { target: backend, changeOrigin: true },
      ]),
    );

export default defineConfig({
  plugins: mock ? [spaPlugin, mockApi()] : [spaPlugin],
  server: {
    host: "127.0.0.1",
    proxy,
  },
  preview: {
    host: "127.0.0.1",
    proxy,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    // es2022: i18n.ts waits for the active language file with a top-level await.
    target: "es2022",
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
    // Two pages: new main app at dist/index.html and Classic v1 at dist/v1/index.html.
    rollupOptions: {
      input: {
        main: fileURLToPath(new URL("./index.html", import.meta.url)),
        v1: fileURLToPath(new URL("./v1/index.html", import.meta.url)),
      },
    },
  },
});
