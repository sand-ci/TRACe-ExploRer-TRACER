import { expect, Page, test } from "@playwright/test";

import { mockApi, RESOLUTION, summary, topology } from "./corridorFixtures";

// ps-triage names corridors by the producers' raw netsite, which is narrower
// than the normalized site (AGLT2 has the AGLT2_UM and AGLT2_MSU netsites).
const NETSITE_SOURCE = {
  ...RESOLUTION.source,
  selector: "netsite",
  netsite: "AGLT2_UM",
  netsites_matched: ["AGLT2_UM"],
  parent_site_ids: ["AGLT2"],
};
const NETSITE_RESOLUTION = { ...RESOLUTION, source: NETSITE_SOURCE };
const NETSITE_FILTERS = { src_site: null, dest_site: "BNL-ATLAS", src_netsite: "AGLT2_UM", dest_netsite: null };

async function mockNetsite(page: Page, source: Record<string, unknown> = NETSITE_SOURCE, overrides = {}) {
  const resolution = { ...RESOLUTION, source };
  const captured = await mockApi(
    page,
    summary({ filters: { ...NETSITE_FILTERS, ipv6: null }, site_resolution: resolution, ...overrides }),
  );
  // Registered after mockApi, so these handlers take precedence.
  await page.route(/\/api\/v2\/topology(\/asn)?\?/, (route) => {
    const url = new URL(route.request().url());
    captured.topology.push(url);
    const body = topology(url.pathname.endsWith("/asn") ? "asn" : "router");
    return route.fulfill({
      contentType: "application/json",
      body: JSON.stringify({ ...body, filters: { ...body.filters, ...NETSITE_FILTERS }, site_resolution: resolution }),
    });
  });
  return captured;
}

const DEEP_LINK = "/?src_netsite=AGLT2_UM&dest_site=BNL-ATLAS&start=now-24h&view=router";

test("a ps-triage netsite deep link opens the netsite-scoped corridor", async ({ page }) => {
  const captured = await mockNetsite(page);
  const compareRequests: URL[] = [];
  await page.route("**/api/v2/corridor/compare?**", (route) => {
    compareRequests.push(new URL(route.request().url()));
    return route.fulfill({ status: 503, body: "not needed" });
  });
  await page.goto(DEEP_LINK);

  const panel = page.getByRole("region", { name: "Site corridor investigation" });
  await expect(panel.getByRole("heading", { level: 2 })).toContainText("AGLT2_UM");
  await expect(panel.getByRole("heading", { level: 2 })).toContainText("within Michigan, United States");

  // Every request carries the netsite, never the wider site.
  for (const url of [captured.summary.at(-1)!, captured.topology.at(-1)!]) {
    expect(url.searchParams.get("src_netsite")).toBe("AGLT2_UM");
    expect(url.searchParams.get("src_site")).toBeNull();
    expect(url.searchParams.get("dest_site")).toBe("BNL-ATLAS");
  }
  await expect.poll(() => captured.corridors.at(-1)?.searchParams.get("src_netsite")).toBe("AGLT2_UM");

  await expect(page.getByLabel("Active path context")).toContainText(
    "AGLT2_UM (netsite of Michigan, United States) → Brookhaven National Laboratory, United States (CRIC)",
  );
  const scope = page.getByRole("group", { name: "Source netsite scope" });
  await expect(scope).toContainText("AGLT2_UM");
  await expect(scope).toContainText("within AGLT2");
  await expect(page.getByLabel("Source IP")).toBeDisabled();
  expect(new URL(page.url()).searchParams.get("src_netsite")).toBe("AGLT2_UM");

  // The comparison keeps the netsite scope.
  await panel.getByRole("button", { name: "Compare periods" }).click();
  await expect.poll(() => compareRequests.length).toBe(1);
  expect(compareRequests[0].searchParams.get("src_netsite")).toBe("AGLT2_UM");
  expect(compareRequests[0].searchParams.get("src_site")).toBeNull();
});

test("widening a netsite scope loads the whole parent site", async ({ page }) => {
  const captured = await mockNetsite(page);
  await page.goto(DEEP_LINK);
  const scope = page.getByRole("group", { name: "Source netsite scope" });
  await scope.getByRole("button", { name: "Use whole site AGLT2" }).click();
  await expect(scope).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Source site" })).toHaveValue(/AGLT2|Michigan/);

  const before = captured.summary.length;
  await page.getByRole("button", { name: "Load corridor" }).click();
  await expect.poll(() => captured.summary.length).toBeGreaterThan(before);
  const url = captured.summary.at(-1)!;
  expect(url.searchParams.get("src_site")).toBe("AGLT2");
  expect(url.searchParams.get("src_netsite")).toBeNull();
  const params = new URL(page.url()).searchParams;
  expect(params.get("src_site")).toBe("AGLT2");
  expect(params.get("src_netsite")).toBeNull();
});

test("a netsite shared by several sites names no single parent", async ({ page }) => {
  await mockNetsite(page, {
    ...NETSITE_SOURCE,
    site_id: null,
    site_name: null,
    identity_source: null,
    parent_site_ids: ["RO-02-NIPNE", "RO-07-NIPNE"],
  });
  await page.goto(DEEP_LINK);
  const panel = page.getByRole("region", { name: "Site corridor investigation" });
  await expect(panel.getByRole("heading", { level: 2 })).toContainText("within RO-02-NIPNE, RO-07-NIPNE");
  const scope = page.getByRole("group", { name: "Source netsite scope" });
  await expect(scope.getByRole("button", { name: /Use whole site/ })).toHaveCount(0);
  await scope.getByRole("button", { name: "Clear netsite" }).click();
  await expect(scope).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Load topology" })).toBeVisible();
});

test("an unresolved netsite explains itself and a site wins over a netsite", async ({ page }) => {
  await mockNetsite(
    page,
    { ...NETSITE_SOURCE, site_id: null, resolved: false, endpoints: [], parent_site_ids: [], netsites_matched: [] },
    { empty_reason: "source_site_unresolved" },
  );
  await page.goto(DEEP_LINK);
  await expect(page.getByRole("region", { name: "Site corridor investigation" })).toContainText(
    "No measured traceroute in this window has netsite AGLT2_UM as its source",
  );

  await page.unrouteAll({ behavior: "ignoreErrors" });
  const captured = await mockApi(page);
  await page.goto("/?src_site=AGLT2&src_netsite=AGLT2_UM&dest_site=BNL-ATLAS&start=now-24h&view=router");
  await expect.poll(() => captured.summary.length).toBeGreaterThan(0);
  expect(captured.summary[0].searchParams.get("src_site")).toBe("AGLT2");
  expect(captured.summary[0].searchParams.get("src_netsite")).toBeNull();
  await expect(page.getByRole("group", { name: "Source netsite scope" })).toHaveCount(0);
});
