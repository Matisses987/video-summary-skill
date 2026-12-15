#!/usr/bin/env python3
"""Cross-platform, capability-aware media preparation CLI for AI video summarization."""

from __future__ import annotations

import argparse
import glob
import hashlib
import importlib.util
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

try:
    from PIL import Image, ImageDraw, ImageFont

    PIL_AVAILABLE = True
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]
    PIL_AVAILABLE = False


FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)

CAPABILITIES = ("av", "vision", "text")
MODES = ("auto", "direct", "dual", "text")
ASR_BACKENDS = ("none", "auto", "faster-whisper", "whisper", "openai-api")


def find_yt_dlp() -> str:
    """Locate yt-dlp, preferring user-local ~/.local/bin before system PATH."""
    exe_name = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
    local_bin = Path.home() / ".local" / "bin" / exe_name
    if local_bin.is_file() and os.access(local_bin, os.X_OK):
        return str(local_bin)
    found = shutil.which("yt-dlp")
    if found:
        return found
    raise FileNotFoundError(
        "yt-dlp executable not found. Install the latest official release or place it in PATH."
    )


def find_binary(name: str) -> str:
    """Locate a required CLI binary via PATH."""
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Required binary '{name}' not found in PATH.")


def is_url(source: str) -> bool:
    """Return True if source looks like an HTTP(S) URL."""
    return source.startswith("http://") or source.startswith("https://")


def default_workdir(source: str) -> Path:
    """Generate a deterministic cross-platform temp directory for a video source."""
    digest = hashlib.sha1(source.encode("utf-8", errors="replace")).hexdigest()[:12]
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(source).stem or "video").strip("_")[:24]
    slug = f"{stem or 'video'}_{digest}"
    return Path(tempfile.gettempdir()) / "video-summary" / slug


