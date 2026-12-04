// Small DOM + formatting helpers shared by every module.
// Security: review text is user-contributed, so all text goes in through textContent (h/fill),
// never innerHTML.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "text") el.textContent = v;
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : String(kid));
  }
  return el;
}

// replaceChildren() neither flattens arrays nor skips null (it would print "null").
export function fill(el, ...kids) {
  el.replaceChildren(...kids.flat(Infinity).filter((k) => k != null && k !== false));
  return el;
}

export const rupees = (n) => (n == null ? "?" : "₹" + Math.round(n).toLocaleString("en-IN"));
export const DIET = { any: "Any diet", egg: "Eggetarian", veg: "Vegetarian", pure_veg: "Pure veg", jain: "Jain" };
export const TYPE = { restaurant: "Restaurant", mess: "Mess", tiffin: "Tiffin", canteen: "Canteen", cafe: "Cafe" };
export const TYPE_EMOJI = { restaurant: "🍽️", mess: "🍛", tiffin: "🍱", canteen: "🥘", cafe: "☕" };
export const isMessType = (t) => t === "mess" || t === "tiffin";
export const isVegPlace = (p) => (p.diet_tags || []).includes("veg_only");

/** Walking time: straight-line km x 1.3 for real streets, at 4.8 km/h (0.08 km a minute). */
export const walkMinutes = (km) => (km == null ? null : Math.max(1, Math.round((km * 1.3) / 0.08)));

export function fmtClock(mins) {
  const m = ((mins % 1440) + 1440) % 1440;
  const hh = Math.floor(m / 60), mm = m % 60;
  const ap = hh < 12 ? "AM" : "PM";
  const h12 = hh % 12 || 12;
  return mm ? `${h12}:${String(mm).padStart(2, "0")} ${ap}` : `${h12} ${ap}`;
}

const toMin = (s) => { const [a, b] = s.split(":").map(Number); return a * 60 + b; };

/** Parse "19:00-22:30 (dinner)" strings into [{open, close}] minute ranges. */
export function parseHours(hours) {
  return (hours || []).map((s) => /^(\d{1,2}:\d{2})-(\d{1,2}:\d{2})/.exec(s)).filter(Boolean)
    .map((m) => ({ open: toMin(m[1]), close: toMin(m[2]) }));
}

/** Open-now status from the summary's hours (closing time exclusive; ranges may pass midnight).
 *  Returns {state: open|soon|closed|unknown, label, minutesLeft}. */
export function openStatus(hours, now = new Date()) {
  const ranges = parseHours(hours);
  if (!ranges.length) return { state: "unknown", label: "Hours unknown" };
  const t = now.getHours() * 60 + now.getMinutes();
  let best = null;
  for (const r of ranges) {
    const len = (r.close - r.open + 1440) % 1440 || 1440;
    const since = (t - r.open + 1440) % 1440;
    if (since < len) {
      const left = len - since;
      if (!best || left > best) best = left;
    }
  }
  if (best != null) {
    const closeAt = t + best;
    return best <= 45
      ? { state: "soon", label: `Closing soon · ${fmtClock(closeAt)}`, minutesLeft: best }
      : { state: "open", label: `Open · till ${fmtClock(closeAt)}`, minutesLeft: best };
  }
  const wait = Math.min(...ranges.map((r) => (r.open - t + 1440) % 1440));
  return { state: "closed", label: `Opens ${fmtClock(t + wait)}`, minutesLeft: 0 };
}

let toastTimer;
export function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 2600);
}

/** Cross-module requests go through DOM events, so modules never import each other in a cycle. */
export const emit = (name, detail) => document.dispatchEvent(new CustomEvent(name, { detail }));
export const on = (name, fn) => document.addEventListener(name, (e) => fn(e.detail));
