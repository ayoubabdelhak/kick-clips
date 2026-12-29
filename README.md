# Kick VOD & YouTube Highlights Extractor

A small Python CLI tool that finds the most exciting moments in a finished
Kick stream (VOD) **or a YouTube video** and cuts them into ready-to-post
clips.

On Kick it reads the chat replay and the audio, and cuts the clips straight
from the HLS manifest — **without downloading the whole video first**. On
YouTube (and any other `yt-dlp` site) there is no chat to read, so the moments
come from the audio alone, and the source video is downloaded once and cut
locally.

It combines two signals to score every second of the stream:

1. **Chat hype** — it pulls the VOD chat replay from Kick's messages API,
   maps each message to video time (`created_at - start_time`), and detects
   minutes with a spike of activity.
2. **Audio energy** — it streams the audio with `ffmpeg`, measures RMS level
   every second, clamps silence, and smooths over ~21s so sustained troughs of
   shouting/laughter score higher than a single spike.

The combined score is normalized (median / 95th-percentile) and the top peaks
(minimum gap apart) are cut into clips with `yt-dlp --download-sections`.

> If a stream's chat is almost empty, the tool automatically falls back to
> audio-only scoring.

---

## The website (easiest way)

**https://ayoubabdelhak.github.io/kick-clips/**

Paste a Kick VOD link **or a YouTube link**, pick how many clips, the length,
the quality and where the facecam sits, and press one button. No account, no
terminal.

- **Kick** — chat hype + audio energy, clips cut from the stream manifest.
- **YouTube** — audio energy only (there is no chat), full source downloaded
  once and cut locally, reels made with no cam crop. YouTube sometimes blocks
  GitHub's servers with *"confirm you're not a bot"*; see
  [YouTube from GitHub Actions](#youtube-from-github-actions) for the fix.

- The page lives in `docs/` and is served by GitHub Pages from `main` /docs.
- It starts the workflow through a small relay in `worker/` (a Cloudflare
  Worker holding a repo-scoped token), because a static page cannot start a
  GitHub run by itself. See `worker/README.md`.
- The finished clips are published as a GitHub release tagged with the request
  id, so each clip can be downloaded on its own. Releases older than 7 days are
  deleted automatically by the workflow.

If the relay is not configured, the page still validates the link and points
you at the Actions page below.

---

## Run it from your phone (GitHub Actions) — no computer needed

1. Open the **Actions** tab of this repo.
2. Pick **Make clips** on the left, then **Run workflow** on the right.
3. Paste the Kick VOD link and press the green **Run workflow** button.
4. Wait for the run to finish (the job prints the report at the bottom of the
   run page as well), then open the run and download **kick-clips-<number>**
   from the **Artifacts** section. It holds the clips plus `report.json` and
   `report.txt`.

What you can set when you start a run:

| Input | Default | What it does |
| --- | --- | --- |
| `vod_url` | — (required) | A Kick VOD link (`https://kick.com/<channel>/videos/<id>`) or a YouTube link (`https://www.youtube.com/watch?v=<id>`) |
| `clips` | `5` | How many clips to cut |
| `clip_len` | `60` | Length of each clip in seconds |
| `reel` | `yes` | Make vertical 1080x1920 clips for TikTok / Reels / Shorts |
| `cam` | `top` | Reel layout: `top` (cam enlarged on top), `overlay` (small cam over the game), `none` (no cam crop) |
| `cam_box` | `0.80,0.02,0.19,0.25` | Where the facecam sits in the source frame, `x,y,w,h` as fractions |
| `quality` | `720p` | Quality to cut from (`720p` / `480p` / `360p`) |

**The facecam box.** The default assumes a small facecam in the **top-right
corner** of the frame. If the camera sits somewhere else, change `cam_box`.
If the whole frame *is* the camera (an IRL or just-chatting stream, no
gameplay), set `cam` to `none`; otherwise the reel shows the camera twice and
looks wrong.

Artifacts are kept for 7 days and a single run can take up to ~90 minutes on a
long VOD.

### YouTube from GitHub Actions

YouTube treats GitHub's runners as suspicious and often answers with
**"Sign in to confirm you're not a bot"**. When that happens the run stops
before any clip is cut, and the reason is written to `error.txt` in the
release (and shown on the site).

Two ways around it:

1. **Cookies (works on GitHub Actions).** Export your YouTube cookies as a
   Netscape `cookies.txt` while signed in, then add a repository secret named
   `YT_COOKIES` with that file's content (Settings → Secrets and variables →
   Actions → New repository secret). The workflow writes it to `cookies.txt`
   and passes `--cookies-file` to the tool. Use a throwaway account if you
   care about the account: cookies used from a server IP can get flagged.
