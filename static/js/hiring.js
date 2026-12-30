/* Hiring screens: JD source toggle, pipeline selection + status modal, bulk file preview. No user-facing
   strings live here; all text comes from the templates (translatable). */
(function () {
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

  /* JD editor: paste text vs upload file */
  function sourceToggle() {
    const seg = $("[data-jd-source]");
    if (!seg) return;
    const apply = () => {
      const v = (seg.querySelector("input:checked") || {}).value || "paste";
      $$("[data-src-pane]").forEach((p) => { p.hidden = p.dataset.srcPane !== v; });
    };
    seg.addEventListener("change", apply);
    apply();
  }

  /* Pipeline: select all + sticky bulk bar */
  function syncBulk(form) {
    const rows = $$("[data-select-row]", form);
    const n = rows.filter((c) => c.checked).length;
    const bar = $("[data-bulk-bar]", form);
    if (bar) bar.hidden = n === 0;
    const cnt = $("[data-bulk-count]", form);
    if (cnt) cnt.textContent = n;
    const all = $("[data-select-all]", form);
    if (all) { all.checked = n > 0 && n === rows.length; all.indeterminate = n > 0 && n < rows.length; }
  }
  document.addEventListener("change", (e) => {
    const t = e.target;
    const form = t.closest && t.closest("[data-bulk-form]");
    if (!form) return;
    if (t.matches("[data-select-all]")) $$("[data-select-row]", form).forEach((c) => { c.checked = t.checked; });
    if (t.matches("[data-select-all], [data-select-row]")) syncBulk(form);
  });

  /* Status modal (CAN-07) */
  document.addEventListener("click", (e) => {
    const btn = e.target.closest && e.target.closest("[data-status-open]");
    if (btn) {
      e.preventDefault();
      e.stopPropagation();
      const dlg = document.getElementById("status-modal");
      if (!dlg) return;
      $("[data-status-form]", dlg).action = btn.dataset.statusOpen;
      const who = $("[data-status-name]", dlg);
      if (who) who.textContent = btn.dataset.statusWho || "";
      dlg.showModal();
      return;
    }
    const tab = e.target.closest && e.target.closest("[data-status-tab]");
    if (tab) {
      const hidden = $("form.hr-toolbar input[name=status]");
      if (hidden) hidden.value = tab.dataset.statusTab;
    }
  }, true);

  /* Bulk upload preview with per-file size check */
  function bulkPreview() {
    const form = $("[data-bulk-upload]");
    if (!form) return;
    const input = $("input[type=file]", form), list = $("[data-file-list]", form);
    const limit = $("[data-file-limit]", form), submit = $("[data-bulk-submit]", form);
    const max = parseInt(form.dataset.max, 10) || 50;
    input.addEventListener("change", () => {
      list.innerHTML = "";
      const files = Array.from(input.files || []);
      files.forEach((f) => {
        const li = document.createElement("li");
        const mb = (f.size / 1048576).toFixed(1);
        const tooBig = !/\.zip$/i.test(f.name) && f.size > 5 * 1048576;
        li.className = tooBig ? "is-bad" : "";
        const name = document.createElement("span"); name.textContent = f.name;
        const size = document.createElement("span"); size.className = "xs subtle"; size.textContent = mb + " MB";
        li.append(name, size);
        list.appendChild(li);
      });
      const over = files.length > max;
      if (limit) limit.hidden = !over;
      if (submit) submit.disabled = over || files.length === 0;
    });
  }

  document.addEventListener("DOMContentLoaded", () => { sourceToggle(); bulkPreview(); });
})();
