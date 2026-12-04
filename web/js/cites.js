// Citation chips [R12] with hover popover; click jumps to the source in that answer.
import { $, h, fill } from "./util.js";

export const sources = new Map();  // cite_id -> evidence (all answers on this page)

export const citeButton = (id) =>
  h("button", { class: "cite", type: "button", "aria-label": `Source ${id}`, dataset: { cite: id }, text: id });

function showCite(btn) {
  const pop = $("#cite-pop");
  const ev = sources.get(btn.dataset.cite);
  fill(pop,
    h("div", { class: "h", text: ev ? `${ev.cite_id} · ${ev.place_name} · ${ev.doc_type.replace("_", " ")}` : btn.dataset.cite }),
    h("div", { text: ev ? `“${ev.text}”` : "Source text not available." }));
  pop.hidden = false;
  const r = btn.getBoundingClientRect();
  const w = Math.min(340, window.innerWidth - 16);
  pop.style.left = `${Math.max(8, Math.min(r.left, window.innerWidth - w - 8))}px`;
  const below = r.bottom + 8;
  pop.style.top = `${below}px`;
  requestAnimationFrame(() => {
    if (below + pop.offsetHeight > window.innerHeight - 8) pop.style.top = `${Math.max(8, r.top - pop.offsetHeight - 8)}px`;
  });
}
export const hideCite = () => ($("#cite-pop").hidden = true);

export function initCites() {
  document.addEventListener("mouseover", (e) => { const b = e.target.closest(".cite"); if (b?.dataset.cite) showCite(b); });
  document.addEventListener("mouseout", (e) => { if (e.target.closest(".cite")) hideCite(); });
  document.addEventListener("focusin", (e) => { const b = e.target.closest(".cite"); if (b?.dataset.cite) showCite(b); });
  document.addEventListener("focusout", (e) => { if (e.target.closest(".cite")) hideCite(); });
  document.addEventListener("click", (e) => {
    const b = e.target.closest(".cite");
    if (!b) return;
    const li = b.closest(".answer")?.querySelector(`.source-list li[data-cite="${CSS.escape(b.dataset.cite)}"]`);
    if (li) {
      li.closest("details").open = true;
      li.scrollIntoView({ behavior: "smooth", block: "center" });
      li.classList.add("flash");
      setTimeout(() => li.classList.remove("flash"), 1400);
    }
  });
}
