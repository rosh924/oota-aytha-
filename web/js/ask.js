// Ask view: craving tiles, "Build your plate" builder, the thali loader and answer rendering.
import { $, h, fill, rupees, DIET, TYPE, fmtClock, toast } from "./util.js";
import { api, askStream, searchPlaces } from "./api.js";
import { state } from "./state.js";
import { citeButton, sources } from "./cites.js";
import { placeCard } from "./place.js";
import { plotPlaces } from "./map.js";
import { countUp, served } from "./fx.js";

const SECTION = { find_food: "🍛 Places to eat", find_mess_plan: "🍱 Monthly mess & tiffin plans" };
const STEP = {
  parse_needs: "Reading your order", load_profile: "Remembering your taste", plan: "Planning the meal",
  start_subtask: "Starting a sub-task", search_places: "Checking kitchens (hard rules)", retrieve_evidence: "Reading student reviews",
  grade: "Tasting the evidence", relax_soft: "Walking a bit further", reformulate: "Asking around again",
  synthesize: "Summarising reviews", guard: "Double-checking rules & citations", cost_compare: "Mess vs eating out",
  draft_message: "Drafting a WhatsApp message", visit_checklist: "Writing a visit checklist", schedule_visit: "Calendar stub",
  update_profile: "Saving your preferences", respond: "Plating the answer", done: "Served",
};
// The five katoris on the loader's thali, filled stage by stage.
const STAGES = [
  { name: "Reading your order", color: "#F2B233", nodes: ["parse_needs", "load_profile"] },
  { name: "Planning the meal", color: "#C8412B", nodes: ["plan", "start_subtask"] },
  { name: "Checking kitchens", color: "#2F7D3A", nodes: ["search_places", "relax_soft"] },
  { name: "Reading reviews", color: "#8A3B12", nodes: ["retrieve_evidence", "grade", "reformulate", "synthesize"] },
  { name: "Plating", color: "#E8891C", nodes: ["guard", "cost_compare", "draft_message", "visit_checklist", "schedule_visit", "update_profile", "respond", "done"] },
];
const FUN = [
  "Asking the dosa tawa if it's hot yet...", "Counting rotis so you don't have to...", "Checking which kitchen still has rice...",
  "Reading seniors' reviews, so you don't have to...", "Making sure 'Jain' really means Jain...", "Pouring the filter coffee...",
  "Haggling with the budget...", "Peeking at the hygiene notes...",
];
// Poster-style craving cards: a spaced-caps line over a retro title, a tag circle, an "Ask now" pill.
// Real OpenStreetMap places have no prices yet, so quick picks avoid budgets (a budget would hide
// every place whose price is unknown, by design).
const CRAVINGS = [
  { emo: "🍛", script: "Near campus", title: "Meals", sub: "South Indian meals a short walk away", tag: "5 min", q: "South Indian meals near S.G. Palya" },
  { emo: "🌿", script: "Veg only", title: "Pure veg", sub: "Kitchens tagged vegetarian-only", tag: "Veg", q: "Pure veg restaurant near campus" },
  { emo: "☕", script: "Study break", title: "Cafés", sub: "Coffee and snacks between classes", tag: "Café", q: "Cafe near S.G. Palya for coffee and snacks" },
  { emo: "🥘", script: "Quick bite", title: "Canteen", sub: "Canteens and messes nearby", tag: "Cheap", q: "Canteen near campus" },
];
// App-style emoji chips for one-tap dishes (matched against OpenStreetMap cuisine notes).
const CHIPS = [
  ["🍗", "Biryani", "Biryani near S.G. Palya"],
  ["🥞", "Dosa", "Dosa and South Indian breakfast near S.G. Palya"],
  ["🌯", "Shawarma", "Shawarma and rolls near S.G. Palya"],
  ["🍕", "Pizza", "Pizza near campus"],
  ["🥟", "Chinese", "Chinese food near S.G. Palya"],
  ["🍔", "Burgers", "Burgers near campus"],
  ["☕", "Coffee", "Coffee near S.G. Palya"],
  ["🎲", "Surprise me", null],
];
const LATE_NIGHT = "Food open after 11 pm near campus";
const SURPRISE = [
  "Kerala food near S.G. Palya",
  "North Indian food near campus",
  "Bakery near S.G. Palya",
  "Ice cream near campus",
  "Andhra meals near S.G. Palya",
  "Momos near campus",
];

