# video-summary-skill

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](./pyproject.toml)
[![Multi-Harness](https://img.shields.io/badge/Harnesses-Antigravity%20%7C%20Claude%20Code%20%7C%20Codex%20%7C%20Cursor%20%7C%20OpenCode-10B981.svg)](#installation)

**Language:** English | [简体中文](./README.zh-CN.md)

A **capability-aware, cross-harness multimodal video summarization skill** for AI coding agents. It turns **1,000+ online video platforms** (via `yt-dlp`: YouTube, Bilibili, X/Twitter, Vimeo, TED, TikTok, direct `.mp4`/`.m3u8` streams, etc.) and **any local audio/video file** (screen recordings, lectures, meetings) into formula-accurate, timestamped, keyframe-illustrated Markdown notes—without forcing a GPU, heavy local ASR installs, or plaintext cookie exports.

---

## Supported Sources

- **1,000+ Online Platforms (`yt-dlp`)**: YouTube, Bilibili, X (Twitter), Vimeo, TED, TikTok, open courseware, and direct `.mp4` / `.m3u8` media links.
- **Any Local Audio/Video (`ffmpeg`)**: `.mp4`, `.mkv`, `.mov`, `.webm`, `.flv`, `.mp3`, `.m4a`—ideal for meeting recordings, local lectures, and screen captures.
- **Dedicated Bilibili Enhancement**: When paired with `chrome-devtools-mcp`, extracts logged-in AI/CC subtitles, multi-part chapters, and UP-pinned errata directly inside your open browser tab without touching disk cookies.
- **Scope & Limitations**:
  - Sites with strict login walls or anti-bot checks may require `--cookies-browser` or downloading the media locally first.
  - DRM-protected streams/courses (e.g., Netflix, Widevine) and ongoing live broadcasts are not supported.

---

## Architecture: 3-Tier Capability-Aware Pipeline

Instead of hardcoding a single rigid workflow, `video_prep.py` adapts automatically to **both the video length and what your AI harness/model can natively read**:

```mermaid
flowchart TD
    Src["Video Source: 1,000+ Online Platforms / Local Media / Open Browser Tab"]
    MCP{"chrome-devtools-mcp available?"}
    Edge["In-Tab WBI Fetch: Metadata, AI/CC Subtitles, Chapters, Pinned Errata (Zero Cookie Disk Write)"]
    Inspect["video_prep.py inspect (Duration + Subtitles)"]
    Tier{"Agent Capability Tier (--capability)"}

    TierAV["Tier av (Audio+Video: Antigravity / Gemini)"]
    TierVis["Tier vision (Images+Text: Claude Code / Cursor / Codex)"]
    TierTxt["Tier text (Text-Only LLMs)"]

    ShortAV["<= 20 min: direct mode (1fps compact.mp4 + mono speech)"]
    LongAV["> 20 min: dual mode (transcript/audio_chunks + 3x3 contact sheets)"]
    DualVis["dual mode: subtitles or optional ASR + 3x3 dHash-deduped contact sheets"]
    TextOnly["text mode: metadata + subtitles/ASR (skips video download)"]

    Verify["Cross-Modal Verification: Fix ASR Homophones, Equations (LaTeX), & Code"]
    Note["Structured Markdown Note + Clickable ?t= Timestamps + Embedded Keyframes"]

    Src --> MCP
    MCP -- Yes (Bilibili) --> Edge --> Inspect
    MCP -- No --> Inspect
    Inspect --> Tier
    Tier -- av --> ShortAV & LongAV
    Tier -- vision --> DualVis
    Tier -- text --> TextOnly
    ShortAV & LongAV & DualVis & TextOnly --> Verify --> Note
```

---

## Why This Skill?

1. **Capability-Aware Adaptation (`av` / `vision` / `text`)**:
   - **Native Audio+Video harnesses** (Antigravity / Gemini) read `1 fps` compact MP4 directly on short/medium videos—zero ASR needed, zero GPU required, hearing tone and seeing UI/equations at once.
   - **Vision+Text harnesses** (Claude Code, Cursor, Codex) get normalized transcripts (or optional local/API ASR) paired with **FFmpeg scene-change keyframes + Pillow dHash deduplication + 3×3 labeled contact sheets (`#NN  MM:SS`)** and on-demand full-res `extract-frame` zoom, cutting visual token cost dramatically.
   - **Text-only harnesses** cleanly skip heavy video downloads whenever subtitles exist.
2. **Zero-Cookie Browser MCP Synergy**:
   - Most Bilibili tools ask users to paste `SESSDATA` into plaintext files or fail on OS keychain locks. When paired with `chrome-devtools-mcp`, this skill reads AI/CC subtitles, official chapters, and UP-pinned errata directly inside your open Chrome/Edge tab (`credentials: 'include'`) without touching disk cookies.
3. **STEM-Grade Cross-Modal Verification**:
   - Uses screen visuals (slides, whiteboards, IDE code) to correct ASR/subtitle homophones, symbol errors, and variable names before rendering LaTeX equations and code blocks.
4. **Clean Workspace & Zero Lock-In**:
   - Intermediate media goes into the OS temp directory (`tempfile.gettempdir()`) and is cleaned up after delivery. Core script uses Python stdlib + `ffmpeg`/`yt-dlp`, with Pillow and ASR backends strictly optional.

---

## Prerequisites

- **Required**:
  - `python3` (`>= 3.9`)
  - `ffmpeg` and `ffprobe`
  - `yt-dlp` (recent `2025+` release recommended for reliable extraction across online platforms)
- **Recommended (Optional)**:
  - `Pillow` (`pip install Pillow`) — enables dHash keyframe deduplication and 3×3 contact sheet rendering.
  - **Optional ASR fallback** (only needed on `vision`/`text` harnesses when a video has no subtitles): `faster-whisper`, `whisper` CLI, or an OpenAI-compatible transcription API (`OPENAI_API_KEY`, `GROQ_API_KEY`, or `VIDEO_SUMMARY_ASR_API_KEY`).

Check your environment anytime:

```bash
python3 ./scripts/video_prep.py doctor
```

---

## Installation

Clone this repository and install for your target AI harness using `./install.sh` (or `python3 ./scripts/install.py` on Windows):

```bash
git clone https://github.com/Matisses987/video-summary-skill.git
cd video-summary-skill

# Antigravity (as a toggleable plugin bundle, default)
./install.sh --target antigravity-plugin

# Antigravity (as a global standalone skill)
./install.sh --target antigravity-skill

# Claude Code (~/.claude/skills/video-summary)
./install.sh --target claude

# Codex CLI (~/.codex/skills/video-summary)
./install.sh --target codex

# Cursor (~/.cursor/skills/video-summary)
./install.sh --target cursor

# OpenCode (~/.config/opencode/skills/video-summary)
./install.sh --target opencode

# Gemini CLI (~/.gemini/skills/video-summary)
./install.sh --target gemini-cli

# Project-scoped (.agents/skills/video-summary inside a repo)
./install.sh --target project --dir /path/to/your/repo
```

To preview without changing files, append `--dry-run`. To uninstall, run `./uninstall.sh --target <name>`.

---

## CLI Quick Reference (`scripts/video_prep.py`)

```bash
# 1. Check dependencies and ASR backends
python3 scripts/video_prep.py doctor

# 2. Inspect an online URL or local media file
python3 scripts/video_prep.py inspect "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
python3 scripts/video_prep.py inspect ./lecture_recording.mp4

# 3. Prepare assets for Antigravity / Gemini (av)
python3 scripts/video_prep.py prepare "<source>" --capability av --with-keyframes

# 4. Prepare assets for Claude Code / Cursor / Codex (vision + optional ASR fallback)
python3 scripts/video_prep.py prepare "<source>" --capability vision --asr-backend auto

# 5. Prepare text-only assets (skips video download when subtitles exist)
python3 scripts/video_prep.py prepare "<source>" --capability text

# 6. Extract full-resolution frames at explicit timestamps
python3 scripts/video_prep.py extract-frame ./video.mp4 --timestamps 12,01:25,03:40 --out ./frames

# 7. Normalize Bilibili JSON / WebVTT / SRT subtitles
python3 scripts/video_prep.py format-subtitles ./sub.json --out ./transcript.txt
```

---

## Security & Privacy

- **Zero cookie persistence**: Browser MCP instructions explicitly forbid reading or storing `document.cookie` or `SESSDATA`.
- **Clean git repos**: Media artifacts default to the OS temp directory (`$TMPDIR/video-summary/...`) rather than the user's project workspace.

## License

[MIT](./LICENSE)