def run_cmd(cmd: list[str], capture: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a subprocess command and raise a descriptive error on failure."""
    proc = subprocess.run(
        cmd,
        text=True,
        capture_output=capture,
        check=False,
    )
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{err_msg}"
        )
    return proc


def format_timestamp(seconds: float) -> str:
    """Format seconds as MM:SS or HH:MM:SS."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_filename_ts(seconds: float) -> str:
    """Format seconds as filesystem-safe timestamp like 00m15s or 01h02m03s."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}h{minutes:02d}m{secs:02d}s"
    return f"{minutes:02d}m{secs:02d}s"


def parse_timestamp(raw: str) -> float:
    """Parse seconds, MM:SS, or HH:MM:SS string into float seconds."""
    text = raw.strip()
    if not text:
        raise ValueError("Empty timestamp value")
    if ":" not in text:
        val = float(text)
        if val < 0:
            raise ValueError(f"Timestamp must be non-negative: {raw}")
        return val
    parts = [float(p) for p in text.split(":")]
    if len(parts) == 2:
        minutes, secs = parts
        return minutes * 60.0 + secs
    if len(parts) == 3:
        hours, minutes, secs = parts
        return hours * 3600.0 + minutes * 60.0 + secs
    raise ValueError(f"Unsupported timestamp format: {raw}")


def resolve_mode(explicit_mode: str, capability: str, duration: float) -> str:
    """Resolve concrete processing mode from explicit flag, capability tier, and duration."""
    if explicit_mode != "auto":
        return explicit_mode
    if capability == "text":
        return "text"
    if capability == "vision":
        return "dual"
    return "direct" if duration <= 1200.0 else "dual"


def probe_media(media_path: Path) -> dict[str, Any]:
    """Run ffprobe to inspect duration, dimensions, and stream presence."""
    ffprobe = find_binary("ffprobe")
    proc = run_cmd(
        [
            ffprobe,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ]
    )
    data = json.loads(proc.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    video_streams = [s for s in streams if s.get("codec_type") == "video"]
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

    duration = float(fmt.get("duration") or 0.0)
    if duration <= 0 and video_streams:
        duration = float(video_streams[0].get("duration") or 0.0)
    if duration <= 0 and audio_streams:
        duration = float(audio_streams[0].get("duration") or 0.0)

    width = int(video_streams[0].get("width") or 0) if video_streams else 0
    height = int(video_streams[0].get("height") or 0) if video_streams else 0
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "has_video": bool(video_streams),
        "has_audio": bool(audio_streams),
        "format_name": fmt.get("format_name"),
    }


def parse_vtt_or_srt_timestamp(ts_str: str) -> float:
    """Convert HH:MM:SS.mmm or MM:SS,mmm subtitle timestamp into seconds."""
    return parse_timestamp(ts_str.strip().replace(",", "."))


def clean_subtitle_text(text: str) -> str:
    """Strip inline HTML/VTT tags and normalize whitespace."""
    no_tags = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s+", " ", no_tags).strip()


def load_subtitle_entries(input_path: Path) -> list[tuple[float, str]]:
    """Parse Bilibili JSON, WebVTT, or SRT into a list of (start_sec, text)."""
    raw_text = input_path.read_text(encoding="utf-8", errors="replace").lstrip("\ufeff")
    stripped = raw_text.strip()

    if stripped.startswith("{") or stripped.startswith("["):
        data = json.loads(stripped)
        body = data.get("body", []) if isinstance(data, dict) else data
        entries: list[tuple[float, str]] = []
        for item in body:
            if not isinstance(item, dict):
                continue
            start = float(item.get("from", item.get("start", 0.0)))
            content = clean_subtitle_text(str(item.get("content", item.get("text", ""))))
            if content:
                entries.append((start, content))
        return entries

    entries = []
    blocks = re.split(r"\r?\n\r?\n+", raw_text)
    ts_pattern = re.compile(
        r"(?P<start>(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*(?P<end>(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})"
    )
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if lines[0].startswith("WEBVTT") or lines[0].startswith(("NOTE", "STYLE", "REGION")):
            continue
        ts_idx = -1
        ts_match = None
        for idx, line in enumerate(lines):
            m = ts_pattern.search(line)
            if m:
                ts_idx = idx
                ts_match = m
                break
        if ts_match is None:
            continue
        start_sec = parse_vtt_or_srt_timestamp(ts_match.group("start"))
        joined = clean_subtitle_text(" ".join(lines[ts_idx + 1 :]))
        if joined:
            entries.append((start_sec, joined))
    return entries


def write_grouped_transcript(
    segments: list[tuple[float, str]], output_path: Path, merge_window: float = 18.0
) -> dict[str, Any]:
    """Deduplicate and group (start_sec, text) segments into timestamped paragraphs."""
    deduped: list[tuple[float, str]] = []
    for start, text in segments:
        cleaned = clean_subtitle_text(text)
        if not cleaned:
            continue
        if deduped and deduped[-1][1] == cleaned:
            continue
        deduped.append((start, cleaned))

    grouped_lines: list[str] = []
    bucket_start: float | None = None
    bucket_texts: list[str] = []

    for start, text in deduped:
        if bucket_start is None:
            bucket_start = start
            bucket_texts = [text]
        elif start - bucket_start <= merge_window:
            bucket_texts.append(text)
        else:
            grouped_lines.append(f"[{format_timestamp(bucket_start)}] {' '.join(bucket_texts)}")
            bucket_start = start
            bucket_texts = [text]

    if bucket_start is not None and bucket_texts:
        grouped_lines.append(f"[{format_timestamp(bucket_start)}] {' '.join(bucket_texts)}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        "\n".join(grouped_lines) + ("\n" if grouped_lines else ""),
        encoding="utf-8",
    )
    return {
        "entries": len(deduped),
        "lines": len(grouped_lines),
        "output_path": str(output_path),
    }


def format_subtitles_file(
    input_path: Path, output_path: Path, merge_window: float = 18.0
) -> dict[str, Any]:
    """Convert raw subtitle file into compact timestamp-grouped transcript text."""
    return write_grouped_transcript(
        load_subtitle_entries(input_path),
        output_path,
        merge_window=merge_window,
    )


def compute_dhash(img_path: Path) -> int:
    """Compute a 64-bit horizontal difference hash (dHash) using Pillow."""
    if not PIL_AVAILABLE:
        raise RuntimeError("Pillow is required for dHash computation.")
    with Image.open(img_path) as img:
        gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
        pixels = list(gray.getdata())
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            if pixels[offset + col] > pixels[offset + col + 1]:
                bits |= 1 << (row * 8 + col)
    return bits


def hamming_distance(a: int, b: int) -> int:
    """Return Hamming distance between two 64-bit integer hashes."""
    return bin(a ^ b).count("1")


def load_font(size: int = 20) -> Any:
    """Load a bold TrueType font if available, falling back cleanly."""
    if not PIL_AVAILABLE:
        return None
    for font_path in FONT_CANDIDATES:
        if Path(font_path).is_file():
            try:
                return ImageFont.truetype(font_path, size=size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def build_contact_sheets(
    keyframes: list[dict[str, Any]], sheets_dir: Path
) -> list[str]:
    """Render 3x3 contact sheets with readable index and timestamp labels."""
    if not PIL_AVAILABLE or not keyframes:
        return []
    sheets_dir.mkdir(parents=True, exist_ok=True)

    tile_w, tile_h = 480, 270
    header_h = 34
    cell_w, cell_h = tile_w, tile_h + header_h
    cols, rows = 3, 3
    per_sheet = cols * rows
    pad = 12
    font = load_font(size=20)
    sheet_paths: list[str] = []

    for sheet_idx in range(0, len(keyframes), per_sheet):
        chunk = keyframes[sheet_idx : sheet_idx + per_sheet]
        n_rows = (len(chunk) + cols - 1) // cols
        canvas_w = cols * cell_w + (cols + 1) * pad
        canvas_h = n_rows * cell_h + (n_rows + 1) * pad
        canvas = Image.new("RGB", (canvas_w, canvas_h), (24, 24, 27))
        draw = ImageDraw.Draw(canvas)

        for local_i, kf in enumerate(chunk):
            r = local_i // cols
            c = local_i % cols
            x0 = pad + c * (cell_w + pad)
            y0 = pad + r * (cell_h + pad)

            draw.rectangle(
                [x0, y0, x0 + cell_w - 1, y0 + header_h - 1],
                fill=(39, 39, 42),
            )
            label = f"#{kf['index']:02d}  {kf['timestamp_str']}"
            draw.text((x0 + 10, y0 + 6), label, fill=(244, 244, 245), font=font)

            thumb_box_y0 = y0 + header_h
            draw.rectangle(
                [x0, thumb_box_y0, x0 + tile_w - 1, thumb_box_y0 + tile_h - 1],
                fill=(30, 30, 30),
            )
            with Image.open(kf["path"]) as src:
                img = src.convert("RGB")
                img.thumbnail((tile_w, tile_h), Image.Resampling.LANCZOS)
                paste_x = x0 + (tile_w - img.width) // 2
                paste_y = thumb_box_y0 + (tile_h - img.height) // 2
                canvas.paste(img, (paste_x, paste_y))

        out_path = sheets_dir / f"sheet_{(sheet_idx // per_sheet) + 1:02d}.jpg"
        canvas.save(out_path, format="JPEG", quality=90)
        sheet_paths.append(str(out_path))

    return sheet_paths


def extract_keyframes_and_sheets(
    video_path: Path,
    workdir: Path,
    duration: float,
    scene_threshold: float,
    min_interval: float,
    max_frames: int,
    warnings: list[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract scene-change keyframes, deduplicate via dHash (when Pillow available), and build sheets."""
    ffmpeg = find_binary("ffmpeg")
    keyframes_dir = workdir / "keyframes"
    sheets_dir = workdir / "sheets"
    keyframes_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=str(workdir), prefix="_raw_kf_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        pattern = str(tmp_path / "raw_%05d.jpg")
        vf = (
            f"select='eq(n,0)+gt(scene,{scene_threshold})',"
            "showinfo,scale=-2:'min(720,ih)'"
        )
        proc = run_cmd(
            [
                ffmpeg,
                "-y",
                "-i",
                str(video_path),
                "-vf",
                vf,
                "-fps_mode",
                "vfr",
                "-q:v",
                "3",
                pattern,
            ]
        )
        pts_matches = re.findall(r"pts_time:(\d+(?:\.\d+)?)", proc.stderr)
        raw_files = sorted(tmp_path.glob("raw_*.jpg"))
        candidates: list[tuple[float, Path]] = []
        for idx, img_file in enumerate(raw_files):
            ts = float(pts_matches[idx]) if idx < len(pts_matches) else 0.0
            candidates.append((ts, img_file))

        min_needed = max(3, min(8, int(duration // 90) + 1)) if duration > 0 else 1
        if len(candidates) < min_needed and duration > 0:
            uniform_dir = tmp_path / "uniform"
            uniform_dir.mkdir(exist_ok=True)
            step = max(3.0, duration / float(max(min_needed, 6)))
            u_proc = run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(video_path),
                    "-vf",
                    f"fps=1/{step:.3f},showinfo,scale=-2:'min(720,ih)'",
                    "-q:v",
                    "3",
                    str(uniform_dir / "uni_%05d.jpg"),
                ]
            )
            u_pts = re.findall(r"pts_time:(\d+(?:\.\d+)?)", u_proc.stderr)
            u_files = sorted(uniform_dir.glob("uni_*.jpg"))
            for idx, img_file in enumerate(u_files):
                ts = float(u_pts[idx]) if idx < len(u_pts) else idx * step
                candidates.append((ts, img_file))
            candidates.sort(key=lambda item: item[0])

        kept: list[tuple[float, Path]] = []
        last_t: float | None = None
        last_hash: int | None = None
        if not PIL_AVAILABLE:
            warnings.append(
                "Pillow not installed; skipped dHash dedup and contact sheet rendering."
            )

        for ts, img_file in candidates:
            if last_t is None:
                kept.append((ts, img_file))
                last_t = ts
                last_hash = compute_dhash(img_file) if PIL_AVAILABLE else None
                continue
            if ts - last_t < min_interval:
                continue
            if PIL_AVAILABLE and last_hash is not None:
                cur_hash = compute_dhash(img_file)
                dist = hamming_distance(cur_hash, last_hash)
                if dist <= 6 and (ts - last_t) < 180.0:
                    continue
                last_hash = cur_hash
            kept.append((ts, img_file))
            last_t = ts

        if len(kept) > max_frames and max_frames >= 2:
            indices = [
                round(i * (len(kept) - 1) / (max_frames - 1))
                for i in range(max_frames)
            ]
            seen_idx: list[int] = []
            for idx in indices:
                if not seen_idx or seen_idx[-1] != idx:
                    seen_idx.append(idx)
            kept = [kept[idx] for idx in seen_idx]

        keyframes_meta: list[dict[str, Any]] = []
        for idx, (ts, src_file) in enumerate(kept, start=1):
            ts_label = format_filename_ts(ts)
            dest = keyframes_dir / f"kf_{idx:03d}_{ts_label}.jpg"
            shutil.copy2(src_file, dest)
            keyframes_meta.append(
                {
                    "index": idx,
                    "timestamp": round(ts, 2),
                    "timestamp_str": format_timestamp(ts),
                    "path": str(dest),
                }
            )

    sheet_paths = build_contact_sheets(keyframes_meta, sheets_dir)
    return keyframes_meta, sheet_paths


def choose_downloaded_subtitle(raw_dir: Path) -> Path | None:
    """Pick the best downloaded subtitle file in raw_dir (preferring Chinese)."""
    candidates = [
        p
        for p in sorted(raw_dir.iterdir())
        if p.is_file()
        and p.suffix.lower() in {".vtt", ".srt", ".json"}
        and not p.name.endswith(".info.json")
    ]
    if not candidates:
        return None
    for lang_hint in ("zh-hans", "zh-cn", "ai-zh", "zh", "en"):
        for path in candidates:
            if lang_hint in path.name.lower():
                return path
    return candidates[0]


def detect_asr_environment() -> dict[str, Any]:
    """Inspect locally installed ASR libraries and API environment variables."""
    has_faster_whisper = importlib.util.find_spec("faster_whisper") is not None
    whisper_cli = shutil.which("whisper")
    api_env_present = {
        key: bool(os.environ.get(key))
        for key in ("VIDEO_SUMMARY_ASR_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY")
    }
    return {
        "faster_whisper": has_faster_whisper,
        "whisper_cli": whisper_cli,
        "api_base": os.environ.get("VIDEO_SUMMARY_ASR_BASE_URL") or None,
        "api_keys_present": api_env_present,
    }


def resolve_asr_backend(requested: str) -> str | None:
    """Pick a concrete ASR backend from user choice or available environment."""
    if requested == "none":
        return None
    env = detect_asr_environment()
    if requested == "auto":
        if env["faster_whisper"]:
            return "faster-whisper"
        if env["whisper_cli"]:
            return "whisper"
        if any(env["api_keys_present"].values()):
            return "openai-api"
        return None
    return requested


def resolve_openai_api_config(
    api_base: str | None, api_model: str | None, api_key_env: str | None
) -> tuple[str, str, str]:
    """Resolve OpenAI-compatible ASR endpoint URL, model name, and API key."""
    base = (
        api_base
        or os.environ.get("VIDEO_SUMMARY_ASR_BASE_URL")
        or (
            "https://api.groq.com/openai/v1"
            if os.environ.get("GROQ_API_KEY") and not os.environ.get("OPENAI_API_KEY")
            else "https://api.openai.com/v1"
        )
    ).rstrip("/")
    model = (
        api_model
        or os.environ.get("VIDEO_SUMMARY_ASR_MODEL")
        or (
            "whisper-large-v3-turbo"
            if "groq.com" in base
            else "whisper-1"
        )
    )
    candidate_keys = (
        [api_key_env]
        if api_key_env
        else ["VIDEO_SUMMARY_ASR_API_KEY", "OPENAI_API_KEY", "GROQ_API_KEY"]
    )
    api_key = ""
    for k in candidate_keys:
        if k and os.environ.get(k):
            api_key = os.environ[k]
            break
    if not api_key:
        raise RuntimeError(
            "No ASR API key found in environment (checked VIDEO_SUMMARY_ASR_API_KEY, OPENAI_API_KEY, GROQ_API_KEY)."
        )
    return base, model, api_key


def post_multipart_transcription(
    audio_path: Path,
    api_base: str,
    api_key: str,
    model: str,
    language: str | None,
) -> dict[str, Any]:
    """Call an OpenAI-compatible /audio/transcriptions endpoint using Python stdlib."""
    boundary = f"----VideoSummaryBoundary{uuid.uuid4().hex}"
    fields: list[tuple[str, str]] = [
        ("model", model),
        ("response_format", "verbose_json"),
    ]
    if language and language != "auto":
        fields.append(("language", language))

    parts: list[bytes] = []
    for name, val in fields:
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{val}\r\n"
            ).encode("utf-8")
        )

    mime_type = mimetypes.guess_type(audio_path.name)[0] or "audio/mp4"
    file_bytes = audio_path.read_bytes()
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{audio_path.name}"\r\n'
            f"Content-Type: {mime_type}\r\n\r\n"
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(parts)

    url = f"{api_base}/audio/transcriptions"
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"ASR API request failed ({exc.code}): {detail}") from exc


