import { expect, test, type Page } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const benchmarkStart = process.env.TRACER_BENCHMARK_START ?? "now-1h";
const benchmarkEnd = process.env.TRACER_BENCHMARK_END ?? "now";
const repetitions = Math.max(
  1,
  Number.parseInt(process.env.TRACER_BENCHMARK_REPETITIONS ?? "3", 10) || 3,
);
const outputRoot = path.resolve(
  process.cwd(),
  process.env.TRACER_BENCHMARK_OUTPUT ?? "benchmark-results",
);

interface BrowserContextEvidence {
  userAgent: string;
  hardwareConcurrency: number | null;
  deviceMemoryGiB: number | null;
  webglRenderer: string | null;
}

interface BenchmarkRun {
  repetition: number;
  coverageRequested: number;
  apiResponseWallMs: number;
  clickToRendererReadyMs: number;
  coverageActual: string;
  resolution: string;
  nodeCount: number;
  edgeCount: number;
  graphBuildMs: number;
  rendererInitMs: number;
  layoutRunMs: number;
  usedJsHeapBytes: number | null;
  screenshot: string;
}

async function browserEvidence(page: Page): Promise<BrowserContextEvidence> {
  return page.evaluate((): BrowserContextEvidence => {
    const nav = navigator as Navigator & { deviceMemory?: number };
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl");

    let webglRenderer: string | null = null;
    if (gl) {
      const debug = gl.getExtension("WEBGL_debug_renderer_info");
      if (debug) {
        webglRenderer = String(gl.getParameter(debug.UNMASKED_RENDERER_WEBGL));
      } else {
        webglRenderer = String(gl.getParameter(gl.RENDERER));
      }
    }

    return {
      userAgent: navigator.userAgent,
      hardwareConcurrency: navigator.hardwareConcurrency || null,
      deviceMemoryGiB: nav.deviceMemory ?? null,
      webglRenderer,
    };
  });
}

async function usedJsHeapBytes(page: Page): Promise<number | null> {
  return page.evaluate(() => {
    const perf = performance as Performance & {
      memory?: { usedJSHeapSize?: number };
    };
    return perf.memory?.usedJSHeapSize ?? null;
  });
}

function markdownReport(
  targetUrl: string,
  context: BrowserContextEvidence,
  runs: BenchmarkRun[],
): string {
  const lines = [
    "# TRACER v2 live renderer benchmark",
    "",
    `Target: ${targetUrl}`,
    `Window: ${benchmarkStart} -> ${benchmarkEnd}`,
    `Repetitions: ${repetitions}`,
    "",
    "## Browser context",
    "",
    `- User agent: ${context.userAgent}`,
    `- Logical CPU cores: ${context.hardwareConcurrency ?? "unknown"}`,
    `- Device memory: ${context.deviceMemoryGiB ?? "unknown"} GiB`,
    `- WebGL renderer: ${context.webglRenderer ?? "unknown"}`,
    "",
    "## Runs",
    "",
    "| Run | Coverage | Nodes | Edges | API response | Click -> ready | Graph build | Sigma init | Layout | JS heap |",
    "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
  ];

  for (const run of runs) {
    lines.push(
      `| ${run.repetition} | ${run.coverageRequested}% | ${run.nodeCount.toLocaleString()} | ${run.edgeCount.toLocaleString()} | ${run.apiResponseWallMs.toFixed(1)} ms | ${run.clickToRendererReadyMs.toFixed(1)} ms | ${run.graphBuildMs.toFixed(1)} ms | ${run.rendererInitMs.toFixed(1)} ms | ${run.layoutRunMs.toFixed(1)} ms | ${run.usedJsHeapBytes === null ? "n/a" : `${(run.usedJsHeapBytes / 1024 / 1024).toFixed(1)} MiB`} |`,
    );
  }

  lines.push(
    "",
    "These measurements are evidence, not pass/fail thresholds. Compare repeated runs for stability and use representative desktop hardware before making renderer performance claims.",
    "",
  );

  return lines.join("\n");
}

