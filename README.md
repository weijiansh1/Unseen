<div align="center">

# Unseen

**Local-First, AI-Assisted Non-Linear Video Editor powered by FFmpeg.**  
*Craft stories before the unseen universe — zero cloud upload, zero watermarks, hardware-accelerated.*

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
- **AI Command Palette (`Ctrl+K`)** — Natural-language timeline orchestration: one-click split-screen + scrolling credits, Picture-in-Picture (`V2`), sunset film grading, cross-dissolves, auto-ducking BGM under speech, and 2-second black-screen music transitions.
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
4. **`Ctrl+K` 悬浮 AI 剪辑指令**：支持自然语言与一键模板——「左屏花絮 + 右屏滚字」「画中画」「晚霞电影调色」「叠化转场」「音乐自动闪避」「2 秒黑屏留白切歌」。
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
