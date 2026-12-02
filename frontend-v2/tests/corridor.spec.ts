import { expect, Page, test } from "@playwright/test";

import {
  Captured,
  DEST_V6,
  DEST_V6_CANON,
  DIRECTORY,
  GAP,
  MAJOR,
  MINOR,
  RAW_GAP_TRACE,
  RESOLUTION,
  SRC_V6,
  SRC_V6_CANON,
  WINDOW,
  mockApi,
  rel,
  route,
  side,
  site,
  summary,
  topology,
} from "./corridorFixtures";

test("site pickers build a corridor investigation and record it in the URL", async ({ page }) => {
  const captured = await mockApi(page);
  await page.goto("/");

  await page.getByLabel("View").selectOption("router");
  await page.getByLabel("Start").fill("now-24h");

  const source = page.getByRole("combobox", { name: "Source site" });
  await source.fill("mich");
  await page.getByRole("option", { name: /Michigan, United States/ }).click();
  await expect(page.getByText("Selected").or(page.locator(".site-picker-hint").first())).toContainText("AGLT2");

  // Destinations are narrowed to those measured from the source in the window.
  const destination = page.getByRole("combobox", { name: "Destination site" });
  await destination.click();
  const destinationList = page.getByRole("listbox", { name: "Destination site options" });
  await expect(destinationList.getByRole("option")).toHaveCount(2);
  await expect(destinationList).toContainText("2,208 traces");
  await expect(destinationList).not.toContainText("psonar9.fnal.gov");
  expect(captured.corridors.at(-1)?.searchParams.get("src_site")).toBe("AGLT2");
  await destinationList.getByRole("option", { name: /Brookhaven/ }).click();

  await page.getByRole("button", { name: "Load corridor" }).click();

  const panel = page.getByRole("region", { name: "Site corridor investigation" });
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("heading", { level: 2 })).toContainText("Michigan, United States");
  await expect(panel.getByRole("heading", { level: 2 })).toContainText("Brookhaven National Laboratory");

  const summaryUrl = captured.summary.at(-1)!;
  expect(summaryUrl.searchParams.get("src_site")).toBe("AGLT2");
  expect(summaryUrl.searchParams.get("dest_site")).toBe("BNL-ATLAS");
  const topologyUrl = captured.topology.at(-1)!;
  expect(topologyUrl.searchParams.get("src_site")).toBe("AGLT2");
  expect(topologyUrl.searchParams.get("dest_site")).toBe("BNL-ATLAS");
  expect(topologyUrl.searchParams.get("src")).toBeNull();

  const params = new URL(page.url()).searchParams;
  expect(params.get("src_site")).toBe("AGLT2");
  expect(params.get("dest_site")).toBe("BNL-ATLAS");
  expect(params.get("start")).toBe("now-24h");
  expect(params.get("view")).toBe("router");
  await expect(page.getByLabel("Active path context")).toContainText("Michigan, United States (CRIC)");
  // The retention comes from the API (the data stream lifecycle), not a constant.
  await expect(page.getByText("comes from the observation stream, which keeps the last 10 days")).toBeVisible();
});

test("corridor panel leads with AS paths, ranks variants and drills to raw evidence", async ({ page }) => {
  await mockApi(page);
  await page.goto("/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&end=now&view=router");

  const panel = page.getByRole("region", { name: "Site corridor investigation" });
  await expect(panel.getByText("Router-level variants", { exact: true })).toBeVisible();

  const groups = panel.getByRole("region", { name: "AS paths" }).getByRole("button");
  await expect(groups).toHaveCount(2);
  await expect(groups.nth(0)).toContainText("AS229 MERIT-AS-14 → AS293 ESNET");
  await expect(groups.nth(0)).toContainText("81.8%");
  await expect(groups.nth(0)).toContainText("2 router-level variants on this AS path");
  await expect(groups.nth(1)).toContainText("destination never reached");

  const variants = panel.getByRole("region", { name: "Route variants" });
  await expect(variants).toContainText("ranked by distinct traces (complete)");
  await expect(variants.getByRole("button", { name: "Route variant rank 1" })).toContainText("54.5%");

  // Filtering by AS path narrows the variant list.
  await groups.nth(1).click();
  await expect(variants.getByRole("button")).toHaveCount(1);
  await expect(variants.getByRole("button", { name: "Route variant rank 3" })).toContainText("1 gap (2 TTLs without reply)");

  const graph = page.getByRole("region", { name: "Interactive topology graph" });
  await variants.getByRole("button", { name: "Route variant rank 3" }).click();
  await expect(graph).toHaveAttribute("data-route-overlay", GAP);

  const evidence = panel.getByRole("region", { name: "Selected route evidence" });
  await expect(evidence).toContainText("Reconstructed from observations");
  await evidence.getByRole("button", { name: new RegExp(`trace-${GAP}`) }).click();

  const raw = evidence.getByLabel("Raw trace evidence");
  await expect(raw).toContainText("Raw source authoritative");
  await expect(raw).toContainText("No final hop-to-destination relationship is inferred");
  await expect(raw.getByLabel("TTL 2 no reply")).toBeVisible();
  await expect(raw.getByLabel("TTL 3 no reply")).toBeVisible();
  await expect(graph).toHaveAttribute("data-trace-overlay", `trace-${GAP}`);
});

