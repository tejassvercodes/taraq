import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { open, test, type Desk } from "./desk";

const RULES = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"];

async function problems(page: Page) {
  const { violations } = await new AxeBuilder({ page }).withTags(RULES).analyze();
  return violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))
    .map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(", ")}`);
}

for (const desk of ["simulator", "dispatcher", "console"] as Desk[]) {
  test(`${desk}: no serious accessibility problem, signed out or in`, async ({ page, request, car }) => {
    const errors: string[] = [];
    page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
    page.on("pageerror", (error) => errors.push(error.message));
    await car.alert();
    await page.goto("/" + desk);
    expect(await problems(page)).toEqual([]);
    await open(page, request, desk);
    if (desk !== "simulator") await expect(page.locator("#facts")).not.toBeEmpty();
    expect(await problems(page)).toEqual([]);
    expect(errors).toEqual([]);
    });
}

/** 1280 px at 400% zoom is 320 px wide. Nothing may need sideways scrolling (WCAG 1.4.10). */
for (const desk of ["simulator", "dispatcher", "console"] as Desk[]) {
  for (const width of [320, 640]) {
    test(`${desk} fits a page ${width} px wide`, async ({ page, request, car }) => {
      await page.setViewportSize({ width, height: 800 });
      await car.alert();
      await open(page, request, desk);
      if (desk !== "simulator") await expect(page.locator("#facts")).not.toBeEmpty();
      const over = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      expect(over).toBeLessThanOrEqual(0);
    });
  }
}

test("a new incident is read aloud, sounded once, and can be muted", async ({ page, request, car }) => {
  await page.addInitScript(() => {
    const start = OscillatorNode.prototype.start;
    (window as any).tones = 0;
    OscillatorNode.prototype.start = function (...when) { (window as any).tones++; return start.apply(this, when); };
  });
  const tones = () => page.evaluate(() => (window as any).tones as number);
  await open(page, request, "dispatcher");
  await expect(page.locator("#connection")).toContainText("Connected");
  expect(await tones()).toBe(0);
  await car.alert();
  await expect(page.getByRole("alert")).toHaveText("New incident " + car.id.slice(0, 12));
  expect(await tones()).toBe(1);

  await page.getByRole("button", { name: "Mute sound" }).click();
  await request.post("/test/later/31"); // nobody has accepted it, so it becomes overdue
  await expect(page.getByRole("alert")).toContainText("Overdue: a coordinator must accept this incident");
  expect(await tones()).toBe(1);
});

test("the 3D view is described in words", async ({ page, request }) => {
  await open(page, request, "simulator");
  await page.getByRole("button", { name: "3D" }).click();
  await expect(page.locator("#world")).toHaveAccessibleName(/Driving view, 35 km\/h .* from the front\./);
  await page.getByRole("button", { name: "Severe crash" }).click();
  await expect(page.locator("#world")).toHaveAccessibleName(/Severe impact signal set/);
});
