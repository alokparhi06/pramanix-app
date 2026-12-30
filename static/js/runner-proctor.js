/* Proctoring layers for the runner (PRD 7.14). Exposes window.PmxProctor.
 * Layer 1: fullscreen, focus/visibility, blocked copy/paste/shortcuts, second monitor.
 * Layer 2: webcam snapshots, MediaPipe face checks (best-effort), mic level, camera stop -> pause.
 * Layer 3: entire-screen share required; stop -> pause overlay (timer keeps running).
 * hooks: emit(type, detail), upload(blob, kind, detail), pause(reason, detail), resume(), seq(), block(name, on), warn(msg)
 */
(function () {
  "use strict";
  const MP_VER = "0.10.14";
  const MP_BASE = `https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@${MP_VER}`;
  const MP_MODEL = "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite";

  function Proctor(cfg, hooks) {
    this.cfg = cfg; this.p = cfg.profile; this.h = hooks; this.T = cfg.i18n;
    this.away = false; this.cam = null; this.screen = null; this.detector = null;
    this.started = false;
  }

  /* ------------------------------------------------------------ Layer 1 */
  Proctor.prototype.isFullscreen = function () { return !!(document.fullscreenElement || document.webkitFullscreenElement); };
  Proctor.prototype.enterFullscreen = async function () {
    const el = document.documentElement;
    try { await (el.requestFullscreen ? el.requestFullscreen({ navigationUI: "hide" }) : el.webkitRequestFullscreen()); } catch (e) { /* user may refuse */ }
    return this.isFullscreen();
  };
  Proctor.prototype.layer1 = function () {
    const self = this, h = this.h;
    const onFs = () => {
      if (!self.started) return;
      if (!self.isFullscreen()) { h.emit("fullscreen_exit", {}); h.block("fullscreen", true); }
      else h.block("fullscreen", false);
    };
    document.addEventListener("fullscreenchange", onFs);
    document.addEventListener("webkitfullscreenchange", onFs);
    // one focus-loss episode = one event; hidden page => tab_switch, otherwise window_blur
    const lose = (kind) => {
      if (!self.started || self.away) return;
      self.away = true;
      setTimeout(() => h.emit(document.hidden ? "tab_switch" : kind, { hidden: document.hidden }, true), 60);
    };
    const back = () => { if (self.away) { self.away = false; h.focusBack(); } };
    document.addEventListener("visibilitychange", () => (document.hidden ? lose("tab_switch") : back()));
    window.addEventListener("blur", () => lose("window_blur"));
    window.addEventListener("focus", back);

    if (this.p.block_copy_paste) {
      const block = (type, e, detail) => { e.preventDefault(); e.stopPropagation(); h.emit(type, detail || {}); h.warn(self.T.blocked); };
      document.addEventListener("copy", (e) => { if (!e.target.closest || !e.target.closest(".monaco-editor")) block("copy_attempt", e, { action: "copy" }); }, true);
      document.addEventListener("cut", (e) => { if (!e.target.closest || !e.target.closest(".monaco-editor")) block("copy_attempt", e, { action: "cut" }); }, true);
      document.addEventListener("paste", (e) => {
        const len = ((e.clipboardData && e.clipboardData.getData("text")) || "").length;
        block("paste_attempt", e, { length: len, editor: !!(e.target.closest && e.target.closest(".monaco-editor")) });
      }, true);
      document.addEventListener("contextmenu", (e) => block("right_click", e));
      document.addEventListener("dragstart", (e) => e.preventDefault());
    }
    document.addEventListener("keydown", (e) => {
      const k = (e.key || "").toLowerCase(), mod = e.ctrlKey || e.metaKey;
      let what = "";
      if (mod && ["p", "s", "u"].includes(k)) what = { p: "print", s: "save", u: "view_source" }[k];
      else if (mod && e.shiftKey && ["i", "j", "c"].includes(k)) what = "devtools";
      else if (k === "f12") what = "devtools";
      else if (k === "printscreen") what = "print_screen";
      if (what) { e.preventDefault(); e.stopPropagation(); h.emit("shortcut_blocked", { key: what }); h.warn(self.T.blocked); }
    }, true);
    window.addEventListener("beforeprint", () => h.emit("shortcut_blocked", { key: "print" }));
    if (this.p.detect_second_monitor && typeof window.screen.isExtended === "boolean") {
      let reported = false;
      const check = () => { if (window.screen.isExtended && !reported) { reported = true; h.emit("second_monitor", { at: "during" }); h.warn(self.T.second_monitor); } };
      if (window.screen.addEventListener) window.screen.addEventListener("change", check);
      setInterval(check, 15000);
    }
  };

  /* ------------------------------------------------------------ Layer 2 */
  Proctor.prototype.startCamera = async function () {
    const self = this;
    try {
      this.cam = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480, facingMode: "user" }, audio: false });
    } catch (e) { return false; }
    const box = document.querySelector("[data-cam]");
    const v = box.querySelector("video");
    v.srcObject = this.cam; box.hidden = false;
    this.video = v;
    this.cam.getVideoTracks().forEach((t) => {
      t.addEventListener("ended", () => self.cameraLost("ended"));
      t.addEventListener("mute", () => setTimeout(() => { if (t.muted) self.cameraLost("muted"); }, 3000));
    });
    return true;
  };
  Proctor.prototype.cameraLost = function (why) {
    if (this.camLost) return;
    this.camLost = true;
    this.h.pause("camera_stopped", { why: why });
    this.h.block("camera", true);
  };
  Proctor.prototype.restoreCamera = async function () {
    if (this.cam) this.cam.getTracks().forEach((t) => t.stop());
    const ok = await this.startCamera();
    if (ok) { this.camLost = false; this.dark = 0; this.h.block("camera", false); this.h.resume(); }
    return ok;
  };
  Proctor.prototype.frame = function (w, h) {
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    const ctx = c.getContext("2d");
    ctx.drawImage(this.video, 0, 0, w, h);
    return { c, ctx };
  };
  Proctor.prototype.jpeg = async function () {
    // PRC-24: 640x480 JPEG under 50 KB — lower quality until it fits
    if (!this.video || !this.video.videoWidth) return null;
    const { c } = this.frame(640, 480);
    for (const q of [0.7, 0.55, 0.42, 0.32, 0.24]) {
      const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", q));
      if (blob && blob.size <= 50 * 1024) return blob;
    }
    const small = this.frame(480, 360).c;
    return new Promise((r) => small.toBlob(r, "image/jpeg", 0.4));
  };
  Proctor.prototype.snapshot = async function (kind, detail) {
    if (this.camLost) return;
    const blob = await this.jpeg();
    if (blob) this.h.upload(blob, kind || "snapshot", detail || {});
  };
  Proctor.prototype.luminance = function () {
    if (!this.video || !this.video.videoWidth) return 255;
    const { ctx } = this.frame(32, 24);
    const d = ctx.getImageData(0, 0, 32, 24).data;
    let s = 0; for (let i = 0; i < d.length; i += 4) s += (d[i] + d[i + 1] + d[i + 2]) / 3;
    return s / (d.length / 4);
  };
  Proctor.prototype.loadDetector = async function () {
    try {
      const mp = await import(`${MP_BASE}/vision_bundle.mjs`);
      const files = await mp.FilesetResolver.forVisionTasks(`${MP_BASE}/wasm`);
      this.detector = await mp.FaceDetector.createFromOptions(files, {
        baseOptions: { modelAssetPath: MP_MODEL, delegate: "GPU" }, runningMode: "VIDEO", minDetectionConfidence: 0.5 });
    } catch (e) { this.detector = null; /* degrade gracefully: snapshots still run */ }
  };
  Proctor.prototype.faceLoop = function () {
    const self = this;
    let noFaceSince = 0, awaySince = 0, multi = 0, last = {};
    const cool = (k, ms) => { const now = Date.now(); if (last[k] && now - last[k] < ms) return false; last[k] = now; return true; };
    setInterval(() => {
      if (!self.video || !self.video.videoWidth || self.camLost) return;
      // covered camera: very dark frames for ~3 s
      if (self.luminance() < 10) { self.dark = (self.dark || 0) + 1; if (self.dark >= 3) self.cameraLost("covered"); return; }
      self.dark = 0;
      if (!self.detector) return;
      let res;
      try { res = self.detector.detectForVideo(self.video, performance.now()); } catch (e) { return; }
      const faces = (res && res.detections) || [];
      const now = Date.now();
      if (faces.length === 0) {
        noFaceSince = noFaceSince || now;
        if (now - noFaceSince > 5000 && cool("no_face", 30000)) { self.snapshot("no_face", { seconds: Math.round((now - noFaceSince) / 1000) }); self.h.warn(self.T.face_none); }
      } else noFaceSince = 0;
      if (faces.length > 1) { multi += 1; if (multi >= 2 && cool("multiple_faces", 30000)) { self.snapshot("multiple_faces", { faces: faces.length }); self.h.warn(self.T.face_many); } }
      else multi = 0;
      if (faces.length === 1) {
        const k = faces[0].keypoints || [];
        if (k.length >= 3) {
          const eyeMid = (k[0].x + k[1].x) / 2, eyeDist = Math.abs(k[0].x - k[1].x) || 0.001;
          const yaw = Math.abs(k[2].x - eyeMid) / eyeDist;
          if (yaw > 0.65) { awaySince = awaySince || now; if (now - awaySince > 5000 && cool("looking_away", 30000)) self.snapshot("looking_away", { yaw: Math.round(yaw * 100) / 100 }); }
          else awaySince = 0;
        }
      } else awaySince = 0;
    }, 1000);
  };
  Proctor.prototype.micLoop = async function () {
    const self = this;
    try {
      const s = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const an = ctx.createAnalyser(); an.fftSize = 1024;
      ctx.createMediaStreamSource(s).connect(an);
      const buf = new Float32Array(an.fftSize);
      let loudSince = 0, lastFlag = 0;
      setInterval(() => {
        an.getFloatTimeDomainData(buf);
        let sum = 0; for (const v of buf) sum += v * v;
        const rms = Math.sqrt(sum / buf.length);
        const now = Date.now();
        if (rms > 0.05) { loudSince = loudSince || now; if (now - loudSince > 3000 && now - lastFlag > 30000) { lastFlag = now; self.h.emit("voice_detected", { seconds: Math.round((now - loudSince) / 1000) }); } }
        else loudSince = 0;
      }, 250);
    } catch (e) { /* mic denied after consent: nothing recorded */ }
  };
  Proctor.prototype.layer2 = async function () {
    const self = this;
    const ok = await this.startCamera();
    if (!ok) { this.cameraLost("denied"); return; }
    const every = (this.p.snapshot_interval_sec || 45) * 1000;
    setTimeout(() => self.snapshot("snapshot"), 4000);
    setInterval(() => self.snapshot("snapshot"), every);
    if (this.p.face_detection) this.loadDetector();
    this.faceLoop();
    if (this.p.mic_check) this.micLoop();
  };

  /* ------------------------------------------------------------ Layer 3 */
  Proctor.prototype.shareScreen = async function () {
    const self = this;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) return "unsupported";
    let s;
    try { s = await navigator.mediaDevices.getDisplayMedia({ video: { displaySurface: "monitor" }, audio: false }); }
    catch (e) { return "denied"; }
    const track = s.getVideoTracks()[0];
    if ((track.getSettings() || {}).displaySurface !== "monitor") { s.getTracks().forEach((t) => t.stop()); return "wrong"; }
    this.screen = s;
    track.addEventListener("ended", () => { self.screen = null; self.h.pause("screen_share_stopped", {}); self.h.block("screen", true); });
    return "ok";
  };

  Proctor.prototype.needsScreen = function () { return this.p.layer3 && !this.screen; };
  Proctor.prototype.begin = function () {
    this.started = true;
    if (this.p.layer1) this.layer1();
    if (this.p.layer2) this.layer2();
  };
  window.PmxProctor = Proctor;
})();
