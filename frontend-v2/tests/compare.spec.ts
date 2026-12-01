import { expect, Page, test } from "@playwright/test";

import { DEST_V6_CANON, GAP, mockApi, RESOLUTION, SRC_V6_CANON } from "./corridorFixtures";

const BEFORE = { start: "2026-12-01T10:00:00Z", end: "2026-12-01T11:00:00Z" };
const AFTER = { start: "2026-12-01T11:00:00Z", end: "2026-12-01T12:00:00Z" };

function side(traces: number, share: number, rtt?: number | null) {
  return rtt === undefined ? { traces, share } : { traces, share, median_source_rtt_ms: rtt };
}

function comparison(overrides: Record<string, unknown> = {}) {
  const evidence = [{ trace_id: `trace-${GAP}`, timestamp: "2026-12-01T11:50:00Z", period: "after" }];
  return {
    filters: { src_site: "AGLT2", dest_site: "BNL-ATLAS", ipv6: null, before: BEFORE, after: AFTER },
    parameters: { min_share: 0.05, absent_share: 0.01, common_host_pairs: true },
    site_resolution: RESOLUTION,
    periods_overlap: false,
    retention: {
      before: { retention_hours: 48, window_parsed: true, exceeds_retention: false, message: "inside" },
      after: { retention_hours: 48, window_parsed: true, exceeds_retention: false, message: "inside" },
    },
    empty_reason: null,
    periods: {
      before: {
        start: BEFORE.start, end: BEFORE.end, host_pairs_measured: 1, traces_measured: 10, traces_compared: 10,
        compared_fraction: 1, excluded_host_pairs: [], traces: 10, destination_reached_traces: 10,
        destination_reached_fraction: 1,
        host_pairs_compared: [{ src_ip: SRC_V6_CANON, src_host: "psmsu01.aglt2.org", dest_ip: DEST_V6_CANON, dest_host: "lhcmon.bnl.gov", address_family: "ipv6", traces: 10 }],
      },
      after: {
        start: AFTER.start, end: AFTER.end, host_pairs_measured: 2, traces_measured: 15, traces_compared: 10,
        compared_fraction: 0.666667,
        excluded_host_pairs: [{ src_ip: "2001:db8::77", src_host: "psum05.aglt2.org", dest_ip: DEST_V6_CANON, dest_host: "lhcmon.bnl.gov", address_family: "ipv6", traces: 5 }],
        traces: 10, destination_reached_traces: 4, destination_reached_fraction: 0.4,
        host_pairs_compared: [{ src_ip: SRC_V6_CANON, src_host: "psmsu01.aglt2.org", dest_ip: DEST_V6_CANON, dest_host: "lhcmon.bnl.gov", address_family: "ipv6", traces: 10 }],
      },
    },
    verdict: {
      kind: "as_path_change",
      as_level_changes: 2,
      router_level_changes: 1,
      shifted_items: 3,
      caveats: [{ code: "partial_host_pair_coverage", period: "after", message: "Only 67% of after-period traces come from host pairs measured in both periods." }],
    },
    asns: [
      { id: "AS36375", asn: 36375, before: side(0, 0), after: side(6, 0.6), share_delta: 0.6, status: "gained", evidence },
      { id: "AS293", asn: 293, before: side(10, 1), after: side(4, 0.4), share_delta: -0.6, status: "shifted" },
      { id: "AS229", asn: 229, before: side(10, 1), after: side(10, 1), share_delta: 0, status: "shared" },
    ],
    as_transitions: [
      { id: "AS36375->AS293", from_asn: 36375, to_asn: 293, before: side(0, 0), after: side(6, 0.6), share_delta: 0.6, status: "gained", evidence },
      { id: "AS229->AS293", from_asn: 229, to_asn: 293, before: side(10, 1), after: side(4, 0.4), share_delta: -0.6, status: "shifted" },
    ],
    routers: [
      { id: "2001:db8:9::9", ip: "2001:db8:9::9", asn: 36375, before: side(0, 0, null), after: side(6, 0.6, 10), share_delta: 0.6, status: "gained", evidence },
      { id: "2001:db8:1::1", ip: "2001:db8:1::1", asn: 293, before: side(10, 1, 5), after: side(4, 0.4, 5.2), share_delta: -0.6, status: "shifted" },
      { id: "2001:db8::1", ip: "2001:db8::1", asn: 229, before: side(10, 1, 2.5), after: side(10, 1, 2.6), share_delta: 0, status: "shared" },
    ],
    relationships: [
      { id: `${SRC_V6_CANON}->2001:db8::1`, from_ip: SRC_V6_CANON, to_ip: "2001:db8::1", adjacency: "observed", before: side(10, 1), after: side(10, 1), share_delta: 0, status: "shared" },
      { id: "2001:db8::1->2001:db8:1::1", from_ip: "2001:db8::1", to_ip: "2001:db8:1::1", adjacency: "observed", before: side(10, 1), after: side(4, 0.4), share_delta: -0.6, status: "shifted" },
      { id: `2001:db8:1::1->${DEST_V6_CANON}`, from_ip: "2001:db8:1::1", to_ip: DEST_V6_CANON, adjacency: "observed", before: side(10, 1), after: side(4, 0.4), share_delta: -0.6, status: "shifted" },
    ],
    gaps: [
      { id: "2001:db8::1->2001:db8:9::9", from_ip: "2001:db8::1", to_ip: "2001:db8:9::9", adjacency: "gap", before: side(0, 0), after: side(6, 0.6), share_delta: 0.6, status: "gained" },
    ],
    ...overrides,
  };
}

