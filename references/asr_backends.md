# Optional ASR Backends (Speech-to-Text Fallback)

When a video has **no subtitles** and your harness/model cannot ingest `.mp4` or `.m4a` audio directly (e.g., Claude Code, Cursor, Codex, or text-only models), `video_prep.py` supports three zero-lock-in ASR backends via `transcribe` or `prepare --asr-backend ...`.

## Check Available Backends

```bash
python3 ./scripts/video_prep.py doctor
```

## Supported Backends

| Backend Flag | Type | Best For | Requirements / Env Vars |
| :--- | :--- | :--- | :--- |
| `openai-api` | Cloud / Self-hosted OpenAI-compatible `/v1/audio/transcriptions` | Thin laptops without a GPU; fast SenseVoice / Whisper Large | Set `OPENAI_API_KEY`, `GROQ_API_KEY`, or `VIDEO_SUMMARY_ASR_API_KEY` + optional `VIDEO_SUMMARY_ASR_BASE_URL` & `VIDEO_SUMMARY_ASR_MODEL` |
| `faster-whisper` | Local Python (CTranslate2) | Offline privacy; machines with NVIDIA GPU or CPU `int8` | `pip install faster-whisper` |
| `whisper` | Local CLI (`openai-whisper`) | Existing local Whisper CLI installs | `whisper` binary in `PATH` |
| `auto` | Auto-select | Picks `faster-whisper` -> `whisper` -> `openai-api` in order | Any of the above |

## API Provider Examples

### 1. OpenAI Whisper
```bash
export OPENAI_API_KEY="sk-..."
python3 ./scripts/video_prep.py prepare "<url>" --capability vision --asr-backend openai-api
```

### 2. Groq (`whisper-large-v3-turbo`, very fast)
```bash
export GROQ_API_KEY="gsk_..."
python3 ./scripts/video_prep.py prepare "<url>" --capability vision --asr-backend openai-api
```

### 3. Custom OpenAI-Compatible Endpoint (e.g., SiliconFlow SenseVoice / local Speaches)
```bash
export VIDEO_SUMMARY_ASR_BASE_URL="https://api.siliconflow.cn/v1"
export VIDEO_SUMMARY_ASR_MODEL="FunAudioLLM/SenseVoiceSmall"
export VIDEO_SUMMARY_ASR_API_KEY="sk-..."
python3 ./scripts/video_prep.py transcribe ./audio.m4a --out ./transcript.txt --backend openai-api
```

> Long audio is automatically segmented into `<= 15 min` mono 32 kbps AAC chunks before uploading, and chunk timestamps are offset back to the full timeline automatically.
