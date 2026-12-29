(function () {
  "use strict";

  var CFG = window.KICK_CLIPS_CONFIG || {};
  var API = (CFG.apiBase || "").replace(/\/+$/, "");
  var REPO = CFG.repo || "ayoubabdelhak/kick-clips";
  var WF = CFG.workflow || "clips.yml";
  var BRANCH = CFG.branch || "main";

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  var el = {
    form: $("#form"),
    vod: $("#vod"),
    hint: $("#vodHint"),
    ytNote: $("#ytNote"),
    paste: $("#pasteBtn"),
    reel: $("#reelToggle"),
    camWrap: $("#camWrap"),
    camBox: $("#camBox"),
    wm: $("#wm"),
    wmAuto: $("#wmAuto"),
    go: $("#goBtn"),
    goTxt: $("#goBtn span"),
    layout: $(".layout"),
    progress: $("#progress"),
    pTitle: $("#pTitle"),
    elapsed: $("#elapsed"),
    pNote: $("#pNote"),
    steps: $("#steps"),
    runLink: $("#runLink"),
    cancel: $("#cancelBtn"),
    results: $("#results"),
    clips: $("#clips"),
    rMeta: $("#rMeta"),
    again: $("#againBtn"),
    phone: $("#phoneScreen"),
    pvWm: $("#pvWm"),
    sheet: $("#sheetBack"),
    sheetClose: $("#sheetClose"),
    toast: $("#toast")
  };

  var LS_REQ = "kickclips.request.v1";
  var LS_FORM = "kickclips.form.v1";
  var STEPS = ["queued", "setup", "work", "publish"];

  var S = { id: null, startedAt: 0, tick: null, poll: null, payload: null, done: false, chatAvailable: false };

  /* ---------------- helpers ---------------- */

  function toast(msg, ms) {
    el.toast.textContent = msg;
    el.toast.hidden = false;
    clearTimeout(el.toast._t);
    el.toast._t = setTimeout(function () { el.toast.hidden = true; }, ms || 3200);
  }

  function radio(name) {
    var r = el.form.querySelector('input[name="' + name + '"]:checked');
    return r ? r.value : null;
  }

  function pad2(n) { return (n < 10 ? "0" : "") + n; }

  function clock(sec) {
    sec = Math.max(0, Math.floor(sec));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    return h > 0 ? h + ":" + pad2(m) + ":" + pad2(s) : m + ":" + pad2(s);
  }

  var YT_ID = /^[A-Za-z0-9_-]{11}$/;

  function parseVideo(raw) {
    if (!raw) return null;
    var s = String(raw).trim();

    // ---- Kick ----
    var m = s.match(/^(?:https?:\/\/)?(?:www\.)?kick\.com\/([A-Za-z0-9_.\-]{2,})\/videos\/([0-9a-fA-F\-]{8,})/i);
    if (!m) {
      // الرابط اللي كيكون فالبحبوحة فوق ملي كتشوف الفود: kick.com/<channel>?video=<id>
      m = s.match(/^(?:https?:\/\/)?(?:www\.)?kick\.com\/([A-Za-z0-9_.\-]{2,})\/?(?:[?#][^#]*?)?\bvideo=([0-9a-fA-F\-]{8,})/i);
    }
    if (m) {
      return {
        platform: "kick",
        channel: m[1],
        id: m[2],
        url: "https://kick.com/" + m[1] + "/videos/" + m[2]
      };
    }

    // ---- YouTube ----
    // watch?v=، shorts/، live/، embed/، youtu.be/ — وكنقبلو حتى رابط فيه &t= ولا &list=
    var y = s.match(/(?:youtube\.com\/(?:watch\?(?:[^#]*&)?v=|shorts\/|live\/|embed\/)|youtu\.be\/)([A-Za-z0-9_-]{11})/i);
    if (y && YT_ID.test(y[1])) {
      return {
        platform: "youtube",
        channel: "",
        id: y[1],
        url: "https://www.youtube.com/watch?v=" + y[1]
      };
    }
    return null;
  }

  /* ---------------- form + preview ---------------- */

  function checkVod(quiet) {
    var v = parseVideo(el.vod.value);
    if (!el.vod.value.trim()) {
      el.hint.className = "hint";
      el.hint.innerHTML = 'حل الفود فـ كِيك ولا الفيديو فـ يوتيوب، وانسخ الرابط. مثلاً <code dir="ltr">kick.com/…</code> ولا <code dir="ltr">youtube.com/watch?v=…</code>';
      syncPlatformUi(null);
      return null;
    }
    if (!v) {
      el.hint.className = "hint bad";
      el.hint.textContent = "هاد الرابط ماشي ديال فود فـ كِيك ولا فيديو فـ يوتيوب. خاصو يكون بحال kick.com/اسم_القناة/videos/… ولا youtube.com/watch?v=…";
      syncPlatformUi(null);
      return null;
    }
    el.hint.className = "hint good";
    el.hint.textContent = v.platform === "youtube"
      ? "رابط يوتيوب صحيح · التحليل على الصوت بوحدو (ما كاينش شات)"
      : "رابط صحيح · القناة: " + v.channel;
    syncPlatformUi(v);
    syncPreview(v);
    return v;
  }

  // يوتيوب: ما كاينش كام ولا شات، لهذا كنحيدو اختيار الكام وكنبينو ملاحظة.
  var lastPlatform = null;
  function syncPlatformUi(v) {
    var yt = !!(v && v.platform === "youtube");
    if (el.ytNote) el.ytNote.hidden = !yt;
    if (yt) {
      if (lastPlatform !== "youtube") setRadio("cam", "none");
    } else if (v && v.platform === "kick" && lastPlatform === "youtube") {
      if (radio("cam") === "none") setRadio("cam", "top");
    }
    lastPlatform = v ? v.platform : lastPlatform;
    syncCam();
  }

  function syncPreview(v) {
    var pv = v || parseVideo(el.vod.value);
    var ch = (pv && pv.channel) || "channel";
    var custom = el.wm.value.trim();
    var txt = custom || "@" + ch;
    el.pvWm.textContent = txt;
    el.wmAuto.textContent = (pv && pv.platform === "youtube") ? "اسم القناة فـ يوتيوب" : "@" + ch;
  }

  function syncCam() {
    var cam = radio("cam") || "top";
    var on = el.reel.getAttribute("aria-checked") === "true";
    var yt = lastPlatform === "youtube";
    el.camWrap.hidden = !on || yt;
    el.phone.setAttribute("data-cam", (on && !yt) ? cam : "none");
  }

  el.reel.addEventListener("click", function () {
    var on = el.reel.getAttribute("aria-checked") === "true";
    el.reel.setAttribute("aria-checked", String(!on));
    syncCam();
  });

  el.vod.addEventListener("input", function () { checkVod(true); saveForm(); });
  el.wm.addEventListener("input", function () { syncPreview(parseVideo(el.vod.value)); saveForm(); });
  el.camBox.addEventListener("input", saveForm);

  $$('input[name="cam"]').forEach(function (r) { r.addEventListener("change", syncCam); });
  $$('input[name="clips"], input[name="len"], input[name="quality"]').forEach(function (r) {
    r.addEventListener("change", saveForm);
  });

  el.paste.addEventListener("click", function () {
    if (!navigator.clipboard || !navigator.clipboard.readText) {
      el.vod.focus();
      toast("انسخ الرابط بيدك وحطو هنا");
      return;
    }
    navigator.clipboard.readText().then(function (txt) {
      if (!txt) { el.vod.focus(); return; }
      el.vod.value = txt.trim();
      var v = checkVod();
      if (v) el.vod.blur();
    }).catch(function () {
      el.vod.focus();
      toast("المتصفح ما خلاناش نقراو الكليب بورد. الصق بيدك.");
    });
  });

  function saveForm() {
    try {
      localStorage.setItem(LS_FORM, JSON.stringify({
        vod: el.vod.value,
        clips: radio("clips"),
        len: radio("len"),
        quality: radio("quality"),
        cam: radio("cam"),
        reel: el.reel.getAttribute("aria-checked") === "true",
        camBox: el.camBox.value,
        wm: el.wm.value
      }));
    } catch (e) {}
  }

  function loadForm() {
    var d;
    try { d = JSON.parse(localStorage.getItem(LS_FORM) || "null"); } catch (e) { d = null; }
    if (!d) return;
    if (d.vod) el.vod.value = d.vod;
    if (d.clips) setRadio("clips", d.clips);
    if (d.len) setRadio("len", d.len);
    if (d.quality) setRadio("quality", d.quality);
    if (d.cam) setRadio("cam", d.cam);
    if (d.camBox) el.camBox.value = d.camBox;
    if (d.wm) el.wm.value = d.wm;
    if (typeof d.reel === "boolean") el.reel.setAttribute("aria-checked", String(d.reel));
    checkVod(true);
    syncCam();
  }

  function setRadio(name, val) {
    var r = el.form.querySelector('input[name="' + name + '"][value="' + val + '"]');
    if (r) r.checked = true;
  }

  /* ---------------- sheet ---------------- */

  function openSheet() {
    $("#sheetGo").href = "https://github.com/" + REPO + "/actions/workflows/" + WF;
    el.sheet.hidden = false;
  }
  el.sheetClose.addEventListener("click", function () { el.sheet.hidden = true; });
  el.sheet.addEventListener("click", function (e) { if (e.target === el.sheet) el.sheet.hidden = true; });

  /* ---------------- submit ---------------- */

  el.form.addEventListener("submit", function (e) {
    e.preventDefault();
    var v = parseVideo(el.vod.value);
    if (!v) {
      checkVod();
      el.vod.focus();
      return;
    }
    if (!API) { openSheet(); return; }

    var payload = {
      vod_url: v.url,
      platform: v.platform,
      clips: Number(radio("clips") || 5),
      clip_len: Number(radio("len") || 60),
      reel: el.reel.getAttribute("aria-checked") === "true",
      cam: radio("cam") || "top",
      cam_box: (el.camBox.value.trim() || "0.80,0.02,0.19,0.25"),
      quality: radio("quality") || "480p",
      watermark: el.wm.value.trim()
    };
    saveForm();
    start(payload);
  });

  function start(payload) {
    el.go.disabled = true;
    el.goTxt.textContent = "كنبداو…";
    fetch(API + "/run", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (!r.ok || !d.request_id) throw new Error(d.error || ("HTTP " + r.status));
        return d;
      });
    }).then(function (d) {
      begin(d.request_id, payload);
    }).catch(function (err) {
      el.go.disabled = false;
      el.goTxt.textContent = "صايب الكليبات";
      toast("ما قدرناش نبداو: " + (err.message || "مشكل فالاتصال"));
    });
  }

  /* ---------------- tracking ---------------- */

  function begin(id, payload) {
    S.id = id;
    S.payload = payload || null;
    S.startedAt = Date.now();
    S.done = false;
    try {
      localStorage.setItem(LS_REQ, JSON.stringify({ id: id, at: S.startedAt, payload: payload || null }));
    } catch (e) {}

    el.layout.hidden = true;
    el.results.hidden = true;
    el.progress.hidden = false;
    el.go.disabled = false;
    el.goTxt.textContent = "صايب الكليبات";

    setStep("queued");
    el.pTitle.textContent = "خدامين عليها…";
    el.pNote.textContent = "أطول خطوة هي تحليل الصوت على طول الفود. متوسط الوقت 10 دقايق على فود 6 سوايع.";
    el.runLink.hidden = true;

    clearInterval(S.tick);
    S.tick = setInterval(function () {
      el.elapsed.textContent = clock((Date.now() - S.startedAt) / 1000);
    }, 1000);
    el.elapsed.textContent = "0:00";

    poll();
    window.scrollTo({ top: el.progress.offsetTop - 20, behavior: "smooth" });
  }

  function stopTracking() {
    clearInterval(S.tick);
    clearTimeout(S.poll);
    S.tick = S.poll = null;
  }

  function setStep(step, allDone) {
    var idx = STEPS.indexOf(step);
    STEPS.forEach(function (s, i) {
      var li = el.steps.querySelector('[data-step="' + s + '"]');
      if (!li) return;
      li.className = "";
      if (allDone || i < idx) li.classList.add("done");
      else if (i === idx) li.classList.add("active");
    });
  }

  function poll() {
    if (!S.id) return;
    fetch(API + "/status?id=" + encodeURIComponent(S.id), { cache: "no-store" })
      .then(function (r) { return r.json().catch(function () { return {}; }); })
      .then(function (d) {
        var st = d.state || "queued";
        if (d.run_url) {
          el.runLink.href = d.run_url;
          el.runLink.hidden = false;
        }
        if (st === "done") {
          S.done = true;
          stopTracking();
          renderResults(d);
          try { localStorage.removeItem(LS_REQ); } catch (e) {}
          return;
        }
        if (st === "failed") {
          stopTracking();
          el.pTitle.textContent = "ما كملاتش";
          setStep("work", false);
          $$("#steps li").forEach(function (li) { li.className = "done"; });
          var failed = d.error || "وقع مشكل فالتشغيل. عاود جرّب، وإلا بقا نفس الشي شوف التقدم فـ GitHub.";
          if (!d.error && S.payload && S.payload.platform === "youtube") {
            failed += " (يوتيوب من بعد كيحجب سيرفرات GitHub بـ«confirm you\u2019re not a bot»؛ شوف التفاصيل فـ GitHub.)";
          }
          el.pNote.textContent = failed;
          if (!d.run_url) el.runLink.hidden = true;
          try { localStorage.removeItem(LS_REQ); } catch (e) {}
          return;
        }
        setStep(d.step && STEPS.indexOf(d.step) > -1 ? d.step : (st === "running" ? "setup" : "queued"));
        S.poll = setTimeout(poll, 5000);
      })
      .catch(function () {
        S.poll = setTimeout(poll, 8000);
      });
  }

  /* ---------------- results ---------------- */

  function renderResults(d) {
    var report = d.report || null;
    var files = (d.files || []).slice();
    var segs = (report && report.segments) ? report.segments.slice() : [];
    S.chatAvailable = !!(report && report.chat_available);

    el.progress.hidden = true;
    el.results.hidden = false;
    el.clips.innerHTML = "";

    var meta = [];
    if (segs.length) meta.push(segs.length + " كليبات");
    else if (files.length) meta.push(files.length + " ملف");
    if (report && report.duration) meta.push("المدة " + report.duration);
    if (report && report.quality) meta.push(report.quality);
    if (report && report.reel) meta.push("ريل");
    if (report && report.audio_only) meta.push("تحليل صوتي (بلا شات)");
    else if (report && report.platform === "youtube") meta.push("يوتيوب");
    el.rMeta.textContent = meta.join(" · ");

    if (!segs.length && !files.length) {
      el.clips.innerHTML = '<div class="zipline">التشغيل كمل ولكن ما لقيناش ملفات. شوف التقرير فـ GitHub.</div>';
      return;
    }

    if (segs.length) {
      segs.forEach(function (s) {
        var f = findFile(files, s.rank);
        el.clips.appendChild(clipCard(s, f));
      });
    } else {
      files.forEach(function (f, i) {
        el.clips.appendChild(fileCard(f, i + 1));
      });
    }

    var extra = document.createElement("div");
    extra.className = "zipline";
    extra.innerHTML = '<span>الكليبات كتبقى متاحة 7 أيام من دابا. نزّلهم قبل.</span>' +
      (report && report.source ? '<a class="link" href="' + esc(report.source) + '" target="_blank" rel="noopener">المصدر الأصلي</a>' : "");
    el.clips.appendChild(extra);

    window.scrollTo({ top: el.results.offsetTop - 20, behavior: "smooth" });
  }

  function findFile(files, rank) {
    var tag = "highlight_" + pad2(rank);
    for (var i = 0; i < files.length; i++) {
      if ((files[i].name || "").indexOf(tag) === 0) return files[i];
    }
    return null;
  }

  function clipCard(s, file) {
    var card = document.createElement("article");
    card.className = "clip";

    var rank = document.createElement("div");
    rank.className = "clip-rank";
    rank.textContent = s.rank;

    var body = document.createElement("div");
    body.className = "clip-body";

    var time = document.createElement("div");
    time.className = "clip-time";
    time.textContent = s.range || (clock(s.start) + " — " + clock(s.end));
    body.appendChild(time);

    var bits = [];
    if (typeof s.score === "number") bits.push("النقاط " + Math.round(s.score));
    if (S.chatAvailable && typeof s.chat_count === "number") bits.push(s.chat_count + " رسالة فالشات");
    if (bits.length) {
      var m = document.createElement("div");
      m.className = "clip-meta";
      m.textContent = bits.join(" · ");
      body.appendChild(m);
    }
    if (s.sample_chat && s.sample_chat.length) {
      var c = document.createElement("p");
      c.className = "clip-chat";
      c.textContent = s.sample_chat[0];
      body.appendChild(c);
    }

    card.appendChild(rank);
    card.appendChild(body);

    if (file && file.url) {
      var a = document.createElement("a");
      a.className = "btn-dl";
      a.href = file.url;
      a.target = "_blank";
      a.rel = "noopener";
      a.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4v11m0 0l-4-4m4 4l4-4M5 20h14"/></svg>نزل';
      card.appendChild(a);
    } else if (s.link) {
      var l = document.createElement("a");
      l.className = "btn-dl";
      l.href = s.link;
      l.target = "_blank";
      l.rel = "noopener";
      l.textContent = "فـ كِيك";
      card.appendChild(l);
    }
    return card;
  }

  function fileCard(f, n) {
    var card = document.createElement("article");
    card.className = "clip";
    card.innerHTML =
      '<div class="clip-rank">' + n + '</div>' +
      '<div class="clip-body"><div class="clip-time" style="direction:ltr;text-align:right">' +
      esc(shortName(f.name)) + '</div>' +
      '<div class="clip-meta">' + sizeTxt(f.size) + '</div></div>';
    if (f.url) {
      var a = document.createElement("a");
      a.className = "btn-dl";
      a.href = f.url;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "نزل";
      card.appendChild(a);
    }
    return card;
  }

  function shortName(n) {
    n = String(n || "ملف");
    return n.length > 34 ? n.slice(0, 31) + "…" : n;
  }

  function sizeTxt(b) {
    if (!b) return "";
    var mb = b / (1024 * 1024);
    return mb < 1 ? Math.round(b / 1024) + " كيلوبايت" : mb.toFixed(1) + " ميغا";
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c];
    });
  }

  /* ---------------- reset / resume ---------------- */

  el.again.addEventListener("click", reset);
  el.cancel.addEventListener("click", reset);

  function reset() {
    stopTracking();
    S.id = null;
    S.done = false;
    try { localStorage.removeItem(LS_REQ); } catch (e) {}
    el.results.hidden = true;
    el.progress.hidden = true;
    el.layout.hidden = false;
    el.go.disabled = false;
    el.goTxt.textContent = "صايب الكليبات";
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function resume() {
    var d;
    try { d = JSON.parse(localStorage.getItem(LS_REQ) || "null"); } catch (e) { d = null; }
    if (!d || !d.id) return;
    if (Date.now() - (d.at || 0) > 6 * 3600 * 1000) {
      try { localStorage.removeItem(LS_REQ); } catch (e) {}
      return;
    }
    if (!API) return;
    S.id = d.id;
    S.startedAt = d.at || Date.now();
    S.payload = d.payload || null;
    el.layout.hidden = true;
    el.progress.hidden = false;
    el.elapsed.textContent = clock((Date.now() - S.startedAt) / 1000);
    clearInterval(S.tick);
    S.tick = setInterval(function () {
      el.elapsed.textContent = clock((Date.now() - S.startedAt) / 1000);
    }, 1000);
    poll();
  }

  /* ---------------- boot ---------------- */

  loadForm();
  syncCam();
  syncPreview(parseVideo(el.vod.value));
  resume();
})();

