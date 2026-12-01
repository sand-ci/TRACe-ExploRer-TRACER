import { expect, Page, test } from "@playwright/test";

// Producer spelling (uncompressed) vs canonical node IDs (compressed).
const SRC_V6 = "2001:48a8:68f7:1:0:0:0:3";
const SRC_V6_CANON = "2001:48a8:68f7:1::3";
const DEST_V6 = "2620:0:210:1:0:0:0:17";
const DEST_V6_CANON = "2620:0:210:1::17";

const WINDOW = { start: "now-24h", end: "now" };
const MAJOR = "route-major";
const MINOR = "route-minor";
const GAP = "route-gap";

function site(site_id: string, site_name: string, identity_source: string, hosts: string[], traces: number) {
  return {
    site_id,
    site_name,
    identity_source,
    identity_sources_seen: [identity_source],
    cric: null,
    source_trace_count: traces,
    destination_trace_count: traces,
    trace_count: traces * 2,
    source_endpoints: hosts.length,
    destination_endpoints: hosts.length,
    hosts,
    ips: [],
    netsites: [],
    raw_sites: [],
    raw_rcsites: [],
    countries: identity_source === "cric_host" ? ["United States"] : [],
    institutes: [],
    address_families: ["ipv6"],
    identity_conflicts: 0,
    first_seen: null,
    last_seen: null,
  };
}

const DIRECTORY = {
  window: { start: "now-2h", end: "now" },
  diagnostics: { scan_truncated: false, matched_sites: 4, limit_truncated: false },
  cache: { hit: true, age_seconds: 3, ttl_seconds: 120 },
  sites: [
    site("AGLT2", "Michigan, United States", "cric_host", ["psum01.aglt2.org", "psmsu01.aglt2.org"], 4800),
    site("BNL-ATLAS", "Brookhaven National Laboratory, United States", "cric_host", ["lhcmon.bnl.gov"], 0),
    site("CERN-PROD", "CERN, Switzerland", "cric_host", ["psb02-gva.cern.ch"], 6700),
    site("psonar9.fnal.gov", "psonar9.fnal.gov", "host", ["psonar9.fnal.gov"], 1980),
  ],
};

function side(siteId: string, name: string, direction: "source" | "destination", ip: string, canonical: string, host: string, identity = "cric_host") {
  return {
    site_id: siteId,
    direction,
    resolved: true,
    site_name: name,
    identity_source: identity,
    identity_sources_seen: [identity],
    cric: null,
    hosts: [host],
    ips: [ip],
    ips_canonical: [canonical],
    address_families: ["ipv6"],
    endpoints: [
      {
        ip,
        ip_canonical: canonical,
        host,
        address_family: "ipv6",
        site_id: siteId,
        identity_source: identity,
        cric_rcsite: identity === "cric_host" ? siteId : null,
        override: null,
        raw: { site: null, netsite: null, rcsite: identity === "cric_host" ? siteId : null },
        trace_count: 11,
        first_seen: null,
        last_seen: null,
        historical_null_metadata: true,
        metadata_variants: 1,
      },
    ],
    diagnostics: { scan_truncated: false },
  };
}

const RESOLUTION = {
  source: side("AGLT2", "Michigan, United States", "source", SRC_V6, SRC_V6_CANON, "psmsu01.aglt2.org"),
  destination: side("BNL-ATLAS", "Brookhaven National Laboratory, United States", "destination", DEST_V6, DEST_V6_CANON, "lhcmon.bnl.gov"),
  retention: { retention_hours: 48, window_parsed: true, exceeds_retention: false, message: "inside" },
};

function rel(from_ip: string, from_ttl: number, to_ip: string, to_ttl: number) {
  const delta = to_ttl - from_ttl;
  return {
    from_ip,
    to_ip,
    from_ttl,
    to_ttl,
    ttl_delta: delta,
    adjacency: delta === 1 ? "observed" : delta > 1 ? "gap" : "anomalous",
    missing_hops: Math.max(0, delta - 1),
  };
}