test("live production topology renderer benchmark", async ({ page }) => {
  const pageErrors: Error[] = [];
  const consoleErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });

  await mkdir(path.join(outputRoot, "screenshots"), { recursive: true });
  await page.goto("/");

  const context = await browserEvidence(page);
  const runs: BenchmarkRun[] = [];

  for (let repetition = 1; repetition <= repetitions; repetition += 1) {
    for (const coverage of [90, 100]) {
      await page.getByLabel("Start").fill(benchmarkStart);
      await page.getByLabel("End").fill(benchmarkEnd);
      await page.getByLabel("Coverage").selectOption(String(coverage));
      await page.getByLabel("View").selectOption("router");
      await page.getByLabel("Address family").selectOption("all");

      const gapToggle = page.getByRole("checkbox");
      if (await gapToggle.isChecked()) await gapToggle.uncheck();

      const panel = page.locator('.topology-panel[aria-label="Interactive topology graph"]');
      if (await panel.count()) {
        await expect(panel).toHaveAttribute("data-renderer-ready", "true");
      }

      const apiStarted = performance.now();
      const responsePromise = page.waitForResponse(
        (response) =>
          response.url().includes("/api/v2/topology") &&
          response.request().method() === "GET",
      );

      const clickStarted = performance.now();
      await page.getByRole("button", { name: /load topology/i }).click();
      const response = await responsePromise;
      const apiResponseWallMs = performance.now() - apiStarted;

      expect(response.ok(), `Topology API returned ${response.status()}`).toBeTruthy();

      await expect(panel).toBeVisible();
      await expect(panel).toHaveAttribute("data-renderer-ready", "false");
      await expect(panel).toHaveAttribute("data-renderer-ready", "true");
      const clickToRendererReadyMs = performance.now() - clickStarted;

      const attributes = await panel.evaluate((element) => ({
        nodes: element.getAttribute("data-renderer-nodes"),
        edges: element.getAttribute("data-renderer-edges"),
        graphBuildMs: element.getAttribute("data-renderer-graph-build-ms"),
        rendererInitMs: element.getAttribute("data-renderer-init-ms"),
        layoutRunMs: element.getAttribute("data-renderer-layout-ms"),
      }));

      const status = page.locator(".topology-status span");
      const coverageActual = await status.nth(0).innerText();
      const resolution = await status.nth(1).innerText();
      const heap = await usedJsHeapBytes(page);

      const screenshotName = `live-coverage-${coverage}-run-${repetition}.png`;
      const screenshotPath = path.join(outputRoot, "screenshots", screenshotName);
      await page.screenshot({ path: screenshotPath, fullPage: true });

      runs.push({
        repetition,
        coverageRequested: coverage,
        apiResponseWallMs,
        clickToRendererReadyMs,
        coverageActual,
        resolution,
        nodeCount: Number(attributes.nodes),
        edgeCount: Number(attributes.edges),
        graphBuildMs: Number(attributes.graphBuildMs),
        rendererInitMs: Number(attributes.rendererInitMs),
        layoutRunMs: Number(attributes.layoutRunMs),
        usedJsHeapBytes: heap,
        screenshot: path.relative(outputRoot, screenshotPath),
      });
    }
  }

  const report = {
    generatedAt: new Date().toISOString(),
    targetUrl: process.env.TRACER_BENCHMARK_URL,
    window: { start: benchmarkStart, end: benchmarkEnd },
    repetitions,
    browser: context,
    consoleErrors,
    runs,
  };

  await writeFile(
    path.join(outputRoot, "live-renderer-benchmark.json"),
    `${JSON.stringify(report, null, 2)}\n`,
    "utf8",
  );
  await writeFile(
    path.join(outputRoot, "live-renderer-benchmark.md"),
    markdownReport(String(process.env.TRACER_BENCHMARK_URL), context, runs),
    "utf8",
  );

  expect(pageErrors, pageErrors.map((error) => error.message).join("\n")).toEqual([]);
});
