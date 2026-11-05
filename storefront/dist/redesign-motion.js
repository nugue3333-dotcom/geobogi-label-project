"use strict";

(() => {
  const toggle = document.getElementById("menu-toggle");
  const menu = document.getElementById("site-menu");

  if (toggle && menu) {
    const setOpen = (open, restoreFocus = false) => {
      menu.hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
      toggle.setAttribute("aria-label", open ? "메뉴 닫기" : "메뉴 열기");
      if (restoreFocus) toggle.focus();
    };

    setOpen(false);
    toggle.addEventListener("click", () => setOpen(menu.hidden));

    menu.addEventListener("click", event => {
      if (event.target.closest("a")) setOpen(false);
    });

    document.addEventListener("click", event => {
      if (!menu.hidden && !menu.contains(event.target) && !toggle.contains(event.target)) {
        setOpen(false);
      }
    });

    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && !menu.hidden) {
        event.preventDefault();
        setOpen(false, true);
      }
    });
  }

  const revealElements = Array.from(document.querySelectorAll(".reveal"));
  if (!revealElements.length) return;

  const motionPreference = typeof window.matchMedia === "function"
    ? window.matchMedia("(prefers-reduced-motion: reduce)")
    : null;
  let observer;

  const revealAll = () => {
    if (observer) observer.disconnect();
    revealElements.forEach(element => element.classList.add("is-visible"));
  };

  if (motionPreference?.matches || !("IntersectionObserver" in window)) {
    revealAll();
    return;
  }

  document.documentElement.classList.add("has-reveal-motion");
  observer = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (entry.isIntersecting) {
        entry.target.classList.add("is-visible");
        observer.unobserve(entry.target);
      }
    });
  }, { threshold: 0.12 });
  revealElements.forEach(element => observer.observe(element));

  motionPreference?.addEventListener?.("change", event => {
    if (event.matches) revealAll();
  });
})();