test("IPv6 site endpoints are marked on canonical topology nodes", async ({ page }) => {
  await mockApi(page);
  await page.goto("/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&view=router");

  const graph = page.getByRole("region", { name: "Interactive topology graph" });
  await expect(graph).toHaveAttribute("data-renderer-ready", "true");
  // Endpoints use uncompressed producer spelling; node IDs are compressed.
  await expect(graph).toHaveAttribute("data-source-marker-count", "1");
  await expect(graph).toHaveAttribute("data-destination-marker-count", "1");
});

test("timeline shows AS paths over time with legend, tooltip and table view", async ({ page }) => {
  await mockApi(page);
  await page.goto("/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&view=router");

  const timeline = page.getByRole("region", { name: "Traces over time by AS path" });
  const legend = timeline.getByRole("list", { name: "AS path legend" });
  await expect(legend.getByRole("listitem")).toHaveCount(3);
  await expect(legend).toContainText("Other AS paths / path not reconstructed");

  const columns = timeline.locator(".timeline-column");
  await expect(columns).toHaveCount(4);
  await columns.nth(3).hover();
  await expect(timeline.getByRole("status")).toContainText("6 traces");
  await expect(timeline.getByRole("status")).toContainText("AS229 MERIT-AS-14 → AS293 ESNET: 6");

  await timeline.getByRole("button", { name: "Show table" }).click();
  await expect(timeline.getByRole("table").locator("tbody tr")).toHaveCount(4);
});

test("empty, fallback, retention and incomplete-ranking states are explained", async ({ page }) => {
  await mockApi(
    page,
    summary({
      empty_reason: "source_site_unresolved",
      filters: { src_site: "BNL-ATLAS", dest_site: "AGLT2", ipv6: null },
      site_resolution: {
        source: { ...RESOLUTION.destination, direction: "source", resolved: false, endpoints: [], ips: [], ips_canonical: [], identity_source: null, site_name: null },
        destination: { ...RESOLUTION.source, direction: "destination" },
      },
    }),
  );
  await page.goto("/?src_site=BNL-ATLAS&dest_site=AGLT2&start=now-24h&view=router");
  const panel = page.getByRole("region", { name: "Site corridor investigation" });
  await expect(panel.getByRole("status")).toContainText(
    "No measured traceroute in this window has BNL-ATLAS as its source",
  );
  await expect(panel.getByRole("region", { name: "Route variants" })).toHaveCount(0);

  await page.unrouteAll({ behavior: "ignoreErrors" });
  await mockApi(
    page,
    summary({
      retention: {
        retention_hours: 240,
        retention_label: "10 days",
        window_parsed: true,
        exceeds_retention: true,
        message: "Requested window starts before the oldest observation (2026-11-29T23:30:00Z); the 10 days retention is still filling, so earlier evidence is unavailable.",
      },
      ranking: { basis: "distinct_traces", complete: false, traces_scanned: 20000, scan_limit: 20000, scan_truncated: true, oldest_scanned: "2026-12-01T10:00:00Z", routes_returned: 3 },
      site_resolution: {
        ...RESOLUTION,
        source: side("psonar9.fnal.gov", "psonar9.fnal.gov", "source", SRC_V6, SRC_V6_CANON, "psonar9.fnal.gov", "host"),
      },
    }),
  );
  await page.goto("/?src_site=psonar9.fnal.gov&dest_site=OLD-SITE&start=now-3d&view=router");
  // The API's retention message is shown as-is (it knows the effective retention).
  await expect(panel).toContainText("the 10 days retention is still filling");
  await expect(panel).toContainText("Ranking incomplete: only the newest 20,000 traces");
  await expect(panel).toContainText("identified only by host name or IP");
  await expect(panel.locator(".provenance-badge.fallback").first()).toHaveText("Host name only");
  await expect(panel.getByRole("region", { name: "Route variants" })).toContainText("(incomplete)");

  // A deep-linked site that is not in the recent directory is still accepted.
  await expect(page.locator(".site-picker-hint").nth(1)).toContainText("OLD-SITE");
  await expect(page.locator(".site-picker-hint").nth(1)).toContainText("not in the recent directory");
});