2. **Run it on your own machine** instead of Actions, where YouTube knows your
   IP:
   `python3 kick_tool.py "URL" --cookies-from-browser chrome`.

Some videos work from Actions without cookies, some don't — it depends on the
video and on the runner's IP that day. A run that fails for this reason is not
a bug in the tool.

---

## Requirements (local use)

- Python 3.10+
- [`yt-dlp`](https://github.com/yt-dlp/yt-dlp)
- `ffmpeg` (see install steps below)

## Quick start

```bash
git clone https://github.com/ayoubabdelhak/kick-clips.git
cd kick-clips

# 1) Python dependency
pip install -r requirements.txt

# 2) ffmpeg — Linux / WSL (downloads a portable static build into ./tools)
bash install_tools.sh
# macOS:  brew install ffmpeg   (then the script finds it in PATH)
# Windows: install ffmpeg from https://ffmpeg.org/download.html and add it to PATH
```

### Usage

```bash
# Video info only (title, duration, available qualities)
python3 kick_tool.py "https://kick.com/<channel>/videos/<vod-id>" --info

# Automatic highlights: top 5 moments, 60s each, 480p
python3 kick_tool.py "https://kick.com/<channel>/videos/<vod-id>" --mode auto --top 5 --quality 480p

# Longer clips: 3 clips of 2.5 minutes each
python3 kick_tool.py "https://kick.com/<channel>/videos/<vod-id>" \
  --mode auto --top 3 --clip-len 150 --pre 75 --post 75 --min-gap 240

# Chat-only or audio-only detection
python3 kick_tool.py "URL" --mode chat  --top 5
python3 kick_tool.py "URL" --mode audio --top 5 --quality 720p

# Manual timestamps (you pick the moments, the tool cuts them)
python3 kick_tool.py "URL" --mode manual --timestamps "10:20-10:50,32:00-32:40"

# Report only (peak times + scores, no cutting)
python3 kick_tool.py "URL" --mode auto --report-only

# Download the full VOD
python3 kick_tool.py "URL" --download-full --quality 720p

# Work on a local video file instead of a URL
python3 kick_tool.py local_video.mp4 --mode audio --top 5
```

### Reels: vertical 9:16 with cam on top

Add `--reel` to convert every clip to a 1080x1920 vertical video made for
TikTok / Reels / Shorts, in the style of popular clip edits:

- the streamer's facecam (cropped from its box in the source frame) is
  enlarged to full width on top,
- the gameplay plays below it, full width,
- the remaining space is filled with a blurred, darkened copy of the gameplay,
- the channel handle is drawn at the seam between cam and gameplay.

```bash
# 3 clips of 2.5 min, vertical with cam on top
python3 kick_tool.py "URL" --mode auto --top 3 --clip-len 150 --reel

# Cam as a small overlay instead, custom watermark
python3 kick_tool.py "URL" --mode auto --top 5 --reel --cam overlay --watermark "@YourName"

# If your facecam is not in the top-right corner, tell the tool where it is:
# --cam-box x,y,w,h as fractions of the frame (e.g. top-left cam:)
python3 kick_tool.py "URL" --mode auto --top 5 --reel --cam-box "0.02,0.02,0.20,0.25"

# Whole frame is the camera (IRL stream, no gameplay): no cam crop at all
python3 kick_tool.py "URL" --mode auto --top 5 --reel --cam none
```

> Tip: for reel output, prefer `--quality 720p` — the cam and gameplay are
> upscaled to 1080 wide, so starting from the highest available source
> quality makes a noticeable difference.

Reel clips are saved with a `_reel` suffix
(e.g. `highlight_01_00-06-02_480p_reel.mp4`).

## Options

| Option | Default | Description |
| --- | --- | --- |
| `--mode` | `auto` | `auto` (chat + audio), `chat`, `audio`, or `manual` |
| `--top` | `5` | Number of highlight clips |
| `--quality` | `480p` | Clip quality (`360p` / `480p` / `720p`) |
| `--clip-len` | `60` | Clip length in seconds |
| `--pre` / `--post` | `clip-len/3` / rest | Seconds before/after the peak moment |
| `--min-gap` | `120` | Minimum seconds between two selected moments |
| `--skip-intro` | `30` | Ignore the first N seconds (intros) |
| `--window` | `60` | Chat analysis window in seconds |
| `--audio-weight` / `--chat-weight` | `0.5` / `0.5` | Signal weights in `auto` mode |
| `--timestamps` | — | Manual mode ranges, e.g. `"10:20-10:50,32:00-32:40"` |
| `--outdir` | `highlights` | Output folder |
| `--report-only` | off | Write the report without cutting clips |
| `--download-full` | off | Download the full VOD instead of highlights |
| `--reel` | off | Convert clips to vertical 1080x1920 (TikTok/Reels) with cam on top |
| `--cam` | `top` | Facecam layout in reel mode: `top`, `overlay`, or `none` |
| `--cam-box` | `0.80,0.02,0.19,0.25` | Facecam position in the source frame (`x,y,w,h` fractions) |
| `--watermark` | `@<channel>` | Text drawn at the cam/gameplay seam in reel mode |
| `--cookies-from-browser` | — | Pass cookies from a local browser to `yt-dlp` (e.g. `chrome`) |
| `--cookies-file` | — | Pass a Netscape `cookies.txt` to `yt-dlp` (used by the workflow) |

## Output

```
highlights/
├── report.txt                              # human-readable report (times, scores, sample chat, Kick links)
├── report.json                             # machine-readable report
├── highlight_01_00-06-02_480p.mp4
├── highlight_02_00-03-57_480p.mp4
└── ...
```

Each clip is named by its rank and start time, and the report includes a
direct link (`?t=<seconds>` on Kick, `&t=<seconds>` on YouTube) to every peak
moment. `report.json` also carries `platform` (`kick` / `youtube` /
`generic`), `chat_available` and `audio_only`.

## How it works

1. **Metadata** — `yt-dlp` provides the title, duration, qualities, channel id
   and the stream start timestamp.
2. **Chat replay** — messages are fetched in 60-second windows by seeding
   `GET https://kick.com/api/v2/channels/{channel_id}/messages` with a
   microsecond cursor at each window's end, then mapped to video time.
3. **Audio analysis** — `ffmpeg` decodes the (low-quality) stream to 16 kHz
   mono PCM; RMS is computed per second in dBFS.
4. **Scoring & peak picking** — both signals are smoothed, clamped and
   normalized, merged with the configured weights, and peaks are selected
   greedily with a minimum-gap constraint.
5. **Cutting** — on Kick, `yt-dlp --download-sections` downloads only the
   needed ranges from the HLS manifest, so a 3-minute highlight from a 3-hour
   VOD only downloads ~3 minutes. On YouTube and other sites the source is
   downloaded once at the chosen quality, the clips are cut locally with
   `ffmpeg`, and the temporary source file is deleted.

## Notes & limitations

- Works on **finished, public VODs**. Live streams must finish first (the VOD
  stays available on the channel unless the streamer disabled VOD storage).
- The chat endpoint is an unofficial website API; it may change without
  notice. If chat is unavailable or very sparse, audio scoring still works.
- Quality options depend on what the VOD offers (typically up to 720p).
- The cut step hands `yt-dlp` the ffmpeg it found on the system (or in
  `./tools`). If ffmpeg is missing, the tool fails with a clear error; run
  `install_tools.sh` or install ffmpeg.
- Please respect creators' rights and Kick's Terms of Service: use this tool
  for personal/educational purposes, and credit the original streamer when
  posting clips.

## Project structure

```
.
├── kick_tool.py              # the tool (single file, no other Python modules needed)
├── install_tools.sh          # downloads a portable ffmpeg build into ./tools (Linux)
├── requirements.txt
├── .github/workflows/clips.yml   # "Run workflow" on your phone
├── LICENSE
└── .gitignore
```

`ffmpeg` binaries in `./tools/` are intentionally **not** committed — run
`install_tools.sh` (or install ffmpeg system-wide) instead.

## License

MIT — see [LICENSE](LICENSE).

