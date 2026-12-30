#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
kick_tool.py — أداة استخراج أحسن لحظات من Kick VODs

كتدير 3 حوايج:
  1) كتجيب معلومات الفيديو (العنوان، المدة، الجودات) بـ yt-dlp
  2) كتحلل: الشات (نقزات التفاعل) + الصوت (لحظات الغوات/الضحك)  -> scores
  3) كتقطع الكليبات بـ yt-dlp --download-sections (بلا ما تنزّل الفيديو كامل)

أمثلة:
  python3 kick_tool.py "https://kick.com/zackouch/videos/01a2aaef-..." --info
  python3 kick_tool.py "URL" --mode auto --top 5 --quality 480p
  python3 kick_tool.py "URL" --mode chat  --top 5
  python3 kick_tool.py "URL" --mode audio --top 5 --quality 720p
  python3 kick_tool.py "URL" --timestamps "10:20-10:50,32:00-32:40"
  python3 kick_tool.py local_video.mp4 --mode audio --top 5
  python3 kick_tool.py "URL" --download-full --quality 720p
  python3 kick_tool.py "URL" --mode auto --top 3 --clip-len 150 --reel
"""
import argparse, array, json, math, os, re, shutil, subprocess, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "tools")

def find_ffmpeg():
    p = shutil.which("ffmpeg")
    if p: return p
    for cand in (os.path.join(TOOLS, "ffmpeg"), os.path.join(HERE, "ffmpeg")):
        if os.path.exists(cand): return cand
    return "ffmpeg"

FFMPEG = find_ffmpeg()
EXTRA_YT_ARGS = []  # مثلا --cookies-from-browser chrome (لـ YouTube)
COOKIES_FILE = None  # ملف كوكيز يوتيوب: كنستعملوه غير إلا طلب يوتيوب تسجيل الدخول

def log(*a): print(*a, flush=True)

BOT_CHECK_MARKERS = ("confirm you're not a bot", "confirm you\u2019re not a bot", "sign in to confirm")

def bot_check_error(stderr):
    """يوتيوب كيحجب سيرفرات GitHub: نرجعو رسالة واضحة عوض stack trace."""
    low = (stderr or "").lower()
    if any(m in low for m in BOT_CHECK_MARKERS):
        return ("YouTube طلب «confirm you're not a bot» — السيرفر اللي كيخدم عليه هاد التشغيل محجوب من يوتيوب.\n"
                "الحل: زيد كوكيز يوتيوب فـ secret سميتو YT_COOKIES فـ إعدادات الريبو (شوف README)،\n"
                "ولا شغل الأداة من جهازك: python3 kick_tool.py \"URL\" --cookies-from-browser chrome")
    return None

def fmt_time(sec):
    sec = int(round(sec))
    h, r = divmod(sec, 3600); m, s = divmod(r, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"

def fmt_short(sec):
    return fmt_time(sec).replace(":", "-")

def parse_ts(s):
    s = str(s).strip()
    if ":" in s:
        parts = [float(x) for x in s.split(":")]
        total = 0.0
        for p in parts: total = total * 60 + p
        return total
    return float(s)

# ---------- yt-dlp helpers ----------
# يوتيوب كيبدل شمن player client كيعطي فورمات مباشرة. إلا الـ client الافتراضي
# رجع "Requested format is not available" (كوكيز + فورمات SABR)، كنجربو clients
# آخرين حتى واحد يخدم، ومن بعد كنكملو بيه حتى فـ التحميل.
YT_CLIENT_CANDIDATES = ["tv", "web_safari", "mweb", "android_vr", "ios", "web_embedded", "web_creator", "tv_simply", "android"]

def _format_error(err):
    low = (err or "").lower()
    return ("requested format is not available" in low) or ("no video formats found" in low)

def _yt_json(url, extra=None):
    cmd = yt_base() + ["--no-warnings"] + list(extra or []) + ["--dump-json", url]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode == 0:
        lines = [l for l in (r.stdout or "").strip().splitlines() if l.strip()]
        if lines:
            try:
                return json.loads(lines[0]), None
            except Exception as e:
                return None, "json parse: %s" % e
    return None, (r.stderr or "")

def get_info(url):
    info, err = _yt_json(url)
    if info:
        return info
    bot = bot_check_error(err)
    if bot:
        # الكوكيز كتبدل الرد ديال يوتيوب: كيرجع غير storyboards بلا فورمات.
        # لهذا كنستعملوها غير إلا كان يوتيوب طالب تسجيل الدخول.
        if COOKIES_FILE and os.path.exists(COOKIES_FILE):
            log(" ! يوتيوب طلب تسجيل الدخول، كنجرب بالكوكيز")
            info2, err2 = _yt_json(url, ["--cookies", COOKIES_FILE])
            if info2:
                EXTRA_YT_ARGS.extend(["--cookies", COOKIES_FILE])
                log(" + الكوكيز خدمو، غادي نكمل بيهم")
                return info2
            lastc = ((err2 or "").strip().splitlines() or [""])[-1]
            log(" ! الكوكيز ما عطاوش فورمات: " + lastc[:200])
            err = err2 or err
        raise RuntimeError(bot + "\n\n" + (err or "")[-2000:])
    if _format_error(err):
        # تشخيص: واش أصلا كاينين فورمات فـ الرد ديال يوتيوب ولا غير storyboards
        diag, derr = _yt_json(url, ["--ignore-no-formats-error"])
        if diag is not None:
            fs = diag.get("formats") or []
            log(f" formats={len(fs)}")
            for f in fs[:12]:
                log("  id=%s h=%s v=%s a=%s proto=%s" % (f.get("format_id"), f.get("height"),
                    f.get("vcodec"), f.get("acodec"), f.get("protocol")))
        else:
            lastd = ((derr or "").strip().splitlines() or [""])[-1]
            log(" ! تشخيص فشل: " + lastd[:160])
        for cl in YT_CLIENT_CANDIDATES:
            log(f" ! الفورمات ما كايناش فـ default، كنجرب player_client={cl}")
            info2, err2 = _yt_json(url, ["--extractor-args", f"youtube:player_client={cl}"])
            if info2:
                EXTRA_YT_ARGS.extend(["--extractor-args", f"youtube:player_client={cl}"])
                log(f" + player_client={cl} خدم، غادي نكمل بيه")
                return info2
            last = ((err2 or "").strip().splitlines() or [""])[-1]
            log(f" ! player_client={cl} فشل: {last[:200]}")
        raise RuntimeError("yt-dlp فشل: الفورمات ما كايناش حتى مع الكوكيز\n" + (err or "")[-1500:])
    raise RuntimeError("yt-dlp فشل:\n" + (err or "")[-2000:])

def pick_format(info, want_height):
    """يرجع (format_id_or_selector, direct_url)"""
    fmts = info.get("formats") or []
    by_id = {f.get("format_id"): f for f in fmts}
    fid = f"{want_height}p"
    if fid in by_id and by_id[fid].get("url"):
        return fid, by_id[fid]["url"]
    # fallback: أعلى جودة <= want_height
    cands = [f for f in fmts if f.get("height") and f["height"] <= want_height and f.get("url")]
    if cands:
        best = max(cands, key=lambda f: f["height"])
        return best.get("format_id") or f"best[height<={want_height}]", best["url"]
    return f"best[height<={want_height}]/b", info.get("url")

def quality_selector(q):
    q = str(q).replace("p", "")
    return q + "p"  # Kick عندو format_ids بحال 720p/480p/360p

_YT_JS_ARGS = None

def yt_js_args():
    """yt-dlp 2026 خاصو JS runtime (node ولا deno) باش يقرا فورمات يوتيوب.
    بلا runtime كيقول "Requested format is not available" حتى مع الكوكيز."""
    global _YT_JS_ARGS
    if _YT_JS_ARGS is None:
        _YT_JS_ARGS = []
        try:
            h = subprocess.run([sys.executable, "-m", "yt_dlp", "--help"],
                               capture_output=True, text=True).stdout or ""
            if "--js-runtimes" in h:
                _YT_JS_ARGS = ["--js-runtimes", "node"]
        except Exception:
            pass
    return _YT_JS_ARGS

def yt_base():
    """أمر yt-dlp الأساسي، مع --ffmpeg-location غير إلا كان ffmpeg المحلي كاين"""
    base=[sys.executable,"-m","yt_dlp"]
    if os.path.isfile(os.path.join(TOOLS,"ffmpeg")):
        base+=["--ffmpeg-location",TOOLS]
    base+=yt_js_args()
    # يوتيوب كيحيد الفورمات اللي محتاجة PO token، وكيبقاو غير storyboards.
    # missing_pot كيرجعهم، ومع الكوكيز غالبا كيتنزّلو عادي.
    base+=["--extractor-args", "youtube:formats=missing_pot"]
    base+=EXTRA_YT_ARGS
    return base

def selector_for(url, quality, info=None):
    """Kick عندو format_ids بحال 720p؛ YouTube/المواقع الأخرى خاصهم height selector"""
    domain = ((info or {}).get("webpage_url_domain") or "") + " " + (url or "")
    if "kick.com" in domain:
        return quality_selector(quality)
    h = str(quality).replace("p", "")
    # YouTube/المواقع الأخرى ما عندهمش فورمات muxed (صوت+صورة فملف واحد)،
    # لهذا selector بحال "best[height<=480]" كيرجع خاوي وyt-dlp كيقول "Requested format is not available".
    # bv*+ba كياخد أحسن فيديو (واخا يكون video-only) + أحسن أوديو وكيدمجهم.
    return f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b"

def pick_audio_source(info):
    """أحسن مصدر للصوت: فورمات فيه الصوت+الصورة (muxed) أولا، ولا أوديو بوحدو"""
    fmts = info.get("formats") or []
    muxed = [f for f in fmts if f.get("url") and f.get("acodec") not in (None, "none")
             and f.get("vcodec") not in (None, "none") and (f.get("height") or 999) <= 360]
    if muxed:
        return max(muxed, key=lambda f: (f.get("height") or 0, f.get("tbr") or 0)).get("url")
    aud = [f for f in fmts if f.get("url") and f.get("vcodec") in (None, "none")
           and f.get("acodec") not in (None, "none")]
    if aud:
        return max(aud, key=lambda f: f.get("abr") or f.get("tbr") or 0).get("url")
    _, direct = pick_format(info, 360)
    return direct

def download_source_file(url, quality, out_path, info=None):
    """تنزيل الفيديو كامل مرة وحدة (ضروري لـ YouTube باش نقطعو منو المحليا)"""
    sel = selector_for(url, quality, info)
    r = None
    for attempt_sel in (sel, "best"):
        cmd = yt_base() + ["-f", attempt_sel, "--merge-output-format", "mp4",
                           "--no-warnings", "-o", out_path, url]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and os.path.exists(out_path):
            return out_path
    err = ((r.stderr if r else "") or "")
    bot = bot_check_error(err)
    raise RuntimeError((bot + "\n\n" if bot else "") + "download source فشل:\n" + err[-1500:])

def cut_url(url, start, end, quality, out_path):
    sel = quality_selector(quality)
    cmd = yt_base() + ["-f", sel,
           "--download-sections", f"*{fmt_time(start)}-{fmt_time(end)}",
           "--no-warnings", "-o", out_path, url]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError("yt-dlp cut فشل:\n" + (r.stderr or "")[-1500:])
    return out_path

def cut_local(path, start, end, out_path):
    dur = end - start
    cmd = [FFMPEG, "-y", "-v", "error", "-ss", str(start), "-i", path, "-t", str(dur),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-c:a", "aac", "-movflags", "+faststart", out_path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg cut فشل:\n" + (r.stderr or "")[-1500:])
    return out_path

def download_full(url, quality, outdir):
    os.makedirs(outdir, exist_ok=True)
    sel = selector_for(url, quality)
    out = os.path.join(outdir, "%(title).80s [%(id)s].%(ext)s")
    cmd = yt_base() + ["-f", sel, "--merge-output-format", "mp4",
           "--no-warnings", "-o", out, url]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("download-full فشل:\n" + (r.stderr or "")[-1500:])

# ---------- chat analysis ----------
def fetch_chat_page(channel_id, cursor_us, retries=2):
    url = f"https://kick.com/api/v2/channels/{channel_id}/messages?cursor={int(cursor_us)}"
    last = None
    for _ in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.load(resp)
            return (((data or {}).get("data") or {}).get("messages")) or []
        except Exception as e:
            last = e; time.sleep(1.0)
    log(f"  ! chat fetch فشل: {last}")
    return []

def analyze_chat(channel_id, start_epoch, duration, window=60, skip=0):
    """كيجبد الشات ديال كل نافذة 60s (seed = cursor) ويربطو بوقت الفيديو."""
    msgs = []  # (offset_sec, username, content)
    total_windows = max(1, int((duration - skip) // window))
    for i, ws in enumerate(range(int(skip), int(duration), int(window))):
        we = min(ws + window, duration)
        seed_us = (start_epoch + we) * 1_000_000
        page = fetch_chat_page(channel_id, seed_us)
        for m in page:
            try:
                ts = datetime.fromisoformat(m["created_at"].replace("Z", "+00:00")).timestamp()
            except Exception:
                continue
            off = ts - start_epoch
            if ws <= off < we + 1:  # +1s tolerance
                user = ((m.get("sender") or {}).get("username")) or "?"
                msgs.append((off, user, (m.get("content") or "").strip()))
        if (i + 1) % 15 == 0 or i == 0:
            log(f"  chat: نافذة {i+1}/{total_windows}... ({len(msgs)} مساج حتى دابا)")
        time.sleep(0.1)
    msgs.sort(key=lambda x: x[0])
    return msgs

# ---------- audio analysis ----------
def analyze_audio_db(source):
    """ffmpeg كيخرج PCM خام، كنحسبو RMS dBFS كل ثانية."""
    cmd = [FFMPEG, "-v", "error", "-i", source, "-vn", "-f", "s16le", "-ac", "1", "-ar", "16000", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    dbs = []
    buf = b""
    CHUNK = 32000  # 1 sec @16kHz mono s16
    try:
        while True:
            data = proc.stdout.read(CHUNK)
            if not data:
                break
            buf += data
            while len(buf) >= CHUNK:
                frame, buf = buf[:CHUNK], buf[CHUNK:]
                a = array.array("h"); a.frombytes(frame)
                if not a:
                    dbs.append(-120.0); continue
                ms = sum(x * x for x in a) / len(a)
                rms = math.sqrt(ms) if ms > 0 else 0.0
                dbs.append(20 * math.log10(rms / 32768.0) if rms > 0 else -120.0)
            if len(dbs) % 300 == 0 and len(dbs) > 0 and (len(dbs) // 300) != getattr(analyze_audio_db, "_p", 0):
                analyze_audio_db._p = len(dbs) // 300
                log(f"  audio: حللنا {len(dbs)}s ...")
    finally:
        try: proc.kill()
        except Exception: pass
    return dbs

def local_duration(path):
    ffprobe = shutil.which("ffprobe") or os.path.join(TOOLS, "ffprobe")
    if os.path.exists(ffprobe):
        r = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=noprint_wrappers=1:nokey=1", path],
                           capture_output=True, text=True)
        try: return float(r.stdout.strip())
        except Exception: pass
    r = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True)
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stderr or "")
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    raise RuntimeError("ما قدرتش نعرف مدة الملف")

# ---------- scoring ----------
def median(v):
    if not v: return 0.0
    s = sorted(v); n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])

def percentile(v, p):
    if not v: return 0.0
    s = sorted(v); idx = min(len(s) - 1, max(0, int(p * len(s))))
    return s[idx]

def normalize(vals):
    if not vals: return []
    med = median(vals); hi = percentile(vals, 0.95)
    denom = max(hi - med, 1e-6)
    return [max(0.0, min(1.5, (x - med) / denom)) for x in vals]

def smooth(vals, win=5):
    if not vals: return []
    out = []
    for i in range(len(vals)):
        lo = max(0, i - win // 2); hi = min(len(vals), i + win // 2 + 1)
        out.append(sum(vals[lo:hi]) / (hi - lo))
    return out

def pick_peaks(scores, duration, top, pre, post, min_gap, skip_intro, skip_outro):
    idx = list(range(len(scores)))
    cand = [i for i in idx if i >= skip_intro and i <= duration - skip_outro]
    chosen = []
    banned = set()
    for _ in range(top):
        best = None; bestv = -1
        for i in cand:
            if i in banned: continue
            if scores[i] > bestv:
                bestv = scores[i]; best = i
        if best is None: break
        chosen.append(best)
        for i in range(best - min_gap, best + min_gap + 1):
            banned.add(i)
    segs = []
    for rank, peak in enumerate(sorted(chosen, key=lambda i: -scores[i]), 1):
        segs.append({
            "rank": rank, "peak": int(peak), "score": round(float(scores[peak]), 3),
            "start": max(0, int(peak - pre)), "end": min(int(duration), int(peak + post)),
        })
    return segs

def parse_manual(spec, duration, clip_len):
    segs = []
    for n, part in enumerate([p for p in re.split(r"[,\n;]+", spec) if p.strip()], 1):
        part = part.strip()
        if "-" in part and part.count(":") >= 0:
            a, b = part.split("-", 1)
            s, e = parse_ts(a), parse_ts(b)
        else:
            s = parse_ts(part); e = s + clip_len
        segs.append({"rank": n, "peak": int((s + e) // 2), "score": None,
                     "start": max(0, int(s)), "end": min(int(duration), int(e))})
    return segs

# ---------- reel (vertical 9:16) conversion ----------
def probe_dims(path):
    ffprobe = shutil.which("ffprobe") or os.path.join(TOOLS, "ffprobe")
    if os.path.exists(ffprobe):
        r = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height",
                            "-of", "csv=p=0:s=x", path], capture_output=True, text=True)
        m = re.match(r"(\d+)x(\d+)", (r.stdout or "").strip())
        if m:
            return int(m.group(1)), int(m.group(2))
    r = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True)
    m = re.search(r"Video:.*?(\d{3,5})x(\d{3,5})", r.stderr or "")
    if m:
        return int(m.group(1)), int(m.group(2))
    raise RuntimeError("ما قدرتش نعرف أبعاد الفيديو")

def _even(n):
    n = int(round(n))
    return n if n % 2 == 0 else n + 1

def _esc_drawtext(t):
    return (t.replace("\\", "\\\\").replace(":", "\\:")
             .replace("'", "\\'").replace("%", "\\%"))

def convert_to_reel(src, dst, cam_mode="top", cam_box="0.80,0.02,0.19,0.25", watermark=""):
    """يحول كليب أفقي لـ 1080x1920 عمودي: خلفية ضبابية + كام كبيرة الفوق + اللعب لتحتها (بحال كليبات TikTok)."""
    W, H = 1080, 1920
    iw, ih = probe_dims(src)
    try:
        cx, cy, cw, ch = [float(v) for v in str(cam_box).split(",")]
    except Exception:
        cx, cy, cw, ch = 0.80, 0.02, 0.19, 0.25
    cx = max(0.0, min(cx, 0.95)); cy = max(0.0, min(cy, 0.95))
    cw = max(0.05, min(cw, 1.0 - cx)); ch = max(0.05, min(ch, 1.0 - cy))
    crop_expr = f"crop=iw*{cw}:ih*{ch}:iw*{cx}:ih*{cy}"

    bg = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
          "scale=540:960,gblur=sigma=16,scale=1080:1920,"
          "eq=brightness=-0.12:saturation=0.9")

    if cam_mode == "none":
        fg_h, fg_y = 1180, (H - 1180) // 2
        fc = (f"[0:v]split=2[bg0][fg0];[bg0]{bg}[bg];"
              f"[fg0]scale=1080:{fg_h}:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:{fg_h},unsharp=5:5:0.75[fg];"
              f"[bg][fg]overlay=0:{fg_y}[vpre]")
        wm_y = fg_y - 34
    elif cam_mode == "overlay":
        # الكام مصغرة فوق-يمين على اللعب
        cam_w = 480
        cam_h = _even(cam_w * (ih * ch) / max(1.0, iw * cw))
        fg_h, fg_y = 1180, (H - 1180) // 2
        fc = (f"[0:v]split=3[bg0][fg0][cam0];[bg0]{bg}[bg];"
              f"[fg0]scale=1080:{fg_h}:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:{fg_h},unsharp=5:5:0.75[fg];"
              f"[cam0]{crop_expr},scale={cam_w}:{cam_h}:flags=lanczos,unsharp=5:5:0.6[cam];"
              f"[bg][fg]overlay=0:{fg_y}[c1];"
              f"[c1][cam]overlay={W-cam_w-24}:{fg_y+24}[vpre]")
        wm_y = fg_y - 34
    else:  # top — الكام كبيرة بعرض الشاشة الفوق، واللعب لتحتها
        cam_w, cam_h = W, _even(W * (ih * ch) / max(1.0, iw * cw))
        if cam_h > 1000:  # كام طويلة بزاف: صغّر العرض باش ما تاكلش الشاشة
            cam_h = 1000
            cam_w = _even(cam_h * (iw * cw) / max(1.0, ih * ch))
        cam_x = (W - cam_w) // 2
        cam_y = 56
        fg_y = cam_y + cam_h + 10
        fg_h = max(360, min(860, H - fg_y - 40))
        fc = (f"[0:v]split=3[bg0][fg0][cam0];[bg0]{bg}[bg];"
              f"[fg0]scale=1080:{fg_h}:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:{fg_h},unsharp=5:5:0.75[fg];"
              f"[cam0]{crop_expr},scale={cam_w}:{cam_h}:flags=lanczos,unsharp=5:5:0.6[cam];"
              f"[bg][cam]overlay={cam_x}:{cam_y}[c1];"
              f"[c1][fg]overlay=0:{fg_y}[vpre]")
        wm_y = fg_y - 32

    if watermark:
        fontfile = ""
        for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                     "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
            if os.path.exists(cand):
                fontfile = f"fontfile={cand}:"
                break
        fc += (f";[vpre]drawtext={fontfile}text='{_esc_drawtext(watermark)}':"
               f"fontsize=46:fontcolor=white:borderw=3:bordercolor=black:"
               f"x=(w-text_w)/2:y={max(0, wm_y)}[vout]")
    else:
        fc += ";[vpre]null[vout]"

    cmd = [FFMPEG, "-y", "-v", "error", "-i", src,
           "-filter_complex", fc, "-map", "[vout]", "-map", "0:a?",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
           "-c:a", "aac", "-movflags", "+faststart", dst]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(dst):
        raise RuntimeError("ffmpeg reel فشل:\n" + (r.stderr or "")[-1500:])
    return dst

# ---------- main flow ----------
def main():
    ap = argparse.ArgumentParser(description="Kick VOD highlights extractor (chat + audio)")
    ap.add_argument("source", help="رابط Kick VOD أو مسار ملف فيديو محلي")
    ap.add_argument("--info", action="store_true", help="غير طبع معلومات الفيديو")
    ap.add_argument("--mode", choices=["auto", "audio", "chat", "manual"], default="auto")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--quality", default="480p", help="480p افتراضي للكليبات (720p = أحسن بصح أكبر)")
    ap.add_argument("--clip-len", type=int, default=60)
    ap.add_argument("--pre", type=int, default=None, help="ثواني قبل اللحظة (افتراضي clip-len/3)")
    ap.add_argument("--post", type=int, default=None)
    ap.add_argument("--min-gap", type=int, default=120, help="أقل مسافة بين جوج لحظات")
    ap.add_argument("--skip-intro", type=int, default=30)
    ap.add_argument("--window", type=int, default=60, help="نافذة الشات بالثواني")
    ap.add_argument("--audio-weight", type=float, default=0.5)
    ap.add_argument("--chat-weight", type=float, default=0.5)
    ap.add_argument("--timestamps", help='يدوي: "10:20-10:50,32:00-32:40"')
    ap.add_argument("--outdir", default="highlights")
    ap.add_argument("--report-only", action="store_true", help="غير التقرير، بلا ما تقطع")
    ap.add_argument("--download-full", action="store_true", help="نزّل الفيديو كامل")
    ap.add_argument("--cookies-from-browser", default=None, help="مثال chrome/firefox — إلا طلب YouTube تسجيل الدخول")
    ap.add_argument("--cookies-file", default=None, help="ملف كوكيز Netscape (لـ YouTube من سيرفر محجوب)")
    ap.add_argument("--reel", action="store_true", help="حوّل الكليبات لـ 1080x1920 عمودي (TikTok/Reels) مع الكام الفوق")
    ap.add_argument("--cam", choices=["top", "overlay", "none"], default="top", help="موضع الكام فالريل (افتراضي top)")
    ap.add_argument("--cam-box", default="0.80,0.02,0.19,0.25", help="موضع الكام فالفيديو الأصلي x,y,w,h كنسب (افتراضي فوق-يمين)")
    ap.add_argument("--watermark", default=None, help="النص فالحدود بين الكام واللعب (افتراضي @الستريمر)")
    args = ap.parse_args()
    global COOKIES_FILE
    if args.cookies_from_browser:
        EXTRA_YT_ARGS.extend(["--cookies-from-browser", args.cookies_from_browser])
    if args.cookies_file:
        COOKIES_FILE = args.cookies_file

    is_url = args.source.lower().startswith("http")
    pre = args.pre if args.pre is not None else args.clip_len // 3
    post = args.post if args.post is not None else args.clip_len - pre

    info = None; duration = None; title = "video"; start_epoch = None; channel_id = None; is_kick = False
    if is_url:
        log("== كنجيب معلومات الفيديو (yt-dlp) ==")
        info = get_info(args.source)
        title = info.get("title") or "kick_vod"
        duration = int(info.get("duration") or 0)
        start_epoch = info.get("timestamp")
        channel_id = info.get("channel_id")
        is_kick = "kick.com" in ((info.get("webpage_url_domain") or "") + " " + (info.get("webpage_url") or "") + " " + args.source)
        _where = ((info.get("webpage_url_domain") or "") + " " + (info.get("webpage_url") or "") + " " + args.source).lower()
        platform = "kick" if is_kick else ("youtube" if ("youtu.be" in _where or "youtube" in _where) else "generic")
        log(f"العنوان : {title}")
        log(f"القناة  : {info.get('channel')}  |  المدة: {fmt_time(duration)}  |  لايف؟ {info.get('is_live')}")
        log(f"البداية : {datetime.fromtimestamp(start_epoch, timezone.utc).isoformat() if start_epoch else '?'} (UTC)")
        heights = sorted({f.get('height') for f in (info.get('formats') or []) if f.get('height')})
        log(f"الجودات : {heights}")
        if args.info:
            return
        if args.download_full:
            log("== كننزّل الفيديو كامل ==")
            download_full(args.source, args.quality, args.outdir)
            log(f"تم! شوف {args.outdir}/")
            return
    else:
        if not os.path.exists(args.source):
            log(f"الملف ما كاينش: {args.source}"); sys.exit(1)
        duration = int(local_duration(args.source))
        title = os.path.splitext(os.path.basename(args.source))[0]
        log(f"ملف محلي: {title} | المدة {fmt_time(duration)}")
        if args.info:
            return

    os.makedirs(args.outdir, exist_ok=True)
    segments = []
    audio_dbs = []
    chat_msgs = []

    if args.mode == "manual":
        if not args.timestamps:
            log("--mode manual خاصو --timestamps"); sys.exit(1)
        segments = parse_manual(args.timestamps, duration, args.clip_len)
    else:
        want_audio = args.mode in ("auto", "audio")
        want_chat = args.mode in ("auto", "chat") and is_url and is_kick and channel_id and str(channel_id).isdigit() and start_epoch
        if is_url and not want_chat and args.mode == "auto":
            log("  ما كاينش شات فهاد الموقع — التحليل على الصوت بوحدو")
        # --- audio ---
        audio_scores = None
        if want_audio:
            log("== تحليل الصوت (RMS كل ثانية) ==")
            if is_url:
                src = pick_audio_source(info)
            else:
                src = args.source
            audio_dbs = analyze_audio_db(src)
            log(f"  audio: {len(audio_dbs)} ثانية محللة")
            # نحدّو الأرضية (-60dB) و نملّسو على 21s باش نكافئو الحماس المستمر (غوات/ضحك) ماشي غير دفعة وحدة
            clamped = [max(d, -60.0) for d in audio_dbs]
            audio_scores = normalize(smooth(clamped, 21))
        # --- chat ---
        chat_scores = None
        if want_chat:
            log("== تحليل الشات ==")
            chat_msgs = analyze_chat(int(channel_id), int(start_epoch), duration, args.window, 0)
            log(f"  chat: {len(chat_msgs)} مساج فهاد الستريم")
            if len(chat_msgs) >= 20:
                buckets = [0] * int(duration + 1)
                for off, _, _ in chat_msgs:
                    if 0 <= int(off) <= duration: buckets[int(off)] += 1
                # smooth على 30s ثم broadcast
                sm = smooth([float(x) for x in buckets], 31)
                chat_scores = normalize(sm[:duration])
            else:
                log("  الشات خفيف بزاف (<20 مساج) — غادي نعتمد على الصوت")
        # --- combine ---
        if audio_scores and chat_scores:
            n = max(len(audio_scores), len(chat_scores))
            audio_scores = (audio_scores + [0.0] * n)[:n]
            chat_scores = (chat_scores + [0.0] * n)[:n]
            combined = [args.audio_weight * a + args.chat_weight * c for a, c in zip(audio_scores, chat_scores)]
            log(f"== مدمج: صوت({args.audio_weight}) + شات({args.chat_weight}) ==")
        elif audio_scores:
            combined = audio_scores; log("== النقاط من الصوت بوحدو ==")
        elif chat_scores:
            combined = chat_scores; log("== النقاط من الشات بوحدو ==")
        else:
            log("ما كاين حتى مصدر نقاط!"); sys.exit(1)
        combined = combined[:duration]
        if not is_kick and duration and args.top > 1:
            # فيديو قصير (YouTube): نخففو المسافة بين اللحظات باش يطلعو الكليبات المطلوبة.
            auto_gap = max(20, int(duration) // (args.top + 1))
            if auto_gap < args.min_gap:
                log(f"  فيديو قصير: نقصنا المسافة بين اللحظات من {args.min_gap}s لـ{auto_gap}s")
                args.min_gap = auto_gap
        segments = pick_peaks(combined, duration, args.top, pre, post, args.min_gap,
                              args.skip_intro, 10)

    # إثراء كل مقطع بمعلومات مفيدة
    for s in segments:
        lo, hi = s["start"], s["end"]
        if audio_dbs and lo < len(audio_dbs):
            seg = [max(d, -60.0) for d in audio_dbs[lo:min(hi, len(audio_dbs))]]
            s["avg_db"] = round(sum(seg) / len(seg), 1) if seg else None
            s["peak_db"] = round(max(seg), 1) if seg else None
        in_clip = [(o, u, c) for (o, u, c) in chat_msgs if lo <= o < hi]
        s["chat_count"] = len(in_clip)
        s["sample_chat"] = [f"{u}: {c}" for _, u, c in in_clip[:3]]
        s["range"] = f"{fmt_time(lo)} - {fmt_time(hi)}"
        _sep = "&" if "?" in args.source else "?"
        s["link"] = (f"{args.source}{_sep}t={s['peak']}" if is_url else args.source)

    # --- report ---
    report = {
        "title": title, "source": args.source, "duration_sec": duration,
        "duration": fmt_time(duration), "mode": args.mode, "quality": args.quality,
        "chat_messages_total": len(chat_msgs), "platform": platform,
        "chat_available": bool(is_kick and chat_msgs), "audio_only": (not chat_msgs),
        "reel": args.reel, "cam": (args.cam if args.reel else None), "segments": segments,
    }
    with open(os.path.join(args.outdir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = [f"🎬 أحسن لحظات: {title}", f"المصدر: {args.source}",
             f"المدة: {fmt_time(duration)} | الوضع: {args.mode} | الجودة: {args.quality}", ""]
    for s in segments:
        lines.append(f"#{s['rank']}  {s['range']}  (اللحظة القوية: {fmt_time(s['peak'])})")
        if s.get("score") is not None: lines.append(f"    النقاط: {s['score']}")
        if s.get("avg_db") is not None: lines.append(f"    الصوت: متوسط {s['avg_db']}dB | أقصى {s.get('peak_db')}dB")
        if is_kick:
            lines.append(f"    الشات فهاد المقطع: {s['chat_count']} مساج")
        for m in s.get("sample_chat", []):
            lines.append(f"      💬 {m[:90]}")
        if is_url: lines.append(f"    {'Kick' if is_kick else 'المصدر'}: {s['link']}")
        lines.append("")
    report_txt = os.path.join(args.outdir, "report.txt")
    with open(report_txt, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    log("\n" + "\n".join(lines))

    if args.report_only:
        log(f"report-only: التقرير فـ {report_txt} (بلا تقطيع)")
        return

    # --- cutting ---
    log("== كنقطع الكليبات ==")
    watermark = args.watermark
    if args.reel and watermark is None:
        slug = ((info or {}).get("uploader_id") or (info or {}).get("channel") or "")
        watermark = f"@{slug}" if slug else ""
    source_file = None
    if is_url and not is_kick:
        source_file = os.path.join(args.outdir, ".source_full.mp4")
        log("== كنجيب الفيديو المصدر كامل مرة وحدة باش نقطع منو (YouTube/مواقع أخرى) ==")
        download_source_file(args.source, args.quality, source_file, info)
        log(f"  المصدر جاهز: {os.path.getsize(source_file)//(1024*1024)}MB")
    for s in segments:
        out = os.path.join(args.outdir, f"highlight_{s['rank']:02d}_{fmt_short(s['start'])}_{args.quality}.mp4")
        stem, ext = os.path.splitext(out)
        raw = out
        if args.reel:
            out = stem + "_reel" + ext
            raw = stem + ".raw" + ext
        log(f"  #{s['rank']} {s['range']} -> {os.path.basename(out)}")
        if is_url and is_kick:
            cut_url(args.source, s["start"], s["end"], args.quality, raw)
        elif is_url:
            cut_local(source_file, s["start"], s["end"], raw)
        else:
            cut_local(args.source, s["start"], s["end"], raw)
        if args.reel:
            log(f"    -> تحويل reel ‏1080x1920 (cam: {args.cam})")
            convert_to_reel(raw, out, args.cam, args.cam_box, watermark or "")
            os.remove(raw)
        s["file"] = out
    if source_file and os.path.exists(source_file):
        os.remove(source_file)
        log("  (تم حذف ملف المصدر المؤقت)")
    with open(os.path.join(args.outdir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    log(f"\n✅ سالينا! الكليبات فـ {args.outdir}/ والتقرير فـ {report_txt}")

if __name__ == "__main__":
    main()