const input = () => $("#message");

// ------------------------------------------------------------------ builder
const B = { diet: null, when: null, budget: 310, matters: new Set(), extras: new Set() };
const B_DIET = [["veg", "🥬 Veg"], ["pure_veg", "🌱 Pure veg"], ["jain", "🌿 Jain"], ["egg", "🥚 Egg ok"], ["any", "🍗 Non-veg"]];
const B_DIET_WORD = { veg: "Veg", pure_veg: "Pure veg", jain: "Jain", egg: "Eggetarian", any: "Non-veg" };
const B_WHEN = [["now", "⏰ Now"], ["breakfast", "🌅 Breakfast"], ["lunch", "☀️ Lunch"], ["dinner", "🌆 Dinner"], ["late", "🌙 Late night"]];
// words chosen so the agent's deterministic rules (agent/rules.py) recognise them
const B_MATTERS = [["hygiene", "🧼 Clean", "hygiene"], ["taste", "😋 Tasty", "taste"], ["portion", "🍚 Big portions", "big portions"],
  ["value", "💸 Value", "value for money"], ["service", "🙋 Friendly", "friendly service"]];
const B_EXTRAS = [["mess", "🍱 Compare a mess", "compare a monthly mess"], ["wa", "💬 WhatsApp draft", "draft a WhatsApp message"],
  ["check", "✅ Visit checklist", "give me a visit checklist"]];

function nowPhrase() {
  const d = new Date();
  const mins = Math.ceil((d.getHours() * 60 + d.getMinutes()) / 15) * 15;
  return `open at ${fmtClock(mins)}`;
}

function composeSentence() {
  const parts = [];
  const diet = B.diet ? B_DIET_WORD[B.diet] : "";
  const meal = { breakfast: "breakfast", lunch: "lunch", dinner: "dinner", late: "late-night food" }[B.when] || "food";
  parts.push([diet, meal].filter(Boolean).join(" "));
  if (B.budget < 310) parts.push(`under ₹${B.budget}`);
  if (B.when === "now") parts.push(nowPhrase());
  if (B.when === "late") parts.push("open after 11 pm");
  parts.push("near S.G. Palya");
  let s = parts.join(" ");
  s = s[0].toUpperCase() + s.slice(1);
  const m = B_MATTERS.filter(([k]) => B.matters.has(k)).map(([, , w]) => w);
  if (m.length) s += `, ${m.join(" and ")} matter${m.length > 1 ? "" : "s"}`;
  const x = B_EXTRAS.filter(([k]) => B.extras.has(k)).map(([, , w]) => w);
  if (x.length) s += `. Also ${x.join(", ")}`;
  return s + ".";
}

function pills(el, options, isOn, onClick, hot = false) {
  const draw = () => fill(el, options.map(([k, label]) => h("button", {
    type: "button", class: `pill ${isOn(k) ? "on" : ""} ${hot ? "hot" : ""}`, "aria-pressed": String(isOn(k)), text: label,
    onclick: () => { onClick(k); draw(); syncBuilder(); },
  })));
  draw();
}

function syncBuilder() {
  input().value = composeSentence();
  autoGrow();
}

