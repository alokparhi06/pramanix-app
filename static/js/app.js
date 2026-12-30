/* Pramanix shared UI behaviour. Vanilla JS + HTMX. See docs/DESIGN_SYSTEM.md. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  /* ---- theme ---- */
  const Theme = {
    get() { try { return localStorage.getItem("pmx-theme"); } catch (e) { return null; } },
    apply(t) {
      const theme = t || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
      document.documentElement.dataset.theme = theme;
    },
    toggle() {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem("pmx-theme", next); } catch (e) { /* ignore */ }
      Theme.apply(next);
    },
  };
  Theme.apply(Theme.get());

  /* ---- toasts ---- */
  function toast(message, level = "success", ms = 4200) {
    let host = $(".toasts");
    if (!host) { host = document.createElement("div"); host.className = "toasts"; document.body.appendChild(host); }
    const el = document.createElement("div");
    const iconName = level === "error" ? "alert-triangle" : level === "warning" ? "info" : "check-circle";
    el.className = `toast toast-${level}`;
    el.setAttribute("role", "status");
    el.innerHTML = `<svg class="icon" width="18" height="18"><use href="#i-${iconName}"></use></svg><span></span>`;
    el.querySelector("span").textContent = message;
    host.appendChild(el);
    setTimeout(() => { el.classList.add("is-leaving"); setTimeout(() => el.remove(), 300); }, ms);
  }
  window.pmxToast = toast;

  function csrf() {
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : ($("meta[name=csrf-token]") || {}).content || "";
  }
  window.pmxCsrf = csrf;

  /* ---- count-up numbers: <span data-count="87">0</span> ---- */
  function countUp(root) {
    $$("[data-count]", root).forEach((el) => {
      if (el.dataset.counted) return;
      el.dataset.counted = "1";
      const target = parseFloat(el.dataset.count) || 0;
      const dec = (el.dataset.count.split(".")[1] || "").length;
      const start = performance.now(), dur = 900;
      const step = (now) => {
        const p = Math.min(1, (now - start) / dur), e = 1 - Math.pow(1 - p, 3);
        el.textContent = (target * e).toFixed(dec);
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }

  /* ---- score rings animate from 0 ---- */
  function rings(root) {
    $$(".score-ring .value", root).forEach((c) => {
      if (c.dataset.done) return;
      c.dataset.done = "1";
      const final = c.getAttribute("stroke-dashoffset");
      c.setAttribute("stroke-dashoffset", c.getAttribute("stroke-dasharray"));
      requestAnimationFrame(() => requestAnimationFrame(() => c.setAttribute("stroke-dashoffset", final)));
    });
  }

  /* ---- dropzones: <label class="dropzone"><input type=file></label> ---- */
  function dropzones(root) {
    $$(".dropzone", root).forEach((dz) => {
      if (dz.dataset.bound) return;
      dz.dataset.bound = "1";
      const input = $("input[type=file]", dz);
      const out = $(".dz-files", dz);
      const show = () => { if (out && input) out.textContent = Array.from(input.files).map((f) => f.name).join(", "); };
      ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("is-over"); }));
      ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("is-over"); }));
      dz.addEventListener("drop", (e) => { if (input) { input.files = e.dataTransfer.files; show(); input.dispatchEvent(new Event("change", { bubbles: true })); } });
      if (input) input.addEventListener("change", show);
    });
  }

  function init(root = document) { countUp(root); rings(root); dropzones(root); }

  /* ---- delegated clicks ---- */
  document.addEventListener("click", (e) => {
    const t = e.target;
    const themeBtn = t.closest("[data-theme-toggle]");
    if (themeBtn) { Theme.toggle(); return; }
    const menuBtn = t.closest("[data-menu-toggle]");
    if (menuBtn) {
      if (window.matchMedia("(max-width: 960px)").matches) { document.body.classList.toggle("nav-open"); return; }
      const pinned = document.documentElement.classList.toggle("nav-pinned");   // desktop: pin / unpin the rail
      try { localStorage.setItem("pmx-nav-pinned", pinned ? "1" : "0"); } catch (err) { /* ignore */ }
      if (!pinned && document.activeElement) document.activeElement.blur();
      return;
    }
    const ddBtn = t.closest("[data-dropdown]");
    $$(".dropdown.is-open").forEach((d) => { if (!ddBtn || d !== ddBtn.closest(".dropdown")) d.classList.remove("is-open"); });
    if (ddBtn) { ddBtn.closest(".dropdown").classList.toggle("is-open"); return; }
    const open = t.closest("[data-open-modal]");
    if (open) { const d = document.getElementById(open.dataset.openModal); if (d) d.showModal(); return; }
    const close = t.closest("[data-close-modal]");
    if (close) { const d = close.closest("dialog"); if (d) d.close(); return; }
    const copy = t.closest("[data-copy]");
    if (copy) {
      navigator.clipboard.writeText(copy.dataset.copy).then(() => toast(copy.dataset.copyMsg || "Copied to clipboard"));
      return;
    }
    const row = t.closest("tr[data-href]");
    if (row && !t.closest("a, button, input, label, select")) { window.location = row.dataset.href; return; }
    if (document.body.classList.contains("nav-open") && !t.closest(".sidebar")) document.body.classList.remove("nav-open");
  });

  /* confirm on forms/buttons: data-confirm="text" */
  document.addEventListener("submit", (e) => {
    const f = e.target;
    const msg = f.dataset.confirm || (e.submitter && e.submitter.dataset.confirm);
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    const b = e.submitter;
    if (b && b.classList.contains("btn") && !f.dataset.noBusy) { b.classList.add("is-loading"); }
  });

  /* ---- HTMX integration ---- */
  document.addEventListener("htmx:configRequest", (e) => { e.detail.headers["X-CSRFToken"] = csrf(); });
  document.addEventListener("htmx:afterSwap", (e) => init(e.detail.target));
  document.addEventListener("htmx:responseError", (e) => {
    toast(e.detail.xhr.status === 403 ? "You do not have access to that." : "Something went wrong. Please try again.", "error");
  });
  document.addEventListener("pmx:toast", (e) => toast(e.detail.message || e.detail.value, e.detail.level || "success"));

  document.addEventListener("DOMContentLoaded", () => {
    init();
    $$("[data-django-message]").forEach((m, i) => setTimeout(() => toast(m.dataset.djangoMessage, m.dataset.level), 120 * i));
  });
})();
