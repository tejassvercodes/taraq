"use strict";

const byId = (id) => document.getElementById(id);
const words = (value) => String(value ?? "Unknown").replaceAll("_", " ");
const title = (value) => words(value).replace(/^./, (letter) => letter.toUpperCase());
const clock = (value) => value ? new Date(value).toLocaleTimeString() : "—";
if(location.pathname==="/dispatcher")document.querySelector("h1").textContent="Dispatch desk · role-play";
let token = "", role = "", selected = "", generation = 0;
let fresh = false, pending = false, refreshing = false;
let state = null, desks = [], roads = [];

function node(tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
}

async function api(path, body) {
  const response = await fetch(path, {
    headers: { Authorization: "Bearer " + token, ...(body ? {"Content-Type": "application/json"} : {}) },
    method: body ? "POST" : "GET", body: body ? JSON.stringify(body) : undefined,
    cache: "no-store", signal: AbortSignal.timeout(body ? 22000 : 6000)
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = typeof payload.detail === "string" ? payload.detail : "Check the entered values or refresh the incident.";
    const error = new Error(detail);
    error.status = response.status;
    throw error;
  }
  return response.headers.get("content-type")?.includes("text/plain") ? response.text() : response.json();
}

function note(message = "") {
  byId("notice").textContent = message;
  byId("notice").hidden = !message;
}

function updateButtons() {
  for (const button of byId("actions").querySelectorAll("button")) button.disabled = !fresh || pending;
}

function logout() {
  generation++;
  token = role = selected = "";
  state = null; desks = []; roads = []; fresh = false; pending = false;
  byId("workspace").hidden = true;
  byId("login").hidden = false;
  byId("token").value = "";
  byId("connection").textContent = "Signed out";
  for (const id of ["queue", "facts", "actions", "timeline"]) byId(id).replaceChildren();
  note();
}

byId("logout").onclick = logout;
byId("login").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  token = byId("token").value.trim();
  try {
    if(/^\d{8}$/.test(token)){
      const r=await fetch("/pair/exchange",{method:"POST",headers:{"Content-Type":"application/json"},
        redirect:"error",cache:"no-store",body:JSON.stringify({page:location.pathname.slice(1),code:token})});
      if(!r.ok)throw new Error("Invalid or expired code.");
      token=(await r.json()).session;
    }
    role = (await api("/console/session")).role;
    if((location.pathname==="/dispatcher")!==(role==="dispatcher")){role="";throw Error("Use the matching role page.");}
    byId("token").value = "";
    byId("login").hidden = true;
    byId("workspace").hidden = false;
    if (["coordinator", "supervisor"].includes(role)) {
      const [directory, map] = await Promise.allSettled([api("/desks"), api("/console/map")]);
      desks = directory.status === "fulfilled" ? directory.value : [];
      roads = map.status === "fulfilled" ? map.value.split(/\r?\n/).filter(line => line.startsWith("W|")).map(line =>
        line.split("|")[4].split(";").map(point => point.split(",").map(Number))) : [];
    }
    await refresh();
  } catch (error) {
    token = "";
    note(error.message);
  } finally { button.disabled = false; }
};

function renderQueue(items) {
  const queue = byId("queue");
  const focused = document.activeElement?.dataset?.incident;
  queue.replaceChildren(...items.map(item => {
    const button = node("button", item.incident_id.slice(0, 12) + " · " + title(item.assignment ?? item.activation_state));
    button.className = "incident";
    button.dataset.incident = item.incident_id;
    button.setAttribute("aria-current", String(item.incident_id === selected));
    button.onclick = () => { selected = item.incident_id; state = null; fresh = false; updateButtons(); refresh(); };
    return button;
  }));
  [...queue.children].find(button => button.dataset.incident === focused)?.focus();
  if (!items.length) queue.append(node("p", "No active incidents."));
}

