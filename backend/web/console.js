import { actionKey, actionsFor, mapText, news, openDesks, overdueText, secondsLeft } from "./logic.js";

const byId = (id) => document.getElementById(id);
const words = (value) => String(value ?? "Unknown").replaceAll("_", " ");
const title = (value) => words(value).replace(/^./, (letter) => letter.toUpperCase());
const clock = (value) => value ? new Date(value).toLocaleTimeString() : "—";
const dispatching = location.pathname === "/dispatcher";
const pageName = (dispatching ? "Dispatch desk" : "Incident console") + " · TARAQ";
if (dispatching) document.querySelector("h1").textContent = "Dispatch desk · role-play";
document.title = pageName;
let token = "", role = "", selected = "", generation = 0;
let fresh = false, pending = false, refreshing = false;
let state = null, desks = [], roads = [];
let shownActions = "", clockOffset = 0;
let seen = null, sound = null, muted = false, tonedAt = 0;
let failed = false;  // whether the notice is about a lost connection
const serverNow = () => Date.now() + clockOffset;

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
  const sent = Date.parse(response.headers.get("date"));
  if (sent) clockOffset = sent - Date.now();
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

/** Screen readers repeat a status each time it is written, so it is written only when it changes. */
function say(id, text) {
  if (byId(id).textContent !== text) byId(id).textContent = text;
}

function tone() {
  if (muted || !sound) return;
  const beep = sound.createOscillator(), volume = sound.createGain(), now = sound.currentTime;
  beep.frequency.value = 880;
  volume.gain.setValueAtTime(.2, now);
  volume.gain.exponentialRampToValueAtTime(.001, now + .4);
  beep.connect(volume).connect(sound.destination);
  beep.start(now);
  beep.stop(now + .4);
}

/** Announce what is new, and repeat the tone every 10 seconds while something is overdue. */
function announce(items) {
  const latest = news(seen, items);
  seen = items;
  const late = items.filter(overdueText).length;
  document.title = (items.length ? `(${items.length}${late ? `, ${late} overdue` : ""}) ` : "") + pageName;
  if (latest.length) byId("news").textContent = latest.join(". ");
  if (latest.length || late && Date.now() - tonedAt >= 10_000) { tonedAt = Date.now(); tone(); }
}

byId("mute").onclick = () => {
  muted = !muted;
  byId("mute").setAttribute("aria-pressed", String(muted));
};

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
  shownActions = "";
  seen = null;
  document.title = pageName;
  say("news", "");
  note();
  byId("token").focus();
}

byId("logout").onclick = () => {
  fetch("/session/end", {method:"POST", headers:{Authorization:"Bearer " + token}}).catch(() => {});
  logout();
};
byId("login").onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  token = byId("token").value.trim();
  sound ??= window.AudioContext ? new AudioContext() : null;
  try {
    if(/^\d{8}$/.test(token)){
      const r=await fetch("/pair/exchange",{method:"POST",headers:{"Content-Type":"application/json"},
        redirect:"error",cache:"no-store",body:JSON.stringify({page:location.pathname.slice(1),code:token})});
      if(!r.ok)throw new Error("Invalid or expired code.");
      token=(await r.json()).session;
    }
    role = (await api("/console/session")).role;
    if((dispatching)!==(role==="dispatcher")){role="";throw Error("Use the matching role page.");}
    byId("token").value = "";
    byId("login").hidden = true;
    byId("workspace").hidden = false;
    if (["coordinator", "supervisor"].includes(role)) {
      const [directory, map] = await Promise.allSettled([api("/desks"), api("/console/map")]);
      desks = directory.status === "fulfilled" ? directory.value : [];
      roads = map.status === "fulfilled" ? map.value.split(/\r?\n/).filter(line => line.startsWith("W|")).map(line =>
        line.split("|")[4].split(";").map(point => point.split(",").map(Number))) : [];
    }
    note();
    await refresh();
    byId("headline").focus();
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
    button.className = overdueText(item) ? "incident late" : "incident";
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
    announce(items);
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
    if (failed) { failed = false; note(); }
    say("connection", title(role) + " · Connected");
    byId("updated").textContent = current ? "Last checked " + clock(Date.now()) : "";
  } catch (error) {
    if (session !== generation) return;
    fresh = false;
    if (error.status === 401) { logout(); note("Session rejected. Enter a current role token."); return; }
    say("connection", "Disconnected · last known status");
    failed = true;
    if (byId("notice").textContent !== error.message) note(error.message);
  } finally { refreshing = false; updateButtons(); }
}

const casePath = (id) => "/incidents/" + encodeURIComponent(id);
// IDs are for deduplication, including when the console is opened over local HTTP.
const eventId = () => "web-" + Array.from(crypto.getRandomValues(new Uint32Array(4)), n => n.toString(16).padStart(8, "0")).join("");

async function act(route, data) {
  if (!fresh || pending || !state || state.incident_id !== selected || state.activation_state !== "active") return false;
  pending = true; updateButtons(); note();
  const session = generation;
  let recorded = false;
  try {
    await api(casePath(selected) + "/" + route, {...data, event_id: eventId()});
    if (session === generation) note("Action recorded.");
    recorded = true;
  } catch (error) {
    if (session === generation) note(error.message);
  } finally {
    pending = false;
    if (session === generation) await refresh();
  }
  return recorded;
}

function fact(label, value) {
  const box = node("div");
  box.append(node("dt", label), node("dd", value));
  byId("facts").append(box);
}

