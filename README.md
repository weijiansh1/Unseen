<div align="center">

# Unseen

**The First Agent-Native, Local-First Video Editor powered by FFmpeg & MCP.**  
*Drive your live NLE timeline directly from Antigravity, Codex, Claude Code, or Cursor — zero extra API key, zero cloud upload, zero watermarks.*

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![FFmpeg](https://img.shields.io/badge/Powered%20by-FFmpeg-007808.svg)](https://ffmpeg.org/)
[![GPU Accelerated](https://img.shields.io/badge/GPU-NVENC%20%7C%20QSV%20%7C%20AMF-10b981.svg)](#features)

[English](#english) · [简体中文](#简体中文)

<br/>

<img src="docs/screenshot.png" alt="Unseen NLE Workbench" width="100%" />

</div>

---

<a name="english"></a>
## Why Unseen?

Most modern editors either lock basic exports behind subscriptions, upload your private footage to the cloud, or drown you in bloated installers. **Unseen** is a lightweight, local-first desktop web NLE built for real-world documentary, vlog, and beat-synced montage workflows:

- **100% Local & Private** — Zero-copy local folder scanning (`D:\footage` → instant thumbnails & waveforms). Your raw 4K files never leave your machine.
- **Auto 720p Proxy Engine** — Automatically transcodes heavy 4K / HEVC / 60fps / MKV clips into ultra-light 720p H.264 proxies for buttery scrubbing, then seamlessly switches back to full-resolution originals on export.
- **BPM Beat-Grid & Auto-Snap** — Built-in low-pass kick-drum autocorrelation (`scipy`) detects exact BPM and draws beat/bar snap lines directly across the timeline.
- **True LLM Timeline Director & Vision Curator (`Ctrl+K`)** — Connect **DeepSeek / Gemini / OpenAI / local Ollama** (BYOK, stored locally). Let Vision models watch your footage to auto-tag scenes & quality scores, and command the LLM Director in plain language (*"pick the best 6 sunset shots, sync to 104 BPM, swap clip 8 & 9, add feathered split-screen + scrolling credits"*) with full `Ctrl+Z` undo.
- **Feathered Masks (Linear / Mirror / Circle / Rect)** — Real-time feathered Canvas compositing + matching FFmpeg `alphamerge` export with X/Y, W/H, feather, rotation, and invert controls.
- **Battle-Tested Editing Utilities** — `-noautorotate` phone metadata fix, `-16 LUFS` loudness normalization, leading/trailing silence auto-trim, perceptual-hash (`dHash`) duplicate photo flagging, and transcript/activity search-to-cut.
- **GPU-Accelerated Multi-Track Export** — Auto-detects `h264_nvenc`, `h264_qsv`, and `h264_amf` with graceful CPU `libx264` fallback. Export `16:9`, `9:16` vertical, `720p`, or `4K` at `24 / 30 / 60 fps`.

## Quick Start

### Prerequisites
- **Python 3.10+**
- **FFmpeg** installed and available in `PATH` (`ffmpeg -version`)

### Install & Run
```bash
git clone https://github.com/weijiansh1/Unseen.git
cd Unseen
pip install -r requirements.txt
python server.py
```

Open **http://127.0.0.1:8788** in your browser (or double-click `start.bat` on Windows).

> **Optional**: Install `faster-whisper` (`pip install faster-whisper`) to upgrade the built-in speech-activity detector to full offline Whisper transcription.

## Agent-Native MCP Integration (Zero Extra API Key!)

Already using **Antigravity**, **Codex**, **Claude Code**, or **Cursor**? Connect Unseen's built-in zero-dependency MCP server (`mcp_server.py`) so your AI coding agent becomes your real-time video editor — any timeline edit your agent makes **hot-syncs live into your open browser UI** (with full `Ctrl+Z` undo):

```json
{
  "mcpServers": {
    "unseen-nle": {
      "command": "python",
      "args": ["/absolute/path/to/Unseen/mcp_server.py"],
      "env": {
        "UNSEEN_URL": "http://127.0.0.1:8788"
      }
    }
  }
}
```

Exposed MCP tools: `unseen_scan_folder`, `unseen_list_media`, `unseen_analyze_bpm`, `unseen_transcribe`, `unseen_get_timeline`, `unseen_set_timeline`, `unseen_run_command`, `unseen_export_video`.

## Keyboard Shortcuts

| Shortcut | Action |
| --- | --- |
| `Space` | Play / Pause |
| `←` / `→` | Step backward / forward 1 frame |
| `B` | Split selected clip at playhead |
| `Delete` | Delete selected clip(s) (with Ripple close-gap when enabled) |
| `Shift + Click` | Multi-select clips for group drag & batch edits |
| `Ctrl + K` | Open AI Command Palette |
| `Ctrl + Wheel` | Zoom timeline horizontally |
| `S` / `R` | Toggle Magnetic Snap / Ripple Edit |
| `Ctrl + Z` / `Ctrl + Y` | Undo / Redo |

---

<a name="简体中文"></a>
## 简体中文简介

**Unseen（未见）** 是一款 100% 本地运行的开源非线性视频剪辑工作台（NLE），由 **未见宇宙之前** 发起，融合 DaVinci Resolve / Linear 深色极简美学与 FFmpeg 硬件加速渲染引擎——**无会员限制、无水印、无需上传云端**。

### 核心亮点
1. **专业 5 轨深色工作台**：`T1` 文字/滚字、`V2` 画中画叠层、`V1` 主视频、`A1` 背景音乐、`A2` 原声/音效；支持磁吸、波纹剪辑（删段自动前移、拉长防重叠）、`Shift+多选`、轨道独立静音/锁定与可拖动时间线分割条。
2. **4K 自动代理（Proxy）**：导入高码率 4K / H.265 / MKV 时后台自动生成 720p 轻量代理，预览拖动丝滑不黑屏，导出自动切回原片无损画质。
3. **BPM 鼓点自动踩点**：低频鼓点分析自动生成小节吸附线，一键按节奏对齐镜头。
4. **真 · 多模型 AI 剪辑导演与视觉看片（`Ctrl+K`）**：支持自带 API Key 接入 **DeepSeek / Gemini / OpenAI / 本地 Ollama**——多模态模型自动看片打标签与评分，LLM 导演读懂素材库与时间线 JSON，直接按自然语言完成挑镜、调换顺序、BPM 踩点、写滚字文案与一键成片（支持 `Ctrl+Z` 随时撤销；未填 Key 时自动回退本地规则引擎）。
5. **羽化蒙板系统（Mask）**：支持 **线性 / 镜面 / 圆形 / 矩形** 4 种蒙板，实时调节位置、尺寸、羽化、角度与反转，Canvas 预览与 FFmpeg `alphamerge` 导出像素级一致。
5. **实战避坑工具箱**：忽略手机旋转元数据（`-noautorotate`）、`-16 LUFS` 响度标准化、一键去头尾静音、64 位感知哈希重复照片标记、以及台词/高能语音段检索直切时间线。
6. **自动显卡硬件加速**：自动探测 `NVENC / Intel QSV / AMD AMF`，支持横屏 `1080p`、竖屏 `9:16`（视频号/抖音）与 `4K` 多帧率导出。

### 快速启动
```bash
git clone https://github.com/weijiansh1/Unseen.git
cd Unseen
pip install -r requirements.txt
python server.py
```
启动后浏览器访问 **http://127.0.0.1:8788**（Windows 也可直接双击 `start.bat`）。

## Roadmap
- [ ] Real-time WebGL / WebGPU timeline scopes & LUT `.cube` import
- [ ] Multi-point position/scale keyframe curve editor
- [ ] Auto-sync Whisper `.srt` export & karaoke word-level captions
- [ ] Native desktop wrapper (Tauri / Electron)

---

<div align="center">
Crafted by <b>未见宇宙之前 (weijiansh1)</b> · MIT License
</div>
