import { expect, test } from "@playwright/test";

test("edge drill-down: routes -> traces -> raw trace detail", async ({ page }, testInfo) => {
  const pageErrors: Error[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));
  const routeRequests: URL[] = [];

  await page.route("**/api/v2/routes?**", async (route) => {
    const url = new URL(route.request().url());
    routeRequests.push(url);
    const cursor = url.searchParams.get("cursor");

    if (cursor === "route-next") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          window: {
            start: "2026-11-29T19:00:00Z",
            end: "2026-11-29T20:00:00Z",
          },
          source: {
            name: "edge_observations",
            retention: "48h",
            historical_completeness: "bounded_by_retention",
          },
          filters: {
            from_ip: "192.0.2.1",
            to_ip: "192.0.2.2",
            adjacency: "observed",
            src: null,
            dest: null,
            ipv6: null,
            route_id: null,
          },
          summary: { returned_routes: 1 },
          routes: [
            {
              route_id: "route-b",
              legacy_route_sha1: "legacy-b",
              src: "192.0.2.10",
              dest: "192.0.2.88",
              ipv6: false,
              observations: 21,
              first_seen: "2026-11-29T19:10:00Z",
              last_seen: "2026-11-29T19:50:00Z",
              representative_trace_id: "trace-b",
            },
          ],
          next_cursor: null,
        }),
      });
      return;
    }

    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: {
          start: "2026-11-29T19:00:00Z",
          end: "2026-11-29T20:00:00Z",
        },
        source: {
          name: "edge_observations",
          retention: "48h",
          historical_completeness: "bounded_by_retention",
        },
        filters: {
          from_ip: "192.0.2.1",
          to_ip: "192.0.2.2",
          adjacency: "observed",
          src: null,
          dest: null,
          ipv6: null,
          route_id: null,
        },
        ordering: "ranked by distinct-trace count across the bounded result; see ranking.complete",
        ranking: {
          basis: "distinct_traces",
          complete: true,
          traces_scanned: 339,
          routes_found: 2,
          scan_limit: 20000,
          scan_truncated: false,
        },
        summary: { returned_routes: 2 },
        routes: [
          {
            rank: 1,
            route_id: "route-a",
            legacy_route_sha1: "legacy-a",
            src: "192.0.2.10",
            dest: "192.0.2.99",
            ipv6: false,
            observations: 318,
            share_of_scanned_traces: 0.938053,
            first_seen: "2026-11-29T19:02:01Z",
            last_seen: "2026-11-29T19:59:48Z",
            representative_trace_id: "trace-a",
          },
          {
            rank: 2,
            route_id: "route-b",
            legacy_route_sha1: "legacy-b",
            src: "192.0.2.10",
            dest: "192.0.2.88",
            ipv6: false,
            observations: 21,
            share_of_scanned_traces: 0.061947,
            first_seen: "2026-11-29T19:10:00Z",
            last_seen: "2026-11-29T19:50:00Z",
            representative_trace_id: "trace-b",
          },
        ],
        next_cursor: null,
      }),
    });
  });

  await page.route("**/api/v2/traces?**", async (route) => {
    const url = new URL(route.request().url());
    const cursor = url.searchParams.get("cursor");

    if (cursor === "trace-next") {
      await route.fulfill({
        contentType: "application/json",
        body: JSON.stringify({
          window: {
            start: "2026-11-29T19:00:00Z",
            end: "2026-11-29T20:00:00Z",
          },
          source: {
            name: "edge_observations",
            retention: "48h",
            historical_completeness: "bounded_by_retention",
          },
          filters: {
            route_id: "route-a",
            from_ip: null,
            to_ip: null,
            adjacency: null,
            src: null,
            dest: null,
            ipv6: null,
          },
          summary: { returned_traces: 1 },
          traces: [
            {
              trace_id: "trace-2",
              timestamp: "2026-11-29T19:30:00Z",
              route_id: "route-a",
              legacy_route_sha1: "legacy-a",
              src: "192.0.2.10",
              dest: "192.0.2.99",
              ipv6: false,
              destination_reached: true,
            },
          ],
          next_cursor: null,
        }),
      });
      return;
    }

    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: {
          start: "2026-11-29T19:00:00Z",
          end: "2026-11-29T20:00:00Z",
        },
        source: {
          name: "edge_observations",
          retention: "48h",
          historical_completeness: "bounded_by_retention",
        },
        filters: {
          route_id: "route-a",
          from_ip: null,
          to_ip: null,
          adjacency: null,
          src: null,
          dest: null,
          ipv6: null,
        },
        summary: { returned_traces: 1 },
        traces: [
          {
            trace_id: "trace-1",
            timestamp: "2026-11-29T19:59:48Z",
            route_id: "route-a",
            legacy_route_sha1: "legacy-a",
            src: "192.0.2.10",
            dest: "192.0.2.99",
            ipv6: false,
            destination_reached: false,
          },
        ],
        next_cursor: "trace-next",
      }),
    });
  });

  await page.route("**/api/v2/traces/trace-1", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        trace_id: "trace-1",
        timestamp: "2026-11-29T19:59:48Z",
        route_id: "route-a",
        legacy_route_sha1: "legacy-a",
        src: "192.0.2.10",
        dest: "192.0.2.99",
        ipv6: false,
        destination_reached: false,
        source: {
          name: "raw_ps_trace",
          index_pattern: "ps_trace-*",
          authoritative: true,
        },
        hops: [
          { ttl: 1, ip: "192.0.2.1", asn: 64500, rtt_ms: 1.2 },
          { ttl: 2, ip: "192.0.2.2", asn: 64500, rtt_ms: 2.3 },
          { ttl: 5, ip: "192.0.2.5", asn: 64501, rtt_ms: 10.5 },
        ],
        relationships: [
          {
            from_ip: "192.0.2.10",
            to_ip: "192.0.2.1",
            from_ttl: 0,
            to_ttl: 1,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
          {
            from_ip: "192.0.2.1",
            to_ip: "192.0.2.2",
            from_ttl: 1,
            to_ttl: 2,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
          {
            from_ip: "192.0.2.2",
            to_ip: "192.0.2.5",
            from_ttl: 2,
            to_ttl: 5,
            ttl_delta: 3,
            adjacency: "gap",
            missing_hops: 2,
          },
        ],
      }),
    });
  });

  await page.goto("/?drilldown_lab=1");

  await expect(
    page.getByRole("heading", { name: "Drill-down acceptance harness" }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: /192\.0\.2\.1.*192\.0\.2\.2/ })).toBeVisible();

  await expect(page.getByText(/318 trace observations/)).toBeVisible();
  await expect(page.getByText(/21 trace observations/)).toBeVisible();

  // Routes are a real ranking (distinct traces across the bounded result),
  // not the busiest row of a route-ID-ordered page.
  expect(routeRequests[0].searchParams.get("sort")).toBe("observations");
  expect(routeRequests[0].searchParams.get("cursor")).toBeNull();
  await expect(page.getByLabel("Route ranking basis")).toContainText(
    "Ranked by distinct traces across all 339 matching traces",
  );
  await expect(page.getByRole("button", { name: "Load more routes" })).toHaveCount(0);

  const routesPanel = page.getByRole("region", { name: "Routes" });
  await expect(routesPanel.getByLabel("Route rank 1")).toBeVisible();
  await expect(routesPanel.getByLabel("Route rank 2")).toBeVisible();
  await expect(
    routesPanel.getByRole("progressbar", {
      name: "Relative observations for route-a",
    }),
  ).toHaveAttribute("aria-valuenow", "100");
  await expect(
    routesPanel.getByRole("progressbar", {
      name: "Relative observations for route-b",
    }),
  ).toHaveAttribute("aria-valuenow", "7");

  await page.getByRole("button", { name: /192\.0\.2\.10.*192\.0\.2\.99/ }).first().click();
  await expect(page.getByText("Destination not reached")).toBeVisible();

  await page.getByRole("button", { name: "Load more traces" }).click();
  await expect(page.getByText("Destination reached")).toBeVisible();

  await page.getByRole("button", { name: /Destination not reached/ }).click();

  await expect(page.getByText("Raw source authoritative")).toBeVisible();
  await expect(
    page.getByText("No final hop-to-destination relationship is inferred for this incomplete trace."),
  ).toBeVisible();
  await expect(page.getByText("2 missing hops")).toBeVisible();
  await expect(page.getByLabel("TTL 3 no reply")).toBeVisible();
  await expect(page.getByLabel("TTL 4 no reply")).toBeVisible();
  await expect(page.getByLabel("TTL 3 no reply")).toContainText("No reply");
  await expect(page.getByLabel("TTL 4 no reply")).toContainText("No reply");
  await expect(page.getByText("Source RTT 10.500 ms")).toBeVisible();

  await page.screenshot({
    path: testInfo.outputPath("drilldown.png"),
    fullPage: true,
  });

  expect(pageErrors, pageErrors.map((error) => error.message).join("\n")).toEqual([]);
});


