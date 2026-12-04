// "My plate": saved places side by side, with a compare table (best value in each row highlighted).
import { $, h, fill, rupees, TYPE, walkMinutes, openStatus, isVegPlace, on, emit } from "./util.js";
import { plate } from "./state.js";
import { placeCard } from "./place.js";

export function initPlate() {
  $("#plate-clear").addEventListener("click", () => { if (plate.list().length) plate.clear(); });
  on("ff:plate", () => { updateCount(true); if (!$("#view-plate").hidden) renderPlate(); });
  updateCount(false);
}

function updateCount(bump) {
  const n = plate.list().length;
  const el = $("#plate-count");
  el.textContent = n;
  el.hidden = n === 0;
  if (bump) { el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump"); }
}

export function renderPlate() {
  const list = plate.list();
  const body = $("#plate-body");
  $("#plate-clear").hidden = !list.length;
  if (!list.length) {
    fill(body, h("div", { class: "empty-plate" },
      h("span", { class: "big", text: "🍽️" }),
      h("h3", { text: "Your plate is empty" }),
      h("p", { text: "Tap ♥ on any place in Ask or Explore to save it here and compare." }),
      h("button", { class: "btn accent", type: "button", text: "Explore places", onclick: () => emit("ff:show", "explore") })));
    return;
  }
  const now = new Date();
  const price = (p) => p.effective_price ?? p.price_min;
  const minPlan = (p) => (p.plans?.length ? Math.min(...p.plans.map((x) => x.monthly_price)) : null);
  const rows = [
    ["Kind", (p) => TYPE[p.type] || p.type],
    ["Kitchen", (p) => (isVegPlace(p) ? "🟢 Veg only" : "🟤 Egg / non-veg")],
    ["Area", (p) => p.area],
    ["Walk", (p) => { const w = walkMinutes(p.distance_km); return w ? `${w} min` : "?"; }, (p) => p.distance_km],
    ["From", (p) => rupees(price(p)), price],
    ["Monthly plan", (p) => (minPlan(p) ? `${rupees(minPlan(p))}/mo` : "—"), minPlan],
    ["Right now", (p) => openStatus(p.hours, now).label],
    ["Diet tags", (p) => (p.diet_tags || []).map((t) => t.replace(/_/g, " ")).join(", ") || "—"],
  ];
  const table = h("table", { class: "compare" },
    h("thead", {}, h("tr", {}, h("th", { text: "" }), list.map((p) => h("th", { text: p.name })))),
    h("tbody", {}, rows.map(([label, show, metric]) => {
      let best = null;
      if (metric) {
        const vals = list.map(metric).filter((v) => v != null);
        if (vals.length > 1) best = Math.min(...vals);
      }
      return h("tr", {}, h("th", { text: label }), list.map((p) => h("td", {
        class: best != null && metric(p) === best ? "best" : null, text: show(p) })));
    })));
  fill(body,
    h("div", { class: "place-grid" }, list.map((p, i) => placeCard(p, { key: `plate-${p.id}`, label: String(i + 1),
      mess: ["mess", "tiffin"].includes(p.type), showPlans: true, delay: i * 50 }))),
    list.length > 1 ? h("div", { class: "compare-wrap" }, h("h3", { text: "⚖️ Side by side", style: "margin-bottom:.5rem" }), table)
      : h("p", { class: "hint", style: "margin-top:1rem", text: "Save one more place to compare them side by side." }));
}
