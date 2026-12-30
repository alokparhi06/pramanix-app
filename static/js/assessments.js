/* Assessments area behaviour: setup form, inline option editor, countdowns, drawer, coding review. Vanilla JS + HTMX. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const t = (key, fallback) => (window.PMX_ASSESS_I18N && window.PMX_ASSESS_I18N[key]) || fallback;

  /* ---------------- setup: skills table ---------------- */
  function skillTotals() {
    const table = $("[data-skill-table]");
    if (!table) return;
    let mcq = 0, coding = 0;
    $$("tbody tr", table).forEach((tr) => {
      mcq += parseInt($("[name=skill_mcq]", tr).value || "0", 10) || 0;
      coding += parseInt($("[name=skill_coding]", tr).value || "0", 10) || 0;
    });
    const total = mcq + coding;
    const pill = $("[data-total-pill]");
    if (pill) {
      $("[data-total]", pill).textContent = total;
      pill.classList.toggle("is-bad", total < 5 || total > 60);
    }
    const c = $("[data-coding-total]");
    if (c) c.textContent = coding;
    const empty = $("[data-skill-empty]");
    if (empty) empty.hidden = $$("tbody tr", table).length > 0;
  }

  function addSkillRow(name) {
    const table = $("[data-skill-table]");
    const tpl = $("#skill-row-tpl");
    if (!table || !tpl) return;
    const row = tpl.content.firstElementChild.cloneNode(true);
    if (name) $("[name=skill_name]", row).value = name;
    $("tbody", table).appendChild(row);
    $("[name=skill_name]", row).focus();
    skillTotals();
  }

  let suggestTimer = null;
  function suggest(input) {
    const list = $("#skill-options");
    const url = input.closest("[data-suggest-url]") && input.closest("[data-suggest-url]").dataset.suggestUrl;
    if (!list || !url) return;
    clearTimeout(suggestTimer);
    const q = input.value.trim();
    if (!q) return;
    suggestTimer = setTimeout(() => {
      fetch(`${url}?q=${encodeURIComponent(q)}`, { headers: { "X-Requested-With": "fetch" } })
        .then((r) => (r.ok ? r.json() : { items: [] }))
        .then((data) => {
          list.innerHTML = "";
          (data.items || []).forEach((s) => { const o = document.createElement("option"); o.value = s; list.appendChild(o); });
        })
        .catch(() => {});
    }, 180);
  }

  /* ---------------- setup: difficulty mix ---------------- */
  function renderMix() {
    const box = $("[data-mix]");
    if (!box) return;
    const profiles = JSON.parse(box.dataset.mix);
    const chosen = $("[name=difficulty_profile]:checked");
    const profile = chosen ? chosen.value : "mid";
    const sliders = $("[data-mix-sliders]");
    let mix;
    if (profile === "custom") {
      sliders.hidden = false;
      mix = {};
      ["easy", "medium", "hard"].forEach((k) => { mix[k] = parseInt($(`[name=mix_${k}]`).value || "0", 10); });
    } else {
      sliders.hidden = true;
      mix = profiles[profile];
      ["easy", "medium", "hard"].forEach((k) => { $(`[name=mix_${k}]`).value = mix[k]; });
    }
    ["easy", "medium", "hard"].forEach((k) => {
      const bar = $(`.m-${k}`, box); if (bar) bar.style.width = `${mix[k]}%`;
      const out = $(`[data-mix-out=${k}]`); if (out) out.textContent = `${mix[k]}%`;
    });
    const sum = mix.easy + mix.medium + mix.hard;
    const s = $("[data-mix-sum]");
    if (s) { s.textContent = `${sum}%`; s.closest(".badge").className = `badge ${sum === 100 ? "badge-success" : "badge-danger"}`; }
  }

  function ranges(root) {
    $$("input[type=range][data-out]", root).forEach((r) => {
      const out = document.getElementById(r.dataset.out);
      const show = () => { if (out) out.textContent = r.value + (r.dataset.suffix || ""); };
      if (!r.dataset.bound) { r.dataset.bound = "1"; r.addEventListener("input", show); }
      show();
    });
  }

  /* ---------------- proctoring layers + consent preview (PRC-01, PRC-21) ---------------- */
  function layers(root) {
    $$(".layer", root).forEach((layer) => {
      const main = $("[data-layer-toggle]", layer);
      if (main) layer.classList.toggle("is-on", main.checked);
    });
    const list = $("[data-consent-list]", root);
    if (!list) return;
    const on = (n) => { const el = $(`[name$=${n}]`, list.closest("form") || document); return el && el.checked; };
    const val = (n) => { const el = $(`[name$=${n}]`, list.closest("form") || document); return el ? el.value : ""; };
    const items = [];
    if (on("layer1_enabled")) items.push(t("l1", "Browser events: fullscreen exits, tab switches, blocked copy and paste."));
    if (on("layer2_enabled")) {
      items.push(t("l2", "Webcam photos about every {n} seconds.").replace("{n}", val("snapshot_interval_sec") || "45"));
      if (on("mic_check")) items.push(t("mic", "Microphone sound level (no recording is kept)."));
    }
    if (on("layer3_enabled")) items.push(t("l3", "Screen sharing status for the whole test."));
    if (on("layer4_enabled")) items.push(t("l4", "Answer timing per question."));
    list.innerHTML = "";
    if (!items.length) items.push(t("none", "No proctoring data is captured."));
    items.forEach((s) => { const li = document.createElement("li"); li.textContent = s; list.appendChild(li); });
  }

  /* ---------------- inline MCQ option editor ---------------- */
  function reindexOptions(form) {
    $$("[data-opt-row]", form).forEach((row, i) => {
      const c = $("[name=option_correct]", row);
      if (c) c.value = String(i);
      const k = $("[data-opt-key]", row);
      if (k) k.textContent = String.fromCharCode(65 + i);
    });
  }

  /* ---------------- countdowns ---------------- */
  function countdowns(root) {
    const now = Date.now();
    $$("[data-expires]", root || document).forEach((el) => {
      const ms = new Date(el.dataset.expires).getTime() - now;
      if (isNaN(ms)) return;
      if (ms <= 0) { el.textContent = t("expired", "expired"); el.classList.remove("is-soon"); return; }
      const d = Math.floor(ms / 86400000), h = Math.floor((ms % 86400000) / 3600000), m = Math.floor((ms % 3600000) / 60000);
      const parts = d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
      el.textContent = t("left", "{t} left").replace("{t}", parts);
      el.classList.toggle("is-soon", ms < 86400000);
    });
  }

  /* ---------------- drawer ---------------- */
  function openDrawer(url) {
    const drawer = $("#pmx-drawer"), scrim = $("#pmx-drawer-scrim");
    if (!drawer) return;
    const body = $(".drawer-body", drawer);
    body.innerHTML = '<div class="skeleton" style="height:22px;width:60%"></div><div class="skeleton" style="height:120px;margin-top:16px"></div>';
    drawer.classList.add("is-open"); scrim.classList.add("is-open");
    drawer.setAttribute("aria-hidden", "false");
    if (window.htmx) window.htmx.ajax("GET", url, { target: body, swap: "innerHTML" });
  }
  function closeDrawer() {
    const drawer = $("#pmx-drawer"), scrim = $("#pmx-drawer-scrim");
    if (drawer) { drawer.classList.remove("is-open"); drawer.setAttribute("aria-hidden", "true"); }
    if (scrim) scrim.classList.remove("is-open");
  }

  /* ---------------- coding review ---------------- */
  function addCase(visibility) {
    const host = $("[data-cases]"), tpl = $("#case-tpl");
    if (!host || !tpl) return;
    const card = tpl.content.firstElementChild.cloneNode(true);
    $("[name=case_visibility]", card).value = visibility;
    card.classList.add(visibility === "visible" ? "is-visible-case" : "is-hidden-case");
    host.appendChild(card);
    markDirty(card);
    caseCounts();
  }
  function caseCounts() {
    const host = $("[data-cases]");
    if (!host) return;
    let v = 0, h = 0;
    $$(".case-card", host).forEach((c) => {
      if ($("[name=case_delete]", c).value === "1") return;
      if ($("[name=case_visibility]", c).value === "visible") v++; else h++;
    });
    const vo = $("[data-count-visible]"), ho = $("[data-count-hidden]");
    if (vo) { vo.textContent = v; vo.closest(".badge").className = `badge ${v >= 2 ? "badge-success" : "badge-danger"}`; }
    if (ho) { ho.textContent = h; ho.closest(".badge").className = `badge ${h >= 5 ? "badge-success" : "badge-danger"}`; }
  }
  function markDirty(el) {
    const form = el.closest("form[data-coding-form]");
    if (form && (el.closest("[data-verify-sensitive]") || el.matches("[data-verify-sensitive]"))) form.classList.add("is-dirty");
  }

  function init(root = document) {
    skillTotals(); renderMix(); ranges(root); layers(document); countdowns(root); caseCounts();
  }

  document.addEventListener("click", (e) => {
    const tg = e.target;
    if (tg.closest("[data-add-skill]")) { e.preventDefault(); addSkillRow(); return; }
    const rm = tg.closest("[data-remove-skill]");
    if (rm) {
      e.preventDefault();
      const tr = rm.closest("tr"); tr.classList.add("is-leaving");
      setTimeout(() => { tr.remove(); skillTotals(); }, 220);
      return;
    }
    const chip = tg.closest("[data-suggest-skill]");
    if (chip) { e.preventDefault(); addSkillRow(chip.dataset.suggestSkill); chip.remove(); return; }
    const addOpt = tg.closest("[data-add-option]");
    if (addOpt) {
      e.preventDefault();
      const form = addOpt.closest("form"), tpl = $("template[data-option-tpl]", form), host = $("[data-options]", form);
      if ($$("[data-opt-row]", host).length >= 6) return;
      host.appendChild(tpl.content.firstElementChild.cloneNode(true));
      reindexOptions(form);
      return;
    }
    const rmOpt = tg.closest("[data-remove-option]");
    if (rmOpt) {
      e.preventDefault();
      const form = rmOpt.closest("form");
      if ($$("[data-opt-row]", form).length <= 2) return;
      rmOpt.closest("[data-opt-row]").remove();
      reindexOptions(form);
      return;
    }
    const dr = tg.closest("[data-drawer-url]");
    if (dr && !tg.closest("form")) { e.preventDefault(); openDrawer(dr.dataset.drawerUrl); return; }
    if (tg.closest("[data-drawer-close]") || tg.id === "pmx-drawer-scrim") { closeDrawer(); return; }
    const lt = tg.closest("[data-lang-tab]");
    if (lt) {
      e.preventDefault();
      const wrap = lt.closest("[data-lang-tabs-wrap]");
      $$("[data-lang-tab]", wrap).forEach((b) => b.classList.toggle("is-active", b === lt));
      $$("[data-lang-pane]", wrap).forEach((p) => p.classList.toggle("is-active", p.dataset.langPane === lt.dataset.langTab));
      return;
    }
    const ac = tg.closest("[data-add-case]");
    if (ac) { e.preventDefault(); addCase(ac.dataset.addCase); return; }
    const dc = tg.closest("[data-delete-case]");
    if (dc) {
      e.preventDefault();
      const card = dc.closest(".case-card"), inp = $("[name=case_delete]", card);
      inp.value = inp.value === "1" ? "0" : "1";
      card.classList.toggle("is-deleted", inp.value === "1");
      markDirty(card); caseCounts();
      return;
    }
    const sa = tg.closest("[data-select-all]");
    if (sa) {
      const boxes = $$("[name=candidates]:not(:disabled)");
      const all = boxes.every((b) => b.checked);
      boxes.forEach((b) => { b.checked = !all; });
      return;
    }
  });

  document.addEventListener("input", (e) => {
    const tg = e.target;
    if (tg.matches("[name=skill_mcq], [name=skill_coding]")) skillTotals();
    if (tg.matches("[name=skill_name]")) suggest(tg);
    if (tg.matches("[name^=mix_]")) renderMix();
    if (tg.closest(".layer")) layers(document);
    if (tg.closest("[data-verify-sensitive]")) markDirty(tg);
  });

  document.addEventListener("change", (e) => {
    const tg = e.target;
    if (tg.matches("[name=difficulty_profile]")) renderMix();
    if (tg.closest(".layer")) layers(document);
    if (tg.closest("[data-verify-sensitive]")) markDirty(tg);
    if (tg.matches("[name=option_correct]")) {
      const form = tg.closest("form"), type = $("[name=type]", form);
      if (tg.checked && type && type.value !== "mcq_multi") {
        $$("[name=option_correct]", form).forEach((c) => { if (c !== tg) c.checked = false; });
      }
    }
    if (tg.matches("[name=case_visibility]")) {
      const card = tg.closest(".case-card");
      card.classList.toggle("is-visible-case", tg.value === "visible");
      card.classList.toggle("is-hidden-case", tg.value !== "visible");
      caseCounts();
    }
  });

  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
  document.addEventListener("htmx:afterSwap", (e) => { init(e.detail.target); });
  document.addEventListener("htmx:afterRequest", (e) => {
    const dlg = e.detail.elt && e.detail.elt.closest && e.detail.elt.closest("dialog[data-close-on-success]");
    const verb = e.detail.requestConfig && e.detail.requestConfig.verb;
    if (dlg && e.detail.successful && verb === "post") dlg.close();
  });
  document.addEventListener("DOMContentLoaded", () => { init(); setInterval(() => countdowns(), 30000); });
})();
