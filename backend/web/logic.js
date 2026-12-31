// What each role can do with an incident. No page access here, so it can be tested on its own.

const CALL_STILL_WAITING = ["held", "queued", "blocked"];
const READINESS = [["unknown", "Unknown"], ["ready", "Ready"], ["unavailable", "Unavailable"]];

export const openDesks = desks => desks.filter(desk => desk.emergency_capable && desk.consented && desk.available);

function dispatch(kind) {
  return (values, state, now) => ({
    kind, unit_id: values.unit_id ?? state.unit, occurred_at: now,
    dispatch_sequence: state.dispatch_sequence + 1,
    location_revision: kind === "unit_cancelled" ? state.assigned_revision : state.location.revision,
    supersedes: state.assignment_event ?? null,
  });
}

function dispatcherActions(state) {
  const actions = [];
  const current = state.assigned_revision === state.location.revision;
  if (["verified", "stale"].includes(state.assignment) && current && !state.location_disputed) {
    actions.push({ id: "reconfirm", label: `Reconfirm unit ${state.unit}`, route: "dispatch", fields: [],
      body: dispatch("unit_reconfirmed") });
  }
  if (!state.location_disputed) {
    actions.push({ id: "assign", label: state.unit ? "Replace ambulance" : "Confirm ambulance", route: "dispatch",
      fields: [{ name: "unit_id", label: "Unit reference" }], body: dispatch("unit_assigned") });
  }
  if (state.assignment_event && state.unit) {
    actions.push({ id: "cancel", label: `Cancel unit ${state.unit}`, route: "dispatch", fields: [],
      body: dispatch("unit_cancelled") });
  }
  return actions;
}

function coordinatorActions(state, desks) {
  if (!state.owner) return [{ id: "accept", label: "Accept incident", route: "follow-up", 
    fields: [{ name: "name", label: "Your name", limit: 40 }], body: ({ name }) => ({ action: "accept", name }) }];
  const reason = { name: "reason", label: "Reason" };
  const actions = [
    { id: "follow-up", label: "Record follow-up", route: "follow-up",
      fields: [{ name: "action", label: "Action", options: [["check", "Check existing request"], ["close", "Close exercise"]] }, reason],
      body: values => values },
    { id: "location", label: "Record corrected landmark", route: "location",
      fields: [{ name: "landmark", label: "Confirmed landmark" }, { name: "reason", label: "Correction reason" }],
      body: (values, now) => ({ reason: values.reason, location: {
        status: "landmark_only", landmark: values.landmark, source: "coordinator", revision: now.location.revision + 1 } }) },
  ];
  const choices = openDesks(desks).map(desk => [desk.desk_id, desk.name]);
  const waiting = CALL_STILL_WAITING.includes(state.call?.status) && !state.location_disputed;
  if (waiting && choices.length) {
    actions.push({ id: "desk", label: "Select or release desk", route: "desk",
      fields: [{ name: "desk_id", label: "Eligible desk", options: choices }, reason], body: values => values });
  }
  return actions;
}

const BY_ROLE = {
  dispatcher: dispatcherActions,
  coordinator: coordinatorActions,
  intake: () => [{ id: "intake", label: "Record intake read-back", route: "intake",
    fields: [{ name: "reference", label: "Intake reference" }, { name: "road", label: "Road" }, { name: "direction", label: "Direction" }],
    body: ({ reference, road, direction }) => ({ reference, read_back: { road, direction } }) }],
  hospital: () => [{ id: "hospital", label: "Record desk readiness", route: "hospital",
    fields: [{ name: "readiness", label: "Readiness", options: READINESS }], body: values => values }],
};

/** `body(values, state, now)` must be given the newest state, so an open form never sends old numbers. */
export function actionsFor(role, state, desks = []) {
  if (state?.activation_state !== "active") return [];
  return BY_ROLE[role]?.(state, desks) ?? [];
}

/** Changes only when the forms themselves change, so an update never erases what someone is typing. */
export const actionKey = actions => JSON.stringify(actions.map(({ id, label, fields }) => [id, label, fields]));

export function secondsLeft(iso, now) {
  return iso ? Math.max(0, Math.floor((Date.parse(iso) - now) / 1000)) : null;
}

const DUTIES = {
  accept: () => "accept this incident",
  check_unit: state => `check unit ${state.unit}`,
  phone_desk: state => `phone ${state.call?.desk_name ?? "the response desk"}`,
  check_request: () => "check the existing request",
};

/** Who must do what, when something is late. Empty when nothing is. */
export function overdueText(state) {
  if (!state?.overdue) return "";
  const { who, what } = state.overdue;
  return `Overdue: ${who ?? "a coordinator"} must ${DUTIES[what](state)}`;
}

/** What changed since the last look, as short sentences to read aloud. Nothing on the first look. */
export function news(before, items) {
  if (!before) return [];
  const known = new Map(before.map(item => [item.incident_id, item]));
  return items.flatMap(item => {
    const old = known.get(item.incident_id), name = item.incident_id.slice(0, 12);
    if (!old) return [`New incident ${name}`];
    const late = overdueText(item);
    if (late && late !== overdueText(old)) return [`${name}: ${late}`];
    if (item.assignment === "stale" && old.assignment !== "stale") return [`${name}: unit ${item.unit} not reconfirmed`];
    return [];
  });
}

/** The desks on the map in words, for people who cannot see it. */
export function mapText({ call }) {
  if (!call?.desk_id) return "No desk is selected.";
  const away = call.distance_km == null ? "" : `, ${call.distance_km} km away`;
  const others = (call.alternatives ?? []).map(({ desk_name, distance_km }) =>
    desk_name + (distance_km == null ? "" : `, ${distance_km} km`));
  return `Selected desk: ${call.desk_name}${away}.` + (others.length ? ` Other desks: ${others.join("; ")}.` : "");
}
