import { expect } from "@playwright/test";
import { open, test } from "./desk";

test("a complete drill, from the impact to the closed incident", async ({ browser, request, car }) => {
  const [simulator, dispatcher, coordinator] = await Promise.all(
    [0, 1, 2].map(async () => (await browser.newContext()).newPage()));
  await open(simulator, request, "simulator");
  await open(dispatcher, request, "dispatcher");
  await open(coordinator, request, "console");
  await expect(dispatcher.getByText("TRAINING DRILL").first()).toBeVisible();

  await simulator.getByRole("button", { name: "Severe crash" }).click();
  await simulator.getByRole("button", { name: "Apply impact" }).click();
  await expect(simulator.locator("#status")).toContainText("Impact sent");
  expect(await car.judge()).toBe(true);
  await car.alert();
  await expect(simulator.locator("#decision")).toContainText(/possible crash/i);

  await coordinator.getByLabel("Your name").fill("Asha");
  await coordinator.getByRole("button", { name: "Accept incident" }).click();
  await expect(coordinator.getByText("Action recorded.")).toBeVisible();
  await expect(coordinator).toHaveTitle("(1) Incident console · TARAQ");

  await dispatcher.getByLabel("Unit reference").fill("AMB-7");
  await dispatcher.getByRole("button", { name: "Confirm ambulance" }).click();
  await expect(dispatcher.locator("#deadline")).toContainText("Unit AMB-7 · reconfirm within");
  await expect.poll(async () => (await car.sees()).assignment).toBe("verified");

  await request.post("/test/later/121");
  await expect(dispatcher.locator("#deadline")).toContainText("Unit AMB-7 is not reconfirmed");
  await expect(dispatcher.locator("#deadline")).toHaveClass(/late/);
  expect((await car.sees()).assignment).toBe("stale");
  await expect(coordinator.locator("#news")).toContainText("unit AMB-7 not reconfirmed");
  await request.post("/test/later/31");
  await expect(coordinator.locator("#overdue")).toHaveText("Overdue: Asha must check unit AMB-7");
  await expect(dispatcher.locator("#overdue")).toHaveText("Overdue: Asha must check unit AMB-7");
  await expect(coordinator).toHaveTitle("(1, 1 overdue) Incident console · TARAQ");
  await dispatcher.getByRole("button", { name: "Reconfirm unit AMB-7" }).click();
  await expect.poll(async () => (await car.sees()).assignment).toBe("verified");

  await dispatcher.getByRole("button", { name: "Cancel unit AMB-7" }).click();
  await expect.poll(async () => (await car.sees()).assignment).toBe("cancelled");
  await expect(coordinator.locator("#overdue")).toBeHidden();

  await coordinator.getByLabel("Action").selectOption("close");
  await coordinator.getByLabel("Reason", { exact: true }).first().fill("Drill finished");
  await coordinator.getByRole("button", { name: "Record follow-up" }).click();
  await expect.poll(async () => (await car.sees()).activation_state).toBe("closed");
});

test("an update never erases what someone is typing", async ({ page, request, car }) => {
  await car.alert();
  await open(page, request, "dispatcher");
  const unit = page.getByLabel("Unit reference");
  await unit.fill("AMB-1");
  const before = (await car.sees()).version;
  await request.post(`/incidents/${car.id}/observations`, {
    headers: { Authorization: "Bearer vehicle-browser-test-token" },
    data: { event_id: "said", response: "driver_correction" },
  });
  expect((await car.sees()).version).toBeGreaterThan(before);
  await page.waitForTimeout(3_000); // longer than one refresh of the page
  await expect(unit).toHaveValue("AMB-1");
  await expect(unit).toBeFocused();
});

test("signing out clears the page and ends the session", async ({ page, request, car }) => {
  await car.alert();
  await open(page, request, "console");
  await expect(page.locator("#facts")).toContainText("20.52481");
  await expect(page.locator("#headline")).toBeFocused();
  await expect(page.locator("#map-text")).toContainText("Selected desk:");
  const used = page.waitForRequest((sent) => sent.url().endsWith("/session/end"));
  await page.getByRole("button", { name: "Sign out" }).click();
  const session = (await (await used).allHeaders()).authorization;
  await expect(page.locator("#workspace")).toBeHidden();
  await expect(page.locator("#facts")).toBeEmpty();
  await expect(page.locator("#timeline")).toBeEmpty();
  await expect(page.locator("#token")).toBeFocused();
  await expect.poll(async () =>
    (await request.get("/console/session", { headers: { Authorization: session } })).status()).toBe(401);
});

test("a wrong code is refused with a reason", async ({ page }) => {
  await page.goto("/dispatcher");
  await page.locator("#token").fill("12345678");
  await page.getByRole("button", { name: "Open console" }).click();
  await expect(page.locator("#notice")).toContainText("Invalid or expired code.");
  await expect(page.locator("#workspace")).toBeHidden();
});
