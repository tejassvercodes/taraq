"use strict";
const byId = (id) => document.getElementById(id);
let key = "", loading = false;

async function refresh() {
  if (!key || loading) return;
  loading = true;
  try {
    const response = await fetch("/notification", {
      headers: {Authorization: "Bearer " + key}, cache: "no-store", signal: AbortSignal.timeout(5000),
    });
    if (response.status === 401) {
      key = "";
      byId("message").hidden = true;
      byId("login").hidden = false;
      byId("status").textContent = "Check the inbox key or start a new inbox session.";
      return;
    }
    if (!response.ok) throw new Error("Inbox temporarily unavailable.");
    const {notification} = await response.json();
    byId("login").hidden = true;
    byId("message").hidden = !notification;
    byId("status").textContent = notification ? "One simulated notification" : "Waiting for an exercise alert.";
    if (notification) {
      byId("activated").dateTime = notification.activated_at;
      byId("activated").textContent = new Date(notification.activated_at).toLocaleString();
    }
  } catch {
    byId("message").hidden = true;
    byId("status").textContent = "Inbox connection lost. Retrying…";
  } finally { loading = false; }
}

byId("login").onsubmit = (event) => {
  event.preventDefault();
  key = byId("key").value.trim();
  byId("key").value = "";
  refresh();
};
setInterval(refresh, 1800);