function route(rank: number, route_id: string, traces: number, share: number, hops: [number, string, number | null][], as_path: number[], reached: boolean) {
  const relationships = hops.map((hop, index) =>
    index === 0 ? rel(SRC_V6_CANON, 0, hop[1], hop[0]) : rel(hops[index - 1][1], hops[index - 1][0], hop[1], hop[0]),
  );
  const gaps = relationships.filter((r) => r.adjacency === "gap");
  return {
    rank,
    route_id,
    legacy_route_sha1: `legacy-${route_id}`,
    src: SRC_V6,
    src_canonical: SRC_V6_CANON,
    src_host: "psmsu01.aglt2.org",
    dest: DEST_V6,
    dest_canonical: DEST_V6_CANON,
    dest_host: "lhcmon.bnl.gov",
    address_family: "ipv6",
    traces,
    share,
    destination_reached_traces: reached ? traces : 0,
    first_seen: "2026-12-01T10:00:00Z",
    last_seen: "2026-12-01T11:50:00Z",
    as_path,
    as_path_key: as_path.map((asn) => `AS${asn}`).join(" "),
    unknown_asn_replies: hops.filter((hop) => hop[2] === null).length,
    representative_trace_id: `trace-${route_id}`,
    representative_destination_reached: reached,
    path: {
      hops: hops.map(([ttl, ip, asn]) => ({ ttl, ip, asn, source_rtt_ms: ttl * 2.5 })),
      relationships,
      path_reconstruction: "complete",
      gap_relationships: gaps.length,
      missing_hops: gaps.reduce((total, r) => total + r.missing_hops, 0),
      anomalous_relationships: 0,
    },
    recent_traces: [
      { trace_id: `trace-${route_id}`, timestamp: "2026-12-01T11:50:00Z", src: SRC_V6, dest: DEST_V6, ipv6: true, destination_reached: reached },
    ],
  };
}

function summary(overrides: Record<string, unknown> = {}) {
  return {
    window: WINDOW,
    filters: { src_site: "AGLT2", dest_site: "BNL-ATLAS", ipv6: null },
    site_resolution: RESOLUTION,
    retention: RESOLUTION.retention,
    empty_reason: null,
    summary: {
      traces: 11,
      host_pairs: 1,
      route_variants: 3,
      as_path_variants: 2,
      destination_reached_traces: 9,
      destination_reached_fraction: 0.818182,
      first_seen: "2026-12-01T10:00:00Z",
      last_seen: "2026-12-01T11:50:00Z",
    },
    ranking: {
      basis: "distinct_traces",
      complete: true,
      traces_scanned: 11,
      scan_limit: 20000,
      scan_truncated: false,
      oldest_scanned: "2026-12-01T10:00:00Z",
      routes_returned: 3,
    },
    as_path_grouping: { routes_with_paths: 3, path_route_limit: 1000, traces_grouped: 11, traces_ungrouped: 0, coverage: 1 },
    host_pairs: [
      {
        src_ip: SRC_V6, src_host: "psmsu01.aglt2.org", dest_ip: DEST_V6, dest_host: "lhcmon.bnl.gov",
        address_family: "ipv6", traces: 11, destination_reached_traces: 9, route_variants: 3,
        first_seen: "2026-12-01T10:00:00Z", last_seen: "2026-12-01T11:50:00Z",
      },
    ],
    routes: [
      route(1, MAJOR, 6, 0.545455, [[1, "2001:db8::1", 229], [2, "2001:db8:1::1", 293], [3, DEST_V6_CANON, 293]], [229, 293], true),
      route(2, MINOR, 3, 0.272727, [[1, "2001:db8::1", 229], [2, "2001:db8:1::2", 293], [3, DEST_V6_CANON, 293]], [229, 293], true),
      route(3, GAP, 2, 0.181818, [[1, "2001:db8::1", 229], [4, "2001:db8:9::9", 36375]], [229, 36375], false),
    ],
    as_path_groups: [
      { rank: 1, as_path_key: "AS229 AS293", as_path: [229, 293], traces: 9, share: 0.818182, destination_reached_traces: 9, route_variants: 2, route_ids: [MAJOR, MINOR], router_level_variation: true, first_seen: null, last_seen: null },
      { rank: 2, as_path_key: "AS229 AS36375", as_path: [229, 36375], traces: 2, share: 0.181818, destination_reached_traces: 0, route_variants: 1, route_ids: [GAP], router_level_variation: false, first_seen: null, last_seen: null },
    ],
    timeline: {
      basis: "requested_window",
      bucket_seconds: 1800,
      route_ids: [MAJOR, MINOR, GAP],
      as_path_keys: ["AS229 AS293", "AS229 AS36375"],
      buckets: [
        { start: "2026-12-01T10:00:00Z", end: "2026-12-01T10:30:00Z", traces: 2, destination_reached_traces: 0, routes: { [GAP]: 2 }, other_routes: 0, as_paths: { "AS229 AS36375": 2 }, other_as_paths: 0, unclassified_as_path: 0 },
        { start: "2026-12-01T10:30:00Z", end: "2026-12-01T11:00:00Z", traces: 3, destination_reached_traces: 3, routes: { [MINOR]: 3 }, other_routes: 0, as_paths: { "AS229 AS293": 3 }, other_as_paths: 0, unclassified_as_path: 0 },
        { start: "2026-12-01T11:00:00Z", end: "2026-12-01T11:30:00Z", traces: 0, destination_reached_traces: 0, routes: {}, other_routes: 0, as_paths: {}, other_as_paths: 0, unclassified_as_path: 0 },
        { start: "2026-12-01T11:30:00Z", end: "2026-12-01T12:00:00Z", traces: 6, destination_reached_traces: 6, routes: { [MAJOR]: 6 }, other_routes: 0, as_paths: { "AS229 AS293": 6 }, other_as_paths: 0, unclassified_as_path: 0 },
      ],
    },
    ...overrides,
  };
}

