/* Org module behaviour: brand colour live preview, language search, range outputs, layer cards, audit drawer. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  function brandPreview() {
    const picker = $("[data-brand-picker]");
    const preview = $("[data-brand-preview]");
    if (!picker || !preview) return;
    const text = $("[data-brand-hex]");
    const apply = (v) => { preview.style.setProperty("--pv", v); if (text && document.activeElement !== text) text.value = v.toUpperCase(); };
    picker.addEventListener("input", () => apply(picker.value));
    if (text) text.addEventListener("input", () => {
      if (/^#[0-9a-f]{6}$/i.test(text.value)) { picker.value = text.value; apply(text.value); }
    });
    $$("[data-swatch]").forEach((b) => b.addEventListener("click", () => { picker.value = b.dataset.swatch; apply(b.dataset.swatch); }));
    const name = $("#id_display_name"), pvName = $("[data-pv-name]");
    if (name && pvName) name.addEventListener("input", () => { pvName.textContent = name.value || pvName.dataset.fallback; });
    const file = $("#id_logo"), pvLogo = $("[data-pv-logo]");
    if (file && pvLogo) file.addEventListener("change", () => {
      const f = file.files[0];
      if (!f) return;
      pvLogo.src = URL.createObjectURL(f);
      pvLogo.hidden = false;
    });
    apply(picker.value);
  }

  function languagePicker() {
    const root = $("[data-lang-picker]");
    if (!root) return;
    const search = $("[data-lang-search]", root), counter = $("[data-lang-count]", root);
    const onlySel = $("[data-lang-only-selected]", root);
    const items = $$("label[data-lang]", root);
    const refresh = () => {
      const q = (search.value || "").trim().toLowerCase();
      let n = 0;
      items.forEach((l) => {
        const cb = $("input", l);
        l.classList.toggle("is-checked", cb.checked);
        if (cb.checked) n++;
        const hit = !q || l.dataset.lang.includes(q);
        l.hidden = !hit || (onlySel && onlySel.checked && !cb.checked);
      });
      if (counter) counter.textContent = n;
    };
    root.addEventListener("change", refresh);
    search.addEventListener("input", refresh);
    const def = $("#id_default_language");
    if (def) def.addEventListener("change", () => {
      const cb = $(`input[value="${CSS.escape(def.value)}"]`, root);
      if (cb) { cb.checked = true; refresh(); }
    });
    refresh();
  }

  function ranges() {
    $$("[data-range-out]").forEach((r) => {
      const out = document.getElementById(r.dataset.rangeOut);
      const set = () => { if (out) out.textContent = r.value + "%"; };
      r.addEventListener("input", set);
      set();
    });
  }

  function layers() {
    $$("[data-layer-card]").forEach((card) => {
      const t = $("[data-layer-toggle] input", card);
      if (!t) return;
      const set = () => card.classList.toggle("is-on", t.checked);
      t.addEventListener("change", set);
      set();
    });
  }

  function weights() {
    $$("[data-weight-row]").forEach((row) => {
      const input = $("input", row);
      if (!input) return;
      const set = () => row.classList.toggle("is-changed", String(input.value) !== row.dataset.default);
      input.addEventListener("input", set);
      set();
    });
  }

  function providerFields() {
    const form = $("[data-ai-form]");
    if (!form) return;
    const custom = $("[data-custom-fields]", form);
    const sync = () => {
      const mode = (form.querySelector("input[name=mode]:checked") || {}).value;
      if (custom) custom.hidden = mode !== "custom";
    };
    form.addEventListener("change", sync);
    sync();
  }

  function auditDrawer() {
    const drawer = $("#audit-drawer");
    if (!drawer) return;
    document.addEventListener("click", (e) => {
      const row = e.target.closest("[data-audit-row]");
      if (!row) return;
      const src = row.querySelector("template");
      $("[data-drawer-content]", drawer).replaceChildren(src.content.cloneNode(true));
      drawer.showModal();
    });
    document.addEventListener("keydown", (e) => {
      const row = e.target.closest && e.target.closest("[data-audit-row]");
      if (row && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); row.click(); }
    });
    drawer.addEventListener("click", (e) => { if (e.target === drawer) drawer.close(); });
  }

  document.addEventListener("DOMContentLoaded", () => {
    brandPreview(); languagePicker(); ranges(); layers(); weights(); providerFields(); auditDrawer();
  });
})();
