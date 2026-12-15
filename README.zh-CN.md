# video-summary-skill

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](./pyproject.toml)
[![Multi-Harness](https://img.shields.io/badge/支持平台-Antigravity%20%7C%20Claude%20Code%20%7C%20Codex%20%7C%20Cursor%20%7C%20OpenCode-10B981.svg)](#安装方式)

**语言：** [English](./README.md) | 简体中文

一个**能力自适应、跨平台、跨 Harness 的高精度多模态视频总结 Agent Skill**。支持 **`yt-dlp` 覆盖的 1,000+ 在线视频平台**（如 YouTube、B 站、X/Twitter、Vimeo、TED、TikTok、公开课与直链 `.mp4`/`.m3u8`）以及**任意本地音视频文件**（网课录像、会议录屏、本地音频），在无需独立显卡、无需繁重本地模型、无需导出明文 Cookie 的前提下，生成带时间戳跳转、公式准确、关键帧配图的结构化 Markdown 笔记。

---

## 支持的视频来源

- **1,000+ 在线视频平台（基于 `yt-dlp`）**：支持 YouTube、B 站（Bilibili）、X (Twitter)、Vimeo、TED、TikTok、各大公开课平台以及直链 `.mp4` / `.m3u8` 视频流。
- **任意本地音视频文件（基于 `ffmpeg`）**：支持 `.mp4`、`.mkv`、`.mov`、`.webm`、`.flv`、`.mp3`、`.m4a` 等常见格式，适合会议回放、屏幕录制和本地下载课程。
- **B 站专项增强**：配合 `chrome-devtools-mcp` 时，可在不写入磁盘 Cookie 的前提下，直接从已登录标签页提取 AI/CC 字幕、分 P 章节和 UP 主置顶勘误。
- **适用边界说明**：
  - 强登录校验或反爬严格的网站（如部分短视频/私密课程）可能需要传入 `--cookies-browser`，或先保存为本地文件再处理。
  - 不支持带 DRM 版权加密的流媒体/付费课程，也不支持正在进行中的实时直播。

---

## 核心架构：三级能力自适应流水线

不同于把流程写死（要么硬跑本地 Whisper、要么只抓字幕丢画面）的传统 Skill，`video_prep.py` 会同时根据**视频时长**和**当前 AI / Harness 的多模态能力**自动切换策略：

```mermaid
flowchart TD
    Src["视频来源：1,000+ 在线平台 / 本地音视频 / 已打开的浏览器标签页"]
    MCP{"是否已连接 chrome-devtools-mcp？"}
    Edge["标签页内 WBI 请求：元数据、AI/CC 字幕、章节、置顶勘误（零 Cookie 落盘）"]
    Inspect["video_prep.py inspect（探测时长与可用字幕）"]
    Tier{"Agent 能力档位（--capability）"}

    TierAV["av 档（原生音视频：Antigravity / Gemini）"]
    TierVis["vision 档（图像+文本：Claude Code / Cursor / Codex）"]
    TierTxt["text 档（纯文本模型）"]

    ShortAV["<= 20 分钟：direct 模式（1fps 轻量 MP4 + 单声道语音）"]
    LongAV["> 20 分钟：dual 模式（讲稿/音频分段 + 3x3 关键帧拼图）"]
    DualVis["dual 模式：字幕或可选 ASR + 场景变化 dHash 去重 3x3 拼图"]
    TextOnly["text 模式：元数据 + 字幕/ASR（有字幕时跳过视频下载）"]

    Verify["音画交叉校对：修正同音错字、数学公式（LaTeX）与代码标识符"]
    Note["输出结构化 Markdown 笔记（可点击 ?t= 时间戳 + 精选关键帧配图）"]

    Src --> MCP
    MCP -- 是（B站） --> Edge --> Inspect
    MCP -- 否 --> Inspect
    Inspect --> Tier
    Tier -- av --> ShortAV & LongAV
    Tier -- vision --> DualVis
    Tier -- text --> TextOnly
    ShortAV & LongAV & DualVis & TextOnly --> Verify --> Note
```

---

## 核心优势

1. **按能力自动分级（`av` / `vision` / `text`）**：
   - **原生音视频环境**（Antigravity / Gemini）：20 分钟内视频直接压成 `1 fps` + 语音的轻量 MP4 直读，**零 ASR 依赖、无显卡也能拿满精度**，既听语气又看画面。
   - **视觉+文本环境**（Claude Code、Cursor、Codex）：字幕（或可选本地/API 语音转写）配合 **FFmpeg 场景变化检测 + Pillow dHash 去重 + 带 `#NN  MM:SS` 编号的 3×3 拼图索引**，需要看清小字公式/代码时再按需调用 `extract-frame` 提取高清单帧，大幅节省视觉 token。
   - **纯文本环境**：URL 存在字幕时直接跳过视频下载，轻量快速。
2. **零 Cookie 落盘的浏览器 MCP 协同**：
   - 市面多数 B 站工具需要手工复制 `SESSDATA` 写进配置文件，或调用系统钥匙串报错。配合 `chrome-devtools-mcp` 时，本 Skill 直接在你已登录的 Chrome / Edge 标签页内通过 `credentials: 'include'` 提取 AI/CC 字幕、章节和 UP 主置顶勘误，**全程不在磁盘读写任何 Cookie**。
3. **理工科与教程特化的「音画交叉校对」**：
   - 明确用屏幕上的 PPT、板书和 IDE 代码反向纠正语音/字幕的同音错字与专有名词，输出规范 LaTeX 公式和代码块。
4. **环境洁癖与零绑定**：
   - 临时媒体统一写入系统临时目录（`tempfile.gettempdir()`），总结完自动清理，不污染你的代码仓库；核心脚本基于 Python 标准库 + `ffmpeg` + `yt-dlp`，Pillow 与 ASR 后端均为可选增强。

---

## 环境依赖

- **基础必需**：
  - `python3`（`>= 3.9`）
  - `ffmpeg` 与 `ffprobe`
  - `yt-dlp`（建议 `2025+` 最新版本以稳定支持主流在线平台）
- **推荐可选**：
  - `Pillow`（`pip install Pillow`）：启用 dHash 关键帧去重和 3×3 拼图渲染。
  - **可选 ASR 语音转写兜底**（仅在 `vision`/`text` 环境且视频无任何字幕时需要）：`faster-whisper`、`whisper` CLI 或 OpenAI 兼容语音转写接口（`OPENAI_API_KEY`、`GROQ_API_KEY` 或 `VIDEO_SUMMARY_ASR_API_KEY`）。

随时检查环境就绪状态：

```bash
python3 ./scripts/video_prep.py doctor
```

---

## 安装方式

克隆仓库后，通过 `./install.sh`（Windows 可直接运行 `python3 ./scripts/install.py`）一键安装到任意支持的 AI 工具：

```bash
git clone https://github.com/Matisses987/video-summary-skill.git
cd video-summary-skill

# Antigravity（安装为可在插件页一键开关的插件，默认）
./install.sh --target antigravity-plugin

# Antigravity（安装为全局独立 Skill）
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

# 项目级安装（写入指定项目的 .agents/skills/video-summary）
./install.sh --target project --dir /path/to/your/repo
```

加 `--dry-run` 可预览安装路径而不修改文件；卸载运行 `./uninstall.sh --target <目标名>`。

---

## CLI 常用命令（`scripts/video_prep.py`）

```bash
# 1. 环境与 ASR 后端体检
python3 scripts/video_prep.py doctor

# 2. 探测在线链接或本地媒体元数据与推荐模式
python3 scripts/video_prep.py inspect "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
python3 scripts/video_prep.py inspect ./lecture_recording.mp4

# 3. 为 Antigravity / Gemini (av) 准备素材（含关键帧）
python3 scripts/video_prep.py prepare "<source>" --capability av --with-keyframes

# 4. 为 Claude Code / Cursor / Codex (vision) 准备素材（无字幕时自动走 ASR）
python3 scripts/video_prep.py prepare "<source>" --capability vision --asr-backend auto

# 5. 纯文本模式（有字幕时跳过视频下载）
python3 scripts/video_prep.py prepare "<source>" --capability text

# 6. 按指定时间点抽取高清单帧
python3 scripts/video_prep.py extract-frame ./video.mp4 --timestamps 12,01:25,03:40 --out ./frames

# 7. 将 B 站 JSON / WebVTT / SRT 字幕整理为带时间戳的讲稿
python3 scripts/video_prep.py format-subtitles ./sub.json --out ./transcript.txt
```

---

## 安全与隐私承诺

- **零 Cookie 落盘**：浏览器 MCP 指引严格禁止读取、打印或持久化 `document.cookie` / `SESSDATA`。
- **工作区无残留**：临时视频与切片默认保存在系统临时目录，总结完成后清理。

## 开源协议

[MIT](./LICENSE)
