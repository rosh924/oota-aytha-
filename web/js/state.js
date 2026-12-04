// Shared page state + "My plate" (saved places, kept in localStorage on this device only).
import { emit } from "./util.js";

// S.G. Palya centre, used for the dashed neighbourhood circle on the maps.
export const SG_PALYA = { lat: 12.9330, lon: 77.6105, radius: 450 };

export const state = {
  user: localStorage.getItem("ff_user") || "demo",
  campus: null,
  health: null,
  busy: false,
  places: null,   // full place list (menu form, explore)
};

// v2: place ids changed when the synthetic demo data was replaced by OpenStreetMap places.
const PLATE_KEY = "ff_plate_v2";
localStorage.removeItem("ff_plate");

function readPlate() {
  try {
    const v = JSON.parse(localStorage.getItem(PLATE_KEY) || "[]");
    return Array.isArray(v) ? v.filter((p) => p && typeof p.id === "number") : [];
  } catch { return []; }
}

export const plate = {
  list: readPlate,
  has: (id) => readPlate().some((p) => p.id === id),
  toggle(place) {
    const cur = readPlate();
    const i = cur.findIndex((p) => p.id === place.id);
    if (i >= 0) cur.splice(i, 1);
    else cur.push(place);
    localStorage.setItem(PLATE_KEY, JSON.stringify(cur));
    emit("ff:plate", { added: i < 0, place });
    return i < 0;
  },
  clear() { localStorage.removeItem(PLATE_KEY); emit("ff:plate", { cleared: true }); },
};
