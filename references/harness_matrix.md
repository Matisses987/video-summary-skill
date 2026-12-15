# Harness & Model Capability Matrix

Use this table to pick the right `--capability` flag in `video_prep.py prepare`.

| Harness | Typical Model | Recommended `--capability` | How Media Is Read | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | Gemini (multimodal) | `av` (default) | Native `.mp4` / `.m4a` + `.jpg` + `.txt` | `<= 20 min` uses `direct` 1fps MP4; `> 20 min` uses `dual` (subtitles or `audio_chunks/` + 3x3 contact sheets) |
| **Gemini CLI** | Gemini (multimodal) | `av` or `vision` | Depending on file tool support | Use `vision` if your build only attaches images |
| **Claude Code** | Claude (vision + text) | `vision` | `transcript.txt` + `sheets/*.jpg` + `keyframes/*.jpg` | Use `--asr-backend auto` when videos lack subtitles |
| **Cursor / Windsurf** | Claude / GPT / Gemini | `vision` | `transcript.txt` + `sheets/*.jpg` + `keyframes/*.jpg` | Pair with `chrome-devtools-mcp` for logged-in Bilibili subtitles |
| **Codex CLI** | GPT (vision + text) | `vision` | `transcript.txt` + `sheets/*.jpg` + `keyframes/*.jpg` | Same as above |
| **OpenCode** | Various models | `vision` or `text` | Depends on active model | Use `text` for pure-text models |
| **Text-only CLI / CI** | Any text-only LLM | `text` | `manifest.json` + `transcript.txt` | Skips video downloads when URL subtitles are available |