test("validation_edge_rank opens the real drill-down panel after topology load", async ({ page }) => {
  await page.route("**/api/v2/topology?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: {
          start: "2026-11-29T19:00:00Z",
          end: "2026-11-29T20:00:00Z",
        },
        resolution: "rollup_1m",
        coverage_requested: 90,
        coverage_actual: 100,
        filters: {
          ipv6: null,
          src: null,
          dest: null,
          include_gaps: false,
        },
        summary: {
          total_observations: 318,
          returned_observations: 318,
          total_edges: 1,
          returned_edges: 1,
          returned_nodes: 2,
        },
        nodes: [
          { id: "192.0.2.1", observations: 318 },
          { id: "192.0.2.2", observations: 318 },
        ],
        edges: [
          {
            source: "192.0.2.1",
            target: "192.0.2.2",
            observations: 318,
            rtt_to_ms: { min: 1.2, max: 2.3 },
          },
        ],
      }),
    });
  });

  await page.route("**/api/v2/routes?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: {
          start: "2026-11-29T19:00:00Z",
          end: "2026-11-29T20:00:00Z",
        },
        source: {
          name: "edge_observations",
          retention: "48h",
          historical_completeness: "bounded_by_retention",
        },
        filters: {
          from_ip: "192.0.2.1",
          to_ip: "192.0.2.2",
          adjacency: "observed",
          src: null,
          dest: null,
          ipv6: null,
          route_id: null,
        },
        summary: { returned_routes: 1 },
        routes: [
          {
            route_id: "route-a",
            legacy_route_sha1: "legacy-a",
            src: "192.0.2.10",
            dest: "192.0.2.99",
            ipv6: false,
            observations: 318,
            first_seen: "2026-11-29T19:02:01Z",
            last_seen: "2026-11-29T19:59:48Z",
            representative_trace_id: "trace-a",
          },
        ],
        next_cursor: null,
      }),
    });
  });

  await page.goto("/?validation_edge_rank=1");
  await page.getByLabel("View").selectOption("router");
  await page.getByLabel("Start").fill("2026-11-29T19:00:00Z");
  await page.getByLabel("End").fill("2026-11-29T20:00:00Z");
  await expect(
    page.getByRole("complementary", {
      name: "Query and topology exploration controls",
    }),
  ).toBeVisible();
  await page.getByRole("button", { name: /load topology/i }).click();
  await expect(page.getByRole("complementary", { name: "Selection inspector" })).toBeVisible();

  const panel = page.locator('.drilldown-panel[aria-label="Topology drill-down"]');
  await expect(panel).toBeVisible();
  await expect(
    panel.getByRole("heading", { name: /192\.0\.2\.1.*192\.0\.2\.2/ }),
  ).toBeVisible();
  await expect(panel.getByText("318 trace observations")).toBeVisible();
  await panel.getByRole("button", { name: "Collapse evidence" }).click();
  await expect(panel.getByRole("heading", { name: "Routes" })).toBeHidden();
  await panel.getByRole("button", { name: "Expand evidence" }).click();
  await expect(panel.getByRole("heading", { name: "Routes" })).toBeVisible();
});


