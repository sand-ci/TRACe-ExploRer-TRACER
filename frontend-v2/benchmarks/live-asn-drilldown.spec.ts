import { expect, test, type Page } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const validationStart = process.env.TRACER_BENCHMARK_START ?? "now-1h";
const validationEnd = process.env.TRACER_BENCHMARK_END ?? "now";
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

async function browserEvidence(page: Page): Promise<BrowserContextEvidence> {
  return page.evaluate((): BrowserContextEvidence => {
    const nav = navigator as Navigator & { deviceMemory?: number };
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2") ?? canvas.getContext("webgl");

    let webglRenderer: string | null = null;
    if (gl) {
      const debug = gl.getExtension("WEBGL_debug_renderer_info");
      webglRenderer = debug
        ? String(gl.getParameter(debug.UNMASKED_RENDERER_WEBGL))
        : String(gl.getParameter(gl.RENDERER));
    }

    return {
      userAgent: navigator.userAgent,
      hardwareConcurrency: navigator.hardwareConcurrency || null,
      deviceMemoryGiB: nav.deviceMemory ?? null,
      webglRenderer,
    };
  });
}

test("live production ASN overview drill-down", async ({ page }) => {
  const pageErrors: Error[] = [];
  const consoleErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  page.on("console", (message) => {
    if (message.type() === "error") consoleErrors.push(message.text());
  });

  await mkdir(path.join(outputRoot, "screenshots"), { recursive: true });

  await page.goto("/?validation_edge_rank=1");
  const context = await browserEvidence(page);

  await page.getByLabel("Start").fill(validationStart);
  await page.getByLabel("End").fill(validationEnd);
  await page.getByLabel("Coverage").selectOption("90");
  await page.getByLabel("View").selectOption("asn");
  await page.getByLabel("Address family").selectOption("all");

  const asnResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v2/topology/asn") &&
      response.request().method() === "GET",
  );
  const labelsResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v2/asn/labels?") &&
      response.request().method() === "GET",
  );
  const routeResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v2/routes") &&
      response.request().method() === "GET",
  );

  await page.getByRole("button", { name: /load topology/i }).click();

  const asnResponse = await asnResponsePromise;
  expect(asnResponse.ok(), `ASN topology API returned ${asnResponse.status()}`).toBeTruthy();

  const graphPanel = page.locator('.topology-panel[aria-label="Interactive topology graph"]');
  await expect(graphPanel).toBeVisible();
  await expect(graphPanel).toHaveAttribute("data-renderer-ready", "true");

  await expect(page.getByLabel("Search ASN")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Top ASNs", exact: true }),
  ).toBeVisible();

  const labelsResponse = await labelsResponsePromise;
  expect(
    labelsResponse.ok(),
    `ASN label API returned ${labelsResponse.status()}`,
  ).toBeTruthy();

  const labelsPayload = (await labelsResponse.json()) as {
    source: {
      name: string;
      endpoint: string;
      semantics: string;
      cache_ttl_seconds: number;
    };
    labels: Array<{ asn: number; holder: string | null }>;
  };
  const resolvedLabels = labelsPayload.labels.filter(
    (label): label is { asn: number; holder: string } =>
      typeof label.holder === "string" && label.holder.length > 0,
  );
  expect(
    resolvedLabels.length,
    "ASN holder enrichment returned no holder names",
  ).toBeGreaterThan(0);

  const sampleLabel = resolvedLabels[0];
  const sampleAsn = `AS${sampleLabel.asn}`;
  const sampleItem = page
    .locator('.exploration-section[aria-label="ASN choices"] .exploration-item')
    .filter({ hasText: sampleAsn });
  await expect(sampleItem).toContainText(sampleLabel.holder);

  await page.getByLabel("Search ASN").fill(sampleLabel.holder);
  await expect(sampleItem).toBeVisible();
  await page.getByLabel("Search ASN").fill("");

  await expect
    .poll(async () => Number(await graphPanel.getAttribute("data-asn-label-count")))
    .toBeGreaterThan(0);

  const renderedNodes = Number(await graphPanel.getAttribute("data-renderer-nodes"));
  const renderedEdges = Number(await graphPanel.getAttribute("data-renderer-edges"));
  expect(renderedNodes).toBeGreaterThan(0);
  expect(renderedEdges).toBeGreaterThan(0);

  const routeResponse = await routeResponsePromise;
  expect(routeResponse.ok(), `Route API returned ${routeResponse.status()}`).toBeTruthy();

  const routeUrl = new URL(routeResponse.url());
  expect(routeUrl.searchParams.get("from_asn")).toBeTruthy();
  expect(routeUrl.searchParams.get("to_asn")).toBeTruthy();
  expect(routeUrl.searchParams.get("adjacency")).toBe("observed");
  expect(routeUrl.searchParams.get("from_ip")).toBeNull();

  const drilldown = page.locator('.drilldown-panel[aria-label="Topology drill-down"]');
  await expect(drilldown).toBeVisible();

  const selectedTransition = await drilldown.locator("h2").innerText();
  expect(selectedTransition).toMatch(/AS\d+.*AS\d+/);

  const routeItems = drilldown.locator(
    '.drilldown-column[aria-label="Routes"] .drilldown-item',
  );
  await expect.poll(async () => routeItems.count()).toBeGreaterThan(0);

  const traceResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v2/traces?") &&
      response.request().method() === "GET",
  );
  await routeItems.first().click();

  const traceResponse = await traceResponsePromise;
  expect(traceResponse.ok(), `Trace-list API returned ${traceResponse.status()}`).toBeTruthy();

  const traceItems = drilldown.locator(
    '.drilldown-column[aria-label="Traces"] .drilldown-item',
  );
  await expect.poll(async () => traceItems.count()).toBeGreaterThan(0);

  const selectedTraceId = await traceItems.first().locator("code").getAttribute("title");
  expect(selectedTraceId).toBeTruthy();

  const detailResponsePromise = page.waitForResponse(
    (response) =>
      Boolean(selectedTraceId) &&
      response.url().includes(`/api/v2/traces/${selectedTraceId}`) &&
      response.request().method() === "GET",
  );
  await traceItems.first().click();

  const detailResponse = await detailResponsePromise;
  expect(
    detailResponse.ok(),
    `Raw trace-detail API returned ${detailResponse.status()}`,
  ).toBeTruthy();

  await expect(drilldown.getByText("Raw source authoritative")).toBeVisible();

  const rawHopCards = drilldown.locator(".hop-card");
  await expect.poll(async () => rawHopCards.count()).toBeGreaterThan(0);

  const selectedRouteId = await routeItems.first().locator("code").getAttribute("title");
  const destinationState = await traceItems
    .first()
    .getByText(/Destination (reached|not reached)/)
    .innerText();

  const screenshotPath = path.join(
    outputRoot,
    "screenshots",
    "live-asn-drilldown-validation.png",
  );
  await page.screenshot({ path: screenshotPath, fullPage: true });

  const evidence = {
    generatedAt: new Date().toISOString(),
    targetUrl: process.env.TRACER_BENCHMARK_URL,
    window: { start: validationStart, end: validationEnd },
    browser: context,
    topology: {
      status: asnResponse.status(),
      url: asnResponse.url(),
      nodes: renderedNodes,
      edges: renderedEdges,
      rendererReady: await graphPanel.getAttribute("data-renderer-ready"),
    },
    asnLabels: {
      status: labelsResponse.status(),
      url: labelsResponse.url(),
      source: labelsPayload.source,
      requested: labelsPayload.labels.length,
      resolved: resolvedLabels.length,
      graphLabelCount: Number(
        await graphPanel.getAttribute("data-asn-label-count"),
      ),
      sample: {
        asn: sampleAsn,
        holder: sampleLabel.holder,
      },
      holderSearchVerified: true,
    },
    drilldown: {
      selectedTransition,
      routeStatus: routeResponse.status(),
      routeUrl: routeResponse.url(),
      routeCountLoaded: await routeItems.count(),
      selectedRouteId,
      traceStatus: traceResponse.status(),
      traceUrl: traceResponse.url(),
      traceCountLoaded: await traceItems.count(),
      selectedTraceId,
      destinationState,
      detailStatus: detailResponse.status(),
      detailUrl: detailResponse.url(),
      hopCount: await rawHopCards.count(),
      rawSourceAuthoritativeVisible: true,
    },
    consoleErrors,
    screenshot: path.relative(outputRoot, screenshotPath),
  };

  await writeFile(
    path.join(outputRoot, "live-asn-drilldown-validation.json"),
    `${JSON.stringify(evidence, null, 2)}\n`,
    "utf8",
  );

  const markdown = [
    "# TRACER v2 live ASN browser drill-down validation",
    "",
    `Target: ${String(process.env.TRACER_BENCHMARK_URL)}`,
    `Window: ${validationStart} -> ${validationEnd}`,
    "",
    "## Result",
    "",
    `- ASN topology status: ${asnResponse.status()}`,
    `- Rendered ASN topology: ${renderedNodes.toLocaleString()} nodes / ${renderedEdges.toLocaleString()} edges`,
    `- ASN label status: ${labelsResponse.status()}`,
    `- ASN holder labels resolved: ${resolvedLabels.length} / ${labelsPayload.labels.length}`,
    `- Sample ASN label: ${sampleAsn} · ${sampleLabel.holder}`,
    "- Holder-name search: verified",
    `- Selected transition: ${selectedTransition}`,
    `- Route status: ${routeResponse.status()}`,
    `- Routes loaded: ${evidence.drilldown.routeCountLoaded}`,
    `- Selected route: ${selectedRouteId}`,
    `- Trace-list status: ${traceResponse.status()}`,
    `- Traces loaded: ${evidence.drilldown.traceCountLoaded}`,
    `- Selected trace: ${selectedTraceId}`,
    `- Destination state: ${destinationState}`,
    `- Raw-detail status: ${detailResponse.status()}`,
    `- Raw hop replies displayed: ${evidence.drilldown.hopCount}`,
    "- Raw source authoritative indicator: visible",
    `- Console errors: ${consoleErrors.length}`,
    "",
    "This is live browser correctness evidence for ASN overview, cached ASN holder enrichment (ps_asns with RIPEstat fallback), holder-name search, and drill-down against the deployed same-origin frontend/API path.",
    "",
  ].join("\n");

  await writeFile(
    path.join(outputRoot, "live-asn-drilldown-validation.md"),
    markdown,
    "utf8",
  );

  expect(pageErrors, pageErrors.map((error) => error.message).join("\n")).toEqual([]);
  expect(consoleErrors).toEqual([]);
});
