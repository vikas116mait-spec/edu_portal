// Motion and pointer effects for the pages app.js renders. Everything here
// is optional polish: the site reads and works the same without it, and it
// stays off for readers who ask their device for reduced motion.
(() => {
  const root = document.documentElement;
  const app = document.querySelector("#app");
  if (!app || !("IntersectionObserver" in window)) return;

  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)");
  if (reducedMotion.matches) return;
  root.classList.add("motion");

  const seen = new WeakSet();

  // ---------- Reveal on scroll ----------

  const revealer = new IntersectionObserver((entries) => {
    let order = 0;
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      entry.target.style.setProperty("--reveal-delay", order * 70 + "ms");
      entry.target.classList.add("is-in");
      revealer.unobserve(entry.target);
      order += 1;
      entry.target.querySelectorAll("[data-count]").forEach(countUp);
    });
  }, { rootMargin: "0px 0px -6% 0px", threshold: 0.08 });

  function countUp(element) {
    const target = Number(element.dataset.count);
    const text = element.firstChild;
    if (!Number.isFinite(target) || target <= 0 || !text) return;
    const duration = 900;
    const started = performance.now();
    function frame(now) {
      if (!element.isConnected) return;
      const progress = Math.min((now - started) / duration, 1);
      const eased = 1 - Math.pow(1 - progress, 3);
      text.nodeValue = String(Math.round(target * eased));
      if (progress < 1) window.requestAnimationFrame(frame);
    }
    window.requestAnimationFrame(frame);
  }

  // ---------- Example searches typed into the big search button ----------

  function typewriter(element) {
    let words = [];
    try {
      words = JSON.parse(element.dataset.typewriter || "[]");
    } catch (error) {
      return;
    }
    const text = element.firstChild;
    if (!words.length || !text) return;
    const idle = text.nodeValue;
    let word = 0;
    let length = 0;
    let deleting = false;

    function tick() {
      if (!element.isConnected) return;
      const current = words[word];
      length += deleting ? -1 : 1;
      text.nodeValue = length > 0 ? "Search “" + current.slice(0, length) + "”" : idle;
      let wait = deleting ? 28 : 62;
      if (!deleting && length === current.length) {
        deleting = true;
        wait = 1700;
      } else if (deleting && length === 0) {
        deleting = false;
        word = (word + 1) % words.length;
        wait = 900;
      }
      window.setTimeout(tick, wait);
    }
    window.setTimeout(tick, 2200);
  }

  // ---------- Pick up newly rendered content ----------

  function scan() {
    app.querySelectorAll("[data-reveal]").forEach((element) => {
      if (seen.has(element)) return;
      seen.add(element);
      revealer.observe(element);
    });
    app.querySelectorAll("[data-typewriter]").forEach((element) => {
      if (seen.has(element)) return;
      seen.add(element);
      typewriter(element);
    });
  }

  let scanQueued = false;
  new MutationObserver(() => {
    if (scanQueued) return;
    scanQueued = true;
    window.requestAnimationFrame(() => {
      scanQueued = false;
      scan();
    });
  }).observe(app, { childList: true, subtree: true });
  scan();

  // ---------- Pointer: card spotlight, tilt and hero parallax ----------

  if (!finePointer.matches) return;

  let litCard = null;
  let pointer = null;
  let frameQueued = false;

  function release(card) {
    if (!card) return;
    card.style.removeProperty("--rx");
    card.style.removeProperty("--ry");
  }

  function applyPointer() {
    frameQueued = false;
    if (!pointer) return;
    const target = pointer.target instanceof Element ? pointer.target : null;
    const card = target ? target.closest("[data-spot]") : null;
    if (card !== litCard) {
      release(litCard);
      litCard = card;
    }
    if (card) {
      const box = card.getBoundingClientRect();
      const x = pointer.clientX - box.left;
      const y = pointer.clientY - box.top;
      card.style.setProperty("--mx", x.toFixed(1) + "px");
      card.style.setProperty("--my", y.toFixed(1) + "px");
      if (card.hasAttribute("data-tilt")) {
        card.style.setProperty("--ry", ((x / box.width - 0.5) * 5).toFixed(2) + "deg");
        card.style.setProperty("--rx", ((0.5 - y / box.height) * 5).toFixed(2) + "deg");
      }
    }
    const hero = app.querySelector("[data-parallax]");
    if (hero) {
      const box = hero.getBoundingClientRect();
      if (box.bottom > 0) {
        const px = (pointer.clientX - (box.left + box.width / 2)) / (box.width / 2);
        const py = (pointer.clientY - (box.top + box.height / 2)) / (box.height / 2);
        hero.style.setProperty("--px", Math.max(-1, Math.min(1, px)).toFixed(3));
        hero.style.setProperty("--py", Math.max(-1, Math.min(1, py)).toFixed(3));
        hero.style.setProperty("--gx", (pointer.clientX - box.left).toFixed(0) + "px");
        hero.style.setProperty("--gy", (pointer.clientY - box.top).toFixed(0) + "px");
      }
    }
  }

  document.addEventListener("pointermove", (event) => {
    pointer = event;
    if (frameQueued) return;
    frameQueued = true;
    window.requestAnimationFrame(applyPointer);
  }, { passive: true });

  document.addEventListener("pointerleave", () => {
    release(litCard);
    litCard = null;
  });
})();