test("exploration workspace drives router focus and raw trace overlay", async ({ page }) => {
  await page.route("**/api/v2/topology?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        resolution: "rollup_1m",
        coverage_requested: 90,
        coverage_actual: 90.01,
        filters: {
          ipv6: null,
          src: null,
          dest: null,
          include_gaps: false,
        },
        summary: {
          total_observations: 1000,
          returned_observations: 900,
          total_edges: 4,
          returned_edges: 4,
          returned_nodes: 4,
        },
        nodes: [
          { id: "192.0.2.1", observations: 800 },
          { id: "192.0.2.2", observations: 650 },
          { id: "192.0.2.3", observations: 300 },
          { id: "192.0.2.4", observations: 100 },
        ],
        edges: [
          {
            source: "192.0.2.1",
            target: "192.0.2.2",
            observations: 700,
            rtt_to_ms: { min: 1, max: 2 },
          },
          {
            source: "192.0.2.2",
            target: "192.0.2.3",
            observations: 250,
            rtt_to_ms: { min: 2, max: 3 },
          },
          {
            source: "192.0.2.3",
            target: "192.0.2.4",
            observations: 75,
            rtt_to_ms: { min: 3, max: 4 },
          },
          {
            source: "192.0.2.2",
            target: "192.0.2.4",
            observations: 60,
            rtt_to_ms: { min: 2.5, max: 4.5 },
          },
        ],
      }),
    });
  });

  await page.route("**/api/v2/routes?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        source: {
          name: "edge_observations",
          retention: "48h",
          historical_completeness: "bounded_by_retention",
        },
        filters: {
          from_ip: "192.0.2.1",
          to_ip: "192.0.2.2",
          adjacency: "observed",
          src: null,
          dest: null,
          ipv6: null,
          route_id: null,
        },
        summary: { returned_routes: 2 },
        routes: [
          {
            route_id: "route-explore",
            legacy_route_sha1: "legacy-explore",
            src: "192.0.2.10",
            dest: "192.0.2.4",
            ipv6: false,
            observations: 42,
            first_seen: "2026-11-29T21:00:00Z",
            last_seen: "2026-11-29T21:59:00Z",
            representative_trace_id: "trace-explore",
          },
          {
            route_id: "route-compare",
            legacy_route_sha1: "legacy-compare",
            src: "192.0.2.10",
            dest: "192.0.2.4",
            ipv6: false,
            observations: 18,
            first_seen: "2026-11-29T21:10:00Z",
            last_seen: "2026-11-29T21:45:00Z",
            representative_trace_id: "trace-compare",
          },
        ],
        next_cursor: null,
      }),
    });
  });

  await page.route("**/api/v2/traces?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        source: {
          name: "edge_observations",
          retention: "48h",
          historical_completeness: "bounded_by_retention",
        },
        filters: {
          route_id: "route-explore",
          from_ip: null,
          to_ip: null,
          adjacency: null,
          src: null,
          dest: null,
          ipv6: null,
        },
        summary: { returned_traces: 1 },
        traces: [
          {
            trace_id: "trace-explore",
            timestamp: "2026-11-29T21:59:00Z",
            route_id: "route-explore",
            legacy_route_sha1: "legacy-explore",
            src: "192.0.2.10",
            dest: "192.0.2.4",
            ipv6: false,
            destination_reached: false,
          },
        ],
        next_cursor: null,
      }),
    });
  });

  await page.route("**/api/v2/traces/trace-compare", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        trace_id: "trace-compare",
        timestamp: "2026-11-29T21:45:00Z",
        route_id: "route-compare",
        legacy_route_sha1: "legacy-compare",
        src: "192.0.2.10",
        dest: "192.0.2.4",
        ipv6: false,
        destination_reached: true,
        source: {
          name: "raw_ps_trace",
          index_pattern: "ps_trace-*",
          authoritative: true,
        },
        hops: [
          { ttl: 1, ip: "192.0.2.1", asn: 64500, rtt_ms: 1.0 },
          { ttl: 2, ip: "192.0.2.2", asn: 64500, rtt_ms: 2.0 },
          { ttl: 3, ip: "192.0.2.4", asn: 64502, rtt_ms: 4.0 },
        ],
        relationships: [
          {
            from_ip: "192.0.2.10",
            to_ip: "192.0.2.1",
            from_ttl: 0,
            to_ttl: 1,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
          {
            from_ip: "192.0.2.1",
            to_ip: "192.0.2.2",
            from_ttl: 1,
            to_ttl: 2,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
          {
            from_ip: "192.0.2.2",
            to_ip: "192.0.2.4",
            from_ttl: 2,
            to_ttl: 3,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
        ],
      }),
    });
  });

  await page.route("**/api/v2/traces/trace-explore", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        trace_id: "trace-explore",
        timestamp: "2026-11-29T21:59:00Z",
        route_id: "route-explore",
        legacy_route_sha1: "legacy-explore",
        src: "192.0.2.10",
        dest: "192.0.2.4",
        ipv6: false,
        destination_reached: false,
        source: {
          name: "raw_ps_trace",
          index_pattern: "ps_trace-*",
          authoritative: true,
        },
        hops: [
          { ttl: 1, ip: "192.0.2.1", asn: 64500, rtt_ms: 1.1 },
          { ttl: 2, ip: "192.0.2.2", asn: 64500, rtt_ms: 2.2 },
          { ttl: 4, ip: "192.0.2.3", asn: 64501, rtt_ms: 5.5 },
        ],
        relationships: [
          {
            from_ip: "192.0.2.10",
            to_ip: "192.0.2.1",
            from_ttl: 0,
            to_ttl: 1,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
          {
            from_ip: "192.0.2.1",
            to_ip: "192.0.2.2",
            from_ttl: 1,
            to_ttl: 2,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
          {
            from_ip: "192.0.2.2",
            to_ip: "192.0.2.3",
            from_ttl: 2,
            to_ttl: 4,
            ttl_delta: 2,
            adjacency: "gap",
            missing_hops: 1,
          },
        ],
      }),
    });
  });

  await page.goto("/");
  await page.getByLabel("View").selectOption("router");
  await page.getByRole("button", { name: /load topology/i }).click();

  const graph = page.locator('.topology-panel[aria-label="Interactive topology graph"]');
  await expect(graph).toBeVisible();
  const topologySummary = graph.getByLabel("Topology summary");
  await expect(topologySummary).toBeVisible();
  await expect(topologySummary).toContainText("Coverage");
  await expect(topologySummary).toContainText("Resolution");
  const rail = page.getByRole("complementary", {
    name: "Query and topology exploration controls",
  });
  await expect(
    rail.getByRole("heading", { name: "Find a starting point" }),
  ).toBeVisible();

  await page.getByLabel("Search router / IP").fill("192.0.2.2");
  await page.getByRole("button", { name: /192\.0\.2\.2.*650/ }).click();
  await expect(graph).toHaveAttribute("data-focused-node", "192.0.2.2");

  const inspector = page.getByRole("complementary", {
    name: "Selection inspector",
  });
  await expect(inspector.getByText("Neighbors")).toBeVisible();
  await expect(inspector.getByText("Incoming", { exact: true })).toBeVisible();
  await expect(inspector.getByText("Outgoing", { exact: true })).toBeVisible();
  const connected = inspector.getByRole("region", {
    name: "Connected relationships",
  });
  await expect(connected.getByText("192.0.2.1", { exact: true })).toBeVisible();
  await expect(connected.getByText("192.0.2.3", { exact: true })).toBeVisible();

  await connected.getByRole("button").first().click();
  await expect(graph).toHaveAttribute(
    "data-selected-edge",
    "192.0.2.1->192.0.2.2:observed",
  );

  const drilldown = page.locator('.drilldown-panel[aria-label="Topology drill-down"]');
  await expect(drilldown).toBeVisible();
  const primaryRouteRow = drilldown.locator(".route-variant-row").filter({
    hasText: "route-explore",
  });
  await primaryRouteRow.locator(".route-variant-item").click();

  await expect(inspector.getByRole("heading", { name: "Selected route" })).toBeVisible();
  await expect(inspector.getByText("Trace observations", { exact: true })).toBeVisible();
  await expect(inspector.getByText("42", { exact: true })).toBeVisible();
  await expect(inspector.getByText("Address family", { exact: true })).toBeVisible();
  await expect(inspector.getByText("IPv4", { exact: true })).toBeVisible();
  await expect(inspector.getByText("Representative trace", { exact: true })).toBeVisible();
  await expect(inspector.getByText("trace-explore", { exact: true })).toBeVisible();

  await expect(graph).toHaveAttribute("data-route-overlay", "route-explore");
  await expect(
    graph.getByText("Selected route highlighted using its representative raw trace."),
  ).toBeVisible();

  const compareRow = drilldown.locator(".route-variant-row").filter({
    hasText: "route-compare",
  });
  await compareRow.getByRole("button", { name: "Compare route" }).click();
  await expect(graph).toHaveAttribute(
    "data-comparison-route-overlay",
    "route-compare",
  );
  await expect(graph.getByText("Comparison route", { exact: true })).toBeVisible();
  await expect(
    compareRow.getByRole("button", { name: "Clear comparison" }),
  ).toBeVisible();

  await drilldown.getByRole("button", { name: /Destination not reached/ }).click();
  await expect(graph).toHaveAttribute("data-comparison-route-overlay", "");

  await expect(drilldown.getByText("Raw source authoritative")).toBeVisible();
  await expect(graph).toHaveAttribute("data-trace-overlay", "trace-explore");
  await expect(graph.getByText("Selected trace highlighted; unrelated topology is dimmed.")).toBeVisible();
});


