/* Candidate test runner (S52/S57). Server owns time and rules; this file displays state, saves answers
 * (offline queue + retry), batches proctoring events and drives the Monaco editor for coding questions. */
(function () {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const cfg = JSON.parse($("#runner-config").textContent);
  const T = cfg.i18n, P = cfg.profile;
  const f = (s, v) => String(s).replace(/%\((\w+)\)s/g, (_, k) => (v && k in v ? v[k] : ""));
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : d; } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
  };
  const uid = () => (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
  const QKEY = `pmx-q-${cfg.attempt_id}`, EKEY = `pmx-e-${cfg.attempt_id}`, SKEY = `pmx-s-${cfg.attempt_id}`;

  const S = { key: "", total: 0, seq: 1, q: null, palette: [], deadline: 0, qDeadline: 0, focus: 0, limit: P.max_focus_events,
    dead: false, shownAt: 0, timeMs: {}, blockers: new Set(), editor: null, monacoReady: null, runPoll: null };

  /* ------------------------------------------------------------ API */
  async function api(url, body, method) {
    const opts = { method: method || (body === undefined ? "GET" : "POST"), credentials: "same-origin",
      headers: { "X-CSRFToken": window.pmxCsrf ? window.pmxCsrf() : "", "X-Attempt-Session": S.key, Accept: "application/json" } };
    if (body instanceof FormData) opts.body = body;
    else if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
    let res;
    try { res = await fetch(url, opts); } catch (e) { return { ok: false, status: 0, data: {} }; }
    let data = {};
    try { data = await res.json(); } catch (e) { /* empty */ }
    if (res.status === 409 && data.error === "session_replaced") { replaced(); }
    else if ((data.error === "submitted" || data.error === "time_up") && data.redirect) { leave(data.redirect); }
    else if (res.status === 401) { window.location = cfg.landing_url; }
    return { ok: res.ok, status: res.status, data };
  }
  function leave(url) { if (S.dead) return; S.dead = true; flushTimes(); window.location = url || cfg.done_url; }

  /* ------------------------------------------------------------ blockers (one overlay, priority order) */
  const BLK = {
    replaced: { icon: "monitor", title: T.replaced_title, text: T.replaced_text, btn: T.replaced_btn, act: () => window.location.reload() },
    screen: { icon: "monitor", title: T.screen_title, text: T.screen_text, btn: T.screen_btn, act: shareAgain },
    camera: { icon: "camera", title: T.camera_title, text: T.camera_text, btn: T.camera_btn, act: () => proctor.restoreCamera() },
    fullscreen: { icon: "maximize", title: T.fullscreen_title, text: T.fullscreen_text, btn: T.fullscreen_btn, act: () => proctor.enterFullscreen() },
    begin: { icon: "play", title: T.begin_title, text: T.begin_text, btn: T.begin_btn, act: begin },
  };
  const ORDER = ["replaced", "screen", "camera", "fullscreen", "begin"];
  function block(name, on) {
    if (on) S.blockers.add(name); else S.blockers.delete(name);
    const top = ORDER.find((n) => S.blockers.has(n));
    const el = $("[data-blocker]");
    if (!top) { el.classList.remove("is-on"); $("#runner").removeAttribute("inert"); return; }
    const b = BLK[top];
    $("[data-blk-icon]").innerHTML = `<svg class="icon" width="28" height="28"><use href="#i-${b.icon}"></use></svg>`;
    $("[data-blk-title]").textContent = b.title;
    $("[data-blk-text]").textContent = b.text;
    const btn = $("[data-blk-btn]");
    btn.textContent = b.btn; btn.hidden = !b.act; btn.onclick = b.act;
    el.classList.add("is-on"); $("#runner").setAttribute("inert", "");
    setTimeout(() => btn.focus(), 50);
  }
  function replaced() { S.dead = true; block("replaced", true); }
  function warn(msg) {
    const w = $("[data-warning]");
    w.textContent = msg; w.hidden = false; w.classList.remove("is-in"); void w.offsetWidth; w.classList.add("is-in");
    clearTimeout(S.warnT); S.warnT = setTimeout(() => { w.hidden = true; }, 5000);
  }

  /* ------------------------------------------------------------ events (batched, deduped by id) */
  let evQueue = store.get(EKEY, []);
  function emit(type, detail, urgent) {
    evQueue.push({ id: uid(), type, detail: detail || {}, seq: S.seq, ts: Date.now() });
    store.set(EKEY, evQueue);
    if (urgent) flushEvents();
  }
  let evBusy = false;
  async function flushEvents() {
    if (evBusy || !evQueue.length || S.dead) return;
    evBusy = true;
    const batch = evQueue.slice(0, 50);
    const r = await api(cfg.api.events, { events: batch });
    evBusy = false;
    if (r.ok || (r.status >= 400 && r.status < 500 && r.status !== 429)) {
      const sent = new Set(batch.map((e) => e.id));
      evQueue = evQueue.filter((e) => !sent.has(e.id)); store.set(EKEY, evQueue);
    }
    if (r.ok) {
      S.focus = r.data.focus_events; updateFocus();
      if (r.data.submitted) leave(r.data.redirect);
    }
  }
  function focusBack() {
    if (!P.layer1 || S.dead) return;
    setTimeout(() => { flushEvents(); warn(f(T.focus_warning, { n: Math.min(S.focus + 1, S.limit), t: S.limit })); }, 400);
  }
  function updateFocus() {
    const el = $("[data-focus-label]");
    if (el && P.layer1) el.textContent = `${S.focus} / ${S.limit}`;
  }

  /* ------------------------------------------------------------ proctor wiring */
  const proctor = new window.PmxProctor(cfg, {
    emit, block, warn, focusBack, seq: () => S.seq,
    upload(blob, kind, detail) {
      const fd = new FormData();
      fd.append("file", blob, "s.jpg"); fd.append("kind", kind); fd.append("id", uid());
      fd.append("seq", String(S.seq)); fd.append("ts", String(Date.now())); fd.append("detail", JSON.stringify(detail || {}));
      api(cfg.api.snapshot, fd);
    },
    async pause(reason, detail) { const r = await api(cfg.api.pause, { reason, detail }); if (r.ok) setSave("paused"); },
    async resume() { await api(cfg.api.resume, {}); setSave("saved"); },
  });
  async function shareAgain() {
    const r = await proctor.shareScreen();
    if (r === "ok") { block("screen", false); await api(cfg.api.resume, {}); if (P.layer1 && !proctor.isFullscreen()) block("fullscreen", true); }
    else if (r === "wrong") warn(T.screen_wrong);
  }
  async function begin() {
    if (proctor.needsScreen()) {
      const r = await proctor.shareScreen();
      if (r !== "ok") { if (r === "wrong") warn(T.screen_wrong); block("screen", true); block("begin", false); proctor.begin(); return; }
    }
    if (P.layer1) await proctor.enterFullscreen();
    block("begin", false);
    proctor.begin();
    if (P.layer1 && !proctor.isFullscreen()) block("fullscreen", true);
    $("#q-area").focus();
  }

  /* ------------------------------------------------------------ save state + answer queue (TST-05) */
  function setSave(state) {
    const el = $("[data-save-state]");
    el.className = "save-state" + (state === "saving" ? " is-saving" : state === "saved" ? " is-saved" : state === "offline" ? " is-offline" : "");
    el.textContent = state === "saving" ? T.saving : state === "saved" ? T.saved : state === "offline" ? T.offline : state === "paused" ? T.paused : "";
  }
  let aQueue = store.get(QKEY, {});
  let aBusy = false, retryDelay = 1000;
  function queueAnswer(seq, selected) {
    aQueue[seq] = { seq, selected, time_ms: S.timeMs[seq] || 0, at: Date.now() };
    store.set(QKEY, aQueue);
    setSave("saving");
    flushAnswers();
  }
  async function flushAnswers() {
    if (aBusy || S.dead) return;
    const items = Object.values(aQueue);
    if (!items.length) { setSave("saved"); return; }
    aBusy = true;
    for (const it of items) {
      const r = await api(cfg.api.answer, it);
      if (r.status === 0 || r.status >= 500 || r.status === 429) {
        aBusy = false; setSave("offline");
        setTimeout(flushAnswers, retryDelay); retryDelay = Math.min(retryDelay * 2, 15000); return;
      }
      if (r.status === 423) { aBusy = false; setSave("paused"); setTimeout(flushAnswers, 3000); return; }
      if (aQueue[it.seq] && aQueue[it.seq].at === it.at) delete aQueue[it.seq];
      if (!r.ok && r.data.message && r.data.error !== "session_replaced") warn(r.data.message);
      if (r.ok) { const p = S.palette.find((x) => x.seq === it.seq); if (p) { p.answered = r.data.answered; renderPalette(); } }
    }
    store.set(QKEY, aQueue);
    retryDelay = 1000; aBusy = false;
    if (Object.keys(aQueue).length) flushAnswers(); else setSave("saved");
  }
  window.addEventListener("online", () => { flushAnswers(); flushEvents(); });

  /* ------------------------------------------------------------ time tracking per question */
  function flushTimes() { if (S.shownAt && S.q) { S.timeMs[S.seq] = (S.timeMs[S.seq] || 0) + (performance.now() - S.shownAt); S.shownAt = performance.now(); } }

  /* ------------------------------------------------------------ timer (TST-03) */
  function setRemaining(ms) { S.deadline = performance.now() + ms; }
  function mmss(ms) {
    const s = Math.max(0, Math.ceil(ms / 1000)), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : String(m).padStart(2, "0")) + ":" + String(x).padStart(2, "0");
  }
  let finishing = false;
  function tick() {
    const left = S.deadline - performance.now();
    $("[data-timer-text]").textContent = mmss(left);
    const t = $("[data-timer]");
    if (left < 300000 && !t.classList.contains("is-low")) { t.classList.add("is-low"); warn(T.time_low); }
    if (left <= 0 && !finishing && !S.dead) { finishing = true; warn(T.time_up); setTimeout(syncNow, 3500); }
    const qt = $("[data-qtimer]");
    if (S.qDeadline) {
      const ql = S.qDeadline - performance.now();
      qt.hidden = false; $("span", qt).textContent = mmss(ql);
      qt.classList.toggle("is-low", ql < 15000);
      if (ql <= 0) { S.qDeadline = 0; questionTimeUp(); }
    } else qt.hidden = true;
  }
  async function syncNow() {
    const r = await api(cfg.api.sync);
    if (!r.ok) return;
    if (r.data.status !== "in_progress") { leave(r.data.redirect); return; }
    setRemaining(r.data.remaining_ms); finishing = false;
    S.focus = r.data.focus_events; updateFocus();
  }
  async function questionTimeUp() {
    warn(T.question_time_up);
    flushAnswers();
    if (S.seq < S.total) setTimeout(() => go(S.seq + 1, true), 600);
    else { const p = S.palette.find((x) => x.seq === S.seq); if (p) p.locked = true; render(S.q); }
  }

  /* ------------------------------------------------------------ palette + navigation (TST-04, PRC-09) */
  function renderPalette() {
    const host = $("[data-palette]");
    host.innerHTML = "";
    S.palette.forEach((p) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "pal-btn"; b.textContent = p.seq; b.setAttribute("role", "listitem");
      if (p.answered) b.classList.add("is-answered");
      if (p.marked) b.classList.add("is-marked");
      if (p.seq === S.seq) { b.classList.add("is-current"); b.setAttribute("aria-current", "step"); }
      if (p.section === "coding") b.classList.add("is-code");
      b.setAttribute("aria-label", `${p.seq}${p.answered ? " ✓" : ""}${p.marked ? " ⚑" : ""}`);
      if (P.no_back) b.disabled = true;
      b.addEventListener("click", () => go(p.seq));
      host.appendChild(b);
    });
    const answered = S.palette.filter((p) => p.answered).length;
    $("[data-answered-count]").textContent = `${answered}/${S.total}`;
    $("[data-progress-bar]").style.width = `${(answered / Math.max(1, S.total)) * 100}%`;
  }
  let navBusy = false;
  async function go(seq, auto) {
    if (navBusy || S.dead || seq < 1 || seq > S.total) return;
    navBusy = true;
    flushTimes();
    await saveDraftNow();
    const dir = seq >= S.seq ? 1 : -1;
    const r = await api(cfg.api.goto, { seq });
    navBusy = false;
    if (!r.ok) {
      if (r.data.error === "question_locked" && seq < S.total && (auto || P.no_back)) return go(seq + 1, true);
      if (r.data.message && r.data.error !== "session_replaced") warn(r.data.message);
      return;
    }
    S.palette = r.data.palette; setRemaining(r.data.remaining_ms);
    S.seq = seq; store.set(SKEY + "-seq", seq);
    render(r.data.question, dir);
  }

  function render(q, dir) {
    S.q = q; S.shownAt = performance.now();
    S.qDeadline = q.question_remaining_ms != null ? performance.now() + q.question_remaining_ms : 0;
    const area = $("#q-area");
    const body = $("[data-body]");
    body.classList.toggle("is-coding", q.section === "coding");
    area.innerHTML = "";
    if (q.section === "coding") renderCoding(area, q);
    else renderChoice(area, q);
    const card = $(".q-card", area);
    if (card) { card.classList.add("is-entering"); card.style.setProperty("--dir", dir || 1); }
    $("[data-progress-label]").textContent = f(T.question_of, { n: q.seq, t: S.total });
    const mark = $("[data-mark]");
    mark.setAttribute("aria-pressed", q.marked ? "true" : "false");
    mark.classList.toggle("is-on", !!q.marked);
    $("span", mark).textContent = q.marked ? T.unmark : T.mark;
    mark.hidden = P.no_back;
    $("[data-prev]").hidden = P.no_back;
    $("[data-prev]").disabled = q.seq <= 1;
    const next = $("[data-next]");
    $("span", next).textContent = q.seq >= S.total ? T.finish : T.next;
    renderPalette();
    area.focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function renderChoice(area, q) {
    const card = document.createElement("article");
    card.className = "q-card";
    card.lang = cfg.content_lang; card.dir = cfg.content_dir;
    card.innerHTML = `<div class="q-meta"><span class="badge badge-neutral">${q.seq} / ${S.total}</span>${q.multi ? `<span class="xs subtle">✓✓</span>` : ""}</div><div class="q-text"></div><div class="q-options" role="${q.multi ? "group" : "radiogroup"}"></div>`;
    $(".q-text", card).innerHTML = q.text_html;
    const box = $(".q-options", card);
    box.setAttribute("aria-label", f(T.question_of, { n: q.seq, t: S.total }));
    const selected = new Set(q.selected || []);
    const pend = aQueue[q.seq]; if (pend) { selected.clear(); pend.selected.forEach((s) => selected.add(s)); }
    q.options.forEach((o, i) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "option"; b.dataset.id = o.id;
      b.setAttribute("role", q.multi ? "checkbox" : "radio");
      b.innerHTML = `<span class="option-key">${String.fromCharCode(65 + i)}</span><span class="option-text"></span>`;
      $(".option-text", b).innerHTML = o.html;
      const sync = () => { const on = selected.has(o.id); b.classList.toggle("is-selected", on); b.setAttribute("aria-checked", on ? "true" : "false"); };
      sync();
      if (q.locked) b.disabled = true;
      b.addEventListener("click", () => {
        if (q.locked) { warn(T.locked); return; }
        if (q.multi) { if (selected.has(o.id)) selected.delete(o.id); else selected.add(o.id); }
        else { const was = selected.has(o.id); selected.clear(); if (!was) selected.add(o.id); }
        $$(".option", box).forEach((x) => { const on = selected.has(x.dataset.id); x.classList.toggle("is-selected", on); x.setAttribute("aria-checked", on ? "true" : "false"); });
        flushTimes();
        queueAnswer(q.seq, Array.from(selected));
      });
      box.appendChild(b);
    });
    if (q.locked) { const n = document.createElement("p"); n.className = "alert alert-info"; n.textContent = T.locked; card.appendChild(n); }
    area.appendChild(card);
  }

  /* keyboard: 1..9 / A..I choose, arrows navigate */
  document.addEventListener("keydown", (e) => {
    if (S.dead || S.blockers.size || !S.q || S.q.section === "coding") return;
    if (e.target.closest && e.target.closest("input, textarea, select, .monaco-editor")) return;
    const k = e.key.toLowerCase();
    let idx = -1;
    if (/^[1-9]$/.test(k)) idx = parseInt(k, 10) - 1;
    else if (/^[a-i]$/.test(k) && !e.ctrlKey && !e.metaKey) idx = k.charCodeAt(0) - 97;
    if (idx >= 0) { const o = $$(".q-options .option")[idx]; if (o) { o.click(); e.preventDefault(); } }
    if (k === "arrowright" && e.altKey) $("[data-next]").click();
    if (k === "arrowleft" && e.altKey && !P.no_back) $("[data-prev]").click();
  });

  $("[data-prev]").addEventListener("click", () => go(S.seq - 1));
  $("[data-next]").addEventListener("click", () => { if (S.seq >= S.total) openSubmit(); else go(S.seq + 1); });
  $("[data-mark]").addEventListener("click", async () => {
    if (!S.q) return;
    const marked = !S.q.marked;
    const r = await api(cfg.api.mark, { seq: S.q.seq, marked });
    if (r.ok) { S.q.marked = marked; const p = S.palette.find((x) => x.seq === S.q.seq); if (p) p.marked = marked; render(S.q, 0); }
  });

  /* ------------------------------------------------------------ submit (TST-04) */
  function openSubmit() {
    const un = S.palette.filter((p) => !p.answered).length, mk = S.palette.filter((p) => p.marked).length;
    $("[data-submit-summary]").textContent = (un ? f(T.unanswered, { n: un }) : T.all_answered) + (mk ? " " + f(T.marked_count, { n: mk }) : "");
    $("#submit-modal").showModal();
  }
  $("[data-submit-open]").addEventListener("click", openSubmit);
  $("[data-submit-confirm]").addEventListener("click", async (e) => {
    e.currentTarget.classList.add("is-loading");
    await saveDraftNow();
    await flushAnswers();
    await flushEvents();
    const r = await api(cfg.api.submit, {});
    if (r.ok) leave(r.data.redirect);
    else { e.currentTarget.classList.remove("is-loading"); warn(r.data.message || T.error); }
  });

  /* ------------------------------------------------------------ coding (S57) */
  function loadMonaco() {
    if (S.monacoReady) return S.monacoReady;
    S.monacoReady = new Promise((resolve, reject) => {
      const wait = (n) => {
        if (window.require && window.require.config) {
          window.require.config({ paths: { vs: "https://cdnjs.cloudflare.com/ajax/libs/monaco-editor/0.52.2/min/vs" } });
          window.require(["vs/editor/editor.main"], () => resolve(window.monaco), reject);
        } else if (n > 100) reject(new Error("monaco"));
        else setTimeout(() => wait(n + 1), 100);
      };
      wait(0);
    });
    return S.monacoReady;
  }
  const monacoTheme = () => (document.documentElement.dataset.theme === "dark" ? "vs-dark" : "vs");
  new MutationObserver(() => { if (window.monaco) window.monaco.editor.setTheme(monacoTheme()); })
    .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  function renderCoding(area, q) {
    const frag = $("#tpl-coding").content.cloneNode(true);
    const prob = $("[data-problem]", frag);
    prob.lang = cfg.content_lang; prob.dir = cfg.content_dir;
    let html = `<div class="q-meta"><span class="badge badge-accent">${q.seq} / ${S.total}</span><span class="xs subtle">${q.points} pts · ${q.time_limit_ms} ms · ${q.memory_mb} MB</span></div>`;
    html += `<h2 class="code-title"></h2><div class="q-text">${q.text_html}</div>`;
    if (q.input_format_html) html += `<h4>⇢</h4><div class="small">${q.input_format_html}</div>`;
    if (q.output_format_html) html += `<h4>⇠</h4><div class="small">${q.output_format_html}</div>`;
    if (q.constraints_html) html += `<div class="small subtle">${q.constraints_html}</div>`;
    prob.innerHTML = html;
    $(".code-title", prob).textContent = q.title || "";
    (q.examples || []).forEach((ex, i) => {
      const d = document.createElement("div"); d.className = "code-example";
      d.innerHTML = `<div class="xs subtle"></div><pre class="mono"></pre><div class="xs subtle"></div><pre class="mono"></pre>`;
      const parts = d.children;
      parts[0].textContent = f(T.case, { n: i + 1 }) + " · " + T.input; parts[1].textContent = ex.input;
      parts[2].textContent = T.expected; parts[3].textContent = ex.output;
      prob.appendChild(d);
    });
    area.appendChild(frag);
    const sel = $("[data-lang]", area);
    q.languages.forEach((l) => { const o = document.createElement("option"); o.value = l.code; o.textContent = l.label; sel.appendChild(o); });
    const local = store.get(`pmx-code-${cfg.attempt_id}-${q.seq}`, null);
    const draft = (local && (!q.draft || local.at > Date.parse(q.draft.saved_at || 0)) ? local : q.draft) || null;
    let lang = (draft && q.languages.some((l) => l.code === draft.language)) ? draft.language : q.languages[0].code;
    sel.value = lang;
    const sources = {}; if (draft) sources[lang] = draft.source;
    const starter = (l) => (sources[l] != null ? sources[l] : (q.starter[l] || ""));
    updateCodeMeta(q);
    showSubmission(q.submission);
    const locked = q.locked;
    loadMonaco().then((monaco) => {
      if (!S.q || S.q.seq !== q.seq) return;
      const host = $("[data-monaco]", area); host.innerHTML = "";
      const mid = (c) => q.languages.find((l) => l.code === c).monaco;
      const ed = monaco.editor.create(host, { value: starter(lang), language: mid(lang), theme: monacoTheme(), automaticLayout: true,
        minimap: { enabled: false }, fontSize: 14, fontFamily: "JetBrains Mono, Consolas, monospace", readOnly: locked,
        scrollBeyondLastLine: false, contextmenu: false, tabSize: 4 });
      S.editor = ed;
      ed.onDidPaste(() => { /* paste is blocked earlier at the document level */ });
      ed.onDidChangeModelContent((e) => {
        e.changes.forEach((c) => { if (c.text && c.text.length > 200) emit("large_insert", { chars: c.text.length }); });
        sources[lang] = ed.getValue();
        store.set(`pmx-code-${cfg.attempt_id}-${q.seq}`, { language: lang, source: sources[lang], at: Date.now() });
        clearTimeout(S.draftT); S.draftT = setTimeout(saveDraftNow, 1200);
        $("[data-draft-state]", area).textContent = T.saving;
      });
      sel.onchange = () => {
        sources[lang] = ed.getValue(); lang = sel.value;
        monaco.editor.setModelLanguage(ed.getModel(), mid(lang)); ed.setValue(starter(lang));
      };
      $("[data-reset]", area).onclick = () => { if (window.confirm(T.reset_code)) { delete sources[lang]; ed.setValue(q.starter[lang] || ""); } };
      S.codeLang = () => lang;
    }).catch(() => { const host = $("[data-monaco]", area); host.innerHTML = `<p class="alert alert-danger"></p>`; $("p", host).textContent = T.editor_failed; });
    $("[data-run]", area).onclick = () => runCode(q);
    $("[data-code-submit]", area).onclick = () => submitCode(q);
    if (locked) { $("[data-run]", area).disabled = true; $("[data-code-submit]", area).disabled = true; }
  }
  function codeNow() { return S.editor ? { language: S.codeLang(), source: S.editor.getValue() } : null; }
  async function saveDraftNow() {
    clearTimeout(S.draftT);
    if (!S.q || S.q.section !== "coding" || !S.editor || S.q.locked) return;
    const c = codeNow();
    const r = await api(cfg.api.code_draft, { seq: S.q.seq, ...c });
    const el = $("[data-draft-state]"); if (el) el.textContent = r.ok ? T.draft_saved : "";
  }
  function updateCodeMeta(q) {
    $("[data-runs-left]").textContent = f(T.runs_left, { n: q.runs_left });
    $("[data-submits-left]").textContent = f(T.submits_left, { n: q.submits_left });
    $("[data-run]").disabled = q.runs_left <= 0 || q.locked;
    $("[data-code-submit]").disabled = q.submits_left <= 0 || q.locked;
  }
  function showSubmission(sub) {
    const el = $("[data-submission-state]");
    if (!el) return;
    if (!sub) { el.innerHTML = ""; return; }
    let cls = "alert alert-info", text = T.grading;
    if (sub.status === "graded") { cls = sub.passed === sub.total ? "alert alert-success" : "alert alert-warning"; text = sub.compile_error ? T.compile_error : f(T.graded, { p: sub.passed, t: sub.total }); }
    else if (sub.status === "pending_regrade" || sub.status === "error") text = T.pending_regrade;
    el.innerHTML = `<div class="${cls}"><span></span></div>`; $("span", el).textContent = text;
    const p = S.palette.find((x) => x.seq === S.q.seq); if (p && !p.answered) { p.answered = true; renderPalette(); }
  }
  function showRun(job) {
    const out = $("[data-run-output]"); if (!out) return;
    const btn = $("[data-run]"); btn.classList.remove("is-loading"); $("span", btn).textContent = T.run;
    out.innerHTML = "";
    if (job.status === "error") { out.innerHTML = `<p class="alert alert-danger"></p>`; $("p", out).textContent = job.message || T.error; return; }
    if (job.compile_output) { const pre = document.createElement("pre"); pre.className = "code-compile"; pre.textContent = job.compile_output; out.appendChild(pre); }
    (job.cases || []).forEach((c) => {
      const d = document.createElement("details"); d.className = "case-row-wrap"; if (!c.passed) d.open = true;
      d.innerHTML = `<summary class="case-row ${c.passed ? "is-pass" : "is-fail"}"><strong></strong><span class="grow"></span><span class="xs subtle"></span></summary><div class="case-io"><div><div class="xs subtle"></div><pre></pre></div><div><div class="xs subtle"></div><pre></pre></div><div><div class="xs subtle"></div><pre></pre></div></div>`;
      $("strong", d).textContent = f(T.case, { n: c.n }); $(".grow", d).textContent = c.passed ? T.passed : (c.status || "").replace(/_/g, " ");
      $("summary .xs", d).textContent = c.time_ms != null ? `${c.time_ms} ms` : "";
      const io = $$(".case-io > div", d);
      [[T.input, c.input], [T.expected, c.expected], [T.output, c.stdout]].forEach(([l, v], i) => { io[i].children[0].textContent = l; io[i].children[1].textContent = v || ""; });
      out.appendChild(d);
    });
  }
  async function runCode(q) {
    const c = codeNow(); if (!c) return;
    const btn = $("[data-run]"); btn.classList.add("is-loading"); $("span", btn).textContent = T.running;
    const r = await api(cfg.api.code_run, { seq: q.seq, ...c });
    if (!r.ok) { btn.classList.remove("is-loading"); $("span", btn).textContent = T.run; warn(r.data.message || T.error); return; }
    q.runs_left = r.data.runs_left; updateCodeMeta(q);
    pollRun(r.data.run_id, 0);
  }
  function pollRun(id, n) {
    clearTimeout(S.runPoll);
    S.pendingRun = id;
    S.runPoll = setTimeout(async () => {
      if (S.pendingRun !== id) return;
      const r = await api(cfg.api.code_run_result.replace("RUNID", id));
      if (r.ok && (r.data.status === "done" || r.data.status === "error")) { S.pendingRun = null; showRun(r.data); }
      else if (n < 40) pollRun(id, n + 1);
    }, n === 0 ? 700 : 1500);
  }
  async function submitCode(q) {
    const c = codeNow(); if (!c) return;
    const btn = $("[data-code-submit]"); btn.classList.add("is-loading");
    const key = uid();
    const r = await api(cfg.api.code_submit, { seq: q.seq, idempotency_key: key, ...c });
    btn.classList.remove("is-loading");
    if (!r.ok) { warn(r.data.message || T.error); return; }
    q.submits_left = r.data.submits_left; updateCodeMeta(q);
    showSubmission(r.data.submission);
    pollSubmission(q.seq, 0);
  }
  function pollSubmission(seq, n) {
    setTimeout(async () => {
      if (!S.q || S.q.seq !== seq) return;
      const r = await api(`${cfg.api.code_submission}?seq=${seq}`);
      if (!r.ok) return;
      showSubmission(r.data.submission);
      const st = r.data.submission && r.data.submission.status;
      if ((st === "queued" || st === "running") && n < 40) pollSubmission(seq, n + 1);
    }, n === 0 ? 900 : 2000);
  }

  /* websocket push (COD-10) with polling fallback above */
  function connectWs(n) {
    try {
      const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + cfg.ws_path);
      ws.onmessage = (m) => {
        let d; try { d = JSON.parse(m.data); } catch (e) { return; }
        if (d.kind === "run" && d.run_id === S.pendingRun) { S.pendingRun = null; showRun(d); }
        if (d.kind === "submission" && S.q && d.seq === S.q.seq) showSubmission(d);
      };
      ws.onclose = () => { if (!S.dead && n < 5) setTimeout(() => connectWs(n + 1), 3000 * (n + 1)); };
      setInterval(() => { if (ws.readyState === 1) ws.send('{"type":"ping"}'); }, 25000);
    } catch (e) { /* polling only */ }
  }

  /* ------------------------------------------------------------ boot */
  async function boot() {
    const prev = (() => { try { return sessionStorage.getItem(SKEY) || ""; } catch (e) { return ""; } })();
    let screens = null, detectable = typeof window.screen.isExtended === "boolean";
    if (detectable) screens = window.screen.isExtended ? 2 : 1;
    const fp = [navigator.userAgent, screen.width + "x" + screen.height, Intl.DateTimeFormat().resolvedOptions().timeZone, navigator.language].join("|");
    const r = await api(cfg.api.session, { prev_key: prev, fingerprint: fp.slice(0, 120), screen_count: screens, screens_detectable: detectable });
    if (!r.ok) { if (r.data.redirect) leave(r.data.redirect); else warn(T.error); return; }
    S.key = r.data.session_key;
    try { sessionStorage.setItem(SKEY, S.key); } catch (e) { /* ignore */ }
    S.total = r.data.total; S.palette = r.data.palette; S.focus = r.data.focus_events; S.limit = r.data.focus_limit;
    setRemaining(r.data.remaining_ms); updateFocus();
    if (P.no_back) { $("[data-palette]").closest(".card").hidden = true; $("[data-body]").classList.add("is-noback"); }
    $("[data-monitor-panel]").hidden = !(P.layer1 || P.layer2 || P.layer3);
    setInterval(tick, 250); tick();
    setInterval(syncNow, 30000);
    setInterval(flushEvents, 4000);
    setInterval(() => { if (Object.keys(aQueue).length) flushAnswers(); }, 5000);
    $("#runner").setAttribute("aria-busy", "false");
    await go(r.data.current_seq || 1, true);
    flushAnswers(); flushEvents();
    connectWs(0);
    if (r.data.paused) block(r.data.paused_reason === "screen_share_stopped" ? "screen" : "camera", true);
    if (P.layer1 || P.layer3) block("begin", true); else proctor.begin();
    window.addEventListener("beforeunload", () => { flushTimes(); });
    document.addEventListener("visibilitychange", () => { if (!document.hidden) syncNow(); });
  }
  boot();
})();
