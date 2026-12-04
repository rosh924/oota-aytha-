// Explore view: hard-rule filters (server, /api/places/search) + area / open-now / sort (client side).
import { $, h, fill, openStatus } from "./util.js";
import { searchPlaces } from "./api.js";
import { placeCard } from "./place.js";
import { plotPlaces } from "./map.js";
import { isMessType } from "./util.js";

const F = { diet: "any", meal: null, types: new Set() };
const DIETS = [["any", "Anything"], ["egg", "🥚 Egg ok"], ["veg", "🥬 Veg"], ["pure_veg", "🌱 Pure veg"], ["jain", "🌿 Jain"]];
const MEALS = [["breakfast", "🌅 Breakfast"], ["lunch", "☀️ Lunch"], ["dinner", "🌆 Dinner"], ["snacks", "☕ Snacks"]];
const TYPES = [["restaurant", "🍽️ Restaurant"], ["mess", "🍛 Mess"], ["tiffin", "🍱 Tiffin"], ["canteen", "🥘 Canteen"], ["cafe", "☕ Cafe"]];
const FOCUS_AREA = "S.G. Palya";

const view = { results: [], excluded: [], considered: 0, nearMisses: [], area: null, openNow: false, sort: "near" };
let seq = 0;          // only the newest search may render (an older, slower response must not win)
let searched = false;

function pillGroup(el, options, isOn, onClick) {
  const draw = () => fill(el, options.map(([k, label]) => h("button", {
    type: "button", class: `pill ${isOn(k) ? "on" : ""}`, "aria-pressed": String(isOn(k)), text: label,
    onclick: () => { onClick(k); draw(); run(); },
  })));
  draw();
  return draw;
}

let redraw = [];
export function initExplore() {
  const f = $("#filters");
  redraw = [
    pillGroup($("#f-diet"), DIETS, (k) => F.diet === k, (k) => (F.diet = k)),
    pillGroup($("#f-meal"), MEALS, (k) => F.meal === k, (k) => (F.meal = F.meal === k ? null : k)),
    pillGroup($("#f-type"), TYPES, (k) => F.types.has(k), (k) => (F.types.has(k) ? F.types.delete(k) : F.types.add(k))),
  ];
  f.max_distance_km.addEventListener("input", () => { $("#dist-out").textContent = `${f.max_distance_km.value} km`; });
  f.max_distance_km.addEventListener("change", run);
  f.needs_monthly_plan.addEventListener("change", () => { $("#monthly-field").hidden = !f.needs_monthly_plan.checked; run(); });
  f.addEventListener("submit", (e) => { e.preventDefault(); run(); });
  f.addEventListener("reset", () => setTimeout(() => {
    Object.assign(F, { diet: "any", meal: null, types: new Set() });
    redraw.forEach((d) => d());
    $("#dist-out").textContent = "2 km";
    $("#monthly-field").hidden = true;
    view.area = null;
    run();
  }));
  $("#open-now").addEventListener("change", (e) => { view.openNow = e.target.checked; render(); });
  $("#sort").addEventListener("change", (e) => { view.sort = e.target.value; render(); });
}

export function ensureExplored() { if (!searched) run(); }

function filters() {
  const f = $("#filters");
  const num = (el) => (el.value === "" ? null : Number(el.value));
  return {
    diet: F.diet, budget_per_meal: num(f.budget_per_meal), open_at: f.open_at.value || null, meal: F.meal,
    place_types: [...F.types], max_distance_km: Number(f.max_distance_km.value),
    needs_monthly_plan: f.needs_monthly_plan.checked,
    max_monthly_price: f.needs_monthly_plan.checked ? num(f.max_monthly_price) : null, limit: 100,
  };
}

async function run() {
  searched = true;
  const my = ++seq;
  fill($("#explore-summary"), h("span", { class: "spinner" }), " Checking every kitchen...");
  try {
    const res = await searchPlaces(filters());
    if (my !== seq) return;
    Object.assign(view, { results: res.places, considered: res.considered, matched: res.matched ?? res.places.length, nearMisses: res.near_misses || [],
      excluded: Object.entries(res.excluded || {}).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]) });
    render();
  } catch (e) {
    if (my !== seq) return;
    fill($("#explore-summary"), h("span", { class: "error-box", text: e.message }));
  }
}

function areaPills() {
  const counts = new Map();
  for (const p of view.results) counts.set(p.area, (counts.get(p.area) || 0) + 1);
  const areas = [...counts.keys()].sort((a, b) => (a === FOCUS_AREA ? -1 : b === FOCUS_AREA ? 1 : counts.get(b) - counts.get(a)));
  if (view.area && !counts.has(view.area)) view.area = null;
  const pill = (key, label, n) => h("button", { type: "button", class: `pill ${view.area === key ? "on" : ""}`, "aria-pressed": String(view.area === key),
    onclick: () => { view.area = key; render(); } }, label, h("span", { class: "n", text: n }));
  fill($("#area-pills"), pill(null, "📍 All areas", view.results.length),
    areas.map((a) => pill(a, a === FOCUS_AREA ? `⭐ ${a}` : a, counts.get(a))));
}

function render() {
  areaPills();
  const now = new Date();
  let list = view.results.filter((p) => !view.area || p.area === view.area);
  if (view.openNow) list = list.filter((p) => ["open", "soon"].includes(openStatus(p.hours, now).state));
  const price = (p) => p.effective_price ?? p.price_min ?? 1e9;
  const openRank = (p) => ({ open: 0, soon: 1, closed: 2, unknown: 3 }[openStatus(p.hours, now).state]);
  const dist = (p) => p.distance_km ?? 1e9;
  const cmp = { near: (a, b) => dist(a) - dist(b), cheap: (a, b) => price(a) - price(b) || dist(a) - dist(b),
    open: (a, b) => openRank(a) - openRank(b) || dist(a) - dist(b) }[view.sort];
  list = [...list].sort(cmp);

  const capped = view.matched > view.results.length ? ` · nearest ${view.results.length} listed` : "";
  const shownNote = list.length !== view.results.length ? ` · showing ${list.length}` : capped;
  fill($("#explore-summary"),
    h("strong", { text: `🍽️ ${view.matched} of ${view.considered} places pass your rules${shownNote}` }),
    view.excluded.length ? h("span", { class: "muted", text: " · failing:" }) : null,
    view.excluded.map(([k, v]) => h("span", { class: "chip", text: `${k} ${v}` })),
    view.nearMisses.length ? h("span", { class: "muted small", style: "flex-basis:100%",
      text: `Near misses: ${view.nearMisses.slice(0, 4).map((n) => `${n.place.name} (fails ${n.failed})`).join(", ")}` }) : null);

  const items = list.map((p, i) => ({ place: p, label: String(i + 1), mess: isMessType(p.type), key: `ex-${p.id}` }));
  fill($("#explore-list"), items.map((it, i) => placeCard(it.place, { ...it, showPlans: true, delay: Math.min(i, 12) * 35 })));
  if (!items.length) {
    $("#explore-list").append(h("div", { class: "callout warn", style: "grid-column:1/-1",
      text: view.results.length ? "Nothing here matches the area / open-now view. Try All areas or switch off Open now."
        : "🙅 No place passes all of these rules. Loosen the one with the highest count above." }));
  }
  plotPlaces("explore-map", items);
}