function initBuilder() {
  const box = $("#builder"), toggle = $("#builder-toggle");
  const setOpen = (open) => { box.hidden = !open; toggle.setAttribute("aria-expanded", String(open)); if (open) syncBuilder(); };
  toggle.addEventListener("click", () => setOpen(box.hidden));
  $("#builder-close").addEventListener("click", () => setOpen(false));
  pills($("#b-diet"), B_DIET, (k) => B.diet === k, (k) => (B.diet = B.diet === k ? null : k));
  pills($("#b-when"), B_WHEN, (k) => B.when === k, (k) => (B.when = B.when === k ? null : k));
  pills($("#b-matters"), B_MATTERS, (k) => B.matters.has(k), (k) => (B.matters.has(k) ? B.matters.delete(k) : B.matters.add(k)), true);
  pills($("#b-extras"), B_EXTRAS, (k) => B.extras.has(k), (k) => (B.extras.has(k) ? B.extras.delete(k) : B.extras.add(k)));
  const range = $("#b-budget"), out = $("#b-budget-out");
  range.addEventListener("input", () => {
    B.budget = Number(range.value);
    out.textContent = B.budget >= 310 ? "No limit" : `≤ ₹${B.budget}`;
    syncBuilder();
  });
}

// ------------------------------------------------------------------ composer
function autoGrow() {
  const el = input();
  el.style.height = "auto";
  el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
}

export function initAsk() {
  const pick = (q) => send(q || SURPRISE[Math.floor(Math.random() * SURPRISE.length)]);
  fill($("#craving-chips"), CHIPS.map(([emo, label, q], i) => h("button", { class: "food-chip", type: "button", style: `--i:${i}`, onclick: () => pick(q) },
    h("span", { class: "chip-emo", text: emo }), label)));
  fill($("#cravings"), CRAVINGS.map((c, i) => h("article", { class: "craving reveal", style: `--d:${i * 110}ms` },
    h("span", { class: "craving-tag", text: c.tag }),
    h("span", { class: "emo", text: c.emo }),
    h("span", { class: "script", text: c.script }),
    h("h3", { text: c.title }),
    h("p", { text: c.sub }),
    h("button", { class: "btn mustard small", type: "button", text: "Ask now", onclick: () => pick(c.q) }))));
  $("#promo").addEventListener("click", () => pick(LATE_NIGHT));
  initBuilder();
  $("#hero-build").addEventListener("click", () => { if ($("#builder").hidden) $("#builder-toggle").click(); input().focus(); });
  heroNumbers();
  const el = input();
  el.addEventListener("input", autoGrow);
  el.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); } });
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(el.value); });
}

/** Hero badge numbers come from the data (places within 1 km, total kitchens), not from copy. */
async function heroNumbers() {
  try {
    const [res, health] = await Promise.all([searchPlaces({ max_distance_km: 1, limit: 100 }), api("/health")]);
    countUp($("#hero-min"), res.places.length);   // real places within a 1 km walk (search is capped at 100)
    countUp($("#hero-count"), health.places);
  } catch { /* badge keeps its defaults */ }
}

function loader() {
  const thali = h("div", { class: "thali", "aria-hidden": "true" }, h("span", { class: "rice" }));
  const katoris = STAGES.map((s, i) => {
    const a = (i / STAGES.length) * 2 * Math.PI - Math.PI / 2;
    const k = h("span", { class: "katori", style: `left:${50 + 34 * Math.cos(a)}%;top:${50 + 34 * Math.sin(a)}%;--c:${s.color}` });
    thali.append(k);
    return k;
  });
  const stage = h("div", { class: "stage", text: "Stage 1 of 5" });
  const label = h("b", { text: "Reading your order..." });
  const fun = h("div", { class: "fun", text: FUN[Math.floor(Math.random() * FUN.length)] });
  const el = h("div", { class: "thali-loader", role: "status" }, thali, h("div", { class: "loader-text" }, stage, label, fun));
  let funIdx = 0;
  const timer = setInterval(() => {
    fun.style.opacity = 0;
    setTimeout(() => { fun.textContent = FUN[++funIdx % FUN.length]; fun.style.opacity = 1; }, 300);
  }, 3200);
  let reached = -1;
  return {
    el,
    node(n, text) {
      const idx = STAGES.findIndex((s) => s.nodes.includes(n));
      if (idx > reached) {
        for (let i = 0; i <= idx; i++) katoris[i].classList.add("full");
        reached = idx;
        stage.textContent = `Stage ${idx + 1} of 5 · ${STAGES[idx].name}`;
      }
      label.textContent = text;
    },
    status(text) { label.textContent = text; },
    stop() { clearInterval(timer); },
  };
}

