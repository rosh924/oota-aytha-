// Place cards (used by Ask, Explore and My plate) and the place detail dialog.
import { $, h, fill, rupees, TYPE, TYPE_EMOJI, isVegPlace, walkMinutes, openStatus, toast } from "./util.js";
import { api } from "./api.js";
import { citeButton, sources } from "./cites.js";
import { plate } from "./state.js";
import { highlightMarker } from "./map.js";
import { burst } from "./fx.js";

const SENT = { pos: ["✓", "Good"], neg: ["✕", "Concern"], mixed: ["~", "Mixed"] };
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export const dietMark = (p) => {
  const veg = isVegPlace(p);
  return h("span", { class: `dmark ${veg ? "" : "nv"}`, title: veg ? "Veg-only kitchen" : "Serves egg / non-veg", role: "img",
    "aria-label": veg ? "Veg-only kitchen" : "Serves egg or non-veg" });
};

export function openBadge(p) {
  const s = openStatus(p.hours);
  return s.state === "unknown" ? null : h("span", { class: `open-badge ${s.state}`, text: s.label });
}

export function saveButton(p) {
  const btn = h("button", { class: `save-btn ${plate.has(p.id) ? "on" : ""}`, type: "button",
    "aria-pressed": String(plate.has(p.id)), title: "Save to My plate", "aria-label": `Save ${p.name} to My plate`, text: "♥" });
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const added = plate.toggle(stripVerdict(p));
    btn.classList.toggle("on", added);
    btn.setAttribute("aria-pressed", String(added));
    if (added) { const r = btn.getBoundingClientRect(); burst(r.left + r.width / 2, r.top + r.height / 2); }
    toast(added ? `♥ ${p.name} is on your plate` : `Removed ${p.name} from your plate`);
  });
  return btn;
}

const stripVerdict = (p) => ({ id: p.id, name: p.name, type: p.type, area: p.area, lat: p.lat, lon: p.lon,
  distance_km: p.distance_km, price_min: p.price_min, price_max: p.price_max, effective_price: p.effective_price,
  diet_tags: p.diet_tags, hours: p.hours, plans: p.plans, synthetic: p.synthetic });

/** opts: {key, label, mess, verdict, showPlans, delay} */
export function placeCard(p, opts = {}) {
  const v = opts.verdict;
  const walk = walkMinutes(p.distance_km);
  const card = h("article", { class: "place-card", dataset: { key: opts.key || `p-${p.id}` },
    style: opts.delay ? `animation-delay:${opts.delay}ms` : null },
    saveButton(p),
    h("div", { class: "place-head" },
      h("span", { class: `rank ${opts.mess ? "mess" : ""}` }, opts.label || "", h("span", { class: "emo", text: TYPE_EMOJI[p.type] || "🍽️" })),
      h("div", {},
        h("div", { class: "place-name" }, dietMark(p), h("button", { type: "button", text: p.name, onclick: () => openPlace(p.id) })),
        h("div", { class: "meta" },
          h("span", { class: "badge", text: TYPE[p.type] || p.type }),
          h("span", { text: p.area }),
          walk ? h("span", { title: `${p.distance_km} km in a straight line` }, "🚶 ", h("b", { text: `${walk} min` })) : null,
          (p.effective_price ?? p.price_min) != null
            ? h("span", {}, "from ", h("b", { text: rupees(p.effective_price ?? p.price_min) }))
            : h("span", { class: "unknown", title: "OpenStreetMap doesn't list a price for this place" }, "₹ not known yet")))),
    p.matched_dishes?.length ? h("div", { class: "tags" }, p.matched_dishes.map((d) =>
      h("span", { class: "tag dish", title: "Mentioned in its name, menu, reviews or map listing", text: `🍽️ ${d}` }))) : null,
    h("div", { class: "meta" }, openBadge(p), p.hours?.length ? h("span", { text: `🕒 ${p.hours.join(" · ")}` })
      : h("span", { class: "unknown", text: "🕒 timings not known yet" })),
    opts.showPlans && p.plans?.length ? h("div", { class: "plans" },
      p.plans.map((pl) => h("div", {}, h("span", { text: `🍱 ${pl.name}` }), h("b", { text: `${rupees(pl.monthly_price)}/mo` })))) : null,
    v?.aspects?.length ? h("ul", { class: "notes" }, v.aspects.map((n) => h("li", {},
      h("span", { class: `sent ${n.sentiment}`, title: SENT[n.sentiment]?.[1], text: SENT[n.sentiment]?.[0] || "" }),
      h("div", {}, h("span", { class: "aspect", text: `${n.aspect[0].toUpperCase()}${n.aspect.slice(1)}: ` }), n.summary,
        n.citations.map(citeButton))))) : null,
    v?.caveat ? h("div", { class: "caveat", text: `⚠ ${v.caveat}` }) : null,
    v?.verdict ? h("div", { class: "verdict", text: v.verdict }) : null,
    h("div", { class: "card-actions" },
      h("button", { class: "btn ghost small", type: "button", text: "Menu & reviews", onclick: () => openPlace(p.id) })),
  );
  card.addEventListener("mouseenter", () => highlightMarker(card.dataset.key, true));
  card.addEventListener("mouseleave", () => highlightMarker(card.dataset.key, false));
  return card;
}

