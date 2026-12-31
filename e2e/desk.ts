import { test as base, expect, type APIRequestContext, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

const roles = { simulator: "simulator", dispatcher: "dispatcher", console: "coordinator" } as const;
export type Desk = keyof typeof roles;
export const token = (role: string) => `${role}-browser-test-token`;
const as = (role: string) => ({ Authorization: `Bearer ${token(role)}` });

/** Opens a page and signs in with a one-time code, as people do in a drill. */
export async function open(page: Page, request: APIRequestContext, desk: Desk) {
  const answer = await request.post("/pair/new", { headers: as(roles[desk]) });
  await page.goto("/" + desk);
  await page.locator("#token").fill((await answer.json()).code);
  await page.getByRole("button", { name: desk === "simulator" ? "Connect" : "Open console" }).click();
  await expect(page.locator(desk === "simulator" ? "#deck" : "#workspace")).toBeVisible();
}

/** Stands in for the car, which has its own tests. */
export class Car {
  readonly id = randomUUID();
  constructor(private request: APIRequestContext) {}

  async alert(trigger = "manual_sos") {
    const body = {
      mode: "training", incident_id: this.id, event_id: "first", source_id: "browser-test", trigger_id: this.id,
      trigger, occurred_at: new Date().toISOString(),
      location: { status: "fix", latitude: 20.52481, longitude: 85.94125, accuracy_m: 5, source: "simulator",
        observed_at: new Date().toISOString(), road: "NH-16", landmark: "Manguli Square" },
    };
    expect(await (await this.request.post("/incidents", { headers: as("vehicle"), data: body })).text()).toContain(this.id);
  }

  /** Reads the newest simulated reading and reports what the car decided about it. */
  async judge() {
    const signal = await (await this.request.get("/signals", { headers: as("vehicle") })).json();
    expect(signal.impact).toBe(true);
    const crash = signal.airbag || signal.rollover || signal.g >= signal.threshold;
    const data = { result: crash ? "possible crash" : "below threshold", reason: "Browser test" };
    await this.request.post(`/signals/${signal.id}/result`, { headers: as("vehicle"), data });
    return crash;
  }

  async sees() {
    return (await this.request.get("/incidents/" + this.id, { headers: as("vehicle") })).json();
  }

  async close() {
    const act = (data: object) =>
      this.request.post(`/incidents/${this.id}/follow-up`, { headers: as("coordinator"), data });
    await act({ event_id: "own", action: "accept", name: "Asha" });
    await act({ event_id: "end", action: "close", reason: "Browser test finished" });
  }
}

/** Gives a test its own car, and closes its incident afterwards even if the test fails. */
export const test = base.extend<{ car: Car }>({
  car: async ({ request }, use) => {
    const car = new Car(request);
    await use(car);
    await car.close();
  },
});