async function send(raw) {
  const message = (raw || "").trim();
  if (message.length < 2 || state.busy) return;
  state.busy = true;
  $("#send").disabled = true;
  input().value = "";
  autoGrow();
  $("#builder").hidden = true;
  $("#builder-toggle").setAttribute("aria-expanded", "false");
  $("#hero")?.remove();
  const thread = $("#thread");
  thread.append(h("div", { class: "msg-user", text: message }));
  const ld = loader();
  const pending = h("div", { class: "msg-agent" }, ld.el);
  thread.append(pending);
  pending.scrollIntoView({ behavior: "smooth", block: "end" });
  const steps = $("#steps");
  fill(steps);
  $("#steps-meta").textContent = "cooking...";
  const t0 = performance.now();
  let answered = false;
  try {
    await askStream(message, state.user, (item) => {
      if (item.type === "status") ld.status(item.detail);
      else if (item.type === "event") {
        steps.append(stepItem(item.event));
        steps.lastElementChild.scrollIntoView({ block: "nearest" });
        ld.node(item.event.node, `${STEP[item.event.node] || item.event.node}...`);
      } else if (item.type === "answer") {
        answered = true;
        ld.stop();
        fill(pending, renderAnswer(item));
        served(pending);
        $("#steps-meta").textContent = `${item.trace.length} steps · ${((performance.now() - t0) / 1000).toFixed(1)} s`;
      } else if (item.type === "error") throw new Error(item.detail);
    });
    if (!answered) throw new Error("The server closed the stream without an answer.");
  } catch (err) {
    fill(pending, h("div", { class: "error-box", text: `Sorry, the kitchen dropped that one: ${err.message}` }));
    $("#steps-meta").textContent = "failed";
  } finally {
    ld.stop();
    state.busy = false;
    $("#send").disabled = false;
    input().focus();
  }
}

function stepItem(ev) {
  return h("li", { class: `step ${ev.kind} fresh`, title: ev.kind },
    h("span", { class: "k" }),
    h("div", {}, h("div", { class: "t", text: STEP[ev.node] || ev.node }), ev.summary ? h("div", { class: "s", text: ev.summary }) : null),
    h("span", { class: "ms", text: ev.ms ? (ev.ms >= 1000 ? `${(ev.ms / 1000).toFixed(1)}s` : `${ev.ms}ms`) : "" }));
}

// ------------------------------------------------------------------ answer
function needsChips(a) {
  const n = a.needs, src = a.needs_sources || {};
  const chip = (text, field, cls = "") => h("span", { class: `chip ${cls}` }, text,
    src[field] ? h("span", { class: "src", text: src[field] === "profile" ? "saved" : src[field] }) : null);
  const out = [];
  if (n.diet && n.diet !== "any") out.push(chip(`🥬 ${DIET[n.diet] || n.diet}`, "diet", "diet"));
  if (n.budget_per_meal) out.push(chip(`💰 ≤ ${rupees(n.budget_per_meal)} / meal`, "budget_per_meal"));
  if (n.open_at) out.push(chip(`🕒 open at ${n.open_at}`, "open_at"));
  if (n.meal) out.push(chip(`🍽️ ${n.meal}`, "meal"));
  for (const d of n.dishes || []) out.push(h("span", { class: "chip", title: "Ranks matching places first; never hides others", text: `😋 ${d}` }));
  if (n.wants_monthly_plan) out.push(chip(`🍱 monthly plan${n.max_monthly_price ? ` ≤ ${rupees(n.max_monthly_price)}` : ""}`, "max_monthly_price"));
  for (const t of n.place_types || []) out.push(chip(TYPE[t] || t, "place_types"));
  if (n.max_distance_km) out.push(chip(`📍 within ${n.max_distance_km} km`, "max_distance_km"));
  for (const p of n.priorities || []) out.push(h("span", { class: "chip warn", text: `${p} matters` }));
  out.forEach((c, i) => c.style.setProperty("--i", i));
  return out.length ? out : [h("span", { class: "chip", text: "no specific constraints" })];
}

