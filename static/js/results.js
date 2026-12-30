/* Results page (S60): tabs, meter animation, code highlighting. */
(function () {
  "use strict";
  function ready(fn) { if (document.readyState !== "loading") fn(); else document.addEventListener("DOMContentLoaded", fn); }

  function highlight() {
    if (!window.hljs) return false;
    document.querySelectorAll(".res-code code").forEach(function (el) { window.hljs.highlightElement(el); });
    return true;
  }

  ready(function () {
    var tabs = document.querySelectorAll("[data-res-tab]");
    var panels = document.querySelectorAll("[data-res-panel]");
    if (tabs.length && panels.length) {
      document.body.classList.add("js-tabs");
      var show = function (name, push) {
        var found = false;
        panels.forEach(function (p) {
          var on = p.dataset.resPanel === name;
          p.classList.toggle("is-active", on);
          found = found || on;
        });
        if (!found) return false;
        tabs.forEach(function (t) {
          var on = t.dataset.resTab === name;
          t.classList.toggle("is-active", on);
          t.setAttribute("aria-selected", on ? "true" : "false");
        });
        if (push && history.replaceState) history.replaceState(null, "", "#" + name);
        return true;
      };
      var onClick = function (e) {
        var name = this.dataset.resTab || this.dataset.resGoto;
        if (show(name, true)) {
          e.preventDefault();
          if (this.dataset.resGoto) document.querySelector(".res-tabs").scrollIntoView({ behavior: "smooth" });
        }
      };
      tabs.forEach(function (t) { t.addEventListener("click", onClick); });
      document.querySelectorAll("[data-res-goto]").forEach(function (a) { a.addEventListener("click", onClick); });
      var initial = (location.hash || "").replace("#", "");
      if (initial === "recommendation") initial = "overview";
      if (!show(initial, false)) show("overview", false);
    }

    requestAnimationFrame(function () {
      document.querySelectorAll(".res-bar[data-width]").forEach(function (b) {
        b.style.width = Math.max(0, Math.min(100, parseFloat(b.dataset.width) || 0)) + "%";
      });
    });

    if (!highlight()) window.addEventListener("load", highlight);
  });
})();