function topology(view: "router" | "asn") {
  if (view === "asn") {
    return {
      window: WINDOW,
      resolution: "asn_observations",
      coverage_requested: 90,
      coverage_actual: 100,
      filters: { ipv6: null, src: null, dest: null, src_site: "AGLT2", dest_site: "BNL-ATLAS", include_gaps: false },
      site_resolution: RESOLUTION,
      summary: { total_observations: 20, returned_observations: 20, total_edges: 2, returned_edges: 2, returned_nodes: 3 },
      nodes: [{ id: "AS229", observations: 20 }, { id: "AS293", observations: 18 }, { id: "AS36375", observations: 2 }],
      edges: [
        { source: "AS229", target: "AS293", observations: 18, adjacency: "observed", rtt_to_ms: { min: null, max: null } },
        { source: "AS229", target: "AS36375", observations: 2, adjacency: "observed", rtt_to_ms: { min: null, max: null } },
      ],
    };
  }
  const edges = [
    [SRC_V6_CANON, "2001:db8::1", 11],
    ["2001:db8::1", "2001:db8:1::1", 6],
    ["2001:db8::1", "2001:db8:1::2", 3],
    ["2001:db8:1::1", DEST_V6_CANON, 6],
    ["2001:db8:1::2", DEST_V6_CANON, 3],
  ] as const;
  const nodes = new Map<string, number>();
  for (const [a, b, n] of edges) {
    nodes.set(a, (nodes.get(a) ?? 0) + n);
    nodes.set(b, (nodes.get(b) ?? 0) + n);
  }
  return {
    window: WINDOW,
    resolution: "edge_observations",
    coverage_requested: 100,
    coverage_actual: 100,
    filters: { ipv6: null, src: null, dest: null, src_site: "AGLT2", dest_site: "BNL-ATLAS", include_gaps: false },
    site_resolution: RESOLUTION,
    summary: { total_observations: 29, returned_observations: 29, total_edges: 5, returned_edges: 5, returned_nodes: nodes.size },
    nodes: [...nodes].map(([id, observations]) => ({ id, observations })),
    edges: edges.map(([source, target, observations]) => ({ source, target, observations, rtt_to_ms: { min: 1, max: 9 } })),
  };
}