async function refresh() {
  if (!role || refreshing || pending) return;
  refreshing = true;
  const session = generation;
  try {
    const items = await api("/console/queue");
    if (session !== generation) return;
    if ((!selected || state?.activation_state==="closed") && items.length===1) selected = items[0].incident_id;
    if(items.length>1 && !selected)note("Multiple active incidents. Choose the matching case reference.");
    renderQueue(items);
    const id = selected;
    const current = items.find(item => item.incident_id === id) || (id ? await api(casePath(id)) : null);
    if (session !== generation || id !== selected) return;
    if (state?.incident_id !== current?.incident_id || state?.version !== current?.version || !current) {
      state = current;
      render();
      if (current && ["coordinator", "supervisor"].includes(role)) {
        try {
          const events = await api(casePath(id) + "/events");
          if (id === selected && session === generation) renderTimeline(events);
        } catch {
          byId("timeline").replaceChildren(node("li", "Timeline unavailable. Reopen the incident to retry."));
        }
      }
    }
    fresh = true;
    byId("connection").textContent = title(role) + " · Connected";
    byId("updated").textContent = current ? "Last checked " + clock(Date.now()) : "";
  } catch (error) {
    if (session !== generation) return;
    fresh = false;
    if (error.status === 401) { logout(); note("Session rejected. Enter a current role token."); return; }
    byId("connection").textContent = "Disconnected · last known status";
    note(error.message);
  } finally { refreshing = false; updateButtons(); }
}

const casePath = (id) => "/incidents/" + encodeURIComponent(id);
// IDs are for deduplication, including when the console is opened over local HTTP.
const eventId = () => "web-" + Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, "0")).join("");

async function act(route, data, deduplicate = true) {
  if (!fresh || pending || !state || state.incident_id !== selected || state.activation_state !== "active") return;
  pending = true; updateButtons(); note();
  const session = generation;
  try {
    const result = await api(casePath(selected) + "/" + route, deduplicate ? {...data, event_id: eventId()} : data);
    if (session === generation) note(result.status === "pending" ? "Provider outcome is pending." : "Action recorded.");
  } catch (error) {
    if (session === generation) note(error.message);
  } finally {
    pending = false;
    if (session === generation) await refresh();
  }
}

function fact(label, value) {
  const box = node("div");
  box.append(node("dt", label), node("dd", value));
  byId("facts").append(box);
}

function action(label, handler) {
  const button = node("button", label);
  button.type = "button";
  button.onclick = handler;
  return button;
}

function form(label, fields, handler) {
  const form = node("form");
  form.className = "form-row";
  for (const [name, caption, options] of fields) {
    const field = node("label", caption);
    const input = node(options ? "select" : "input");
    input.name = name; input.required = true;
    if (options) {
      for (const [value, text] of options) {
        const option = node("option", text);
        option.value = value;
        input.append(option);
      }
    } else input.maxLength = 120;
    field.append(input); form.append(field);
  }
  form.append(node("button", label));
  form.onsubmit = (event) => { event.preventDefault(); handler(Object.fromEntries(new FormData(form))); };
  byId("actions").append(form);
}