test("ASN overview drills into routes using ASN transition filters", async ({ page }) => {
  let topologyRequestUrl = "";
  let routeRequestUrl = "";

  await page.route("**/api/v2/asn/labels?**", async (route) => {
    const url = new URL(route.request().url());
    expect(url.searchParams.getAll("asn")).toEqual(["64500", "64501", "64502"]);
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        source: {
          name: "RIPEstat",
          endpoint: "as-overview",
          semantics: "registered ASN holder name",
          cache_ttl_seconds: 86400,
        },
        labels: [
          { asn: 64500, holder: "Example Research Network" },
          { asn: 64501, holder: "Example Transit Network" },
          { asn: 64502, holder: "Example Campus Network" },
        ],
      }),
    });
  });

  await page.route("**/api/v2/traces/trace-asn", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        trace_id: "trace-asn",
        timestamp: "2026-11-29T21:59:00Z",
        route_id: "route-asn",
        legacy_route_sha1: "legacy-asn",
        src: "192.0.2.10",
        dest: "192.0.2.99",
        ipv6: false,
        destination_reached: true,
        source: {
          name: "raw_ps_trace",
          index_pattern: "ps_trace-*",
          authoritative: true,
        },
        hops: [
          { ttl: 1, ip: "192.0.2.1", asn: 64500, rtt_ms: 1.1 },
          { ttl: 2, ip: "192.0.2.2", asn: 64501, rtt_ms: 2.2 },
        ],
        relationships: [
          {
            from_ip: "192.0.2.10",
            to_ip: "192.0.2.1",
            from_ttl: 0,
            to_ttl: 1,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
          {
            from_ip: "192.0.2.1",
            to_ip: "192.0.2.2",
            from_ttl: 1,
            to_ttl: 2,
            ttl_delta: 1,
            adjacency: "observed",
            missing_hops: 0,
          },
        ],
      }),
    });
  });

  await page.route("**/api/v2/traces?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        source: {
          name: "edge_observations",
          retention: "48h",
          historical_completeness: "bounded_by_retention",
        },
        filters: {
          route_id: "route-asn",
          from_ip: null,
          to_ip: null,
          adjacency: null,
          src: "192.0.2.10",
          dest: "192.0.2.99",
          ipv6: null,
        },
        summary: { returned_traces: 1 },
        traces: [
          {
            trace_id: "trace-asn",
            timestamp: "2026-11-29T21:59:00Z",
            route_id: "route-asn",
            legacy_route_sha1: "legacy-asn",
            src: "192.0.2.10",
            dest: "192.0.2.99",
            ipv6: false,
            destination_reached: true,
          },
        ],
        next_cursor: null,
      }),
    });
  });

  await page.route("**/api/v2/topology/asn?**", async (route) => {
    topologyRequestUrl = route.request().url();
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        resolution: "asn_observations",
        coverage_requested: 90,
        coverage_actual: 91.2,
        filters: {
          ipv6: null,
          src: "192.0.2.10",
          dest: "192.0.2.99",
          include_gaps: false,
        },
        summary: {
          total_observations: 100,
          returned_observations: 92,
          total_edges: 2,
          returned_edges: 2,
          returned_nodes: 3,
        },
        nodes: [
          { id: "AS64500", observations: 80 },
          { id: "AS64501", observations: 70 },
          { id: "AS64502", observations: 20 },
        ],
        edges: [
          {
            source: "AS64500",
            target: "AS64501",
            observations: 72,
            adjacency: "observed",
            rtt_to_ms: { min: null, max: null },
          },
          {
            source: "AS64501",
            target: "AS64502",
            observations: 20,
            adjacency: "observed",
            rtt_to_ms: { min: null, max: null },
          },
        ],
      }),
    });
  });

  await page.route("**/api/v2/routes?**", async (route) => {
    routeRequestUrl = route.request().url();
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        source: {
          name: "edge_observations",
          retention: "48h",
          historical_completeness: "bounded_by_retention",
        },
        filters: {
          from_ip: null,
          to_ip: null,
          adjacency: "observed",
          src: "192.0.2.10",
          dest: "192.0.2.99",
          ipv6: null,
          route_id: null,
          from_asn: 64500,
          to_asn: 64501,
        },
        summary: { returned_routes: 1 },
        routes: [
          {
            route_id: "route-asn",
            legacy_route_sha1: "legacy-asn",
            src: "192.0.2.10",
            dest: "192.0.2.99",
            ipv6: false,
            observations: 12,
            first_seen: "2026-11-29T21:00:00Z",
            last_seen: "2026-11-29T21:59:00Z",
            representative_trace_id: "trace-asn",
          },
        ],
        next_cursor: null,
      }),
    });
  });

  await page.goto("/");
  await expect(page.getByLabel("View")).toHaveValue("asn");
  await expect(
    page.getByText("Observed inter-AS transition", { exact: true }),
  ).toBeVisible();
  await page.getByText("Advanced: endpoint IPs").click();
  await page.getByLabel("Source IP").fill("192.0.2.10");
  await page.getByLabel("Destination IP").fill("192.0.2.99");
  await page.getByRole("button", { name: /load topology/i }).click();

  const topologyUrl = new URL(topologyRequestUrl);
  expect(topologyUrl.searchParams.get("src")).toBe("192.0.2.10");
  expect(topologyUrl.searchParams.get("dest")).toBe("192.0.2.99");
  await expect(page.getByLabel("Active path context")).toContainText(
    "192.0.2.10",
  );
  await expect(page.getByLabel("Active path context")).toContainText(
    "192.0.2.99",
  );

  await expect(page.getByLabel("Search ASN")).toBeVisible();
  await expect(page.getByText("Example Research Network")).toBeVisible();
  await page.getByLabel("Search ASN").fill("research network");
  await expect(
    page.getByRole("button", { name: /AS64500.*80/ }),
  ).toBeVisible();
  await page.getByLabel("Search ASN").fill("");
  await expect(
    page.getByRole("heading", { name: "Top ASNs", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Observed inter-AS transitions only")).toBeVisible();
  await expect(page.getByText("Inter-AS observations shown")).toBeVisible();

  const graph = page.locator(
    '.topology-panel[aria-label="Interactive topology graph"]',
  );
  await expect(graph).toHaveAttribute("data-topology-mode", "asn");
  await expect(graph).toHaveAttribute("data-directed-edges", "true");
  await expect(graph).toHaveAttribute("data-key-label-count", "3");
  await expect(graph).toHaveAttribute("data-asn-label-count", "3");

  await page
    .locator('.exploration-section[aria-label="ASN choices"] .exploration-item')
    .first()
    .click();

  await expect(graph).toHaveAttribute("data-focused-node", "AS64500");
  await expect(
    page.getByRole("button", { name: "Fit neighborhood" }),
  ).toBeVisible();

  await page.getByRole("button", { name: "Return to overview" }).click();
  await expect(graph).toHaveAttribute("data-focused-node", "");

  await page.locator(".relationship-item").first().click();

  const routeItem = page.getByRole("button", { name: /192\.0\.2\.10.*192\.0\.2\.99/ });
  await expect(routeItem).toBeVisible();
  await routeItem.click();
  await expect(graph).toHaveAttribute("data-route-overlay", "route-asn");
  await expect(
    graph.getByText(
      "Selected route highlighted from its representative trace using observed inter-AS transitions.",
    ),
  ).toBeVisible();

  const url = new URL(routeRequestUrl);
  expect(url.searchParams.get("from_asn")).toBe("64500");
  expect(url.searchParams.get("to_asn")).toBe("64501");
  expect(url.searchParams.get("adjacency")).toBe("observed");
  expect(url.searchParams.get("src")).toBe("192.0.2.10");
  expect(url.searchParams.get("dest")).toBe("192.0.2.99");
  expect(url.searchParams.get("from_ip")).toBeNull();
});


test("narrow workspace exposes filter and context drawers", async ({ page }) => {
  await page.setViewportSize({ width: 760, height: 900 });

  await page.route("**/api/v2/topology/asn?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        resolution: "asn_observations",
        coverage_requested: 90,
        coverage_actual: 90,
        filters: {
          ipv6: null,
          src: null,
          dest: null,
          include_gaps: false,
        },
        summary: {
          total_observations: 100,
          returned_observations: 90,
          total_edges: 1,
          returned_edges: 1,
          returned_nodes: 2,
        },
        nodes: [
          { id: "AS64500", observations: 90 },
          { id: "AS64501", observations: 80 },
        ],
        edges: [
          {
            source: "AS64500",
            target: "AS64501",
            observations: 90,
            adjacency: "observed",
            rtt_to_ms: { min: null, max: null },
          },
        ],
      }),
    });
  });

  await page.route("**/api/v2/asn/labels?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        source: {
          name: "RIPEstat",
          endpoint: "as-overview",
          semantics: "registered ASN holder name",
          cache_ttl_seconds: 86400,
        },
        labels: [],
      }),
    });
  });

  await page.goto("/");

  const rail = page.getByRole("complementary", {
    name: "Query and topology exploration controls",
  });
  const filterToggle = rail.getByRole("button", {
    name: /Filters & exploration/i,
  });

  await expect(filterToggle).toBeVisible();
  await expect(filterToggle).toHaveAttribute("aria-expanded", "false");
  await expect(rail.getByLabel("View")).toBeHidden();

  await filterToggle.click();
  await expect(filterToggle).toHaveAttribute("aria-expanded", "true");
  await expect(rail.getByLabel("View")).toBeVisible();
  await rail.getByRole("button", { name: /load topology/i }).click();

  const graph = page.locator('.topology-panel[aria-label="Interactive topology graph"]');
  await expect(graph).toBeVisible();

  const inspector = page.getByRole("complementary", {
    name: "Selection inspector",
  });
  const contextToggle = inspector.getByRole("button", { name: /Context/i });

  await expect(contextToggle).toBeVisible();
  await expect(contextToggle).toHaveAttribute("aria-expanded", "false");
  await expect(
    inspector.getByRole("heading", { name: "Topology overview" }),
  ).toBeHidden();

  await contextToggle.click();
  await expect(contextToggle).toHaveAttribute("aria-expanded", "true");
  await expect(
    inspector.getByRole("heading", { name: "Topology overview" }),
  ).toBeVisible();
});


