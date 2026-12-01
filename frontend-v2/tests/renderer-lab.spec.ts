import { expect, test } from "@playwright/test";

const profiles = [
  { id: "semantic", nodes: 10, edges: 12 },
  { id: "overview", nodes: 1113, edges: 1831 },
  { id: "full", nodes: 1680, edges: 5981 },
  { id: "stress", nodes: 3400, edges: 12000 },
] as const;

for (const profile of profiles) {
  test(`renderer lab: ${profile.id}`, async ({ page }, testInfo) => {
    const pageErrors: Error[] = [];
    page.on("pageerror", (error) => pageErrors.push(error));

    await page.goto(`/?renderer_lab=${profile.id}`);

    await expect(
      page.getByRole("heading", { name: "Sigma / Graphology acceptance harness" }),
    ).toBeVisible();

    const expectedSize =
      `${profile.nodes.toLocaleString()} nodes · ${profile.edges.toLocaleString()} edges`;
    await expect(page.locator(".renderer-lab-profile strong")).toHaveText(expectedSize);

    const canvases = page.locator(".topology-canvas canvas");
    await expect.poll(async () => canvases.count()).toBeGreaterThan(0);

    await expect(page.getByText("Graph build")).toBeVisible();
    await expect(page.getByText("Sigma initialize")).toBeVisible();
    await expect(page.getByText("Worker layout run")).toBeVisible();

    if (profile.id === "semantic") {
      await expect(page.getByText("gaps included")).toBeVisible();
      await expect(page.getByText("edge_observations")).toBeVisible();

      const graph = page.locator(
        '.topology-panel[aria-label="Interactive topology graph"]',
      );
      await expect(graph).toHaveAttribute(
        "data-source-marker",
        "double-ring-circle",
      );
      await expect(graph).toHaveAttribute(
        "data-destination-marker",
        "diamond-terminal",
      );
      await expect(graph).toHaveAttribute(
        "data-selected-gap-style",
        "dashed-blue-gray",
      );
      await expect(graph).toHaveAttribute(
        "data-hovered-gap-style",
        "dashed-blue-gray",
      );
    }

    await page.screenshot({
      path: testInfo.outputPath(`${profile.id}.png`),
      fullPage: true,
    });

    expect(pageErrors, pageErrors.map((error) => error.message).join("\n")).toEqual([]);
  });
}