function renderActions(current) {
  const controls = byId("actions");
  controls.replaceChildren();
  byId("action-panel").hidden = true;
  if (current.activation_state !== "active") return;
  if (role === "coordinator") {
    if (!current.owner) controls.append(action("Accept incident", () => act("follow-up", {action:"accept"})));
    else {
      form("Record follow-up", [["action", "Action", [["check","Check existing request"],["close","Close exercise"]]], ["reason","Reason"]],
        (values) => act("follow-up", values));
      form("Record corrected landmark", [["landmark","Confirmed landmark"],["reason","Correction reason"]],
        ({landmark, reason}) => act("location", {reason, location:{
          status:"landmark_only", landmark, source:"coordinator", revision:current.location.revision+1
        }}));
      if (["held","queued","blocked"].includes(current.call?.status) && !current.location_disputed && !current.call?.exercise_call && desks.some(d => d.emergency_capable && d.consented && d.available)) {
        form("Select or release desk", [["desk_id","Eligible desk",desks.filter(d => d.emergency_capable && d.consented && d.available).map(d=>[d.desk_id,d.name])], ["reason","Reason"]],
          (values) => act("desk", values));
        if (!current.contact_notifications && current.call?.status === "queued") {
          controls.append(action("Place exercise desk call", () => act("desk-exercise", {location_revision: current.location.revision}, false)));
        }
      }
      if (current.call?.exercise_call?.attempt_id) controls.append(action("Check call outcome", () => act("desk-exercise/reconcile", {}, false)));
    }
  }
  if (role === "dispatcher" && !current.location_disputed) {
    form("Confirm ambulance", [["unit_id","Unit reference"]],
      ({unit_id}) => act("dispatch", {kind:"unit_assigned", unit_id, occurred_at:new Date().toISOString(),
        dispatch_sequence:current.dispatch_sequence+1, location_revision:current.location.revision,
        supersedes:current.assignment_event ?? null}));
  }
  if (role === "dispatcher" && current.assignment_event && current.unit) {
    controls.append(action("Cancel ambulance", () => act("dispatch", {
      kind:"unit_cancelled", unit_id:current.unit, occurred_at:new Date().toISOString(),
      dispatch_sequence:current.dispatch_sequence+1, location_revision:current.assigned_revision,
      supersedes:current.assignment_event
    })));
  }
  if (role === "intake") {
    form("Record intake read-back", [["reference","Intake reference"],["road","Road"],["direction","Direction"]],
      ({reference, road, direction}) => act("intake", {reference, read_back:{road,direction}}));
  }
  if (role === "hospital") {
    form("Record desk readiness", [["readiness","Readiness",[["unknown","Unknown"],["ready","Ready"],["unavailable","Unavailable"]]]],
      (values) => act("hospital", values));
  }
  byId("action-panel").hidden = !controls.children.length;
}

function render() {
  byId("facts").replaceChildren();
  byId("timeline").replaceChildren();
  byId("reference").textContent = state ? state.incident_id : "SELECT AN INCIDENT";
  byId("headline").textContent = state ? title(state.activation_state) : "No incident selected";
  byId("map-panel").hidden = byId("action-panel").hidden = byId("timeline-panel").hidden = true;
  if (!state) return;
  if(state.location){
    const loc=state.location;
    fact("Scene · "+loc.source+" · "+clock(loc.observed_at||state.crash_time),loc.status==="fix"?[loc.latitude,loc.longitude].map(x=>x.toFixed(5)).join(", "):loc.landmark||"Unknown");
    fact("Approach · car · "+clock(state.journey?.observed_at),state.journey?.travel_direction?.value||"Unknown");
  }
  if(state.unit)fact("Unit · dispatcher · "+clock(state.dispatch_at),state.unit);
  for(const r of state.reports||[])fact("Reported, not confirmed · "+clock(r.at),[r.words,r.direction].filter(Boolean).join(" · "));
  if(state.read_back_check)fact("Read-back",title(state.read_back_check));
  if(role==="dispatcher"&&!state.reports?.length)fact("Reported, not confirmed","No captured statement");
  if(state.provider?.answer_source)fact("Answer evidence",state.provider.answer_source);
  if(state.provider)fact("Dispatcher call · "+state.call.adapter+" · "+clock(state.provider.updated),title(state.provider.status));
  if(state.provider?.error_detail)fact("Sarvam response",state.provider.error_detail);
  for(const m of state.messages||[])fact("SMS · "+title(m.status)+" · "+clock(m.at),
    [m.masked,m.text,m.reason].filter(Boolean).join(" · "));
  if ("owner" in state) fact("Coordinator · "+clock(state.accepted_at), state.owner ? "Accepted" : "Awaiting acceptance");
  if ("intake" in state) fact("Intake reference", state.intake ?? "Unconfirmed");
  if ("assignment" in state) fact("Unit assignment · "+clock(state.dispatch_at), title(state.assignment));
  if ("hospital_report" in state) fact("Hospital readiness", title(state.hospital_report));
  if (state.call) {
    fact("Response desk", state.call.desk_name ?? title(state.call.reason));
    if(!state.provider)fact("Desk call", title(state.call.exercise_call?.status ?? state.call.status));
    if (state.call.exercise_call?.provider_outcome) {
      fact("Provider outcome", title(state.call.exercise_call.provider_outcome.connectivity_status));
      fact("Call language", title(state.call.exercise_call.provider_outcome.language_name));
    }
  }
  if (state.contact_notifications) {
    if(!state.provider)fact("Dispatcher call", title(state.contact_notifications.call));
    const sms=state.sms_detail;

    fact("Contact SMS", [title(state.contact_notifications.sms),sms?.masked,sms?.at&&clock(sms.at),sms?.reason].filter(Boolean).join(" · "));
  }
  if (state.location_disputed) fact("Location", "Disputed · review required");

  if (state.flags?.length) fact("Review flags", state.flags.map(title).join(" · "));
  renderActions(state);
  if (["coordinator", "supervisor"].includes(role)) {
    byId("timeline-panel").hidden = false;
    byId("map-panel").hidden = false;
    drawMap(state.location, state.call?.desk_id);
  }
}