async function mockCompare(page: Page, body: Record<string, unknown> = comparison()): Promise<URL[]> {
  const requests: URL[] = [];
  await page.route("**/api/v2/corridor/compare?**", (route) => {
    requests.push(new URL(route.request().url()));
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(body) });
  });
  return requests;
}

const CORRIDOR_URL = "/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&view=router";

test("compare periods splits the window, explains the verdict and draws the diff", async ({ page }) => {
  await mockApi(page);
  const requests = await mockCompare(page);
  await page.goto(CORRIDOR_URL);

  const corridor = page.getByRole("region", { name: "Site corridor investigation" });
  await corridor.getByRole("button", { name: "Compare periods" }).click();

  // Default: the loaded window (timeline 10:00-12:00) split at its midpoint.
  await expect.poll(() => requests.length).toBe(1);
  const first = requests[0].searchParams;
  expect([first.get("before_start"), first.get("before_end"), first.get("after_start"), first.get("after_end")]).toEqual(
    [BEFORE.start, BEFORE.end, AFTER.start, AFTER.end],
  );
  expect(first.get("src_site")).toBe("AGLT2");

  const panel = page.getByRole("region", { name: "Corridor comparison" });
  await expect(panel.getByLabel("Comparison verdict")).toContainText("AS-path change");
  await expect(panel.getByRole("note").first()).toContainText("Only 67% of after-period traces");
  await expect(panel.getByRole("table", { name: "Compared periods" })).toContainText("psum05.aglt2.org");

  const networks = panel.getByRole("region", { name: "Networks (ASNs)" });
  const gained = networks.locator("tr.compare-row.gained");
  await expect(gained).toContainText("AS36375 UMICH-AS-5");
  await expect(gained).toContainText("Gained");
  await expect(gained).toContainText("0.0%");
  await expect(gained).toContainText("60.0%");
  await expect(gained).toContainText("+60.0 pts");
  // Unchanged rows are hidden until requested.
  await expect(networks.locator("tr.compare-row.shared")).toHaveCount(0);
  await networks.getByRole("button", { name: "Show unchanged (1)" }).click();
  await expect(networks.locator("tr.compare-row.shared")).toContainText("Unchanged");

  const routers = panel.getByRole("region", { name: "Routers" });
  await expect(routers.locator("tr.compare-row.gained")).toContainText("– → 10.0 ms");
  await expect(panel.getByRole("region", { name: "Gaps (missing replies)" })).toContainText("Gained");

  const graph = page.getByRole("region", { name: "Interactive topology graph" });
  await expect(graph).toHaveAttribute("data-topology-mode", "comparison");
  await expect(graph).toHaveAttribute("data-diff-gained-edges", "1"); // the gained gap
  await expect(graph.getByLabel("Graph semantics")).toContainText("Gained (after only)");

  const params = new URL(page.url()).searchParams;
  expect(params.get("before_start")).toBe(BEFORE.start);
  expect(params.get("after_end")).toBe(AFTER.end);

  // Clicking a timeline column re-splits the window there and re-runs.
  const timeline = corridor.getByRole("region", { name: "Traces over time by AS path" });
  await timeline.getByRole("button", { name: /^Split comparison at/ }).nth(3).click();
  await expect.poll(() => requests.length).toBe(2);
  expect(requests[1].searchParams.get("before_end")).toBe("2026-12-01T11:30:00Z");
  expect(requests[1].searchParams.get("after_start")).toBe("2026-12-01T11:30:00Z");
  await expect(timeline.locator(".timeline-column.split-marker")).toHaveCount(1);
});

