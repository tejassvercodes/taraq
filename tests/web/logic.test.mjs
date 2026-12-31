import assert from "node:assert/strict";
import test from "node:test";
import { actionKey, actionsFor, mapText, news, overdueText, secondsLeft } from "../../backend/web/logic.js";

const verified = {
  incident_id: "D1", version: 4, activation_state: "active", location: { revision: 1, status: "fix" },
  assignment: "verified", unit: "U1", assignment_event: "a", assigned_revision: 1, dispatch_sequence: 1,
};
const stale = { ...verified, version: 5, assignment: "stale" };
const ids = (role, state, desks) => actionsFor(role, state, desks).map(action => action.id);
const find = (role, state, id, desks) => actionsFor(role, state, desks).find(action => action.id === id);

test("a dispatcher with a unit is offered reconfirm first, then replace and cancel", () => {
  assert.deepEqual(ids("dispatcher", verified), ["reconfirm", "assign", "cancel"]);
  assert.deepEqual(ids("dispatcher", stale), ["reconfirm", "assign", "cancel"]);
  assert.equal(find("dispatcher", stale, "reconfirm").label, "Reconfirm unit U1");
});

test("reconfirming is offered only while the unit can still be reconfirmed", () => {
  assert.deepEqual(ids("dispatcher", { ...verified, assignment: "disputed" }), ["assign", "cancel"]);
  assert.deepEqual(ids("dispatcher", { ...verified, location: { revision: 2 } }), ["assign", "cancel"]);
  assert.deepEqual(ids("dispatcher", { ...verified, location_disputed: true }), ["cancel"]);
});

test("a finished or missing incident has no actions", () => {
  assert.deepEqual(ids("dispatcher", { ...verified, activation_state: "closed" }), []);
  assert.deepEqual(ids("coordinator", null), []);
});

test("a version change alone keeps the same form, another unit does not", () => {
  const key = state => actionKey(actionsFor("dispatcher", state));
  assert.equal(key(verified), key({ ...verified, version: 9, dispatch_sequence: 7 }));
  assert.equal(key(verified), key(stale));
  assert.notEqual(key(verified), key({ ...verified, unit: "U2" }));
});

test("what is sent comes from the newest state, not from when the form was drawn", () => {
  const drawn = find("dispatcher", verified, "assign");
  const sent = drawn.body({ unit_id: "U7" }, { ...verified, dispatch_sequence: 5, assignment_event: "z" }, "2027-01-15T08:00:00Z");
  assert.deepEqual(sent, { kind: "unit_assigned", unit_id: "U7", occurred_at: "2027-01-15T08:00:00Z",
    dispatch_sequence: 6, location_revision: 1, supersedes: "z" });
  assert.equal(find("dispatcher", verified, "reconfirm").body({}, verified, "t").kind, "unit_reconfirmed");
  assert.equal(find("dispatcher", verified, "cancel").body({}, verified, "t").unit_id, "U1");
});

test("a coordinator accepts first, then sees the other forms", () => {
  const open = { ...verified, owner: null, call: { status: "held" } };
  const desk = { desk_id: "K1", name: "Desk", emergency_capable: true, consented: true, available: true };
  assert.deepEqual(ids("coordinator", open, [desk]), ["accept"]);
  assert.deepEqual(ids("coordinator", { ...open, owner: "c" }, [desk]), ["follow-up", "location", "desk"]);
  assert.deepEqual(ids("coordinator", { ...open, owner: "c" }, [{ ...desk, available: false }]), ["follow-up", "location"]);
  assert.deepEqual(ids("coordinator", { ...open, owner: "c", call: { status: "submitted" } }, [desk]), ["follow-up", "location"]);
  assert.equal(find("coordinator", { ...open, owner: "c" }, "location").body(
    { landmark: "Toll", reason: "r" }, { ...open, location: { revision: 3 } }).location.revision, 4);
});

test("intake, hospital and supervisor see only their own work", () => {
  assert.deepEqual(ids("intake", verified), ["intake"]);
  assert.deepEqual(ids("hospital", verified), ["hospital"]);
  assert.deepEqual(ids("supervisor", verified), []);
});

test("seconds left is counted from the server's time and never goes below zero", () => {
  const now = Date.parse("2027-01-15T08:00:00Z");
  assert.equal(secondsLeft("2027-01-15T08:00:45+00:00", now), 45);
  assert.equal(secondsLeft("2027-01-15T08:02:00.900+00:00", now), 120);
  assert.equal(secondsLeft("2027-01-15T07:59:00+00:00", now), 0);
  assert.equal(secondsLeft(null, now), null);
});

test("accepting asks for the name of the person who is now responsible", () => {
  const [accept] = actionsFor("coordinator", { ...verified, owner: null });
  assert.deepEqual(accept.fields.map(field => field.name), ["name"]);
  assert.deepEqual(accept.body({ name: "Asha" }), { action: "accept", name: "Asha" });
});

test("an overdue incident says who must do what", () => {
  const late = (what, who = "Asha") => overdueText({ unit: "U1", call: { desk_name: "Desk A" }, overdue: { who, what } });
  assert.equal(late("check_unit"), "Overdue: Asha must check unit U1");
  assert.equal(late("phone_desk"), "Overdue: Asha must phone Desk A");
  assert.equal(late("phone_desk", null), "Overdue: a coordinator must phone Desk A");
  assert.equal(late("accept", null), "Overdue: a coordinator must accept this incident");
  assert.equal(late("check_request"), "Overdue: Asha must check the existing request");
  assert.equal(overdueText({ overdue: null }), "");
  assert.equal(overdueText(null), "");
});

test("news is told once, and not for what was there at sign-in", () => {
  const first = { incident_id: "D1", assignment: "verified", unit: "U1" };
  assert.deepEqual(news(null, [first]), []);
  assert.deepEqual(news([first], [first]), []);
  assert.deepEqual(news([], [first]), ["New incident D1"]);
  assert.deepEqual(news([first], [{ ...first, assignment: "stale" }]), ["D1: unit U1 not reconfirmed"]);
  const late = { ...first, overdue: { who: "Asha", what: "check_unit" } };
  assert.deepEqual(news([first], [late]), ["D1: Overdue: Asha must check unit U1"]);
  assert.deepEqual(news([late], [late]), []);
});

test("the map can be read as text", () => {
  const call = { desk_id: "A", desk_name: "Desk A", distance_km: 4.2,
    alternatives: [{ desk_id: "B", desk_name: "Desk B", distance_km: 9 }] };
  assert.equal(mapText({ call }), "Selected desk: Desk A, 4.2 km away. Other desks: Desk B, 9 km.");
  assert.equal(mapText({ call: { ...call, distance_km: null, alternatives: [] } }), "Selected desk: Desk A.");
  assert.equal(mapText({ call: { desk_id: null } }), "No desk is selected.");
  assert.equal(mapText({}), "No desk is selected.");
});
