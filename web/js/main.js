// Oota Aytha? web app entry: tabs, user/profile popover, health, wiring between modules.
// Plain ES modules, no framework, no build step.
import { $, $$, h, fill, DIET, toast, on } from "./util.js";
import { api } from "./api.js";
import { state } from "./state.js";
import { initCites, hideCite } from "./cites.js";
import { makeMap, initRingToggles, invalidateAll } from "./map.js";
import { initAsk } from "./ask.js";
import { initExplore, ensureExplored } from "./explore.js";
import { initPlate, renderPlate } from "./plate.js";
import { initFx, moveTabInk } from "./fx.js";

function showView(name) {
  for (const t of $$(".tab")) {
    const sel = t.dataset.view === name;
    t.classList.toggle("active", sel);
    t.setAttribute("aria-selected", String(sel));
  }
  for (const v of $$(".view")) {
    const sel = v.id === `view-${name}`;
    v.hidden = !sel;
    v.classList.toggle("active", sel);
  }
  requestAnimationFrame(invalidateAll);  // after layout
  moveTabInk();
  if (name === "explore") ensureExplored();
  if (name === "plate") renderPlate();
}

// ------------------------------------------------------------------ health / user
async function loadHealth() {
  const el = $("#status");
  try {
    const hl = await api("/health");
    state.health = hl;
    el.className = `status ${hl.status === "ok" ? "ok" : "warn"}`;
    $("#status-text").textContent = hl.status === "ok" ? "Kitchen open" : (hl.ollama ? "Model missing" : "Model offline");
    el.title = `${hl.chat_model} · Ollama ${hl.ollama ? "reachable" : "not reachable"} · ${hl.places} places (${hl.synthetic_places} synthetic) · ${hl.documents} documents · OCR ${hl.ocr_available ? "installed" : "not installed"}`;
  } catch (e) {
    el.className = "status bad";
    $("#status-text").textContent = "Server offline";
    el.title = e.message;
  }
}

function setUser(name) {
  state.user = name;
  localStorage.setItem("ff_user", name);
  $("#user-label").textContent = name;
  $("#user-avatar").textContent = name.slice(0, 1).toUpperCase();
}

async function renderProfile() {
  const box = $("#profile-view");
  fill(box, h("span", { class: "muted", text: "Loading..." }));
  try {
    const p = await api(`/profile/${encodeURIComponent(state.user)}`);
    fill(box, h("dl", {}, [["Diet", p.diet ? DIET[p.diet] || p.diet : "not saved"], ["Priorities", (p.priorities || []).join(", ") || "none"]]
      .map(([k, v]) => [h("dt", { text: k }), h("dd", { text: v })])));
  } catch (e) {
    fill(box, h("span", { class: "muted", text: e.message }));
  }
}

function closeUserPop() {
  $("#user-pop").hidden = true;
  $("#user-btn").setAttribute("aria-expanded", "false");
}

function initUser() {
  $("#user-btn").addEventListener("click", (e) => {
    e.stopPropagation();
    const pop = $("#user-pop");
    pop.hidden = !pop.hidden;
    $("#user-btn").setAttribute("aria-expanded", String(!pop.hidden));
    if (!pop.hidden) { $("#user-input").value = state.user; renderProfile(); $("#user-input").focus(); }
  });
  $("#user-save").addEventListener("click", () => {
    const v = $("#user-input").value.trim();
    if (!/^[A-Za-z0-9_.-]{1,40}$/.test(v)) { $("#user-input").classList.add("invalid"); return; }
    $("#user-input").classList.remove("invalid");
    setUser(v);
    renderProfile();
    toast(`👋 Namaskara, ${v}`);
  });
  $("#user-input").addEventListener("keydown", (e) => { if (e.key === "Enter") $("#user-save").click(); });
  $("#profile-reset").addEventListener("click", async () => {
    try {
      await api(`/profile/${encodeURIComponent(state.user)}`, { method: "DELETE" });
      renderProfile();
      toast("Saved preferences forgotten");
    } catch (e) { toast(e.message); }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest(".user")) closeUserPop(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { hideCite(); closeUserPop(); } });
}

// ------------------------------------------------------------------ boot
async function boot() {
  for (const t of $$("[data-view]")) t.addEventListener("click", (e) => { e.preventDefault(); showView(t.dataset.view); });
  on("ff:show", showView);
  on("ff:focus-card", (key) => {
    const card = document.querySelector(`.view.active .place-card[data-key="${CSS.escape(key)}"]`);
    if (!card) return;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    card.classList.add("hl");
    setTimeout(() => card.classList.remove("hl"), 1500);
  });
  initCites();
  initUser();
  initAsk();
  initExplore();
  initPlate();
  initFx();
  setUser(state.user);
  try {
    const campuses = await api("/campuses");
    state.campus = campuses.find((c) => c.id === "christ_central") || campuses[0] || null;
  } catch { /* map falls back to the default centre */ }
  makeMap("ask-map");
  makeMap("explore-map");
  initRingToggles();
  await loadHealth();
  setInterval(loadHealth, 30000);
  $("#message").focus();
}
boot();