test("evidence links open the authoritative raw trace on the diff graph", async ({ page }) => {
  await mockApi(page);
  await mockCompare(page);
  await page.goto(CORRIDOR_URL);
  await page.getByRole("region", { name: "Site corridor investigation" }).getByRole("button", { name: "Compare periods" }).click();

  const panel = page.getByRole("region", { name: "Corridor comparison" });
  await panel.getByRole("region", { name: "Routers" }).getByRole("button", { name: /after trace trace-ro/ }).click();
  const raw = panel.getByLabel("Comparison raw trace evidence");
  await expect(raw).toContainText("Raw source authoritative");
  await expect(raw.getByLabel("TTL 2 no reply")).toBeVisible();
  await expect(page.getByRole("region", { name: "Interactive topology graph" })).toHaveAttribute(
    "data-trace-overlay",
    `trace-${GAP}`,
  );
});

test("a deep link with periods opens the comparison directly", async ({ page }) => {
  await mockApi(page);
  const requests = await mockCompare(page);
  await page.goto(
    `${CORRIDOR_URL}&before_start=${BEFORE.start}&before_end=${BEFORE.end}&after_start=${AFTER.start}&after_end=${AFTER.end}`,
  );
  const panel = page.getByRole("region", { name: "Corridor comparison" });
  await expect(panel.getByLabel("Comparison verdict")).toContainText("AS-path change");
  expect(requests[0].searchParams.get("before_start")).toBe(BEFORE.start);
  await expect(panel.getByLabel("Before start")).toHaveValue(BEFORE.start);

  // Closing restores the corridor topology and removes the periods from the URL.
  await panel.getByRole("button", { name: "Close comparison" }).click();
  await expect(panel).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Interactive topology graph" })).toHaveAttribute("data-topology-mode", "router");
  expect(new URL(page.url()).searchParams.get("before_start")).toBeNull();
});

test("router-only, empty and edited-period states", async ({ page }) => {
  await mockApi(page);
  const requests = await mockCompare(
    page,
    comparison({ verdict: { kind: "router_change", as_level_changes: 0, router_level_changes: 2, shifted_items: 0, caveats: [] } }),
  );
  await page.goto(CORRIDOR_URL);
  await page.getByRole("region", { name: "Site corridor investigation" }).getByRole("button", { name: "Compare periods" }).click();
  const panel = page.getByRole("region", { name: "Corridor comparison" });
  await expect(panel.getByLabel("Comparison verdict")).toContainText("Router-level change inside the same networks");

  // Presets and edited timestamps drive the next request.
  await panel.getByRole("button", { name: "Last 1 h vs previous 1 h" }).click();
  await expect(panel.getByLabel("After end")).toHaveValue(AFTER.end);
  await expect(panel.getByLabel("After start")).toHaveValue(AFTER.start);
  await panel.getByLabel("Before start").fill("2026-12-01T10:15:00Z");
  await panel.getByRole("button", { name: "Compare periods" }).click();
  await expect.poll(() => requests.length).toBe(2);
  expect(requests[1].searchParams.get("before_start")).toBe("2026-12-01T10:15:00Z");

  await page.unrouteAll({ behavior: "ignoreErrors" });
  await mockApi(page);
  await mockCompare(page, comparison({ empty_reason: "no_common_host_pairs", verdict: { kind: "insufficient_data", caveats: [] } }));
  await page.goto(CORRIDOR_URL);
  await page.getByRole("region", { name: "Site corridor investigation" }).getByRole("button", { name: "Compare periods" }).click();
  await expect(page.getByRole("region", { name: "Corridor comparison" }).getByRole("status")).toContainText(
    "No host pair was measured in both periods",
  );
  await expect(page.getByRole("region", { name: "Interactive topology graph" })).toHaveAttribute("data-topology-mode", "router");
});
