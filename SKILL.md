---
name: video-summary
description: >-
  Capability-aware multimodal video summarization and structured study note
  generation across Antigravity, Claude Code, Codex, Cursor, Gemini CLI, and
  OpenCode. Use when the user asks to watch, analyze, or summarize a Bilibili,
  YouTube, or local video (including tabs open in their browser), or asks for
  timestamped, formula-accurate, keyframe-illustrated Markdown notes.
---

# Video Summary (Capability-Aware Adaptive Pipeline)

Automatically adapt to **your agent harness and model capabilities**—combining native audio/video ingestion, logged-in browser MCP extraction, FFmpeg scene-change keyframes (3x3 contact sheets), and optional ASR fallback so formulas, code, and spoken explanations stay accurate without heavy local GPU requirements.

## References & Helper Script

- CLI helper (relative to this skill directory): `./scripts/video_prep.py`
- Browser MCP Bilibili extraction (zero-cookie): [bilibili_browser_mcp.md](./references/bilibili_browser_mcp.md)
- Optional ASR backends (for non-audio harnesses): [asr_backends.md](./references/asr_backends.md)
- Harness & capability matrix: [harness_matrix.md](./references/harness_matrix.md)

---

## Step 0: Determine Your Capability Tier (`--capability`)

Pick the highest tier supported by **both** your harness file-reading tools and your active model (see [harness_matrix.md](./references/harness_matrix.md)):

- **`av` (Audio + Video)**: Harness can read `.mp4` and `.m4a` natively (e.g., Antigravity / Gemini).
- **`vision` (Images + Text)**: Harness can read images (`.jpg`/`.png`) and text, but NOT raw audio/video (e.g., Claude Code, Cursor, Codex with vision models).
- **`text` (Text Only)**: Only text input is supported.

Check runtime tools first if unsure:

```bash
python3 ./scripts/video_prep.py doctor
```

---

## Step 1: Identify Source & Optional Browser Context

1. Locate the video source: URL (Bilibili, YouTube, etc.), local file path, or an already-open browser tab.
2. **If Bilibili AND `chrome-devtools` MCP is available**:
   - Follow [bilibili_browser_mcp.md](./references/bilibili_browser_mcp.md) to read logged-in metadata, official chapters, AI/CC subtitles (`subtitle.json`), and UP-pinned errata comments directly from the user's open Chrome/Edge tab.
   - **Never** read, print, or write browser cookies / `SESSDATA` to disk.

---

## Step 2: Inspect Duration & Plan Mode

```bash
python3 ./scripts/video_prep.py inspect "<source>"
```

Mode selection happens automatically via `--capability`:
- `--capability av`: `<= 20 min` uses **`direct`** (1 fps compact MP4 + speech audio); `> 20 min` uses **`dual`** (subtitles/audio chunks + scene-change keyframes).
- `--capability vision`: uses **`dual`** (subtitles or `--asr-backend auto` + scene-change 3x3 contact sheets + on-demand full-res keyframes).
- `--capability text`: uses **`text`** (metadata + subtitles or `--asr-backend auto`, skipping heavy video downloads).

---

## Step 3: Run `prepare` & Ingest Assets

Omit `--out` to let `video_prep.py` use an isolated OS temporary directory (keeping the user's git workspace clean), or pass an explicit temporary path.

### Tier `av` (`direct` mode, <= 20 min)

```bash
python3 ./scripts/video_prep.py prepare "<source>" --capability av
```

- Pass `--with-keyframes` if the user wants embedded slide/board screenshots in a Markdown note.
- Read `compact.mp4` (or sequential `segments/part_*.mp4` if > 18 MB) with your media file reader to **hear speech and see frames simultaneously**.

### Tier `av` (> 20 min) or Tier `vision` (`dual` mode)

```bash
python3 ./scripts/video_prep.py prepare "<source>" --capability vision \
  [--subtitle-file "/path/to/subtitle.json"] \
  [--asr-backend auto]
```

1. **Text / Speech Track**:
   - If `transcript.txt` exists, read it completely.
   - Else if `audio_chunks/chunk_*.m4a` exists (Tier `av`), read each chunk sequentially to transcribe/comprehend speech.
   - Else if no subtitles exist in Tier `vision`, rerun with `--asr-backend auto` (or `transcribe` subcommand; see [asr_backends.md](./references/asr_backends.md)).
2. **Visual Track**:
   - Inspect all `sheets/sheet_*.jpg` to scan the 3x3 timestamped visual overview (`#NN  MM:SS`).
   - For any tile containing dense equations, small IDE code, or diagrams, inspect the full-resolution `keyframes/kf_*.jpg` (or run `extract-frame` at exact timestamps).

### Tier `text` (`text` mode)

```bash
python3 ./scripts/video_prep.py prepare "<source>" --capability text \
  [--subtitle-file "/path/to/subtitle.json"] \
  [--asr-backend auto]
```

Read `manifest.json` and `transcript.txt` (plus any chapters/comments fetched in Step 1).

---

## Step 4: Cross-Modal Verification & Note Synthesis

1. **Cross-check speech against visuals** (when visual frames are available):
   - Fix ASR/subtitle homophones, variable names, and mathematical notation using what is actually shown on slides, whiteboards, or code editors.
   - Incorporate UP-pinned errata or chapter markers when present.
2. **Structure the output clearly**:
   - **TL;DR**: 3–5 sentences capturing core thesis and takeaways.
   - **Chapter Timeline**: Clickable timestamp links (e.g., `[04:12](https://www.bilibili.com/video/BV...?t=252)` or YouTube `?t=252`).
   - **Detailed Notes**: Equations in clean LaTeX (`$...$` / `$$...$$`), code in fenced blocks, structured tables/bullets.
   - **Caveats / Errata**: Mention any pinned corrections or unreadable/clipped frames honestly; never fabricate unverified details.

---

## Step 5: Deliver & Clean Up

- If saving a persistent Markdown note file, copy only the selected embedded keyframes into a sibling `assets/` directory next to the `.md` note and link them with relative paths (`![caption](./assets/kf_001.jpg)`).
- Delete the temporary `workdir` printed in `manifest.json` after completing the summary so temporary downloads do not accumulate.
