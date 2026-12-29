/**
 * kick-clips relay — سيرفر صغير كيشغل GitHub Actions نيابة على الزوار.
 *
 * كيخدم 3 حوايج فقط:
 *   POST /run            -> كيبدا تشغيل جديد، وكيرجع request_id
 *   GET  /status?id=...  -> حالة التشغيل + الكليبات + التقرير
 *   GET  /health         -> جواب سريع
 *
 * الإعدادات (wrangler.toml [vars]): OWNER, REPO, WORKFLOW, BRANCH
 * السر (wrangler secret put GITHUB_TOKEN): توكن ديال GitHub فيه
 *   Actions: read and write + Contents: read، على هاد الريبو بوحدو.
 * اختياري: KV binding RL باش نحدو عدد الطلبات لكل IP.
 */

const JSON_HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
};

function cors(extra) {
  return Object.assign(
    {
      "access-control-allow-origin": "*",
      "access-control-allow-methods": "GET,POST,OPTIONS",
      "access-control-allow-headers": "content-type",
      "access-control-max-age": "86400",
    },
    extra || {}
  );
}

function json(body, status, extra) {
  return new Response(JSON.stringify(body), {
    status: status || 200,
    headers: Object.assign({}, JSON_HEADERS, cors(), extra || {}),
  });
}