test("exports the current topology as a bounded JSON snapshot", async ({ page }) => {
  await page.route("**/api/v2/topology/asn?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: { start: "now-1h", end: "now" },
        resolution: "asn_observations",
        coverage_requested: 90,
        coverage_actual: 90,
        filters: {
          ipv6: null,
          src: null,
          dest: null,
          include_gaps: false,
        },
        summary: {
          total_observations: 100,
          returned_observations: 90,
          total_edges: 1,
          returned_edges: 1,
          returned_nodes: 2,
        },
        nodes: [
          { id: "AS64500", observations: 90 },
          { id: "AS64501", observations: 80 },
        ],
        edges: [
          {
            source: "AS64500",
            target: "AS64501",
            observations: 90,
            adjacency: "observed",
            rtt_to_ms: { min: null, max: null },
          },
        ],
      }),
    });
  });

  await page.route("**/api/v2/asn/labels?**", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        source: {
          name: "RIPEstat",
          endpoint: "as-overview",
          semantics: "registered ASN holder name",
          cache_ttl_seconds: 86400,
        },
        labels: [],
      }),
    });
  });

  await page.goto("/");

  const exportButton = page.getByRole("button", { name: "Export JSON" });
  await expect(exportButton).toBeDisabled();

  await page.getByRole("button", { name: /load topology/i }).click();
  await expect(exportButton).toBeEnabled();

  const downloadPromise = page.waitForEvent("download");
  await exportButton.click();
  const download = await downloadPromise;

  expect(download.suggestedFilename()).toMatch(
    /^tracer-topology-asn-.*\.json$/,
  );

  const path = await download.path();
  expect(path).not.toBeNull();

  const content = await import("node:fs/promises").then((fs) =>
    fs.readFile(path as string, "utf8"),
  );
  const snapshot = JSON.parse(content);

  expect(snapshot.format).toBe("tracer-topology-snapshot");
  expect(snapshot.version).toBe(1);
  expect(snapshot.query.view).toBe("asn");
  expect(snapshot.query.coverage).toBe(90);
  expect(snapshot.selection.trace_id).toBeNull();
  expect(snapshot.selection.route_id).toBeNull();
  expect(snapshot.topology.summary.returned_edges).toBe(1);
  expect(snapshot).not.toHaveProperty("trace_detail");
});