def extract_speech_chunks(
    media_path: Path, chunk_dir: Path, chunk_minutes: int = 15
) -> list[tuple[float, Path]]:
    """Extract compact mono 16kHz speech audio chunks (<=20MB safe for APIs)."""
    ffmpeg = find_binary("ffmpeg")
    chunk_dir.mkdir(parents=True, exist_ok=True)
    chunk_sec = max(60, chunk_minutes * 60)
    run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(media_path),
            "-vn",
            "-c:a",
            "aac",
            "-ac",
            "1",
            "-b:a",
            "32k",
            "-ar",
            "16000",
            "-f",
            "segment",
            "-segment_time",
            str(chunk_sec),
            str(chunk_dir / "chunk_%02d.m4a"),
        ]
    )
    files = sorted(chunk_dir.glob("chunk_*.m4a"))
    results: list[tuple[float, Path]] = []
    offset = 0.0
    for f in files:
        results.append((offset, f))
        info = probe_media(f)
        offset += info["duration"] if info["duration"] > 0 else float(chunk_sec)
    return results


def run_asr_transcription(
    media_path: Path,
    out_path: Path,
    backend: str,
    model_name: str = "base",
    language: str = "auto",
    api_base: str | None = None,
    api_model: str | None = None,
    api_key_env: str | None = None,
    merge_window: float = 18.0,
) -> dict[str, Any]:
    """Transcribe local video or audio into grouped transcript.txt."""
    resolved = resolve_asr_backend(backend)
    if resolved is None:
        raise RuntimeError(
            "No ASR backend available. Install faster-whisper / whisper, or set OPENAI_API_KEY / GROQ_API_KEY / VIDEO_SUMMARY_ASR_API_KEY."
        )

    segments: list[tuple[float, str]] = []

    if resolved == "faster-whisper":
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]

        try:
            model = WhisperModel(model_name, device="auto", compute_type="default")
        except Exception:
            model = WhisperModel(model_name, device="cpu", compute_type="int8")

        lang_arg = None if language == "auto" else language
        raw_segs, _ = model.transcribe(str(media_path), language=lang_arg, vad_filter=True)
        for seg in raw_segs:
            segments.append((float(seg.start), str(seg.text)))

    elif resolved == "whisper":
        whisper_bin = find_binary("whisper")
        with tempfile.TemporaryDirectory(prefix="vs_whisper_") as tmp_dir:
            cmd = [
                whisper_bin,
                str(media_path),
                "--model",
                model_name,
                "--output_format",
                "json",
                "--output_dir",
                tmp_dir,
            ]
            if language != "auto":
                cmd.extend(["--language", language])
            run_cmd(cmd)
            json_files = sorted(Path(tmp_dir).glob("*.json"))
            if not json_files:
                raise RuntimeError("whisper CLI produced no JSON output.")
            data = json.loads(json_files[0].read_text(encoding="utf-8", errors="replace"))
            for seg in data.get("segments", []):
                segments.append((float(seg.get("start", 0.0)), str(seg.get("text", ""))))

    elif resolved == "openai-api":
        base, ep_model, api_key = resolve_openai_api_config(api_base, api_model, api_key_env)
        with tempfile.TemporaryDirectory(prefix="vs_asr_chunks_") as tmp_dir:
            chunks = extract_speech_chunks(media_path, Path(tmp_dir), chunk_minutes=15)
            for offset, chunk_path in chunks:
                resp = post_multipart_transcription(
                    chunk_path,
                    base,
                    api_key,
                    ep_model,
                    None if language == "auto" else language,
                )
                chunk_segs = resp.get("segments")
                if isinstance(chunk_segs, list) and chunk_segs:
                    for seg in chunk_segs:
                        segments.append(
                            (offset + float(seg.get("start", 0.0)), str(seg.get("text", "")))
                        )
                elif resp.get("text"):
                    segments.append((offset, str(resp["text"])))
    else:
        raise ValueError(f"Unsupported ASR backend: {resolved}")

    summary = write_grouped_transcript(segments, out_path, merge_window=merge_window)
    summary["backend"] = resolved
    return summary


