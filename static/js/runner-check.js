/* S56 consent & system check: camera + reference photo, mic level, entire-screen share, displays. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const form = $("[data-check]");
  if (!form) return;
  const T = $("#chk-i18n").dataset;
  const need = { camera: form.dataset.camera === "1", mic: form.dataset.mic === "1", screen: form.dataset.screen === "1", monitor: form.dataset.monitor === "1" };
  const done = { camera: !need.camera, mic: !need.mic, screen: !need.screen, monitor: !need.monitor };
  const startBtn = $("[data-check-start]");
  const step = (name) => $(`[data-step="${name}"]`);
  function setState(name, ok, msg) {
    const s = step(name);
    if (!s) return;
    s.classList.toggle("is-ok", ok === true);
    s.classList.toggle("is-bad", ok === false);
    if (msg !== undefined) $("[data-msg]", s).textContent = msg;
    if (ok === true) done[name] = true;
    if (ok === false) done[name] = false;
    startBtn.disabled = !Object.values(done).every(Boolean);
  }
  startBtn.disabled = !Object.values(done).every(Boolean);

  /* camera + photo (PRC-11) */
  let camStream = null;
  const video = $("[data-video]");
  const takeBtn = $("[data-photo-take]");
  const camBtn = $("[data-cam-start]");
  if (camBtn) camBtn.addEventListener("click", async () => {
    try {
      camStream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: "user" }, audio: false });
      video.srcObject = camStream;
      takeBtn.disabled = false;
      camBtn.hidden = true;
      setState("camera", null, "");
    } catch (e) { setState("camera", false, T.denied); }
  });
  if (takeBtn) takeBtn.addEventListener("click", () => {
    const c = document.createElement("canvas");
    c.width = video.videoWidth || 640; c.height = video.videoHeight || 480;
    c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
    c.toBlob((blob) => {
      const dt = new DataTransfer();
      dt.items.add(new File([blob], "reference.jpg", { type: "image/jpeg" }));
      $("[data-photo-input]").files = dt.files;
      const img = $("[data-photo-preview]");
      img.src = URL.createObjectURL(blob); img.hidden = false; video.hidden = true;
      takeBtn.textContent = T.retake;
      setState("camera", true, T.ok);
    }, "image/jpeg", 0.85);
  });
  if (takeBtn) takeBtn.addEventListener("dblclick", () => { $("[data-photo-preview]").hidden = true; video.hidden = false; });

  /* microphone level (PRC-14) — nothing recorded */
  const micBtn = $("[data-mic-start]");
  if (micBtn) micBtn.addEventListener("click", async () => {
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const an = ctx.createAnalyser(); an.fftSize = 512;
      ctx.createMediaStreamSource(s).connect(an);
      const buf = new Float32Array(an.fftSize);
      const meter = $("[data-level]"), bar = $("span", meter);
      let heard = 0;
      const loop = () => {
        an.getFloatTimeDomainData(buf);
        let sum = 0; for (const v of buf) sum += v * v;
        const lvl = Math.min(100, Math.round(Math.sqrt(sum / buf.length) * 400));
        bar.style.width = lvl + "%"; meter.setAttribute("aria-valuenow", lvl);
        if (lvl > 12) heard += 1;
        if (heard > 15 && !done.mic) { setState("mic", true, T.speak); setTimeout(() => { s.getTracks().forEach((t) => t.stop()); ctx.close(); }, 1500); return; }
        requestAnimationFrame(loop);
      };
      loop();
    } catch (e) { setState("mic", false, T.denied); }
  });

  /* entire-screen share (PRC-16) */
  const scrBtn = $("[data-screen-start]");
  if (scrBtn) scrBtn.addEventListener("click", async () => {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) { setState("screen", false, T.unsupported); return; }
    try {
      const s = await navigator.mediaDevices.getDisplayMedia({ video: { displaySurface: "monitor" }, audio: false });
      const surface = (s.getVideoTracks()[0].getSettings() || {}).displaySurface;
      s.getTracks().forEach((t) => t.stop());
      const ok = surface === "monitor";
      $("[data-screen-ok]").value = ok ? "1" : "0";
      setState("screen", ok, ok ? T.ok : T.wrongSurface);
    } catch (e) { setState("screen", false, T.denied); }
  });

  /* second monitor (PRC-05): Window Management API, else not detectable */
  const monBtn = $("[data-monitor-start]");
  async function checkMonitors() {
    let count = null, detectable = false;
    try {
      if ("getScreenDetails" in window) {
        const d = await window.getScreenDetails();
        count = d.screens.length; detectable = true;
      } else if (typeof window.screen.isExtended === "boolean") {
        count = window.screen.isExtended ? 2 : 1; detectable = true;
      }
    } catch (e) {
      if (typeof window.screen.isExtended === "boolean") { count = window.screen.isExtended ? 2 : 1; detectable = true; }
    }
    $("[data-screens-detectable]").value = detectable ? "1" : "0";
    if (count !== null) $("[data-screen-count]").value = String(count);
    if (!detectable) setState("monitor", true, T.undetectable);
    else if (count > 1) setState("monitor", false, T.multi);
    else setState("monitor", true, T.single);
  }
  if (monBtn) monBtn.addEventListener("click", checkMonitors);
  form.addEventListener("submit", () => { if (camStream) camStream.getTracks().forEach((t) => t.stop()); });
})();
