import { cpus } from "node:os";
import { defineConfig, devices } from "@playwright/test";

// Builds frontend/ and serves dist/ with the contract mock (VITE_MOCK=1 vite preview).
// Set BASE_URL to run the same checks against a deployed site instead.
const external = process.env.BASE_URL;
// PW_PORT lets two worktrees run the mock suite at the same time.
const port = Number(process.env.PW_PORT ?? 4173);
// Default to hardware WebGL on desktop OSes (Windows/macOS) so MapLibre doesn't peg every CPU
// core in SwiftShader; keep SwiftShader on Linux/CI where there is no GPU (or when PW_SWIFTSHADER=1).
const useGpu =
  process.env.PW_GPU === "1" ||
  (process.env.PW_SWIFTSHADER !== "1" &&
    (process.platform === "win32" || process.platform === "darwin"));
const webglArgs = useGpu
  ? [
      ...(process.platform === "win32" ? ["--use-angle=d3d11"] : []),
      // macOS: without this, headless Chromium silently falls back to SwiftShader (CPU); checked
      // 2026-12-13 on an M4 Max via WEBGL_debug_renderer_info ("ANGLE Metal Renderer: Apple M4 Max").
      ...(process.platform === "darwin" ? ["--use-angle=metal"] : []),
      "--enable-webgl",
      "--ignore-gpu-blocklist",
    ]
  : [
      "--use-angle=swiftshader",
      "--enable-unsafe-swiftshader",
      "--ignore-gpu-blocklist",
    ];
// Keep local desktop runs responsive and avoid saturating a single-process backend: cap at 4 by default
// (overridable via PW_WORKERS or --workers=N).
const cores = cpus().length;
const workers =
  Number(process.env.PW_WORKERS) ||
  Math.min(Math.max(2, Math.floor(cores / 4)), 4);

export default defineConfig({
  testDir: ".",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  workers,
  retries: 0,
  reporter: [["list"]],
  outputDir: process.env.PW_OUTPUT_DIR ?? "test-results",
  use: {
    baseURL: external ?? `http://127.0.0.1:${port}`,
    viewport: { width: 1920, height: 1080 },
    trace: "retain-on-failure",
    launchOptions: { args: webglArgs },
  },
  projects: [
    {
      name: "desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1920, height: 1080 },
      },
      grepInvert: /@mobile/,
    },
    { name: "mobile", use: { ...devices["Pixel 7"] }, grep: /@mobile/ },
  ],
  webServer: external
    ? undefined
    : {
        command: `npm --prefix ../../frontend run build && npm --prefix ../../frontend run preview:mock`,
        env: { ...process.env, PW_PORT: String(port) },
        url: `http://127.0.0.1:${port}/health`,
        // Never reuse: a leftover preview keeps its old mock routes and tests stale code.
        reuseExistingServer: false,
        timeout: 180_000,
      },
});