test("collapsing the corridor summary keeps the highlighted topology in view", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await mockApi(page);
  await page.goto("/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&view=router");

  const panel = page.getByRole("region", { name: "Site corridor investigation" });
  const graph = page.getByRole("region", { name: "Interactive topology graph" });
  const groups = panel.getByRole("region", { name: "AS paths" });
  const variants = panel.getByRole("region", { name: "Route variants" });

  await groups.getByRole("button").nth(1).click();
  await variants.getByRole("button", { name: "Route variant rank 3", exact: true }).click();
  await expect(graph).toHaveAttribute("data-route-overlay", GAP);

  const toggle = panel.getByRole("button", { name: "Collapse summary" });
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  await toggle.click();

  await expect(panel.getByRole("button", { name: "Expand summary" })).toHaveAttribute("aria-expanded", "false");
  await expect(groups).toBeHidden();
  await expect(variants).toBeHidden();
  const collapsed = panel.getByLabel("Collapsed corridor summary");
  await expect(collapsed).toContainText("Highlighted on topology");
  await expect(collapsed).toContainText("Route #3");
  await expect(collapsed).toContainText("AS229 MERIT-AS-14 → AS36375 UMICH-AS-5");
  // Headline metrics stay visible in the header.
  await expect(panel.getByText("Router-level variants", { exact: true })).toBeVisible();

  await page.evaluate(() => window.scrollTo(0, 0));
  await expect(graph).toBeInViewport({ ratio: 0.25 });
  await expect(graph).toHaveAttribute("data-route-overlay", GAP);

  await collapsed.getByRole("button", { name: "Clear highlight" }).click();
  await expect(graph).toHaveAttribute("data-route-overlay", "");
  await expect(collapsed).toContainText("Summary collapsed");

  // Expanding restores the body with the AS-path filter preserved.
  await panel.getByRole("button", { name: "Expand summary" }).click();
  await expect(groups).toBeVisible();
  await expect(variants.getByRole("button")).toHaveCount(1);
});

/** Count solid near-white discs (highlighted nodes) in a screenshot of the canvas. */
async function countHighlightedDiscs(page: Page, png: Buffer): Promise<number> {
  return page.evaluate(async (data) => {
    const image = new Image();
    image.src = `data:image/png;base64,${data}`;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.width;
    canvas.height = image.height;
    const context = canvas.getContext("2d")!;
    context.drawImage(image, 0, 0);
    const { data: px, width, height } = context.getImageData(0, 0, image.width, image.height);
    // Highlighted node fill is #f5f8ff; labels (#d9ecff) and edges are excluded.
    const white = new Uint8Array(width * height);
    for (let i = 0; i < width * height; i += 1) {
      const [r, g, b] = [px[i * 4], px[i * 4 + 1], px[i * 4 + 2]];
      white[i] = r >= 235 && g >= 238 && b >= 245 ? 1 : 0;
    }
    let discs = 0;
    for (let start = 0; start < white.length; start += 1) {
      if (!white[start]) continue;
      let size = 0;
      const stack = [start];
      white[start] = 0;
      while (stack.length) {
        const i = stack.pop()!;
        size += 1;
        const x = i % width;
        for (const n of [i - 1, i + 1, i - width, i + width]) {
          if (n < 0 || n >= white.length || white[n]) {
            if (n >= 0 && n < white.length && white[n] && Math.abs((n % width) - x) <= 1) {
              white[n] = 0;
              stack.push(n);
            }
          }
        }
      }
      if (size >= 20) discs += 1;
    }
    return discs;
  }, png.toString("base64"));
}

test("router nodes without an endpoint border are still drawn", async ({ page }) => {
  await mockApi(page);
  await page.goto("/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&end=now&view=router");
  const panel = page.getByRole("region", { name: "Site corridor investigation" });
  const variants = panel.getByRole("region", { name: "Route variants" });
  await variants.getByRole("button", { name: "Route variant rank 3", exact: true }).click();
  const evidence = panel.getByRole("region", { name: "Selected route evidence" });
  await evidence.getByRole("button", { name: new RegExp(`trace-${GAP}`) }).click();

  const graph = page.getByRole("region", { name: "Interactive topology graph" });
  await expect(graph).toHaveAttribute("data-trace-overlay", `trace-${GAP}`);
  // The trace path highlights the bordered source marker and router 2001:db8::1
  // (the only other path hop in this topology). Plain routers have no border,
  // which once made the border layer skip their fill and draw nothing.
  await expect
    .poll(async () => countHighlightedDiscs(page, await graph.locator(".topology-canvas").screenshot()), { timeout: 10_000 })
    .toBeGreaterThanOrEqual(2);
});
