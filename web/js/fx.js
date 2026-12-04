// Motion layer: everything here is decoration. Nothing depends on it, and it all switches
// off when the OS asks for reduced motion (CSS also stops every animation in that case).
import { $, $$, h, rupees } from "./util.js";

const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Count a number up from 0 (used for the hero badge and kitchen count). */
export function countUp(el, to, { money = false, ms = 900 } = {}) {
  if (!el) return;
  const show = (v) => (el.textContent = money ? rupees(v) : String(Math.round(v)));
  if (REDUCED) return show(to);
  const t0 = performance.now();
  const tick = (now) => {
    const k = Math.min(1, (now - t0) / ms);
    show(to * (1 - Math.pow(1 - k, 3)));  // ease-out cubic
    if (k < 1) requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

/** Split a heading into letter spans for a staggered drop-in (screen readers get aria-label). */
function splitLetters(el) {
  if (!el || el.dataset.split) return;
  const text = el.textContent;
  el.dataset.split = "1";
  el.setAttribute("aria-label", text);
  let i = 0;  // letters animate one by one, but each word stays unbreakable
  const words = text.split(" ").map((w) => h("span", { class: "word", "aria-hidden": "true" },
    [...w].map((ch) => h("span", { class: "ltr", style: `--i:${i++}`, text: ch }))));
  el.replaceChildren(...words.flatMap((w, k) => (k ? [" ", w] : [w])));
}

/** Reveal elements with class .reveal as they scroll into view. */
let io;
export function observeReveal(root = document) {
  if (REDUCED || !("IntersectionObserver" in window)) { $$(".reveal", root).forEach((e) => e.classList.add("in")); return; }
  io ||= new IntersectionObserver((entries) => {
    for (const e of entries) if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); }
  }, { threshold: 0.15 });
  $$(".reveal:not(.in)", root).forEach((e) => io.observe(e));
}

/** Little emoji particles bursting out of a point (heart save, answer served). */
export function burst(x, y, emojis = ["❤️", "✨", "🧡"], n = 10) {
  if (REDUCED) return;
  for (let i = 0; i < n; i++) {
    const a = (Math.PI * 2 * i) / n + Math.random() * 0.5;
    const d = 40 + Math.random() * 45;
    const p = h("span", { class: "particle", "aria-hidden": "true", text: emojis[i % emojis.length],
      style: `left:${x}px;top:${y}px;--dx:${Math.cos(a) * d}px;--dy:${Math.sin(a) * d - 20}px;--r:${Math.random() * 120 - 60}deg` });
    document.body.append(p);
    p.addEventListener("animationend", () => p.remove());
  }
}

/** An emoji that flies from a tapped chip/card into the composer ("adding it to your plate"). */
function flyToComposer(fromEl, emoji) {
  if (REDUCED || !emoji) return;
  const a = fromEl.getBoundingClientRect(), b = $("#composer").getBoundingClientRect();
  const f = h("span", { class: "flyer", "aria-hidden": "true", text: emoji,
    style: `left:${a.left + a.width / 2}px;top:${a.top + a.height / 2}px;--tx:${b.left + 40 - (a.left + a.width / 2)}px;--ty:${b.top + b.height / 2 - (a.top + a.height / 2)}px` });
  document.body.append(f);
  f.addEventListener("animationend", () => { f.remove(); $("#composer").classList.add("gulp"); setTimeout(() => $("#composer").classList.remove("gulp"), 450); });
}

/** Sliding "ink" pill behind the active tab. */
export function moveTabInk() {
  const ink = $(".tab-ink"), act = $(".tab.active");
  if (!ink || !act) return;
  ink.style.width = `${act.offsetWidth}px`;
  ink.style.transform = `translateX(${act.offsetLeft}px)`;
  ink.style.height = `${act.offsetHeight}px`;
  ink.style.top = `${act.offsetTop}px`;
}

function initParallax() {
  const art = $(".poster-art");
  if (!art || REDUCED) return;
  const poster = $(".poster");
  poster.addEventListener("pointermove", (e) => {
    const r = poster.getBoundingClientRect();
    art.style.setProperty("--mx", ((e.clientX - r.left) / r.width - 0.5).toFixed(3));
    art.style.setProperty("--my", ((e.clientY - r.top) / r.height - 0.5).toFixed(3));
  });
  poster.addEventListener("pointerleave", () => { art.style.setProperty("--mx", 0); art.style.setProperty("--my", 0); });
}

function initTilt() {
  if (REDUCED || !window.matchMedia("(hover: hover)").matches) return;
  document.addEventListener("pointermove", (e) => {
    const card = e.target.closest?.(".place-card, .craving");
    if (!card) return;
    const r = card.getBoundingClientRect();
    card.style.setProperty("--ry", `${(((e.clientX - r.left) / r.width) - 0.5) * 7}deg`);
    card.style.setProperty("--rx", `${(0.5 - ((e.clientY - r.top) / r.height)) * 7}deg`);
    card.style.setProperty("--gx", `${((e.clientX - r.left) / r.width) * 100}%`);
    card.style.setProperty("--gy", `${((e.clientY - r.top) / r.height) * 100}%`);
  });
  document.addEventListener("pointerout", (e) => {
    const card = e.target.closest?.(".place-card, .craving");
    if (card && !card.contains(e.relatedTarget)) { card.style.setProperty("--rx", "0deg"); card.style.setProperty("--ry", "0deg"); }
  });
}

function initClicks() {
  // capture phase: runs before the chip's own handler removes the hero from the page
  document.addEventListener("click", (e) => {
    const chip = e.target.closest(".food-chip");
    if (chip) flyToComposer(chip, chip.querySelector(".chip-emo")?.textContent);
    const cardBtn = e.target.closest(".craving .btn");
    if (cardBtn) flyToComposer(cardBtn, cardBtn.closest(".craving").querySelector(".emo")?.textContent);
    const promo = e.target.closest(".promo");
    if (promo) flyToComposer(promo, "🌙");
  }, true);
  // bubble phase: the save handler has already toggled .on
  document.addEventListener("click", (e) => {
    const btn = e.target.closest(".btn, .pill, .food-chip, .tab");
    if (btn && !REDUCED) {  // ripple
      const r = btn.getBoundingClientRect();
      const s = Math.max(r.width, r.height) * 2;
      const rip = h("span", { class: "ripple", "aria-hidden": "true",
        style: `width:${s}px;height:${s}px;left:${e.clientX - r.left - s / 2}px;top:${e.clientY - r.top - s / 2}px` });
      btn.append(rip);
      rip.addEventListener("animationend", () => rip.remove());
    }
  });
}

/** Celebrate a freshly served answer: a sprinkle of food over the new message. */
export function served(el) {
  if (!el || REDUCED) return;
  const r = el.getBoundingClientRect();
  burst(r.left + 60, Math.max(80, r.top + 30), ["🍛", "✨", "🌶️", "🥟", "☕"], 12);
}

export function initFx() {
  const tabs = $(".tabs");
  if (tabs && !$(".tab-ink")) tabs.prepend(h("span", { class: "tab-ink", "aria-hidden": "true" }));
  requestAnimationFrame(moveTabInk);
  window.addEventListener("resize", moveTabInk);
  document.fonts?.ready.then(moveTabInk);
  splitLetters($(".poster-copy h1"));
  initParallax();
  initTilt();
  initClicks();
  observeReveal();
}