const RAW_GAP_TRACE = {
  trace_id: `trace-${GAP}`,
  timestamp: "2026-12-01T11:50:00Z",
  route_id: GAP,
  legacy_route_sha1: `legacy-${GAP}`,
  src: SRC_V6,
  dest: DEST_V6,
  ipv6: true,
  destination_reached: false,
  source: { name: "raw_ps_trace", index_pattern: "ps_trace-*", authoritative: true },
  hops: [
    { ttl: 1, ip: "2001:db8::1", asn: 229, rtt_ms: 2.5 },
    { ttl: 4, ip: "2001:db8:9::9", asn: 36375, rtt_ms: 10 },
  ],
  relationships: [rel(SRC_V6, 0, "2001:db8::1", 1), rel("2001:db8::1", 1, "2001:db8:9::9", 4)],
};

interface Captured {
  summary: URL[];
  topology: URL[];
  corridors: URL[];
}

async function mockApi(page: Page, summaryBody: Record<string, unknown> = summary()): Promise<Captured> {
  const captured: Captured = { summary: [], topology: [], corridors: [] };
  await page.route("**/api/v2/health", (route) =>
    route.fulfill({ contentType: "application/json", body: JSON.stringify({ status: "ok", reported_status: "ok", checked_at: null, age_seconds: 1, stale: false, checks: [], message: "ok" }) }),
  );
  await page.route("**/api/v2/sites?**", (route) =>
    route.fulfill({ contentType: "application/json", body: JSON.stringify(DIRECTORY) }),
  );
  await page.route("**/api/v2/corridors?**", (route) => {
    captured.corridors.push(new URL(route.request().url()));
    return route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        window: WINDOW,
        diagnostics: { scan_truncated: false },
        site_resolution: { source: RESOLUTION.source, destination: null },
        corridors: [
          { source: { site_id: "AGLT2", site_name: "Michigan, United States", identity_source: "cric_host", cric: null }, destination: { site_id: "BNL-ATLAS", site_name: "Brookhaven National Laboratory, United States", identity_source: "cric_host", cric: null }, trace_count: 2208, host_pair_count: 8, address_families: ["ipv6"], first_seen: null, last_seen: null },
          { source: { site_id: "AGLT2", site_name: "Michigan, United States", identity_source: "cric_host", cric: null }, destination: { site_id: "CERN-PROD", site_name: "CERN, Switzerland", identity_source: "cric_host", cric: null }, trace_count: 900, host_pair_count: 4, address_families: ["ipv4", "ipv6"], first_seen: null, last_seen: null },
        ],
      }),
    });
  });
  await page.route("**/api/v2/corridor/summary?**", (route) => {
    captured.summary.push(new URL(route.request().url()));
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(summaryBody) });
  });
  await page.route(/\/api\/v2\/topology(\/asn)?\?/, (route) => {
    const url = new URL(route.request().url());
    captured.topology.push(url);
    const view = url.pathname.endsWith("/asn") ? "asn" : "router";
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(topology(view)) });
  });
  await page.route("**/api/v2/asn/labels?**", (route) =>
    route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({
        source: { name: "RIPEstat", endpoint: "as-overview", semantics: "registered ASN holder name", cache_ttl_seconds: 86400 },
        labels: [
          { asn: 229, holder: "MERIT-AS-14" },
          { asn: 293, holder: "ESNET" },
          { asn: 36375, holder: "UMICH-AS-5" },
        ],
      }),
    }),
  );
  await page.route(`**/api/v2/traces/trace-${GAP}`, (route) =>
    route.fulfill({ contentType: "application/json", body: JSON.stringify(RAW_GAP_TRACE) }),
  );
  return captured;
}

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
      retention: { retention_hours: 48, window_parsed: true, exceeds_retention: true, message: "exceeds" },
      ranking: { basis: "distinct_traces", complete: false, traces_scanned: 20000, scan_limit: 20000, scan_truncated: true, oldest_scanned: "2026-12-01T10:00:00Z", routes_returned: 3 },
      site_resolution: {
        ...RESOLUTION,
        source: side("psonar9.fnal.gov", "psonar9.fnal.gov", "source", SRC_V6, SRC_V6_CANON, "psonar9.fnal.gov", "host"),
      },
    }),
  );
  await page.goto("/?src_site=psonar9.fnal.gov&dest_site=OLD-SITE&start=now-3d&view=router");
  await expect(panel).toContainText("before the 48 h observation retention");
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