export async function openPlace(id) {
  const dlg = $("#place-dialog");
  const body = $("#place-body");
  fill(body, h("div", { class: "thali-loader" }, h("span", { class: "spinner" }), "Fetching the menu card..."));
  if (!dlg.open) dlg.showModal();
  try {
    const d = await api(`/places/${id}`);
    const p = d.place;
    for (const doc of d.documents) sources.set(doc.cite_id, { ...doc, place_name: p.name });
    const hours = d.hours.map((x) => h("tr", {}, h("td", { text: x.weekday == null ? "Every day" : DAYS[x.weekday] }),
      h("td", { text: `${x.opens}–${x.closes}${x.closes < x.opens ? " (past midnight)" : ""}` }), h("td", { text: x.meal })));
    const reviews = d.documents.filter((x) => x.doc_type !== "menu_text");
    const menus = d.documents.filter((x) => x.doc_type === "menu_text");
    const summaryLike = { ...p, hours: d.hours.map((x) => `${x.opens}-${x.closes} (${x.meal})`),
      price_min: p.price_per_meal_min, price_max: p.price_per_meal_max, effective_price: p.price_per_meal_min, plans: d.plans };
    const walk = walkMinutes(p.distance_km);
    fill(body,
      h("div", { style: "position:relative;padding-right:2.5rem" },
        h("h2", { class: "place-name", style: "font-size:1.4rem" }, dietMark(p), `${TYPE_EMOJI[p.type] || ""} ${p.name}`)),
      h("div", { class: "meta", style: "margin:.35rem 0 .8rem" },
        h("span", { class: "badge", text: TYPE[p.type] || p.type }), h("span", { text: p.area }),
        p.address ? h("span", { text: p.address }) : null,
        walk ? h("span", { text: `🚶 ${walk} min walk (${p.distance_km} km)` }) : null,
        openBadge(summaryLike),
        p.synthetic ? h("span", { class: "chip warn", text: "synthetic" }) : null,
        p.source === "osm" ? h("a", { class: "chip", href: "https://www.openstreetmap.org/copyright", target: "_blank", rel: "noopener", text: "📍 OpenStreetMap" }) : null),
      h("div", { class: "kv" },
        h("div", { class: "stat" }, h("div", { class: "v", text: p.price_per_meal_min ? `${rupees(p.price_per_meal_min)}–${rupees(p.price_per_meal_max)}` : "not known" }), h("div", { class: "k", text: "per meal" })),
        h("div", { class: "stat" }, h("div", { class: "v", text: reviews.filter((r) => r.author_kind !== "osm").length }), h("div", { class: "k", text: "student reviews & tips" })),
        h("div", { class: "stat" }, h("div", { class: "v", text: d.plans.length ? `${rupees(Math.min(...d.plans.map((x) => x.monthly_price)))}/mo` : "—" }), h("div", { class: "k", text: "cheapest monthly plan" }))),
      p.diet_tags.length ? h("div", { class: "tags", style: "margin-top:.7rem" }, p.diet_tags.map((t) => h("span", { class: "tag", text: t.replace(/_/g, " ") }))) : null,
      h("h3", { text: "🕒 Hours" }), hours.length ? h("table", { class: "simple" }, h("tbody", {}, hours)) : h("p", { class: "muted", text: "Not known." }),
      h("h3", { text: "📋 Menu" }),
      d.menu.length ? h("table", { class: "simple" }, h("thead", {}, h("tr", {}, ["Item", "Price", "Diet", "Meal"].map((x) => h("th", { text: x })))),
        h("tbody", {}, d.menu.map((m) => h("tr", {}, h("td", {}, h("span", { class: `dmark ${["veg", "jain"].includes(m.diet) ? "" : "nv"}`, style: "margin-right:.4rem;vertical-align:-2px" }), m.name),
          h("td", { text: rupees(m.price) }), h("td", { text: m.diet.replace("_", " ") }), h("td", { text: m.meal })))))
        : h("p", { class: "muted", text: "No structured menu yet." }),
      menus.length ? h("p", { class: "small muted", style: "margin-top:.4rem" }, "Menu text sources: ", menus.map((m) => citeButton(m.cite_id))) : null,
      d.plans.length ? [h("h3", { text: "🍱 Monthly plans" }), h("table", { class: "simple" }, h("tbody", {}, d.plans.map((x) => h("tr", {},
        h("td", { text: x.name }), h("td", { text: `${x.meals_per_day} meals/day` }), h("td", { text: x.diet }), h("td", {}, h("b", { text: `${rupees(x.monthly_price)}/mo` }))))))] : null,
      h("h3", { text: `💬 What students say (${reviews.length})` }),
      reviews.length ? h("ul", { class: "reviews" }, reviews.map((r) => h("li", {},
        h("div", { class: "rv-head" }, h("span", { class: "cite", text: r.cite_id }), h("span", { text: r.doc_type }),
          r.rating ? h("span", { class: "stars", text: `${"★".repeat(Math.round(r.rating))}${"☆".repeat(5 - Math.round(r.rating))}` }) : null,
          r.sentiment ? h("span", { class: `sent ${r.sentiment}`, style: "width:auto;padding:0 .4rem", text: r.sentiment }) : null,
          (r.aspects || []).length ? h("span", { text: r.aspects.join(", ") }) : null),
        h("div", { text: r.text })))) : h("p", { class: "muted", text: "No student reviews yet." }),
      h("div", { class: "row-end", style: "margin-top:1rem" },
        p.contact_whatsapp ? h("span", { class: "small muted", style: "margin-right:auto", text: `WhatsApp: ${p.contact_whatsapp}${p.synthetic ? " (fake demo number)" : ""}` }) : null,
        h("button", { class: "btn ghost small", type: "button", text: plate.has(p.id) ? "♥ On your plate" : "♥ Save to plate", onclick: (e) => {
          const added = plate.toggle(stripVerdict({ ...summaryLike, distance_km: p.distance_km }));
          e.currentTarget.textContent = added ? "♥ On your plate" : "♥ Save to plate";
        } }),
      ),
    );
  } catch (e) {
    fill(body, h("div", { class: "error-box", text: e.message }));
  }
}