test("help drawer explains topology semantics and closes accessibly", async ({ page }) => {
  await page.goto("/");

  const helpButton = page.getByRole("button", { name: "Help", exact: true });
  await expect(helpButton).toBeVisible();
  await expect(helpButton).toHaveAttribute("aria-expanded", "false");

  await helpButton.click();

  const dialog = page.getByRole("dialog", {
    name: "How to read the topology workspace",
  });
  await expect(dialog).toBeVisible();
  await expect(helpButton).toHaveAttribute("aria-expanded", "true");
  await expect(dialog.getByText("Observed link", { exact: true })).toBeVisible();
  await expect(dialog.getByText("Gap relationship", { exact: true })).toBeVisible();
  await expect(
    dialog.getByText(/RTT is source-to-hop RTT, not measured physical link latency/i),
  ).toBeVisible();
  await expect(
    dialog.getByText(/Missing TTLs never create synthetic routers or ordinary links/i),
  ).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(helpButton).toHaveAttribute("aria-expanded", "false");
});


test("system health badge opens the authoritative operations drawer", async ({ page }) => {
  await page.route("**/api/v2/health", async (route) => {
    await route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        status: "warning",
        reported_status: "warning",
        checked_at: "2026-11-30T20:05:00Z",
        age_seconds: 145,
        stale: false,
        message: "health snapshot is current",
        checks: [
          {
            name: "worker_timer",
            status: "ok",
            message: "worker timer is active",
            unit: "tracer-edge-worker.timer",
          },
          {
            name: "worker_state",
            status: "warning",
            message: "worker watermark lag exceeds warning threshold",
            watermark_lag_seconds: 245,
            warning_lag_seconds: 240,
            critical_lag_seconds: 600,
          },
          {
            name: "transform",
            status: "ok",
            message: "transform is started, green, and current",
            state: "started",
            health: "green",
            checkpoint: 1465,
            checkpoint_lag_seconds: 87,
            index_failures: 0,
            search_failures: 0,
          },
          {
            name: "api_status",
            status: "ok",
            message: "API status is healthy",
            cluster_name: "atlas",
            elasticsearch_version: "9.4.4",
            elapsed_seconds: 0.212,
          },
          {
            name: "topology_latency",
            status: "ok",
            message: "topology request latency is within target",
            elapsed_seconds: 0.535,
            warning_seconds: 1,
            critical_seconds: 5,
            coverage_actual: 90.004,
            returned_edges: 1735,
            returned_nodes: 1034,
            response_resolution: "rollup_1m",
          },
        ],
      }),
    });
  });

  await page.goto("/");

  const badge = page.getByRole("button", {
    name: /System health.*Warning/i,
  });
  await expect(badge).toBeVisible();
  await badge.click();

  const dialog = page.getByRole("dialog", { name: "System health" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("Overall status")).toBeVisible();
  await expect(dialog.getByText("Warning", { exact: true }).first()).toBeVisible();
  await expect(dialog.getByText("Worker state", { exact: true })).toBeVisible();
  await expect(dialog.getByText("Worker lag", { exact: true })).toBeVisible();
  await expect(dialog.getByText("245.0 s", { exact: true })).toBeVisible();
  await expect(dialog.getByText("One-minute transform", { exact: true })).toBeVisible();
  await expect(dialog.getByText("Topology latency", { exact: true })).toBeVisible();
  await expect(dialog.getByText("0.5 s", { exact: true })).toBeVisible();
  await expect(dialog.getByText("atlas", { exact: true })).toBeVisible();
  await expect(dialog.getByText("Current", { exact: true })).toBeVisible();

  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});
