import { expect, test } from "@playwright/test";

import { mockApi, SRC_V6_CANON } from "./corridorFixtures";

// Automatic coverage: the unscoped overview trims the long tail of rare links (90%),
// while any site, netsite or IP scope shows every observed link (100%).

test("a corridor deep link without coverage loads every observed link", async ({ page }) => {
  const captured = await mockApi(page);
  await page.goto("/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&view=router");

  await expect.poll(() => captured.topology.length).toBeGreaterThan(0);
  expect(captured.topology.at(-1)!.searchParams.get("coverage")).toBe("100");
  await expect(page.getByLabel("Coverage")).toHaveValue("auto");
  await expect(page.getByLabel("Coverage").locator("option:checked")).toHaveText("Auto (100%)");
  // Automatic coverage is not written into the link.
  expect(new URL(page.url()).searchParams.get("coverage")).toBeNull();
});

test("an explicit coverage in a link is kept", async ({ page }) => {
  const captured = await mockApi(page);
  await page.goto("/?src_site=AGLT2&dest_site=BNL-ATLAS&start=now-24h&view=router&coverage=90");

  await expect.poll(() => captured.topology.length).toBeGreaterThan(0);
  expect(captured.topology.at(-1)!.searchParams.get("coverage")).toBe("90");
  await expect(page.getByLabel("Coverage")).toHaveValue("90");
  expect(new URL(page.url()).searchParams.get("coverage")).toBe("90");
});

test("automatic coverage follows the scope, and a fixed choice overrides it", async ({ page }) => {
  const captured = await mockApi(page);
  await page.goto("/");
  const coverage = page.getByLabel("Coverage");
  const autoLabel = coverage.locator('option[value="auto"]');

  // Unscoped overview.
  await expect(autoLabel).toHaveText("Auto (90%)");
  await page.getByRole("button", { name: "Load topology" }).click();
  await expect.poll(() => captured.topology.length).toBe(1);
  expect(captured.topology[0].searchParams.get("coverage")).toBe("90");

  // An exact source IP scopes the graph.
  await page.getByText("Advanced: endpoint IPs").click();
  await page.getByLabel("Source IP").fill(SRC_V6_CANON);
  await expect(autoLabel).toHaveText("Auto (100%)");
  await page.getByRole("button", { name: "Load topology" }).click();
  await expect.poll(() => captured.topology.length).toBe(2);
  expect(captured.topology[1].searchParams.get("coverage")).toBe("100");

  // A fixed choice wins and is recorded in the link.
  await coverage.selectOption("95");
  await page.getByRole("button", { name: "Load topology" }).click();
  await expect.poll(() => captured.topology.length).toBe(3);
  expect(captured.topology[2].searchParams.get("coverage")).toBe("95");
  expect(new URL(page.url()).searchParams.get("coverage")).toBe("95");
});