function renderTimeline(events) {
  byId("timeline").replaceChildren(...events.slice().reverse().map(event =>
    node("li", clock(event.recorded_at) + " · " + title(event.actor) + " · " + title(event.kind))));
}

function drawMap(location, selectedDesk) {
  const canvas = byId("map"), ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  const fix = location?.status === "fix";
  const local = fix && Math.abs(location.latitude-20.55)<.1 && Math.abs(location.longitude-85.94)<.13;
  const freshFix = fix && Number.isFinite(location.age_at_trigger_s)
    ? " · measured " + Math.round(location.age_at_trigger_s) + " s before the trigger" : "";
  byId("map-label").textContent = local
    ? "Reported GPS fix ±" + Math.round(location.accuracy_m) + " m" + freshFix
    : fix ? "Reported fix outside the packaged map" + freshFix
    : location?.landmark ? "Reported landmark: " + location.landmark : "No GPS fix available.";
  const scale = 3000;
  const point = (lat, lon) => [canvas.width/2 + (lon-85.94)*scale, canvas.height/2 - (lat-20.55)*scale];
  ctx.strokeStyle = "#52616a";
  ctx.lineWidth = 1.4;
  for (const road of roads) {
    ctx.beginPath();
    road.forEach(([lat, lon], index) => index ? ctx.lineTo(...point(lat,lon)) : ctx.moveTo(...point(lat,lon)));
    ctx.stroke();
  }
  for (const desk of desks.filter(d => d.emergency_capable && d.consented && d.available)) {
    const [x,y] = point(desk.latitude, desk.longitude);
    ctx.fillStyle = desk.desk_id === selectedDesk ? "#ffcb7d" : "#b3d0e3";
    ctx.fillRect(x-5, y-5, 10, 10);
    ctx.font = "15px system-ui";
    ctx.fillText(desk.desk_id, x+9, y+5);
  }
  if (local) {
    const [x,y] = point(location.latitude,location.longitude);
    ctx.beginPath(); ctx.arc(x,y,Math.max(7,location.accuracy_m*scale/111000),0,Math.PI*2);
    ctx.fillStyle="#73daca44"; ctx.fill();
    ctx.beginPath(); ctx.arc(x,y,4,0,Math.PI*2); ctx.fillStyle="#73daca"; ctx.fill();
  }
}

setInterval(refresh, 2500);
