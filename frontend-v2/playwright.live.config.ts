import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.TRACER_BENCHMARK_URL;

if (!baseURL) {
  throw new Error(
    "TRACER_BENCHMARK_URL is required, for example https://tracer.example.org/",
  );
}

const outputRoot = process.env.TRACER_BENCHMARK_OUTPUT ?? "benchmark-results";

export default defineConfig({
  testDir: "./benchmarks",
  testMatch: ["live-renderer.spec.ts", "live-drilldown.spec.ts", "live-asn-drilldown.spec.ts"],
  fullyParallel: false,
  workers: 1,
  timeout: 120_000,
  expect: {
    timeout: 30_000,
  },
  outputDir: `${outputRoot}/playwright`,
  reporter: [["list"]],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    viewport: { width: 1600, height: 1000 },
    launchOptions: {
      args: ["--enable-precise-memory-info"],
    },
  },
  projects: [
    {
      name: "chromium-live",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1600, height: 1000 },
      },
    },
  ],
});