// Forms are rebuilt only when they change. Typed text and focus are carried over by field name.
function renderActions() {
  const actions = actionsFor(role, state, desks);
  const key = selected + actionKey(actions);
  byId("action-panel").hidden = !actions.length;
  renderDeadline();
  if (key === shownActions) return;
  const controls = byId("actions");
  const sameIncident = shownActions.startsWith(selected);
  const typed = new Map(sameIncident ? [...controls.querySelectorAll("[data-field]")].map(input => [input.dataset.field, input.value]) : []);
  const focused = sameIncident ? document.activeElement?.dataset?.field : undefined;
  controls.replaceChildren(...actions.map(actionForm));
  for (const input of controls.querySelectorAll("[data-field]")) {
    if (typed.has(input.dataset.field)) input.value = typed.get(input.dataset.field);
    if (input.dataset.field === focused) input.focus();
  }
  shownActions = key;
  updateButtons();
}

function actionForm(action) {
  const form = node("form");
  form.className = "form-row";
  for (const { name, label, options, limit } of action.fields) {
    const field = node("label", label);
    const input = node(options ? "select" : "input");
    input.name = name;
    input.required = true;
    input.dataset.field = action.id + "." + name;
    for (const [value, text] of options ?? []) input.append(new Option(text, value));
    if (!options) input.maxLength = limit ?? 120;
    field.append(input);
    form.append(field);
  }
  const button = node("button", action.label);
  button.dataset.field = action.id;
  form.append(button);
  form.onsubmit = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form));
    if (await act(action.route, action.body(values, state, new Date(serverNow()).toISOString()))) form.reset();
  };
  return form;
}

function renderDeadline() {
  const left = secondsLeft(state?.reconfirm_due, serverNow());
  const box = byId("deadline");
  box.hidden = !(state?.assignment === "stale" || left !== null);
  box.classList.toggle("late", state?.assignment === "stale" || left !== null && left <= 30);
  box.textContent = state?.assignment === "stale"
    ? `Unit ${state.unit} is not reconfirmed. Contact the unit, then reconfirm, replace or cancel it.`
    : left === null ? "" : `Unit ${state.unit} · reconfirm within ${left} s`;
}

function render() {
  byId("facts").replaceChildren();
  byId("timeline").replaceChildren();
  byId("reference").textContent = state ? state.incident_id : "SELECT AN INCIDENT";
  byId("headline").textContent = state ? title(state.activation_state) : "No incident selected";
  byId("map-panel").hidden = byId("timeline-panel").hidden = true;
  const late = overdueText(state);
  byId("overdue").hidden = !late;
  byId("overdue").textContent = late;
  renderActions();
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
  if ("owner" in state) fact("Coordinator · "+clock(state.accepted_at), state.owner ? state.owner_name ?? "Accepted" : "Awaiting acceptance");
  if ("intake" in state) fact("Intake reference", state.intake ?? "Unconfirmed");
  if ("assignment" in state) fact("Unit assignment · "+clock(state.dispatch_at), title(state.assignment));
  if ("hospital_report" in state) fact("Hospital readiness", title(state.hospital_report));
  if (state.call) {
    fact("Response desk", state.call.desk_name ?? title(state.call.reason));
    if(!state.provider)fact("Desk call", title(state.call.status));
  }
  if (state.contact_notifications) {
    if(!state.provider)fact("Dispatcher call", title(state.contact_notifications.call));
    const sms=state.sms_detail;

    fact("Contact SMS", [title(state.contact_notifications.sms),sms?.masked,sms?.at&&clock(sms.at),sms?.reason].filter(Boolean).join(" · "));
  }
  if (state.location_disputed) fact("Location", "Disputed · review required");

  if (state.flags?.length) fact("Review flags", state.flags.map(title).join(" · "));
  if (["coordinator", "supervisor"].includes(role)) {
    byId("timeline-panel").hidden = false;
    byId("map-panel").hidden = false;
    byId("map-text").textContent = mapText(state);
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
  const style = getComputedStyle(document.documentElement);
  const colour = (name) => style.getPropertyValue("--" + name);
  ctx.strokeStyle = colour("road");
  ctx.lineWidth = 1.4;
  for (const road of roads) {
    ctx.beginPath();
    road.forEach(([lat, lon], index) => index ? ctx.lineTo(...point(lat,lon)) : ctx.moveTo(...point(lat,lon)));
    ctx.stroke();
  }
  for (const desk of openDesks(desks)) {
    const [x,y] = point(desk.latitude, desk.longitude);
    const chosen = desk.desk_id === selectedDesk;
    ctx.fillStyle = colour(chosen ? "chosen" : "desk");
    // The selected desk is a diamond and the others are squares, so colour is not the only sign.
    if (chosen) { ctx.beginPath(); ctx.moveTo(x, y-9); ctx.lineTo(x+9, y); ctx.lineTo(x, y+9); ctx.lineTo(x-9, y); ctx.fill(); }
    else ctx.fillRect(x-5, y-5, 10, 10);
    ctx.font = "15px system-ui";
    ctx.fillText(desk.desk_id, x+9, y+5);
  }
  if (local) {
    const [x,y] = point(location.latitude,location.longitude);
    ctx.beginPath(); ctx.arc(x,y,Math.max(7,location.accuracy_m*scale/111000),0,Math.PI*2);
    ctx.fillStyle=colour("accent"); ctx.globalAlpha=.27; ctx.fill(); ctx.globalAlpha=1;
    ctx.beginPath(); ctx.arc(x,y,4,0,Math.PI*2); ctx.fill();
  }
}

setInterval(refresh, 2500);
setInterval(renderDeadline, 1000);