function renderResult(r, idx, mapItems) {
  const mess = r.subtask.kind === "find_mess_plan";
  const sec = h("section", { class: "section" },
    h("div", { class: "section-title" },
      h("h3", { text: `${SECTION[r.subtask.kind] || r.subtask.kind}${r.subtask.meal ? ` · ${r.subtask.meal}` : ""}` }),
      h("span", { class: "count", text: r.places.length ? `${r.places.length} match${r.places.length > 1 ? "es" : ""}` : "" })));
  for (const x of r.relaxations || []) sec.append(h("div", { class: "callout info", text: `↔ ${x.note}` }));
  for (const n of (r.notes || []).filter((t) => t.startsWith("No place here mentions")))
    sec.append(h("div", { class: "callout info", text: `🍽️ ${n}` }));
  if (!r.places.length) {
    const box = h("div", { class: "callout warn" }, h("strong", { text: "🙅 Nothing fits all of your hard rules. " }),
      "I won't suggest a place that breaks them.");
    if (r.hard_near_misses?.length) {
      box.append(h("div", { text: "Closest options, each failing exactly one requirement:" }),
        h("ul", {}, r.hard_near_misses.map((n) => h("li", {}, `${n.place.name}: fails `, h("strong", { text: n.failed })))));
    } else if (r.excluded && Object.keys(r.excluded).length) {
      const counts = Object.entries(r.excluded).sort((a, b) => b[1] - a[1]);
      box.append(h("div", { text: `No place misses by only one requirement. Of ${r.considered} places checked, how many fail each one:` }),
        h("div", { class: "tags", style: "margin-top:.35rem" }, counts.map(([k, v]) => h("span", { class: "chip", text: `${k}: ${v}` }))),
        h("div", { class: "small", style: "margin-top:.35rem", text: "Loosening the biggest blocker helps most." }));
    }
    sec.append(box);
    return sec;
  }
  const verdicts = new Map((r.verdicts || []).map((v) => [v.place_id, v]));
  const grid = h("div", { class: "place-grid" });
  r.places.forEach((p, i) => {
    const key = `ask-${idx}-${p.id}-${Date.now()}`;
    const label = String(i + 1);
    mapItems.push({ place: p, label, mess, key });
    grid.append(placeCard(p, { key, label, mess, verdict: verdicts.get(p.id), showPlans: mess, delay: i * 70 }));
  });
  sec.append(grid);
  if (r.comparison) sec.append(h("div", { class: "in-short" }, h("strong", { text: "In short: " }), r.comparison));
  return sec;
}