const VOD_RE = /^https?:\/\/(?:www\.)?kick\.com\/([A-Za-z0-9_.-]{2,})\/videos\/([0-9a-fA-F-]{8,})\/?$/;
const VOD_Q_RE = /^https?:\/\/(?:www\.)?kick\.com\/([A-Za-z0-9_.-]{2,})\/?(?:[?#][^#]*?)?\bvideo=([0-9a-fA-F-]{8,})/i;
// YouTube: watch?v=، shorts/، live/، embed/، youtu.be/
const YT_RE = /^https?:\/\/(?:(?:www\.|m\.)?youtube\.com\/(?:watch\?(?:[^#]*&)?v=|shorts\/|live\/|embed\/)|youtu\.be\/)([A-Za-z0-9_-]{11})(?:[?#&].*)?$/i;
const KICK_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";

function cleanVod(u) {
  if (typeof u !== "string") return null;
  const s = u.trim();
  const m = s.match(VOD_RE) || s.match(VOD_Q_RE);
  if (!m) return null;
  return { platform: "kick", url: "https://kick.com/" + m[1] + "/videos/" + m[2], channel: m[1], id: m[2] };
}

function cleanYouTube(u) {
  if (typeof u !== "string") return null;
  const m = u.trim().match(YT_RE);
  if (!m) return null;
  return { platform: "youtube", url: "https://www.youtube.com/watch?v=" + m[1], channel: "", id: m[1] };
}

function cleanVideo(u) {
  return cleanVod(u) || cleanYouTube(u);
}

// كيتحقق واش الفود مازال كاين فـ كِيك (كِيك كيحيد الفودات القديمة).
// كيرجع true/false، ولا null إلا ما قدرناش نتأكدو.
async function vodExists(channel, id) {
  try {
    const r = await fetch(
      "https://kick.com/api/v2/channels/" + encodeURIComponent(channel) + "/videos",
      { headers: { "user-agent": KICK_UA, accept: "application/json" } }
    );
    if (!r.ok) return null;
    const list = await r.json();
    if (!Array.isArray(list) || !list.length) return null;
    return list.some((v) => {
      const uuid = (v && v.video && v.video.uuid) || (v && v.uuid) || "";
      return String(uuid).toLowerCase() === String(id).toLowerCase();
    });
  } catch (e) {
    return null;
  }
}

function clampInt(v, lo, hi, dflt) {
  const n = Number(v);
  if (!Number.isFinite(n)) return dflt;
  return Math.min(hi, Math.max(lo, Math.round(n)));
}

function cleanBox(v) {
  const s = String(v || "").trim();
  if (!/^-?\d*(\.\d+)?(,-?\d*(\.\d+)?){3}$/.test(s)) return "0.80,0.02,0.19,0.25";
  const parts = s.split(",").map(Number);
  const ok = parts.every((p) => Number.isFinite(p) && p >= 0 && p <= 1) &&
    parts[2] > 0.02 && parts[3] > 0.02;
  return ok ? parts.join(",") : "0.80,0.02,0.19,0.25";
}

function cleanWatermark(v) {
  const s = String(v || "").replace(/[\r\n\t]/g, " ").trim().slice(0, 40);
  return /^[A-Za-z0-9_@.\- ]*$/.test(s) ? s : "";
}

function newId() {
  const bytes = new Uint8Array(12);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

async function gh(env, path, init) {
  const url = "https://api.github.com" + path;
  const headers = Object.assign(
    {
      accept: "application/vnd.github+json",
      authorization: "Bearer " + env.GITHUB_TOKEN,
      "user-agent": "kick-clips-relay",
      "x-github-api-version": "2022-11-28",
    },
    (init && init.headers) || {}
  );
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), 15000);
  try {
    return await fetch(url, Object.assign({}, init, { headers, signal: ctl.signal }));
  } finally {
    clearTimeout(t);
  }
}

/* ---------- rate limit (اختياري) ---------- */

async function tooMany(env, ip) {
  if (!env.RL || !ip) return false;
  const key = "ip:" + ip;
  const now = Date.now();
  const windowMs = 3600 * 1000;
  const limit = Number(env.RATE_LIMIT || 4);
  let raw = null;
  try {
    raw = await env.RL.get(key, "json");
  } catch (e) {
    return false;
  }
  let hits = (raw && raw.hits) || 0;
  let start = (raw && raw.start) || now;
  if (now - start > windowMs) {
    hits = 0;
    start = now;
  }
  hits += 1;
  try {
    await env.RL.put(key, JSON.stringify({ hits, start }), { expirationTtl: 3600 });
  } catch (e) {}
  return hits > limit;
}

/* ---------- status ---------- */

const STEP_MAP = {
  "get the code": "setup",
  "set up python": "setup",
  "install ffmpeg": "setup",
  "install yt-dlp": "setup",
  "check ffmpeg and yt-dlp": "setup",
  "make the clips": "work",
  "put the report in the run summary": "publish",
  "upload the clips and the report": "publish",
  "publish the clips": "publish",
  "clean old releases": "publish",
};

function stepFromJobs(jobs) {
  if (!jobs || !jobs.length) return null;
  const steps = jobs[0].steps || [];
  let current = null;
  for (const s of steps) {
    const map = STEP_MAP[String(s.name || "").toLowerCase()];
    if (!map) continue;
    if (s.status === "in_progress") return map;
    if (s.status === "completed") current = map;
  }
  return current;
}

async function findRun(env, id) {
  const r = await gh(
    env,
    `/repos/${env.OWNER}/${env.REPO}/actions/runs?event=workflow_dispatch&per_page=40`
  );
  if (!r.ok) return { error: "github " + r.status };
  const data = await r.json();
  const runs = data.workflow_runs || [];
  const run = runs.find((x) => {
    const t = String(x.display_title || "");
    return t === id || t === "clips-" + id || t.endsWith(id) || (x.name || "") === id;
  });
  return { run: run || null };
}

// كيقرا error.txt من الـrelease اللي كتكتبو الوركفلو ملي كيفشل،
// باش الموقع يبين السبب الحقيقي (مثلا حجب يوتيوب لسيرفرات GitHub).
async function failureReason(env, tag) {
  try {
    const rr = await gh(env, `/repos/${env.OWNER}/${env.REPO}/releases/tags/${tag}`);
    if (!rr.ok) return "";
    const rel = await rr.json();
    const asset = (rel.assets || []).find((a) => /error\.txt$/i.test(a.name || ""));
    if (!asset) return "";
    const tr = await fetch(asset.browser_download_url, { headers: { "user-agent": "kick-clips-relay" } });
    if (!tr.ok) return "";
    const txt = await tr.text();
    const lines = txt
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l && !/Deprecated Feature|Permission error while accessing|^File "|^\s+File "|Traceback|^\s+[a-z_]+ = |^\s+r = subprocess|^\s+return |^\s+raise |^\s+main\(\)|^\s+download_source_file|^\s+get_info/.test(l));
    const clean = lines.join("\n").slice(0, 700);
    return clean || "";
  } catch (e) {
    return "";
  }
}

async function statusFor(env, id) {
  const found = await findRun(env, id);
  if (found.error) return { state: "queued", error: null };

  const run = found.run;
  if (!run) {
    // مازال ما بانش فالقائمة (كيدوم ثوانا). كنقولو فالطابور.
    return { state: "queued", step: "queued" };
  }

  const base = {
    run_url: run.html_url,
    started_at: run.run_started_at || run.created_at,
  };

  if (run.status !== "completed") {
    let step = run.status === "queued" ? "queued" : "setup";
    if (run.status === "in_progress") {
      try {
        const jr = await gh(env, `/repos/${env.OWNER}/${env.REPO}/actions/runs/${run.id}/jobs`);
        if (jr.ok) {
          const jd = await jr.json();
          step = stepFromJobs(jd.jobs) || "setup";
        }
      } catch (e) {}
    }
    return Object.assign({ state: "running", step }, base);
  }

  if (run.conclusion !== "success") {
    let why = "";
    if (run.conclusion !== "cancelled") {
      why = await failureReason(env, "clips-" + id);
    }
    return Object.assign(
      {
        state: "failed",
        error:
          run.conclusion === "cancelled"
            ? "التشغيل توقف."
            : (why || "التشغيل ما كملش. عادةً السبب هو الرابط (فود محذوف، خاص، ولا الفيديو محجوب)."),
      },
      base
    );
  }

  // نجح: كنجيبو الريلّيس اللي فيها الكليبات + التقرير
  const tag = "clips-" + id;
  const rr = await gh(env, `/repos/${env.OWNER}/${env.REPO}/releases/tags/${tag}`);
  if (!rr.ok) {
    return Object.assign({ state: "done", files: [], report: null }, base);
  }
  const rel = await rr.json();
  const assets = rel.assets || [];
  const files = assets
    .filter((a) => !/\.json$/i.test(a.name))
    .map((a) => ({ name: a.name, url: a.browser_download_url, size: a.size }));

  let report = null;
  const rep = assets.find((a) => /report\.json$/i.test(a.name));
  if (rep) {
    try {
      const tr = await fetch(rep.browser_download_url, { headers: { "user-agent": "kick-clips-relay" } });
      if (tr.ok) report = await tr.json();
    } catch (e) {}
  }

  return Object.assign({ state: "done", files, report }, base);
}

/* ---------- handlers ---------- */

async function handleRun(request, env) {
  let body;
  try {
    body = await request.json();
  } catch (e) {
    return json({ error: "الطلب ماشي JSON صحيح." }, 400);
  }

  const vod = cleanVideo(body.vod_url);
  if (!vod) {
    return json({ error: "الرابط ماشي ديال فود فـ كِيك ولا فيديو فـ يوتيوب. خاصو يكون بحال kick.com/channel/videos/… ولا youtube.com/watch?v=…" }, 400);
  }

  // فحص واش الفود مازال كاين كيدار غير لـكِيك (يوتيوب عندو فحصو فـ yt-dlp).
  if (vod.platform === "kick") {
    const alive = await vodExists(vod.channel, vod.id);
    if (alive === false) {
      return json({ error: "هاد الفود ماكاينش ولا تحيّد من كِيك (كِيك كيحيد الفودات القديمة من بعد شي أيام). حل القناة واختار فود جديد." }, 404);
    }
  }

  const ip = request.headers.get("cf-connecting-ip") || "";
  if (await tooMany(env, ip)) {
    return json({ error: "بزاف من الطلبات من نفس الجهاز. عاود بعد شي ساعة." }, 429);
  }

  const id = newId();
  const inputs = {
    request_id: id,
    vod_url: vod.url,
    clips: String(clampInt(body.clips, 1, 10, 5)),
    clip_len: String(clampInt(body.clip_len, 15, 180, 60)),
    reel: body.reel === false ? "no" : "yes",
    cam: ["top", "overlay", "none"].includes(body.cam) ? body.cam : "top",
    cam_box: cleanBox(body.cam_box),
    quality: ["360p", "480p", "720p"].includes(body.quality) ? body.quality : "480p",
    watermark: cleanWatermark(body.watermark),
  };

  const r = await gh(env, `/repos/${env.OWNER}/${env.REPO}/actions/workflows/${env.WORKFLOW}/dispatches`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ ref: env.BRANCH || "main", inputs }),
  });

  if (r.status !== 204) {
    let msg = "github " + r.status;
    try {
      const d = await r.json();
      if (d && d.message) msg += ": " + d.message;
    } catch (e) {}
    return json({ error: "ما قدرناش نبداو التشغيل (" + msg + ")." }, 502);
  }

  return json({
    request_id: id,
    run_url: `https://github.com/${env.OWNER}/${env.REPO}/actions/workflows/${env.WORKFLOW}`,
  });
}

async function handleStatus(request, env) {
  const id = new URL(request.url).searchParams.get("id") || "";
  if (!/^[a-f0-9]{16,32}$/.test(id)) return json({ error: "id ماشي صحيح." }, 400);
  try {
    const s = await statusFor(env, id);
    return json(s);
  } catch (e) {
    return json({ state: "queued", error: null });
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors() });
    }

    if (url.pathname === "/health") {
      return json({ ok: true, repo: `${env.OWNER}/${env.REPO}` });
    }
    if (url.pathname === "/run" && request.method === "POST") {
      return handleRun(request, env);
    }
    if (url.pathname === "/status" && request.method === "GET") {
      return handleStatus(request, env);
    }
    return json({ error: "not found" }, 404);
  },
};

