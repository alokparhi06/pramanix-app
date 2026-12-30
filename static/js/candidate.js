/* Candidate pages: OTP boxes, live countdowns, consent gating. Vanilla JS. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const lang = document.documentElement.lang || "en";

  /* ---- 6 auto-advancing OTP boxes with paste support ---- */
  function otp() {
    const wrap = $("[data-otp]");
    if (!wrap) return;
    const boxes = $$("input", wrap);
    const form = $("#otp-form");
    const hidden = $("#otp-code");
    const code = () => boxes.map((b) => b.value).join("");
    const sync = () => { hidden.value = code(); };
    const fill = (digits, from) => {
      digits.split("").forEach((d, i) => { if (boxes[from + i]) boxes[from + i].value = d; });
      sync();
      const next = boxes[Math.min(from + digits.length, boxes.length - 1)];
      next.focus();
      if (code().length === boxes.length) setTimeout(() => form.requestSubmit(), 120);
    };
    boxes.forEach((b, i) => {
      b.addEventListener("input", () => {
        const v = b.value.replace(/\D/g, "");
        if (v.length > 1) { fill(v.slice(0, boxes.length - i), i); return; }
        b.value = v;
        sync();
        if (v && i < boxes.length - 1) boxes[i + 1].focus();
        if (code().length === boxes.length) setTimeout(() => form.requestSubmit(), 120);
      });
      b.addEventListener("keydown", (e) => {
        if (e.key === "Backspace" && !b.value && i > 0) { boxes[i - 1].focus(); boxes[i - 1].value = ""; sync(); e.preventDefault(); }
        if (e.key === "ArrowLeft" && i > 0) boxes[i - 1].focus();
        if (e.key === "ArrowRight" && i < boxes.length - 1) boxes[i + 1].focus();
      });
      b.addEventListener("paste", (e) => {
        const t = (e.clipboardData || window.clipboardData).getData("text").replace(/\D/g, "");
        if (t) { e.preventDefault(); fill(t.slice(0, boxes.length), 0); }
      });
      b.addEventListener("focus", () => b.select());
    });
    form.addEventListener("submit", sync);
    if (wrap.classList.contains("is-shake")) { boxes.forEach((b) => { b.value = ""; }); boxes[0].focus(); }
  }

  /* ---- resend cooldown ---- */
  function resend() {
    const btn = $("[data-resend]");
    if (!btn) return;
    let left = parseInt(btn.dataset.wait || "30", 10);
    const label = $("span", btn), base = label.textContent;
    btn.disabled = true;
    const t = setInterval(() => {
      left -= 1;
      label.textContent = left > 0 ? `${base} (${left})` : base;
      if (left <= 0) { btn.disabled = false; clearInterval(t); }
    }, 1000);
  }

  /* ---- live countdowns: <time datetime=iso data-countdown> ---- */
  function fmt(ms) {
    const s = Math.max(0, Math.floor(ms / 1000));
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
    let rtf;
    try { rtf = new Intl.NumberFormat(lang); } catch (e) { rtf = new Intl.NumberFormat("en"); }
    const unit = (v, u) => { try { return new Intl.NumberFormat(lang, { style: "unit", unit: u, unitDisplay: "narrow" }).format(v); } catch (e) { return rtf.format(v) + u[0]; } };
    if (d > 0) return `${unit(d, "day")} ${unit(h, "hour")}`;
    if (h > 0) return `${unit(h, "hour")} ${unit(m, "minute")}`;
    return `${unit(m, "minute")} ${unit(sec, "second")}`;
  }
  function countdowns() {
    const els = $$("[data-countdown]");
    if (!els.length) return;
    const tick = () => els.forEach((el) => {
      const ms = new Date(el.getAttribute("datetime")).getTime() - Date.now();
      if (ms <= 0) { el.textContent = el.dataset.expiredLabel || "—"; el.classList.add("is-expired"); return; }
      el.textContent = fmt(ms);
      el.classList.toggle("is-soon", ms < 6 * 3600 * 1000);
    });
    tick();
    setInterval(tick, 1000);
  }

  /* ---- landing: Start disabled until consent is ticked (TST-02) ---- */
  function consent() {
    $$("[data-consent-form]").forEach((f) => {
      const box = $("[data-consent-box]", f), btn = $("[data-start-btn]", f);
      const sync = () => { btn.disabled = !box.checked; };
      box.addEventListener("change", sync);
      sync();
    });
  }

  document.addEventListener("DOMContentLoaded", () => { otp(); resend(); countdowns(); consent(); });
})();