function renderAction(a) {
  const d = a.data || {};
  if (a.action === "cost_compare" && d.plan_price != null) {
    const saves = d.monthly_savings >= 0;
    return h("div", { class: "action" },
      h("h4", {}, h("span", { class: "ico", text: "₹" }), a.title),
      h("div", { class: "cost-grid" },
        h("div", { class: "stat" }, h("div", { class: "v", text: `${rupees(d.plan_price)}/mo` }), h("div", { class: "k", text: `plan · ${d.meals_per_day} meals/day` })),
        h("div", { class: "stat" }, h("div", { class: "v", text: rupees(d.plan_cost_per_meal) }), h("div", { class: "k", text: "plan cost per meal eaten" })),
        h("div", { class: "stat" }, h("div", { class: "v", text: rupees(d.eating_out_price_per_meal) }), h("div", { class: "k", text: "typical meal outside" })),
        h("div", { class: `stat ${saves ? "good" : "bad"}` }, h("div", { class: "v", text: `${saves ? "" : "−"}${rupees(Math.abs(d.monthly_savings))}` }),
          h("div", { class: "k", text: saves ? "plan saves per month" : "plan costs more per month" }))),
      h("p", { class: "small", text: d.verdict }),
      h("p", { class: "small muted", text: `Break-even: eat at least ${Math.ceil(d.break_even_meals)} meals a month there.` }));
  }
  if (a.action === "draft_message") {
    const box = h("div", { class: "action" }, h("h4", {}, h("span", { class: "ico", text: "💬" }), a.title),
      h("div", { class: "draft", text: d.text || a.content }),
      h("div", { class: "row-end" },
        d.whatsapp_link ? h("a", { class: "btn small leaf", href: d.whatsapp_link, target: "_blank", rel: "noopener", text: "Open in WhatsApp" }) : null,
        h("button", { class: "btn ghost small", type: "button", text: "Copy", onclick: async () => {
          try { await navigator.clipboard.writeText(d.text || a.content); toast("Message copied"); } catch { toast("Copy failed: select the text instead"); }
        } })));
    if (d.warning) box.append(h("p", { class: "small muted", style: "margin-top:.4rem", text: d.warning }));
    box.append(h("p", { class: "small muted", text: "Nothing is sent automatically." }));
    return box;
  }
  if (a.action === "visit_checklist") {
    const items = d.items || a.content.split("\n").map((s) => s.replace(/^- \[ \] /, ""));
    return h("div", { class: "action" }, h("h4", {}, h("span", { class: "ico", text: "✅" }), a.title),
      h("ul", { class: "checklist" }, items.map((it) => h("li", {}, h("label", {}, h("input", { type: "checkbox" }), h("span", { text: it }))))));
  }
  if (a.action === "schedule_visit" && d.ics) {
    return h("div", { class: "action" }, h("h4", {}, h("span", { class: "ico", text: "📅" }), a.title),
      h("p", { class: "small", text: a.content }),
      h("div", { class: "row-end" }, h("button", { class: "btn ghost small", type: "button", text: "Download .ics", onclick: () => {
        const url = URL.createObjectURL(new Blob([d.ics], { type: "text/calendar" }));
        h("a", { href: url, download: "visit.ics" }).click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } })));
  }
  return h("div", { class: "action" }, h("h4", { text: a.title }), h("p", { class: "small", style: "white-space:pre-wrap", text: a.content }));
}

function renderAnswer(resp) {
  const a = resp.answer;
  for (const s of a.sources || []) sources.set(s.cite_id, s);
  const root = h("div", { class: "answer" },
    h("div", { class: "understood" }, h("span", { class: "label", text: "Your order" }), needsChips(a)));
  if (a.profile_applied?.length) root.append(h("p", { class: "note", text: `🧠 Using your saved preferences: ${a.profile_applied.join("; ")}` }));
  const mapItems = [];
  a.results.forEach((r, i) => root.append(renderResult(r, i, mapItems)));
  plotPlaces("ask-map", mapItems);
  if (a.actions?.length) root.append(h("section", { class: "section" }, h("div", { class: "section-title" }, h("h3", { text: "🧾 Next steps" })),
    h("div", { class: "actions" }, a.actions.map(renderAction))));
  if (a.sources?.length) {
    root.append(h("details", { class: "sources" }, h("summary", { text: `📚 Sources (${a.sources.length})` }),
      h("ul", { class: "source-list" }, a.sources.map((s) => h("li", { dataset: { cite: s.cite_id } }, citeButton(s.cite_id),
        h("div", {}, h("strong", { text: s.place_name }), h("span", { class: "muted", text: ` · ${s.doc_type.replace("_", " ")} · ` }), `“${s.text}”`))))));
  }
  const total = resp.trace.find((e) => e.node === "done");
  const guard = a.results.reduce((acc, r) => acc + (r.guard?.invalid_citations?.length || 0) + (r.guard?.dropped_notes || 0), 0);
  const synthetic = a.results.some((r) => r.places.some((p) => p.synthetic));
  root.append(h("div", { class: "footer-meta" },
    h("span", { text: total ? total.summary : "" }),
    h("span", { text: `${a.plan_repairs?.length || 0} plan repairs` }),
    h("span", { text: `guard removed ${guard} unsupported note(s)/citation(s)` }),
    synthetic ? h("span", { text: "synthetic demo data" }) : null,
    h("span", { text: `trace ${resp.session_id}` })));
  root.append(h("details", { class: "raw" }, h("summary", { text: "Raw answer (JSON)" }), h("pre", { class: "json", text: JSON.stringify(a, null, 2) })));
  return root;
}