def cmd_doctor(_: argparse.Namespace) -> None:
    """Check runtime dependencies, versions, and optional ASR capabilities."""
    warnings: list[str] = []
    yt_dlp_path: str | None = None
    yt_dlp_version: str | None = None
    try:
        yt_dlp_path = find_yt_dlp()
        yt_dlp_version = run_cmd([yt_dlp_path, "--version"]).stdout.strip()
        year_match = re.match(r"^(\d{4})\.", yt_dlp_version)
        if year_match and int(year_match.group(1)) < 2025:
            warnings.append(
                f"yt-dlp version {yt_dlp_version} is outdated; upgrade to >= 2025.x for reliable Bilibili/YouTube extraction."
            )
    except Exception as exc:  # noqa: BLE001
        warnings.append(str(exc))

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if not ffmpeg_path or not ffprobe_path:
        warnings.append("ffmpeg/ffprobe missing from PATH.")

    report = {
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "yt_dlp": {"path": yt_dlp_path, "version": yt_dlp_version},
        "ffmpeg": ffmpeg_path,
        "ffprobe": ffprobe_path,
        "pillow": PIL_AVAILABLE,
        "asr": detect_asr_environment(),
        "warnings": warnings,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_inspect(args: argparse.Namespace) -> None:
    """Inspect metadata, chapters, subtitles, and capability-aware recommendations."""
    source = args.source
    if is_url(source):
        yt_dlp = find_yt_dlp()
        cmd = [yt_dlp, "--dump-single-json", "--no-playlist", "--no-warnings"]
        if args.cookies_browser:
            cmd.extend(["--cookies-from-browser", args.cookies_browser])
        cmd.append(source)
        info = json.loads(run_cmd(cmd).stdout)
        duration = float(info.get("duration") or 0.0)
        chapters = [
            {
                "start_time": float(ch.get("start_time") or 0.0),
                "end_time": float(ch.get("end_time") or 0.0),
                "title": str(ch.get("title") or ""),
            }
            for ch in (info.get("chapters") or [])
        ]
        result = {
            "source": source,
            "is_url": True,
            "title": info.get("title"),
            "uploader": info.get("uploader") or info.get("channel"),
            "duration": duration,
            "webpage_url": info.get("webpage_url") or source,
            "description": str(info.get("description") or "")[:2000],
            "chapters": chapters,
            "subtitles": sorted(list((info.get("subtitles") or {}).keys())),
            "automatic_captions": sorted(
                list((info.get("automatic_captions") or {}).keys())
            ),
            "recommended_mode": resolve_mode("auto", "av", duration),
            "recommended_modes": {
                cap: resolve_mode("auto", cap, duration) for cap in CAPABILITIES
            },
        }
    else:
        src_path = Path(source).expanduser().resolve()
        if not src_path.is_file():
            raise FileNotFoundError(f"Local media file not found: {src_path}")
        meta = probe_media(src_path)
        duration = meta["duration"]
        result = {
            "source": str(src_path),
            "is_url": False,
            "title": src_path.stem,
            "uploader": None,
            "duration": duration,
            "webpage_url": None,
            "description": "",
            "chapters": [],
            "subtitles": [],
            "automatic_captions": [],
            "recommended_mode": resolve_mode("auto", "av", duration),
            "recommended_modes": {
                cap: resolve_mode("auto", cap, duration) for cap in CAPABILITIES
            },
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_format_subtitles(args: argparse.Namespace) -> None:
    """Format a Bilibili JSON, VTT, or SRT subtitle file into transcript.txt."""
    input_path = Path(args.input).expanduser().resolve()
    output_path = Path(args.out).expanduser().resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f"Subtitle file not found: {input_path}")
    summary = format_subtitles_file(input_path, output_path, args.merge_window)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def cmd_extract_frame(args: argparse.Namespace) -> None:
    """Extract high-resolution frames at explicit timestamps."""
    video_path = Path(args.video).expanduser().resolve()
    out_dir = Path(args.out).expanduser().resolve()
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_binary("ffmpeg")

    outputs: list[dict[str, Any]] = []
    for raw_ts in args.timestamps.split(","):
        if not raw_ts.strip():
            continue
        ts = parse_timestamp(raw_ts)
        label = format_filename_ts(ts)
        frame_path = out_dir / f"frame_{label}.jpg"
        run_cmd(
            [
                ffmpeg,
                "-y",
                "-ss",
                f"{ts:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                f"scale=-2:'min({args.max_height},ih)'",
                "-q:v",
                "2",
                str(frame_path),
            ]
        )
        outputs.append(
            {
                "timestamp": round(ts, 2),
                "label": format_timestamp(ts),
                "path": str(frame_path),
            }
        )
    print(json.dumps(outputs, ensure_ascii=False, indent=2))


def cmd_transcribe(args: argparse.Namespace) -> None:
    """Transcribe a video or audio file using an available local or API ASR backend."""
    media_path = Path(args.media).expanduser().resolve()
    out_path = Path(args.out).expanduser().resolve()
    if not media_path.is_file():
        raise FileNotFoundError(f"Media file not found: {media_path}")
    summary = run_asr_transcription(
        media_path=media_path,
        out_path=out_path,
        backend=args.backend,
        model_name=args.model,
        language=args.language,
        api_base=args.api_base,
        api_model=args.api_model,
        api_key_env=args.api_key_env,
        merge_window=args.merge_window,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def acquire_source_media(
    source: str,
    workdir: Path,
    max_height: int,
    cookies_browser: str | None,
    download_video: bool = True,
    audio_only: bool = False,
) -> tuple[Path | None, dict[str, Any]]:
    """Resolve local media or fetch URL subtitles/metadata (and media when required)."""
    if not is_url(source):
        local_path = Path(source).expanduser().resolve()
        if not local_path.is_file():
            raise FileNotFoundError(f"Media file not found: {local_path}")
        return local_path, {"title": local_path.stem}

    raw_dir = workdir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    yt_dlp = find_yt_dlp()
    cmd = [
        yt_dlp,
        "--no-playlist",
        "--write-subs",
        "--write-auto-subs",
        "--sub-langs",
        "zh.*,zh-Hans,zh-CN,ai-zh,en.*",
        "--write-info-json",
        "-o",
        str(raw_dir / "video.%(ext)s"),
    ]
    if not download_video and not audio_only:
        cmd.append("--skip-download")
    elif audio_only:
        cmd.extend(["-f", "ba/best"])
    else:
        fmt = f"bv*[height<={max_height}]+ba/b[height<={max_height}]/best"
        cmd.extend(["-f", fmt, "--merge-output-format", "mp4"])

    if cookies_browser:
        cmd.extend(["--cookies-from-browser", cookies_browser])
    cmd.append(source)
    run_cmd(cmd)

    media_path: Path | None = None
    if download_video or audio_only:
        mp4_candidates = sorted(raw_dir.glob("video*.mp4"))
        if mp4_candidates:
            media_path = mp4_candidates[0]
        else:
            media_files = [
                p
                for p in sorted(raw_dir.iterdir())
                if p.is_file()
                and p.suffix.lower()
                in {".mp4", ".mkv", ".webm", ".mov", ".m4a", ".mp3", ".opus", ".aac"}
            ]
            if media_files:
                media_path = media_files[0]

    info_meta: dict[str, Any] = {}
    info_files = sorted(raw_dir.glob("*.info.json"))
    if info_files:
        info_data = json.loads(info_files[0].read_text(encoding="utf-8", errors="replace"))
        info_meta = {
            "title": info_data.get("title"),
            "uploader": info_data.get("uploader") or info_data.get("channel"),
            "webpage_url": info_data.get("webpage_url") or source,
            "duration": float(info_data.get("duration") or 0.0),
            "chapters": info_data.get("chapters") or [],
        }
    return media_path, info_meta


def cmd_prepare(args: argparse.Namespace) -> None:
    """Prepare capability-aware media assets (direct, dual, or text mode)."""
    workdir = (
        Path(args.out).expanduser().resolve()
        if args.out
        else default_workdir(args.source)
    )
    workdir.mkdir(parents=True, exist_ok=True)
    ffmpeg = find_binary("ffmpeg")
    warnings: list[str] = []

    # Fast path for text capability on URLs: try skipping heavy video download first.
    if is_url(args.source) and args.mode == "text" or (
        is_url(args.source) and args.mode == "auto" and args.capability == "text"
    ):
        _, info_meta = acquire_source_media(
            args.source,
            workdir,
            args.max_height,
            args.cookies_browser,
            download_video=False,
            audio_only=False,
        )
        duration = float(info_meta.get("duration") or 0.0)
        sub_source = (
            Path(args.subtitle_file).expanduser().resolve()
            if args.subtitle_file
            else choose_downloaded_subtitle(workdir / "raw")
        )
        transcript_path: Path | None = None
        asr_used: str | None = None
        audio_chunks: list[str] = []
        media_path: Path | None = None

        if sub_source is not None:
            transcript_path = workdir / "transcript.txt"
            format_subtitles_file(sub_source, transcript_path)
        elif args.asr_backend != "none":
            media_path, _ = acquire_source_media(
                args.source,
                workdir,
                args.max_height,
                args.cookies_browser,
                download_video=False,
                audio_only=True,
            )
            if media_path is not None:
                if duration <= 0:
                    duration = probe_media(media_path)["duration"]
                resolved_asr = resolve_asr_backend(args.asr_backend)
                if resolved_asr is not None:
                    transcript_path = workdir / "transcript.txt"
                    asr_res = run_asr_transcription(
                        media_path, transcript_path, resolved_asr
                    )
                    asr_used = asr_res.get("backend")
                else:
                    warnings.append(
                        "No subtitles found and no ASR backend detected; audio downloaded for inspection."
                    )
        else:
            warnings.append(
                "Text capability mode found no subtitles and --asr-backend=none."
            )

        manifest = {
            "source": args.source,
            "video_path": str(media_path) if media_path else None,
            "workdir": str(workdir),
            "capability": args.capability,
            "mode": "text",
            "duration": round(duration, 2),
            "duration_str": format_timestamp(duration),
            "has_audio": media_path is not None,
            "has_video": False,
            "meta": info_meta,
            "transcript_path": str(transcript_path) if transcript_path else None,
            "asr_backend_used": asr_used,
            "compact_video": None,
            "compact_size_mb": None,
            "segments": [],
            "audio_chunks": audio_chunks,
            "keyframe_count": 0,
            "keyframes": [],
            "sheets": [],
            "warnings": warnings,
        }
        (workdir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
        return

    media_path, info_meta = acquire_source_media(
        args.source, workdir, args.max_height, args.cookies_browser
    )
    if media_path is None:
        raise FileNotFoundError("Could not resolve local or downloaded media file.")

    media_probe = probe_media(media_path)
    duration = media_probe["duration"]
    mode = resolve_mode(args.mode, args.capability, duration)

    transcript_path = None
    sub_source: Path | None = None
    if args.subtitle_file:
        sub_source = Path(args.subtitle_file).expanduser().resolve()
        if not sub_source.is_file():
            raise FileNotFoundError(f"Subtitle file not found: {sub_source}")
    elif (workdir / "raw").is_dir():
        sub_source = choose_downloaded_subtitle(workdir / "raw")

    if sub_source is not None:
        transcript_path = workdir / "transcript.txt"
        format_subtitles_file(sub_source, transcript_path)

    compact_video: str | None = None
    compact_size_mb: float | None = None
    segments: list[str] = []
    audio_chunks: list[str] = []
    keyframes: list[dict[str, Any]] = []
    sheets: list[str] = []
    asr_used = None

    if mode == "text":
        if transcript_path is None and media_probe["has_audio"] and args.asr_backend != "none":
            resolved_asr = resolve_asr_backend(args.asr_backend)
            if resolved_asr is not None:
                transcript_path = workdir / "transcript.txt"
                asr_res = run_asr_transcription(media_path, transcript_path, resolved_asr)
                asr_used = asr_res.get("backend")
            else:
                warnings.append(
                    "No subtitles found and no ASR backend available for text mode."
                )
    elif mode == "direct":
        compact_path = workdir / "compact.mp4"
        cmd = [
            ffmpeg,
            "-y",
            "-i",
            str(media_path),
            "-vf",
            f"fps={args.fps},scale=-2:'min({args.max_height},ih)'",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "28",
            "-pix_fmt",
            "yuv420p",
        ]
        if media_probe["has_audio"]:
            cmd.extend(["-c:a", "aac", "-ac", "1", "-b:a", "48k", "-ar", "16000"])
        else:
            cmd.append("-an")
        cmd.extend(["-movflags", "+faststart", str(compact_path)])
        run_cmd(cmd)

        compact_video = str(compact_path)
        compact_size_mb = round(compact_path.stat().st_size / (1024 * 1024), 2)

        if compact_size_mb > args.max_mb and duration > 0:
            seg_dir = workdir / "segments"
            seg_dir.mkdir(parents=True, exist_ok=True)
            seg_sec = max(120, int(duration * (args.max_mb * 0.85) / compact_size_mb))
            run_cmd(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(compact_path),
                    "-f",
                    "segment",
                    "-segment_time",
                    str(seg_sec),
                    "-reset_timestamps",
                    "1",
                    "-c",
                    "copy",
                    str(seg_dir / "part_%02d.mp4"),
                ]
            )
            segments = sorted(glob.glob(str(seg_dir / "part_*.mp4")))

        if args.with_keyframes and media_probe["has_video"]:
            keyframes, sheets = extract_keyframes_and_sheets(
                media_path,
                workdir,
                duration,
                args.scene_threshold,
                args.min_interval,
                args.max_frames,
                warnings,
            )
    else:
        # Dual-track mode
        if transcript_path is None and media_probe["has_audio"]:
            if args.asr_backend != "none":
                resolved_asr = resolve_asr_backend(args.asr_backend)
                if resolved_asr is not None:
                    transcript_path = workdir / "transcript.txt"
                    asr_res = run_asr_transcription(
                        media_path, transcript_path, resolved_asr
                    )
                    asr_used = asr_res.get("backend")

            if transcript_path is None:
                audio_dir = workdir / "audio_chunks"
                chunk_pairs = extract_speech_chunks(
                    media_path, audio_dir, chunk_minutes=args.audio_chunk_min
                )
                audio_chunks = [str(p) for _, p in chunk_pairs]

        if media_probe["has_video"]:
            keyframes, sheets = extract_keyframes_and_sheets(
                media_path,
                workdir,
                duration,
                args.scene_threshold,
                args.min_interval,
                args.max_frames,
                warnings,
            )

    manifest = {
        "source": args.source,
        "video_path": str(media_path),
        "workdir": str(workdir),
        "capability": args.capability,
        "mode": mode,
        "duration": round(duration, 2),
        "duration_str": format_timestamp(duration),
        "has_audio": media_probe["has_audio"],
        "has_video": media_probe["has_video"],
        "meta": info_meta,
        "transcript_path": str(transcript_path) if transcript_path else None,
        "asr_backend_used": asr_used,
        "compact_video": compact_video,
        "compact_size_mb": compact_size_mb,
        "segments": segments,
        "audio_chunks": audio_chunks,
        "keyframe_count": len(keyframes),
        "keyframes": keyframes,
        "sheets": sheets,
        "warnings": warnings,
    }
    (workdir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Capability-aware video inspection and preparation CLI for AI summarization."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check installed dependencies and ASR backends.")
    p_doc.set_defaults(func=cmd_doctor)

    p_inspect = sub.add_parser("inspect", help="Inspect URL or local video metadata.")
    p_inspect.add_argument("source", help="Video URL or local file path.")
    p_inspect.add_argument(
        "--cookies-browser",
        default=None,
        help="Optional browser name for yt-dlp --cookies-from-browser.",
    )
    p_inspect.set_defaults(func=cmd_inspect)

    p_sub = sub.add_parser(
        "format-subtitles", help="Normalize Bilibili JSON / VTT / SRT into transcript.txt."
    )
    p_sub.add_argument("input", help="Path to subtitle file (.json, .vtt, .srt).")
    p_sub.add_argument("--out", required=True, help="Output transcript text file path.")
    p_sub.add_argument(
        "--merge-window",
        type=float,
        default=18.0,
        help="Merge lines within this window (seconds). Default: 18.",
    )
    p_sub.set_defaults(func=cmd_format_subtitles)

    p_frame = sub.add_parser(
        "extract-frame", help="Extract full-resolution JPG frames at timestamps."
    )
    p_frame.add_argument("video", help="Path to local video file.")
    p_frame.add_argument(
        "--timestamps",
        required=True,
        help="Comma-separated timestamps (seconds, MM:SS, or HH:MM:SS).",
    )
    p_frame.add_argument("--out", required=True, help="Output directory for frames.")
    p_frame.add_argument("--max-height", type=int, default=1080)
    p_frame.set_defaults(func=cmd_extract_frame)

    p_asr = sub.add_parser(
        "transcribe", help="Transcribe media audio using local or OpenAI-compatible ASR."
    )
    p_asr.add_argument("media", help="Path to video or audio file.")
    p_asr.add_argument("--out", required=True, help="Output transcript text file path.")
    p_asr.add_argument(
        "--backend",
        choices=["auto", "faster-whisper", "whisper", "openai-api"],
        default="auto",
    )
    p_asr.add_argument("--model", default="base", help="Local Whisper model size.")
    p_asr.add_argument("--language", default="auto")
    p_asr.add_argument("--api-base", default=None)
    p_asr.add_argument("--api-model", default=None)
    p_asr.add_argument("--api-key-env", default=None)
    p_asr.add_argument("--merge-window", type=float, default=18.0)
    p_asr.set_defaults(func=cmd_transcribe)

    p_prep = sub.add_parser(
        "prepare", help="Prepare capability-aware media assets for summarization."
    )
    p_prep.add_argument("source", help="Video URL or local file path.")
    p_prep.add_argument(
        "--out",
        default=None,
        help="Working directory path (defaults to OS temp dir).",
    )
    p_prep.add_argument(
        "--mode",
        choices=MODES,
        default="auto",
        help="Processing mode (default: auto).",
    )
    p_prep.add_argument(
        "--capability",
        choices=CAPABILITIES,
        default="av",
        help="Agent capability tier: av (audio+video), vision (images+text), text (text only).",
    )
    p_prep.add_argument(
        "--asr-backend",
        choices=ASR_BACKENDS,
        default="none",
        help="Optional ASR fallback when subtitles are missing (default: none).",
    )
    p_prep.add_argument("--max-height", type=int, default=720)
    p_prep.add_argument("--fps", type=float, default=1.0)
    p_prep.add_argument("--max-mb", type=float, default=18.0)
    p_prep.add_argument("--scene-threshold", type=float, default=0.25)
    p_prep.add_argument("--min-interval", type=float, default=8.0)
    p_prep.add_argument("--max-frames", type=int, default=36)
    p_prep.add_argument("--audio-chunk-min", type=int, default=15)
    p_prep.add_argument(
        "--subtitle-file",
        default=None,
        help="Optional pre-extracted subtitle file (.json, .vtt, .srt).",
    )
    p_prep.add_argument(
        "--with-keyframes",
        action="store_true",
        help="Also extract keyframes and contact sheets in direct mode.",
    )
    p_prep.add_argument("--cookies-browser", default=None)
    p_prep.set_defaults(func=cmd_prepare)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        args.func(args)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
