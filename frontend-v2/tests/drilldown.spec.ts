import { expect, test } from "@playwright/test";

test("edge drill-down: routes -> traces -> raw trace detail", async ({ page }, testInfo) => {
  const pageErrors: Error[] = [];
  page.on("pageerror", (error) => pageErrors.push(error));

  await page.route("**/api/v2/routes?**", async (route) => {
    const url = new URL(route.request().url());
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
        next_cursor: "route-next",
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

  await expect(page.getByText("318 trace observations")).toBeVisible();

  await page.getByRole("button", { name: "Load more routes" }).click();
  await expect(page.getByText("21 trace observations")).toBeVisible();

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
  await page.getByLabel("Start").fill("2026-11-29T19:00:00Z");
  await page.getByLabel("End").fill("2026-11-29T20:00:00Z");
  await page.getByRole("button", { name: /load topology/i }).click();

  const panel = page.locator('.drilldown-panel[aria-label="Topology drill-down"]');
  await expect(panel).toBeVisible();
  await expect(
    panel.getByRole("heading", { name: /192\.0\.2\.1.*192\.0\.2\.2/ }),
  ).toBeVisible();
  await expect(panel.getByText("318 trace observations")).toBeVisible();
});
