// Leaflet maps: emoji pins, CHRIST campus marker, S.G. Palya circle, walking rings.
import { $$, h, fill, rupees, TYPE, TYPE_EMOJI, walkMinutes, emit } from "./util.js";
import { state, SG_PALYA } from "./state.js";

const maps = {};      // id -> {map, places, rings, pendingFit, markers: Map(key -> marker)}

export function makeMap(id) {
  const el = document.getElementById(id);
  if (typeof L === "undefined") {
    fill(el, h("div", { class: "map-fallback", text: "Map unavailable (no internet for map tiles). Everything else works." }));
    return null;
  }
  const c = state.campus || { lat: 12.9343, lon: 77.6061 };
  const map = L.map(el, { scrollWheelZoom: false }).setView([c.lat, c.lon], 15);
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "© OpenStreetMap contributors",
  }).addTo(map);
  const m = { map, places: L.layerGroup().addTo(map), rings: L.layerGroup(), markers: new Map(), pendingFit: null };
  maps[id] = m;

  L.circle([SG_PALYA.lat, SG_PALYA.lon], {
    radius: SG_PALYA.radius, color: "#C8412B", weight: 2, dashArray: "6 6", fillColor: "#E8891C", fillOpacity: 0.06,
  }).bindTooltip("S.G. Palya", { permanent: true, direction: "center", className: "ring-label" }).addTo(map);

  if (state.campus) {
    L.marker([c.lat, c.lon], {
      icon: L.divIcon({ className: "", html: '<div class="mk-campus">🎓</div>', iconSize: [30, 30], iconAnchor: [15, 15] }),
      zIndexOffset: 1000, title: state.campus.name,
    }).bindPopup(h("div", {}, h("strong", { text: state.campus.name }))).addTo(map);
    for (const [r, label] of [[500, "6 min walk"], [1000, "16 min walk"]]) {
      L.circle([c.lat, c.lon], { radius: r, color: "#2F7D3A", weight: 1.2, fill: false, dashArray: "2 5" })
        .bindTooltip(label, { permanent: true, direction: "top", offset: [0, -2], className: "ring-label" })
        .addTo(m.rings);
    }
    m.rings.addTo(map);
  }

  // A map created or fitted inside a hidden tab has size 0: resize when visible, apply a waiting fit.
  new ResizeObserver(() => {
    if (!el.offsetWidth) return;
    map.invalidateSize();
    if (m.pendingFit) { map.fitBounds(m.pendingFit, { padding: [30, 30], maxZoom: 16 }); m.pendingFit = null; }
  }).observe(el);
  return map;
}

export function initRingToggles() {
  for (const box of $$(".rings-toggle")) {
    box.addEventListener("change", () => {
      const m = maps[box.dataset.map];
      if (!m) return;
      if (box.checked) m.rings.addTo(m.map); else m.rings.remove();
    });
  }
}

export const invalidateAll = () => Object.values(maps).forEach((m) => m.map.invalidateSize());

/** items: [{place, label, mess, key}] */
export function plotPlaces(id, items) {
  const m = maps[id];
  if (!m) return;
  m.places.clearLayers();
  m.markers.clear();
  const pts = [];
  for (const it of items) {
    const p = it.place;
    if (p.lat == null || p.lon == null) continue;
    const emoji = TYPE_EMOJI[p.type] || "🍽️";
    const icon = L.divIcon({  // fixed emoji + a number only: no user text in this HTML
      className: "", iconSize: [34, 34], iconAnchor: [17, 34], popupAnchor: [0, -30],
      html: `<div class="mk ${it.mess ? "mess" : ""}"><span>${emoji}</span><b>${Number(it.label) || ""}</b></div>`,
    });
    const walk = walkMinutes(p.distance_km);
    const popup = h("div", {},
      h("strong", { text: p.name }), h("br"),
      `${TYPE[p.type] || p.type} · ${walk ? `${walk} min walk` : "?"} · from ${rupees(p.effective_price ?? p.price_min)}`);
    const mk = L.marker([p.lat, p.lon], { icon, title: p.name, riseOnHover: true }).bindPopup(popup).addTo(m.places);
    mk.on("click", () => emit("ff:focus-card", it.key));
    m.markers.set(it.key, mk);
    pts.push([p.lat, p.lon]);
  }
  if (state.campus) pts.push([state.campus.lat, state.campus.lon]);
  if (pts.length < 2) return;
  if (m.map.getContainer().offsetWidth) m.map.fitBounds(pts, { padding: [30, 30], maxZoom: 16 });
  else m.pendingFit = pts;
}

export function highlightMarker(key, onOff) {
  for (const m of Object.values(maps)) {
    const mk = m.markers.get(key);
    mk?.getElement()?.querySelector(".mk")?.classList.toggle("hl", onOff);
  }
}
