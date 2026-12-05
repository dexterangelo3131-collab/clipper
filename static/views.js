// Desktop / Tablet / Phone views. "Auto" picks from the window width; choosing one forces that layout
// (on a big screen the page is then shown at tablet / phone width, like a preview of that device).
// Loaded in <head> so the right layout is there before the page paints.
(() => {
  const KEY = "clipperView";
  const VIEWS = ["auto", "desktop", "tablet", "phone"];
  const root = document.documentElement;
  const pick = () => {
    const w = window.innerWidth;
    return w <= 700 ? "phone" : w <= 1100 ? "tablet" : "desktop";
  };
  function apply() {
    let want = localStorage.getItem(KEY);
    if (!VIEWS.includes(want)) want = "auto";
    const v = want === "auto" ? pick() : want;
    root.classList.toggle("v-desktop", v === "desktop");
    root.classList.toggle("v-tablet", v === "tablet" || v === "phone");   // phone gets every tablet rule too
    root.classList.toggle("v-phone", v === "phone");
    root.classList.toggle("v-forced", want !== "auto" && v !== "desktop" && v !== pick());
    root.dataset.view = v;
    document.querySelectorAll("#viewSeg button").forEach(b => {
      b.classList.toggle("active", b.dataset.view === want);
      b.setAttribute("aria-pressed", b.dataset.view === want);
    });
  }
  window.clipperSetView = v => { localStorage.setItem(KEY, v); apply(); };
  apply();
  let t;
  window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(apply, 80); });
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("#viewSeg button").forEach(b =>
      b.addEventListener("click", () => window.clipperSetView(b.dataset.view)));
    apply();
  });
})();
