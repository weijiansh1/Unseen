"""
CutForge Studio v2.0 — 专业视频剪辑工作台后端 (FastAPI + FFmpeg + GPU QSV/NVENC/AMF)
v2.0 新增：
1. 自动 720p H.264 代理转码 (Proxy)：4K/HEVC/MKV 浏览器预览丝滑不卡，导出自动切回原片
2. 自动探测本机 GPU 硬件编码器 (h264_qsv / h264_nvenc / h264_amf)，导出提速 3~5 倍
3. V2 叠层/画中画轨 + 分屏布局 (left_half / right_half / pip_br / pip_tr) + 滚动字幕支持
4. 调色滤镜 (亮度/对比度/饱和度/色温/暗角) + 叠化/闪白转场 + 音频关键帧包络
5. 灵活导出规格 (16:9 / 9:16 竖屏 / 4K / 24-60fps / 码率档位) + AI 自然语言剪辑指令接口
"""

import os
import re
import uuid
import json
import time
import base64
import shutil
import urllib.request
import urllib.error
import threading
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from scipy.io import wavfile
from scipy.signal import butter, sosfilt
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = BASE_DIR / "workspace_data"
UPLOAD_DIR = DATA_DIR / "uploads"
THUMB_DIR = DATA_DIR / "thumbs"
PROXY_DIR = DATA_DIR / "proxies"
EXPORT_DIR = DATA_DIR / "exports"
PROJECT_DIR = DATA_DIR / "projects"
TMP_DIR = DATA_DIR / "tmp"

for d in (STATIC_DIR, DATA_DIR, UPLOAD_DIR, THUMB_DIR, PROXY_DIR, EXPORT_DIR, PROJECT_DIR, TMP_DIR):
    d.mkdir(parents=True, exist_ok=True)

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}

app = FastAPI(title="Unseen NLE API", version="2.4.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def disable_static_cache(request: Request, call_next):
    resp = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        resp.headers["Pragma"] = "no-cache"
    return resp


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
app.mount("/thumbs", StaticFiles(directory=str(THUMB_DIR)), name="thumbs")

MEDIA_DB_PATH = DATA_DIR / "media_index.json"
AI_CFG_PATH = DATA_DIR / "ai_config.json"
LIVE_WS_PATH = DATA_DIR / "live_workspace.json"
MEDIA_LOCK = threading.Lock()
LIVE_LOCK = threading.Lock()
MEDIA_ITEMS: Dict[str, Dict[str, Any]] = {}
EXPORT_JOBS: Dict[str, Dict[str, Any]] = {}
PROXY_EXECUTOR = ThreadPoolExecutor(max_workers=2)

LIVE_WORKSPACE: Dict[str, Any] = {
    "rev": 1,
    "projectName": "未命名剪辑工程",
    "clips": [],
    "bpm": None,
    "beats": [],
    "playhead": 0.0,
    "updatedBy": "init",
    "updatedAt": time.time(),
}


def load_live_workspace():
    if LIVE_WS_PATH.exists():
        try:
            saved = json.loads(LIVE_WS_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict) and isinstance(saved.get("clips"), list):
                LIVE_WORKSPACE.update(saved)
        except Exception:
            pass


def save_live_workspace():
    LIVE_WS_PATH.write_text(json.dumps(LIVE_WORKSPACE, ensure_ascii=False, indent=2), encoding="utf-8")


load_live_workspace()


def load_ai_config() -> Dict[str, str]:
    default_cfg = {
        "provider": "openai_compat",
        "baseUrl": "https://api.deepseek.com/v1",
        "apiKey": "",
        "model": "deepseek-chat",
        "visionModel": "gpt-4o-mini",
    }
    if AI_CFG_PATH.exists():
        try:
            saved = json.loads(AI_CFG_PATH.read_text(encoding="utf-8"))
            default_cfg.update({k: str(v) for k, v in saved.items() if k in default_cfg})
        except Exception:
            pass
    return default_cfg


def save_ai_config(cfg: Dict[str, str]):
    AI_CFG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def call_llm_chat(messages: List[Dict[str, Any]], use_vision: bool = False, temperature: float = 0.2) -> str:
    """Call any OpenAI-compatible Chat Completions endpoint (DeepSeek / OpenAI / Gemini / Ollama)."""
    cfg = load_ai_config()
    api_key = cfg.get("apiKey", "").strip()
    base_url = cfg.get("baseUrl", "").strip().rstrip("/")
    model = (cfg.get("visionModel") if use_vision else cfg.get("model")) or cfg.get("model") or "deepseek-chat"
    if not base_url:
        raise RuntimeError("未配置模型 API Base URL")
    if not api_key and "localhost" not in base_url and "127.0.0.1" not in base_url:
        raise RuntimeError("未配置 API Key")

    url = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    payload = {"model": model, "messages": messages, "temperature": temperature}
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


class AiConfigReq(BaseModel):
    provider: str = "openai_compat"
    baseUrl: str = "https://api.deepseek.com/v1"
    apiKey: str = ""
    model: str = "deepseek-chat"
    visionModel: str = "gpt-4o-mini"


# ---------- Hardware Encoder Detection ----------
def detect_gpu_encoder() -> Optional[str]:
    for enc in ("h264_nvenc", "h264_qsv", "h264_amf"):
        try:
            r = subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=128x128:d=0.15", "-c:v", enc, "-f", "null", "-"],
                capture_output=True,
                timeout=6,
            )
            if r.returncode == 0:
                return enc
        except Exception:
            pass
    return None


GPU_ENCODER = detect_gpu_encoder()


def get_video_encode_args(fps: int, use_gpu: bool = True, quality: str = "standard", for_concat: bool = True) -> List[str]:
    """Return FFmpeg video encoding args for GPU (QSV/NVENC/AMF) or CPU libx264."""
    bitrate_map = {"high": "10000k", "standard": "6000k", "light": "3200k"}
    crf_map = {"high": "17", "standard": "19", "light": "23"}
    br = bitrate_map.get(quality, "6000k")
    crf = crf_map.get(quality, "19")

    base_tail = ["-r", str(fps), "-video_track_timescale", "12288"] if for_concat else ["-r", str(fps)]

    if use_gpu and GPU_ENCODER == "h264_qsv":
        return ["-c:v", "h264_qsv", "-preset", "faster", "-b:v", br, "-maxrate", br, "-profile:v", "high", *base_tail]
    if use_gpu and GPU_ENCODER == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-b:v", br, "-maxrate", br, "-profile:v", "high", *base_tail]
    if use_gpu and GPU_ENCODER == "h264_amf":
        return ["-c:v", "h264_amf", "-b:v", br, "-maxrate", br, "-profile:v", "high", *base_tail]

    return [
        "-c:v", "libx264", "-preset", "superfast", "-crf", crf,
        "-maxrate", br, "-bufsize", "12000k",
        "-profile:v", "high", "-level:v", "4.1", *base_tail,
    ]


# ---------- Media DB & Proxy Engine ----------
def load_media_db():
    global MEDIA_ITEMS
    if MEDIA_DB_PATH.exists():
        try:
            data = json.loads(MEDIA_DB_PATH.read_text(encoding="utf-8"))
            MEDIA_ITEMS = {k: v for k, v in data.items() if os.path.exists(v.get("path", ""))}
            for item in MEDIA_ITEMS.values():
                pp = PROXY_DIR / f"{item['id']}_proxy.mp4"
                if pp.exists():
                    item["proxyStatus"] = "ready"
                elif item.get("proxyStatus") == "building":
                    item["proxyStatus"] = "none"
        except Exception:
            MEDIA_ITEMS = {}


def save_media_db():
    with MEDIA_LOCK:
        MEDIA_DB_PATH.write_text(json.dumps(MEDIA_ITEMS, ensure_ascii=False, indent=2), encoding="utf-8")


load_media_db()


def classify_ext(path: str) -> Optional[str]:
    ext = Path(path).suffix.lower()
    if ext in VIDEO_EXTS:
        return "video"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in AUDIO_EXTS:
        return "audio"
    return None


def probe_media(path: str, kind: str) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "duration": 5.0 if kind == "image" else 0.0,
        "width": 1920,
        "height": 1080,
        "fps": 24.0,
        "codec": "",
        "hasAudio": kind == "audio",
        "rotation": 0,
    }
    if kind == "image":
        try:
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im)
                meta["width"], meta["height"] = im.size
        except Exception:
            pass
        return meta

    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
            text=True, encoding="utf-8", errors="ignore",
        )
        info = json.loads(out)
        fmt = info.get("format", {})
        if fmt.get("duration"):
            meta["duration"] = round(float(fmt["duration"]), 3)
        for st in info.get("streams", []):
            ctype = st.get("codec_type")
            if ctype == "video" and kind == "video":
                meta["width"] = int(st.get("width", 1920))
                meta["height"] = int(st.get("height", 1080))
                meta["codec"] = st.get("codec_name", "")
                rfr = st.get("r_frame_rate", "24/1")
                if "/" in rfr:
                    num, den = rfr.split("/")
                    if float(den) > 0:
                        meta["fps"] = round(float(num) / float(den), 2)
                for sd in st.get("side_data_list", []):
                    if "rotation" in sd:
                        meta["rotation"] = int(sd["rotation"])
            elif ctype == "audio":
                meta["hasAudio"] = True
    except Exception:
        pass
    return meta


def generate_thumbnail(media_id: str, path: str, kind: str) -> Optional[str]:
    thumb_path = THUMB_DIR / f"{media_id}.jpg"
    if thumb_path.exists():
        return f"/thumbs/{media_id}.jpg"
    try:
        if kind == "image":
            with Image.open(path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((320, 180), Image.LANCZOS)
                im.save(thumb_path, quality=82)
            return f"/thumbs/{media_id}.jpg"
        elif kind == "video":
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-ss", "0.5", "-i", path, "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", str(thumb_path)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if thumb_path.exists():
                return f"/thumbs/{media_id}.jpg"
    except Exception:
        pass
    return None


def compute_waveform_peaks(path: str, num_bars: int = 120) -> List[float]:
    try:
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "4000", "-f", "s16le", "-"],
            capture_output=True, timeout=12,
        )
        if not proc.stdout:
            return [0.2] * num_bars
        samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
        if len(samples) < num_bars:
            return [0.2] * num_bars
        chunks = np.array_split(np.abs(samples), num_bars)
        peaks = np.array([float(np.percentile(c, 92)) for c in chunks], dtype=np.float32)
        mx = float(peaks.max()) or 1.0
        peaks = np.clip(peaks / mx, 0.05, 1.0)
        return [round(float(x), 3) for x in peaks]
    except Exception:
        return [0.25] * num_bars


def build_proxy_worker(media_id: str, src_path: str):
    proxy_path = PROXY_DIR / f"{media_id}_proxy.mp4"
    tmp_path = PROXY_DIR / f"{media_id}_proxy.tmp.mp4"
    try:
        enc = ["h264_qsv", "-preset", "veryfast", "-b:v", "1800k"] if GPU_ENCODER == "h264_qsv" else ["libx264", "-preset", "ultrafast", "-crf", "26"]
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", src_path,
                "-vf", "scale='min(1280,iw)':-2,format=yuv420p",
                "-c:v", *enc, "-g", "24",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
                "-movflags", "+faststart", str(tmp_path),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        os.replace(tmp_path, proxy_path)
        with MEDIA_LOCK:
            if media_id in MEDIA_ITEMS:
                MEDIA_ITEMS[media_id]["proxyStatus"] = "ready"
        save_media_db()
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        with MEDIA_LOCK:
            if media_id in MEDIA_ITEMS:
                MEDIA_ITEMS[media_id]["proxyStatus"] = "none"


def needs_proxy(path: str, meta: Dict[str, Any]) -> bool:
    ext = Path(path).suffix.lower()
    if ext in (".mkv", ".avi", ".mov"):
        return True
    if meta.get("codec", "").lower() in ("hevc", "h265", "vp9", "av1"):
        return True
    if max(meta.get("width", 0), meta.get("height", 0)) > 1920 or meta.get("fps", 24) > 45:
        return True
    return False


def compute_image_dhash(path: str) -> Optional[str]:
    """Compute fast 64-bit perceptual dHash hex string for duplicate/near-duplicate photo detection."""
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("L").resize((9, 8), Image.BILINEAR)
            px = np.asarray(im, dtype=np.int16)
            bits = (px[:, 1:] > px[:, :-1]).flatten()
            val = 0
            for b in bits:
                val = (val << 1) | int(b)
            return f"{val:016x}"
    except Exception:
        return None


def hamming_hex(h1: str, h2: str) -> int:
    try:
        return bin(int(h1, 16) ^ int(h2, 16)).count("1")
    except Exception:
        return 64


def register_file(path: str, rel_folder: str = "") -> Optional[Dict[str, Any]]:
    abs_path = os.path.abspath(path)
    kind = classify_ext(abs_path)
    if not kind or not os.path.isfile(abs_path):
        return None
    folder_label = rel_folder.strip("/\\") if rel_folder else os.path.basename(os.path.dirname(abs_path)) or "根目录"
    with MEDIA_LOCK:
        for item in MEDIA_ITEMS.values():
            if os.path.normcase(item["path"]) == os.path.normcase(abs_path):
                if rel_folder and not item.get("folder"):
                    item["folder"] = folder_label
                return item

    media_id = uuid.uuid4().hex[:10]
    meta = probe_media(abs_path, kind)
    thumb = generate_thumbnail(media_id, abs_path, kind)
    peaks = compute_waveform_peaks(abs_path, 120) if (kind == "audio" or (kind == "video" and meta["hasAudio"])) else []

    p_status = "none"
    if kind == "video" and needs_proxy(abs_path, meta):
        p_status = "building"

    dhash = compute_image_dhash(abs_path) if kind == "image" else None
    dup_of = None
    if dhash:
        with MEDIA_LOCK:
            for existing in MEDIA_ITEMS.values():
                if existing.get("kind") == "image" and existing.get("dhash"):
                    if hamming_hex(dhash, existing["dhash"]) <= 8:
                        dup_of = existing["name"]
                        break

    item = {
        "id": media_id,
        "name": os.path.basename(abs_path),
        "path": abs_path,
        "folder": folder_label,
        "kind": kind,
        "size": os.path.getsize(abs_path),
        "duration": meta["duration"],
        "width": meta["width"],
        "height": meta["height"],
        "fps": meta["fps"],
        "codec": meta["codec"],
        "hasAudio": meta["hasAudio"],
        "rotation": meta["rotation"],
        "thumb": thumb,
        "peaks": peaks,
        "bpm": None,
        "beats": [],
        "proxyStatus": p_status,
        "dhash": dhash,
        "isDuplicate": dup_of is not None,
        "duplicateOf": dup_of,
        "transcript": [],
    }
    with MEDIA_LOCK:
        MEDIA_ITEMS[media_id] = item
    save_media_db()

    if p_status == "building":
        PROXY_EXECUTOR.submit(build_proxy_worker, media_id, abs_path)
    return item


# ---------- Pydantic Models ----------
class ScanFolderReq(BaseModel):
    folder: str
    recursive: bool = True
    limit: int = 120


class VolumeKF(BaseModel):
    t: float
    v: float


class ExportClip(BaseModel):
    id: str
    mediaId: Optional[str] = None
    track: str  # T1, V2, V1, A1, A2
    kind: str   # video, image, audio, text
    name: str
    start: float
    duration: float
    inPoint: float = 0.0
    speed: float = 1.0
    volume: float = 1.0
    muted: bool = False
    fadeIn: float = 0.0
    fadeOut: float = 0.0
    rotation: int = 0
    ignoreRotation: bool = False
    loudnorm: bool = False
    fitMode: str = "contain"  # contain, blur, cover
    layoutMode: str = "full"  # full, left_half, right_half, pip_br, pip_tr
    opacity: float = 1.0
    zoomStart: float = 1.0
    zoomEnd: float = 1.05
    # Color grading
    brightness: float = 0.0   # -0.5 .. 0.5
    contrast: float = 1.0     # 0.5 .. 2.0
    saturation: float = 1.0   # 0.0 .. 2.0
    warmth: float = 0.0       # -1.0 .. 1.0
    vignette: float = 0.0     # 0.0 .. 1.0
    # Transitions
    transitionIn: str = "none"   # none, fade, dissolve, flash
    transitionDur: float = 0.4
    # Mask (蒙板)
    maskShape: str = "none"      # none, linear, mirror, circle, rect
    maskX: float = 50.0          # 0..100 %
    maskY: float = 50.0          # 0..100 %
    maskW: float = 60.0          # 5..100 %
    maskH: float = 60.0          # 5..100 %
    maskFeather: float = 15.0    # 0..100 %
    maskAngle: float = 0.0       # -180..180 deg
    maskInvert: bool = False
    # Text / Scroll
    text: str = ""
    fontSize: int = 54
    textColor: str = "#FFFFFF"
    bgAlpha: float = 0.0
    scrollText: bool = False
    textAlignSide: str = "center"  # center, right_half
    # Audio keyframes
    volumeKeyframes: List[VolumeKF] = []


class ExportReq(BaseModel):
    projectName: str = "未命名成片"
    width: int = 1920
    height: int = 1080
    fps: int = 24
    quality: str = "standard"  # high, standard, light
    useGpu: bool = True
    clips: List[ExportClip]


class ProjectSaveReq(BaseModel):
    name: str
    data: Dict[str, Any]


class LiveWorkspaceReq(BaseModel):
    projectName: Optional[str] = None
    clips: Optional[List[Dict[str, Any]]] = None
    bpm: Optional[float] = None
    beats: Optional[List[float]] = None
    playhead: Optional[float] = None
    updatedBy: str = "ui"


class AiCommandReq(BaseModel):
    prompt: str
    clips: List[Dict[str, Any]]
    selectedIds: List[str] = []
    playhead: float = 0.0
    bpm: Optional[float] = None
    beats: List[float] = []
    history: List[Dict[str, str]] = []


class TrimSilenceReq(BaseModel):
    inPoint: float = 0.0
    duration: float = 5.0
    noiseDb: float = -32.0


# ---------- Core Routes ----------
@app.get("/", response_class=HTMLResponse)
def index():
    idx_file = STATIC_DIR / "index.html"
    if not idx_file.exists():
        return HTMLResponse("<h1>CutForge Studio frontend not found</h1>", status_code=404)
    return HTMLResponse(idx_file.read_text(encoding="utf-8"))


@app.get("/api/health")
def health():
    return {"status": "ok", "version": "2.0.0", "gpuEncoder": GPU_ENCODER, "mediaCount": len(MEDIA_ITEMS)}


@app.get("/api/capabilities")
def capabilities():
    return {
        "version": "2.0.0",
        "gpuEncoder": GPU_ENCODER,
        "gpuLabel": {
            "h264_nvenc": "NVIDIA NVENC 显卡加速",
            "h264_qsv": "Intel QSV 核显加速",
            "h264_amf": "AMD AMF 显卡加速",
        }.get(GPU_ENCODER or "", "CPU 软件编码 (libx264)"),
    }


@app.get("/api/media")
def list_media():
    with MEDIA_LOCK:
        items = list(MEDIA_ITEMS.values())
    return {"items": items}


@app.post("/api/media/{media_id}/proxy")
def trigger_proxy(media_id: str):
    item = MEDIA_ITEMS.get(media_id)
    if not item or item["kind"] != "video":
        raise HTTPException(404, "Video media not found")
    pp = PROXY_DIR / f"{media_id}_proxy.mp4"
    if pp.exists():
        item["proxyStatus"] = "ready"
        return {"proxyStatus": "ready"}
    item["proxyStatus"] = "building"
    PROXY_EXECUTOR.submit(build_proxy_worker, media_id, item["path"])
    return {"proxyStatus": "building"}


@app.post("/api/scan-folder")
def scan_folder(req: ScanFolderReq):
    folder = req.folder.strip().strip('"').strip("'")
    if not os.path.isdir(folder):
        raise HTTPException(400, f"目录不存在: {folder}")

    found_pairs: List[tuple] = []
    root_name = os.path.basename(os.path.normpath(folder)) or "根目录"
    if req.recursive:
        for root, _, files in os.walk(folder):
            rel = os.path.relpath(root, folder)
            rel_label = root_name if rel == "." else f"{root_name}/{rel.replace(os.sep, '/')}"
            for f in sorted(files):
                p = os.path.join(root, f)
                if classify_ext(p):
                    found_pairs.append((p, rel_label))
                    if len(found_pairs) >= req.limit:
                        break
            if len(found_pairs) >= req.limit:
                break
    else:
        for f in sorted(os.listdir(folder)):
            p = os.path.join(folder, f)
            if os.path.isfile(p) and classify_ext(p):
                found_pairs.append((p, root_name))
                if len(found_pairs) >= req.limit:
                    break

    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda pr: register_file(pr[0], pr[1]), found_pairs))
    added = [r for r in results if r]
    return {"scanned": len(found_pairs), "items": added}


@app.post("/api/upload")
async def upload_media(files: List[UploadFile] = File(...)):
    added = []
    for uf in files:
        safe_name = re.sub(r'[\\/:*?"<>|]+', "_", uf.filename or "upload.bin")
        dest = UPLOAD_DIR / f"{uuid.uuid4().hex[:6]}_{safe_name}"
        with open(dest, "wb") as out:
            shutil.copyfileobj(uf.file, out)
        item = register_file(str(dest))
        if item:
            added.append(item)
    return {"items": added}


@app.get("/api/stream/{media_id}")
def stream_media(media_id: str, request: Request, proxy: int = Query(1)):
    item = MEDIA_ITEMS.get(media_id)
    if not item or not os.path.isfile(item["path"]):
        raise HTTPException(404, "Media not found")

    file_path = item["path"]
    if proxy and item.get("kind") == "video":
        pp = PROXY_DIR / f"{media_id}_proxy.mp4"
        if pp.exists():
            file_path = str(pp)

    file_size = os.path.getsize(file_path)
    ext = Path(file_path).suffix.lower()
    mime_map = {
        ".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime",
        ".webm": "video/webm", ".mkv": "video/x-matroska",
        ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4",
        ".aac": "audio/aac", ".ogg": "audio/ogg", ".flac": "audio/flac",
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".webp": "image/webp", ".bmp": "image/bmp",
    }
    content_type = mime_map.get(ext, "application/octet-stream")
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(file_path, media_type=content_type)

    m = re.match(r"bytes=(\d+)-(\d*)", range_header)
    if not m:
        return FileResponse(file_path, media_type=content_type)

    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else min(start + 1024 * 1024 * 2 - 1, file_size - 1)
    end = min(end, file_size - 1)
    length = end - start + 1

    def iterfile():
        with open(file_path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
    }
    return StreamingResponse(iterfile(), status_code=206, headers=headers, media_type=content_type)


@app.post("/api/analyze-bpm/{media_id}")
def analyze_bpm(media_id: str):
    item = MEDIA_ITEMS.get(media_id)
    if not item or not os.path.isfile(item["path"]):
        raise HTTPException(404, "Media not found")

    tmp_wav = TMP_DIR / f"bpm_{media_id}.wav"
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", item["path"], "-vn", "-ac", "1", "-ar", "22050", str(tmp_wav)],
            check=True, timeout=25,
        )
        sr, y = wavfile.read(str(tmp_wav))
        y = y.astype(np.float32) / 32768.0
        dur = len(y) / sr
        sos = butter(4, 150, btype="lowpass", fs=sr, output="sos")
        low = np.abs(sosfilt(sos, y))
        hop = sr // 100
        env = np.array([low[k : k + hop].mean() for k in range(0, len(low) - hop, hop)], dtype=np.float32)

        e0 = env - env.mean()
        ac = np.correlate(e0, e0, mode="full")[len(e0) - 1 :]
        lags = np.arange(36, min(81, len(ac)))
        best_lag = int(lags[int(np.argmax(ac[lags]))])
        beat_sec = best_lag / 100.0
        bpm = round(60.0 / beat_sec, 1)

        best_phase = 0.0
        best_score = -1.0
        for p in range(best_lag):
            idxs = np.arange(p, len(env), best_lag)
            score = float(env[idxs].mean())
            if score > best_score:
                best_score = score
                best_phase = p / 100.0

        beats = [round(best_phase + k * beat_sec, 3) for k in range(int((dur - best_phase) / beat_sec) + 1)]
        with MEDIA_LOCK:
            MEDIA_ITEMS[media_id]["bpm"] = bpm
            MEDIA_ITEMS[media_id]["beats"] = beats
        save_media_db()
        return {"mediaId": media_id, "bpm": bpm, "beatInterval": round(beat_sec, 3), "beats": beats}
    except Exception as e:
        raise HTTPException(500, f"BPM 分析失败: {e}")
    finally:
        if tmp_wav.exists():
            tmp_wav.unlink(missing_ok=True)


@app.post("/api/trim-silence/{media_id}")
def trim_silence(media_id: str, req: TrimSilenceReq):
    """Detect leading and trailing silence via FFmpeg silencedetect to trim accidental dead air."""
    item = MEDIA_ITEMS.get(media_id)
    if not item or not os.path.isfile(item["path"]):
        raise HTTPException(404, "Media not found")
    proc = subprocess.run(
        [
            "ffmpeg", "-ss", f"{req.inPoint:.3f}", "-t", f"{req.duration:.3f}", "-i", item["path"],
            "-vn", "-af", f"silencedetect=noise={req.noiseDb:.1f}dB:d=0.20", "-f", "null", "-",
        ],
        capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=15,
    )
    stderr = proc.stderr or ""
    lead_cut = 0.0
    trail_cut = 0.0
    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", stderr)]
    if starts and starts[0] < 0.15 and ends:
        lead_cut = min(req.duration - 0.3, max(0.0, ends[0] - 0.05))
    if starts and (len(starts) > len(ends) or (ends and abs(ends[-1] - req.duration) < 0.25)):
        last_s = starts[-1]
        if last_s > lead_cut + 0.3:
            trail_cut = max(0.0, req.duration - last_s - 0.05)
    new_in = round(req.inPoint + lead_cut, 3)
    new_dur = round(max(0.25, req.duration - lead_cut - trail_cut), 3)
    return {"inPoint": new_in, "duration": new_dur, "trimmedLead": round(lead_cut, 2), "trimmedTrail": round(trail_cut, 2)}


@app.post("/api/transcribe/{media_id}")
def transcribe_media(media_id: str):
    """Extract speech/voice segments with timestamps (uses faster_whisper/whisper if installed, else FFmpeg speech-activity detection)."""
    item = MEDIA_ITEMS.get(media_id)
    if not item or not os.path.isfile(item["path"]):
        raise HTTPException(404, "Media not found")

    segments: List[Dict[str, Any]] = []
    engine = "activity"
    try:
        import faster_whisper  # type: ignore
        model = faster_whisper.WhisperModel("small", device="cpu", compute_type="int8")
        segs, _ = model.transcribe(item["path"], language="zh")
        for s in segs:
            txt = (s.text or "").strip()
            if txt:
                segments.append({"start": round(float(s.start), 2), "end": round(float(s.end), 2), "text": txt})
        engine = "faster_whisper"
    except Exception:
        # Fallback: FFmpeg silence-inverted speech/action activity detector (works 100% offline in <2s!)
        dur = item.get("duration") or 10.0
        proc = subprocess.run(
            ["ffmpeg", "-i", item["path"], "-vn", "-af", "silencedetect=noise=-28dB:d=0.45", "-f", "null", "-"],
            capture_output=True, text=True, encoding="utf-8", errors="ignore", timeout=25,
        )
        stderr = proc.stderr or ""
        s_starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", stderr)]
        s_ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", stderr)]
        silences = []
        for i, st in enumerate(s_starts):
            en = s_ends[i] if i < len(s_ends) else dur
            silences.append((st, en))
        cursor = 0.0
        idx = 1
        for st, en in silences:
            if st - cursor >= 0.6:
                segments.append({"start": round(cursor, 2), "end": round(st, 2), "text": f"人声/高能段 #{idx} ({item['name']})"})
                idx += 1
            cursor = max(cursor, en)
        if dur - cursor >= 0.6:
            segments.append({"start": round(cursor, 2), "end": round(dur, 2), "text": f"人声/高能段 #{idx} ({item['name']})"})
        if not segments:
            segments.append({"start": 0.0, "end": round(min(4.0, dur), 2), "text": f"整段有效音频 ({item['name']})"})

    with MEDIA_LOCK:
        MEDIA_ITEMS[media_id]["transcript"] = segments
    save_media_db()
    return {"mediaId": media_id, "engine": engine, "segments": segments}


# ---------- AI Configuration, Vision Tagging & True LLM Timeline Director ----------
@app.get("/api/ai-config")
def get_ai_config():
    cfg = load_ai_config()
    masked = dict(cfg)
    k = cfg.get("apiKey", "")
    masked["hasKey"] = bool(k)
    masked["apiKeyMasked"] = (k[:4] + "****" + k[-4:]) if len(k) > 8 else ("****" if k else "")
    masked["apiKey"] = ""
    return masked


@app.post("/api/ai-config")
def update_ai_config(req: AiConfigReq):
    cur = load_ai_config()
    new_cfg = {
        "provider": req.provider,
        "baseUrl": req.baseUrl.strip(),
        "apiKey": req.apiKey.strip() if req.apiKey.strip() else cur.get("apiKey", ""),
        "model": req.model.strip(),
        "visionModel": req.visionModel.strip() or req.model.strip(),
    }
    save_ai_config(new_cfg)
    return {"saved": True, "hasKey": bool(new_cfg["apiKey"]), "model": new_cfg["model"]}


@app.post("/api/ai-vision-tag/{media_id}")
def ai_vision_tag(media_id: str):
    """Inspect a representative frame with a Vision LLM to generate semantic tags, scene description, and quality score."""
    item = MEDIA_ITEMS.get(media_id)
    if not item or item["kind"] == "audio":
        raise HTTPException(404, "Visual media not found")
    thumb_path = THUMB_DIR / f"{media_id}.jpg"
    if not thumb_path.exists():
        generate_thumbnail(media_id, item["path"], item["kind"])
    if not thumb_path.exists():
        raise HTTPException(500, "无法提取缩略图")

    b64 = base64.b64encode(thumb_path.read_bytes()).decode("ascii")
    messages = [
        {
            "role": "system",
            "content": "你是专业纪录片与短视频选片导演。根据画面返回严格 JSON：{\"tags\":[\"2-4个简短中文标签\"],\"desc\":\"15字以内画面描述\",\"score\":1到10整数,\"usable\":true或false}，不要输出任何额外文字。",
        },
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"文件名: {item['name']}，分辨率: {item['width']}x{item['height']}，时长: {item['duration']}s。请评价画面内容与可用度。"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        },
    ]
    try:
        raw = call_llm_chat(messages, use_vision=True, temperature=0.1)
        m = re.search(r"\{.*\}", raw, re.S)
        parsed = json.loads(m.group(0) if m else raw)
        with MEDIA_LOCK:
            MEDIA_ITEMS[media_id]["aiTags"] = parsed.get("tags", [])[:4]
            MEDIA_ITEMS[media_id]["aiDesc"] = parsed.get("desc", "")
            MEDIA_ITEMS[media_id]["aiScore"] = int(parsed.get("score", 7))
        save_media_db()
        return {"mediaId": media_id, **parsed}
    except Exception as e:
        raise HTTPException(400, f"视觉看片失败（请先在 Ctrl+K 配置支持视觉的模型 API）: {e}")


def try_llm_timeline_director(req: AiCommandReq) -> Optional[Dict[str, Any]]:
    """Use configured LLM as a real Timeline Director when an API key (or local Ollama) is configured."""
    cfg = load_ai_config()
    if not cfg.get("apiKey") and "localhost" not in cfg.get("baseUrl", "") and "127.0.0.1" not in cfg.get("baseUrl", ""):
        return None

    media_summary = [
        {
            "id": m["id"], "name": m["name"], "kind": m["kind"],
            "duration": m["duration"], "res": f"{m['width']}x{m['height']}",
            "fps": m["fps"], "bpm": m.get("bpm"), "isDup": m.get("isDuplicate", False),
            "aiTags": m.get("aiTags", []), "aiDesc": m.get("aiDesc", ""), "aiScore": m.get("aiScore"),
            "transcript": (m.get("transcript") or [])[:6],
        }
        for m in list(MEDIA_ITEMS.values())[:40]
    ]
    sys_prompt = (
        "你是 Unseen 非线性视频剪辑工作台的 AI 剪辑导演。你精通纪录片叙事、音乐卡点、画面节奏、分屏滚字、调色与蒙板。\n"
        "你会收到用户的自然语言剪辑需求、素材库清单(mediaPool)、当前时间线片段数组(clips)、播放头位置(playhead)和当前 BPM。\n"
        "你可以自由：从素材库挑选新片段加入时间线、删掉指定时间之后的片段、调换两个片段顺序、修改时长/入点/变速(speed)、"
        "设置布局(layoutMode: full/left_half/right_half/pip_br/pip_tr)、调色(brightness/contrast/saturation/warmth/vignette)、"
        "转场(transitionIn: none/fade/dissolve/flash)、蒙板(maskShape: none/linear/mirror/circle/rect, maskFeather)、"
        "添加或润色 T1 轨道文字/滚字(scrollText: true, textAlignSide: right_half/center)。\n"
        "必须只返回严格 JSON：{\"summary\":\"用1-2句中文简述你做了什么剪辑改动\",\"clips\":[完整的新片段数组]}。\n"
        "注意：保留每个已有片段的必要字段；新增片段必须有唯一 id、track(T1/V2/V1/A1/A2)、kind(video/image/audio/text)、name、start、duration、inPoint、speed。"
    )
    user_payload = {
        "instruction": req.prompt,
        "playhead": req.playhead,
        "selectedIds": req.selectedIds,
        "bpm": req.bpm,
        "mediaPool": media_summary,
        "clips": req.clips,
    }
    msgs = [{"role": "system", "content": sys_prompt}]
    for h in (req.history or [])[-8:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": h["content"]})
    msgs.append({"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)})
    raw = call_llm_chat(msgs, use_vision=False, temperature=0.25)
    m = re.search(r"\{.*\}", raw, re.S)
    parsed = json.loads(m.group(0) if m else raw)
    if isinstance(parsed.get("clips"), list):
        # Ensure required defaults on every clip returned by LLM
        clean_clips = []
        for c in parsed["clips"]:
            item = {
                "id": c.get("id") or uuid.uuid4().hex[:8],
                "mediaId": c.get("mediaId"),
                "track": c.get("track", "V1"),
                "kind": c.get("kind", "video"),
                "name": c.get("name", "AI Clip"),
                "start": round(float(c.get("start", 0.0)), 3),
                "duration": round(max(0.2, float(c.get("duration", 3.0))), 3),
                "inPoint": round(max(0.0, float(c.get("inPoint", 0.0))), 3),
                "maxDuration": float(c.get("maxDuration", 60.0)),
                "speed": float(c.get("speed", 1.0)),
                "volume": float(c.get("volume", 1.0)),
                "muted": bool(c.get("muted", False)),
                "fadeIn": float(c.get("fadeIn", 0.0)),
                "fadeOut": float(c.get("fadeOut", 0.0)),
                "rotation": int(c.get("rotation", 0)),
                "ignoreRotation": bool(c.get("ignoreRotation", False)),
                "loudnorm": bool(c.get("loudnorm", False)),
                "fitMode": c.get("fitMode", "contain"),
                "layoutMode": c.get("layoutMode", "full"),
                "opacity": float(c.get("opacity", 1.0)),
                "zoomStart": float(c.get("zoomStart", 1.0)),
                "zoomEnd": float(c.get("zoomEnd", 1.05)),
                "brightness": float(c.get("brightness", 0.0)),
                "contrast": float(c.get("contrast", 1.0)),
                "saturation": float(c.get("saturation", 1.0)),
                "warmth": float(c.get("warmth", 0.0)),
                "vignette": float(c.get("vignette", 0.0)),
                "transitionIn": c.get("transitionIn", "none"),
                "transitionDur": float(c.get("transitionDur", 0.4)),
                "maskShape": c.get("maskShape", "none"),
                "maskX": float(c.get("maskX", 50.0)),
                "maskY": float(c.get("maskY", 50.0)),
                "maskW": float(c.get("maskW", 60.0)),
                "maskH": float(c.get("maskH", 60.0)),
                "maskFeather": float(c.get("maskFeather", 15.0)),
                "maskAngle": float(c.get("maskAngle", 0.0)),
                "maskInvert": bool(c.get("maskInvert", False)),
                "text": c.get("text", ""),
                "fontSize": int(c.get("fontSize", 54)),
                "textColor": c.get("textColor", "#ffffff"),
                "bgAlpha": float(c.get("bgAlpha", 0.0)),
                "scrollText": bool(c.get("scrollText", False)),
                "textAlignSide": c.get("textAlignSide", "center"),
                "volumeKeyframes": c.get("volumeKeyframes", []),
            }
            clean_clips.append(item)
        return {"clips": clean_clips, "summary": f"[LLM 导演] {parsed.get('summary', '已完成智能编排')}", "engine": "llm"}
    return None


# ---------- AI Natural-Language Timeline Assistant ----------
@app.post("/api/ai-command")
def ai_command(req: AiCommandReq):
    """Use real LLM Timeline Director if configured; fall back seamlessly to local deterministic engine."""
    try:
        llm_res = try_llm_timeline_director(req)
        if llm_res:
            return llm_res
    except Exception as e:
        # Fall through to local engine if LLM call fails, reporting note in summary
        llm_err = str(e)
    else:
        llm_err = None

    p = req.prompt.strip()
    clips = [dict(c) for c in req.clips]
    sel = set(req.selectedIds)
    actions: List[str] = []

    target_visuals = [c for c in clips if c["track"] in ("V1", "V2") and (not sel or c["id"] in sel)]
    if not target_visuals:
        target_visuals = [c for c in clips if c["track"] in ("V1", "V2")]

    # 1) Split-screen (左屏花絮 + 右屏滚字)
    if any(k in p for k in ("分屏", "滚字", "左屏", "右屏", "片尾")):
        v1 = sorted([c for c in clips if c["track"] == "V1"], key=lambda x: x["start"])
        # Apply to selected V1 or last 3 V1 clips
        targets = [c for c in v1 if c["id"] in sel] if sel else v1[-min(3, len(v1)):]
        if targets:
            t0 = targets[0]["start"]
            t1 = max(c["start"] + c["duration"] for c in targets)
            for c in targets:
                c["layoutMode"] = "left_half"
            clips.append({
                "id": uuid.uuid4().hex[:8],
                "mediaId": None,
                "track": "T1",
                "kind": "text",
                "name": "AI 右屏滚字",
                "start": round(t0, 3),
                "duration": round(max(3.0, t1 - t0), 3),
                "inPoint": 0, "maxDuration": 120, "speed": 1.0,
                "volume": 0, "muted": True, "fadeIn": 0.5, "fadeOut": 0.5,
                "rotation": 0, "fitMode": "contain", "layoutMode": "full", "opacity": 1.0,
                "zoomStart": 1, "zoomEnd": 1,
                "brightness": 0, "contrast": 1, "saturation": 1, "warmth": 0, "vignette": 0,
                "transitionIn": "none", "transitionDur": 0.4,
                "text": "这一路并不完美，\n但足够真实。\n\n明年，飞得再高一点。",
                "fontSize": 36, "textColor": "#f1f5f9", "bgAlpha": 0.0,
                "scrollText": True, "textAlignSide": "right_half",
                "volumeKeyframes": [],
            })
            actions.append(f"已将 {len(targets)} 个镜头切换为「左半屏花絮」，并在右侧生成滚动字幕轨")

    # 2) Picture-in-Picture (画中画)
    if any(k in p for k in ("画中画", "叠层", "pip", "PIP")):
        if sel:
            for c in clips:
                if c["id"] in sel and c["kind"] in ("video", "image"):
                    c["track"] = "V2"
                    c["layoutMode"] = "pip_br"
                    actions.append(f"已将「{c['name']}」移至 V2 轨右下角画中画")
        else:
            actions.append("请先选中 1 个素材片段再一键设为画中画")

    # 3) Transitions (叠化 / 闪白 / 淡入淡出)
    if any(k in p for k in ("叠化", "溶解", "dissolve", "转场")):
        for idx, c in enumerate(sorted(target_visuals, key=lambda x: x["start"])):
            if idx > 0:
                c["transitionIn"] = "dissolve"
                c["transitionDur"] = 0.45
        actions.append("已为镜头接缝批量添加 0.45s 电影叠化转场")
    elif "闪白" in p:
        for idx, c in enumerate(sorted(target_visuals, key=lambda x: x["start"])):
            if idx > 0:
                c["transitionIn"] = "flash"
                c["transitionDur"] = 0.25
        actions.append("已批量添加 0.25s 闪白冲击转场")

    # 4) Color grading presets (电影 / 暖色 / 晚霞 / 黑白 / 清冷)
    if any(k in p for k in ("暖色", "晚霞", "电影", "胶片")):
        for c in target_visuals:
            c["contrast"] = 1.12
            c["saturation"] = 1.18
            c["warmth"] = 0.35
            c["vignette"] = 0.35
        actions.append(f"已为 {len(target_visuals)} 个画面应用「晚霞电影」调色（暖色调+高对比+柔和暗角）")
    elif any(k in p for k in ("黑白", "复古")):
        for c in target_visuals:
            c["saturation"] = 0.0
            c["contrast"] = 1.25
            c["vignette"] = 0.45
        actions.append(f"已为 {len(target_visuals)} 个画面应用「黑白胶片」调色")
    elif any(k in p for k in ("清冷", "冷色", "纪实")):
        for c in target_visuals:
            c["contrast"] = 1.08
            c["saturation"] = 0.85
            c["warmth"] = -0.3
            c["vignette"] = 0.25
        actions.append(f"已为 {len(target_visuals)} 个画面应用「清冷纪实」调色")

    # 5) Auto-duck BGM under speech/SFX (闪避 / 压低音乐)
    if any(k in p for k in ("闪避", "压低", "duck", "人声优先")):
        a1 = [c for c in clips if c["track"] == "A1"]
        speech = [c for c in clips if c["track"] in ("A2", "V1") and not c.get("muted") and c.get("kind") in ("video", "audio")]
        if a1 and speech:
            for bgm in a1:
                kfs = [{"t": 0.0, "v": bgm.get("volume", 0.9)}]
                for sp in sorted(speech, key=lambda x: x["start"]):
                    rel0 = max(0.05, sp["start"] - bgm["start"])
                    rel1 = min(bgm["duration"] - 0.05, sp["start"] + sp["duration"] - bgm["start"])
                    if rel1 > rel0 + 0.2:
                        kfs.append({"t": round(rel0, 2), "v": 0.30})
                        kfs.append({"t": round(rel1, 2), "v": bgm.get("volume", 0.9)})
                bgm["volumeKeyframes"] = kfs
            actions.append("已为背景音乐轨 A1 自动生成人声闪避音量关键帧 (30%)")

    # 6) Mute all video original audio (静音原声)
    if any(k in p for k in ("静音", "去原声", "只留音乐", "只留bgm")):
        for c in clips:
            if c["track"] in ("V1", "V2"):
                c["muted"] = True
        actions.append("已静音所有视频轨原声，仅保留独立音频轨")

    # 7) BPM auto-beat align
    if any(k in p for k in ("踩点", "卡点", "bpm", "BPM", "节奏")):
        if req.bpm and req.beats:
            v1 = sorted([c for c in clips if c["track"] == "V1"], key=lambda x: x["start"])
            bar = (60.0 / req.bpm) * 4
            cur = req.beats[0]
            for c in v1:
                c["start"] = round(cur, 3)
                bars = 2 if c["kind"] == "image" else 1
                c["duration"] = round(min(c.get("maxDuration", 30) / c.get("speed", 1.0), bar * bars), 3)
                cur += c["duration"]
            actions.append(f"已按 {req.bpm} BPM ({bar:.2f}s/小节) 自动重新排列卡点")
        else:
            actions.append("当前还未检测 BPM，请先在左侧点击音频的「🎵 测BPM」")

    # 8) Cinematic 2s black-screen pause & music transition at playhead (黑屏留白切歌)
    if any(k in p for k in ("留白", "黑屏切歌", "切歌", "呼吸")):
        t_cut = round(max(0.0, req.playhead), 3)
        pause_sec = 2.0
        new_clips = []
        for c in clips:
            c_start, c_end = c["start"], c["start"] + c["duration"]
            if c_start >= t_cut - 0.05:
                c["start"] = round(c_start + pause_sec, 3)
                new_clips.append(c)
            elif c_start < t_cut < c_end - 0.15:
                left = dict(c)
                left["duration"] = round(t_cut - c_start, 3)
                left["fadeOut"] = round(min(1.2, left["duration"]), 2)
                right = dict(c)
                right["id"] = uuid.uuid4().hex[:8]
                right["start"] = round(t_cut + pause_sec, 3)
                right["duration"] = round(c_end - t_cut, 3)
                right["inPoint"] = round(c.get("inPoint", 0) + left["duration"] * c.get("speed", 1.0), 3)
                right["fadeIn"] = round(min(0.6, right["duration"]), 2)
                new_clips.extend([left, right])
            else:
                if abs(c_end - t_cut) < 0.3:
                    c["fadeOut"] = max(c.get("fadeOut", 0), 1.0)
                new_clips.append(c)
        clips = new_clips
        actions.append(f"已在 {t_cut:.2f}s 插入 2.0s 电影感黑屏留白，前段自动淡出、后段整体顺延")

    if not actions:
        actions.append("未识别到具体操作，可试试：「做成左屏花絮右屏滚字」「全部加晚霞电影调色」「镜头加叠化转场」「音乐自动闪避」「按BPM踩点」")

    return {"clips": clips, "summary": "；".join(actions)}


# ---------- One-Click MCP Agent Connector (Antigravity / Codex / Claude Code / DeepSeek) ----------
import connect_agent


@app.get("/api/mcp/clients")
def mcp_clients_status():
    return connect_agent.get_clients_status()


@app.post("/api/mcp/connect/{client_id}")
def mcp_connect(client_id: str):
    try:
        return connect_agent.connect_client(client_id, disconnect=False)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/mcp/connect/{client_id}")
def mcp_disconnect(client_id: str):
    try:
        return connect_agent.connect_client(client_id, disconnect=True)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- Live Bidirectional Workspace Sync (UI <-> External Agents / MCP) ----------
@app.get("/api/workspace/state")
def get_live_workspace(since_rev: int = Query(0)):
    with LIVE_LOCK:
        if since_rev and since_rev == LIVE_WORKSPACE["rev"]:
            return {"unchanged": True, "rev": LIVE_WORKSPACE["rev"]}
        return {"unchanged": False, **LIVE_WORKSPACE}


@app.post("/api/workspace/state")
def update_live_workspace(req: LiveWorkspaceReq):
    with LIVE_LOCK:
        if req.projectName is not None:
            LIVE_WORKSPACE["projectName"] = req.projectName
        if req.clips is not None:
            LIVE_WORKSPACE["clips"] = req.clips
        if req.bpm is not None or req.beats is not None:
            LIVE_WORKSPACE["bpm"] = req.bpm
            LIVE_WORKSPACE["beats"] = req.beats or []
        if req.playhead is not None:
            LIVE_WORKSPACE["playhead"] = round(float(req.playhead), 3)
        LIVE_WORKSPACE["rev"] = int(LIVE_WORKSPACE.get("rev", 1)) + 1
        LIVE_WORKSPACE["updatedBy"] = req.updatedBy or "agent"
        LIVE_WORKSPACE["updatedAt"] = time.time()
        save_live_workspace()
        return {"ok": True, **LIVE_WORKSPACE}


# ---------- Project Save / Load ----------
@app.get("/api/projects")
def list_projects():
    projs = [{"name": p.stem, "updated": int(p.stat().st_mtime)} for p in sorted(PROJECT_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)]
    return {"projects": projs}


@app.post("/api/projects/save")
def save_project(req: ProjectSaveReq):
    safe = re.sub(r'[\\/:*?"<>|]+', "_", req.name.strip() or "未命名工程")
    (PROJECT_DIR / f"{safe}.json").write_text(json.dumps(req.data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"saved": safe}


@app.get("/api/projects/{name}")
def load_project(name: str):
    safe = re.sub(r'[\\/:*?"<>|]+', "_", name)
    p = PROJECT_DIR / f"{safe}.json"
    if not p.exists():
        raise HTTPException(404, "Project not found")
    return json.loads(p.read_text(encoding="utf-8"))


# ---------- FFmpeg v2 Multi-Track Render Engine ----------
def find_cjk_font() -> Optional[str]:
    for c in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simsun.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\STSONG.TTF"):
        if os.path.exists(c):
            return c
    return None


def build_color_filters(c: ExportClip) -> List[str]:
    flt = []
    if abs(c.brightness) > 0.01 or abs(c.contrast - 1.0) > 0.01 or abs(c.saturation - 1.0) > 0.01:
        flt.append(f"eq=brightness={c.brightness:.3f}:contrast={c.contrast:.3f}:saturation={c.saturation:.3f}")
    if abs(c.warmth) > 0.02:
        w = max(-0.5, min(0.5, c.warmth * 0.25))
        flt.append(f"colorbalance=rs={w:.3f}:rm={w:.3f}:bs={-w:.3f}:bm={-w:.3f}")
    if c.vignette > 0.02:
        angle = 0.25 + c.vignette * 0.65
        flt.append(f"vignette=angle={angle:.3f}")
    return flt


def generate_mask_png(c: ExportClip, w: int, h: int, out_png: Path):
    """Render an 8-bit grayscale alpha mask PNG with smooth Gaussian feathering & rotation."""
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    cx = int(w * (c.maskX / 100.0))
    cy = int(h * (c.maskY / 100.0))
    mw = max(4, int(w * (c.maskW / 100.0)))
    mh = max(4, int(h * (c.maskH / 100.0)))

    if c.maskShape == "linear":
        # Top half visible above cy (rotatable)
        draw.rectangle([-w, -h, w * 2, cy], fill=255)
    elif c.maskShape == "mirror":
        # Horizontal band centered at cy with height mh
        draw.rectangle([-w, cy - mh // 2, w * 2, cy + mh // 2], fill=255)
    elif c.maskShape == "circle":
        draw.ellipse([cx - mw // 2, cy - mh // 2, cx + mw // 2, cy + mh // 2], fill=255)
    elif c.maskShape == "rect":
        rad = min(mw, mh) // 10
        draw.rounded_rectangle([cx - mw // 2, cy - mh // 2, cx + mw // 2, cy + mh // 2], radius=rad, fill=255)

    if abs(c.maskAngle) > 0.5:
        mask = mask.rotate(-c.maskAngle, resample=Image.BILINEAR, center=(cx, cy), fillcolor=0)
    if c.maskFeather > 0.5:
        blur_r = max(1.0, (c.maskFeather / 100.0) * min(w, h) * 0.14)
        mask = mask.filter(ImageFilter.GaussianBlur(radius=blur_r))
    if c.maskInvert:
        mask = ImageOps.invert(mask)
    mask.save(out_png)


def layout_box(mode: str, W: int, H: int):
    """Return (box_w, box_h, x, y) for layoutMode."""
    if mode == "left_half":
        bw = int(W * 0.56) & ~1
        bh = int(H * 0.78) & ~1
        return bw, bh, int(W * 0.03), (H - bh) // 2
    if mode == "right_half":
        bw = int(W * 0.56) & ~1
        bh = int(H * 0.78) & ~1
        return bw, bh, W - bw - int(W * 0.03), (H - bh) // 2
    if mode == "pip_br":
        bw = int(W * 0.34) & ~1
        bh = int(H * 0.34) & ~1
        return bw, bh, W - bw - int(W * 0.04), H - bh - int(H * 0.05)
    if mode == "pip_tr":
        bw = int(W * 0.34) & ~1
        bh = int(H * 0.34) & ~1
        return bw, bh, W - bw - int(W * 0.04), int(H * 0.05)
    return W, H, 0, 0


def render_text_card_png(c: ExportClip, W: int, H: int, out_png: Path) -> int:
    """Render static or tall scrolling text PNG. Returns image height."""
    alpha_byte = int(max(0, min(1, c.bgAlpha)) * 255)
    font_path = find_cjk_font()
    fsize = max(18, int(c.fontSize * (W / 1920.0)))
    try:
        font = ImageFont.truetype(font_path, fsize) if font_path else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    lines = [ln for ln in (c.text or "").splitlines()] or [""]
    line_h = int(fsize * 1.55)
    total_h = line_h * len(lines)

    if c.scrollText:
        img_h = max(H, total_h + int(H * 0.6))
        img = Image.new("RGBA", (W, img_h), (14, 14, 16, 0))
        draw = ImageDraw.Draw(img)
        cx = int(W * 0.79) if c.textAlignSide == "right_half" else W // 2
        y0 = int(H * 0.25)
        for i, ln in enumerate(lines):
            bbox = draw.textbbox((0, 0), ln, font=font)
            tw = bbox[2] - bbox[0]
            x = cx - tw // 2
            y = y0 + i * line_h
            draw.text((x + 2, y + 2), ln, font=font, fill=(0, 0, 0, 180))
            draw.text((x, y), ln, font=font, fill=c.textColor)
        img.save(out_png)
        return img_h

    img = Image.new("RGBA", (W, H), (14, 14, 16, alpha_byte))
    draw = ImageDraw.Draw(img)
    cx = int(W * 0.79) if c.textAlignSide == "right_half" else W // 2
    y0 = (H - total_h) // 2 if (c.bgAlpha >= 0.5 or c.textAlignSide == "right_half") else int(H * 0.80 - total_h // 2)
    for i, ln in enumerate(lines):
        bbox = draw.textbbox((0, 0), ln, font=font)
        tw = bbox[2] - bbox[0]
        x = cx - tw // 2
        y = y0 + i * line_h
        draw.text((x + 2, y + 2), ln, font=font, fill=(0, 0, 0, 180))
        draw.text((x, y), ln, font=font, fill=c.textColor)
    img.save(out_png)
    return H


def build_volume_expr(c: ExportClip) -> str:
    if not c.volumeKeyframes:
        return f"{c.volume:.3f}"
    kfs = sorted(c.volumeKeyframes, key=lambda k: k.t)
    if len(kfs) == 1:
        return f"{kfs[0].v:.3f}"
    # Piecewise linear FFmpeg volume expression
    expr = f"{kfs[-1].v:.3f}"
    for i in range(len(kfs) - 2, -1, -1):
        t0, v0 = kfs[i].t, kfs[i].v
        t1, v1 = kfs[i + 1].t, kfs[i + 1].v
        dt = max(0.01, t1 - t0)
        lerp = f"({v0:.3f}+({v1-v0:.3f})*(t-{t0:.3f})/{dt:.3f})"
        expr = f"if(between(t,{t0:.3f},{t1:.3f}),{lerp},{expr})"
    expr = f"if(lt(t,{kfs[0].t:.3f}),{kfs[0].v:.3f},{expr})"
    return f"'{expr}'"


def run_export_job(job_id: str, req: ExportReq):
    job = EXPORT_JOBS[job_id]
    work = TMP_DIR / f"exp_{job_id}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        W, H, FPS = req.width, req.height, req.fps
        v1_clips = sorted([c for c in req.clips if c.track == "V1"], key=lambda x: x.start)
        v2_clips = sorted([c for c in req.clips if c.track == "V2"], key=lambda x: x.start)
        t_clips = sorted([c for c in req.clips if c.track == "T1"], key=lambda x: x.start)
        a_clips = [c for c in req.clips if c.track in ("A1", "A2") and not c.muted]

        all_ends = [c.start + c.duration for c in req.clips]
        if not all_ends:
            raise RuntimeError("时间线上没有任何素材，无法导出")
        total_dur = round(max(all_ends), 3)

        V_ENC = get_video_encode_args(FPS, use_gpu=req.useGpu, quality=req.quality, for_concat=True) + ["-an"]
        enc_label = GPU_ENCODER if (req.useGpu and GPU_ENCODER) else "libx264"
        job["stage"] = f"准备多轨渲染 ({W}×{H} {FPS}fps · {enc_label})"
        job["progress"] = 8

        # Build gapless V1 plan
        v_plan: List[Dict[str, Any]] = []
        cursor = 0.0
        for c in v1_clips:
            if c.start > cursor + 0.02:
                v_plan.append({"gap": True, "start": cursor, "duration": c.start - cursor})
            v_plan.append({"gap": False, "clip": c})
            cursor = max(cursor, c.start + c.duration)
        if cursor < total_dur - 0.02:
            v_plan.append({"gap": True, "start": cursor, "duration": total_dur - cursor})

        def render_visual_clip(c: ExportClip, out_p: Path, box_w: int, box_h: int, pad_full: bool = True):
            dur = max(0.05, c.duration)
            media = MEDIA_ITEMS.get(c.mediaId or "")
            if not media:
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=#0E0E10:s={box_w}x{box_h}:r={FPS}:d={dur:.4f}", "-vf", "format=yuv420p", *V_ENC, str(out_p)],
                    check=True,
                )
                return

            src = media["path"]  # ALWAYS full-resolution original!
            rot_filters = []
            if c.rotation == 90: rot_filters.append("transpose=1")
            elif c.rotation == 180: rot_filters.append("transpose=1,transpose=1")
            elif c.rotation == 270: rot_filters.append("transpose=2")

            color_filters = build_color_filters(c)
            fade_filters = []
            if c.transitionIn == "flash":
                fade_filters.append(f"fade=t=in:st=0:d={min(c.transitionDur, dur):.3f}:color=white")
            elif c.transitionIn == "fade" or c.fadeIn > 0.01:
                fd = max(c.fadeIn, c.transitionDur if c.transitionIn == "fade" else 0.0)
                fade_filters.append(f"fade=t=in:st=0:d={min(fd, dur):.3f}:color=#0E0E10")
            if c.fadeOut > 0.01:
                fade_filters.append(f"fade=t=out:st={max(0, dur - c.fadeOut):.3f}:d={min(c.fadeOut, dur):.3f}:color=#0E0E10")

            # Position inside full WxH if layoutMode != full and pad_full
            bw, bh, bx, by = layout_box(c.layoutMode, W, H) if pad_full else (box_w, box_h, 0, 0)

            if pad_full and c.layoutMode != "full":
                pass  # handled below

            # Optional Mask PNG path (for V1 black-bg blend or V2 transparent alphamerge)
            mask_png = None
            if c.maskShape and c.maskShape != "none":
                mask_png = out_p.with_suffix(".mask.png")
                generate_mask_png(c, bw, bh, mask_png)

            if c.kind == "image":
                n_frames = max(1, int(round(dur * FPS)))
                dz = (c.zoomEnd - c.zoomStart) / max(1, n_frames - 1)
                vf = [
                    *rot_filters,
                    f"scale={bw*2}:{bh*2}:force_original_aspect_ratio=increase,crop={bw*2}:{bh*2}",
                    f"zoompan=z='{c.zoomStart:.4f}+{dz:.6f}*on':d={n_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={bw}x{bh}:fps={FPS}",
                    *color_filters,
                    *fade_filters,
                ]
                if mask_png and pad_full:
                    # Apply mask onto #0E0E10 background for V1
                    pad_step = f",pad={W}:{H}:{bx}:{by}:color=#0E0E10" if c.layoutMode != "full" else ""
                    fc = (
                        f"[0:v]{','.join(vf)},format=rgba[fg];"
                        f"[1:v]format=gray[mk];"
                        f"[fg][mk]alphamerge[masked];"
                        f"color=c=#0E0E10:s={bw}x{bh}:r={FPS}:d={dur:.4f}[bg];"
                        f"[bg][masked]overlay=0:0:shortest=1{pad_step},format=yuv420p[vout]"
                    )
                    subprocess.run(
                        ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", src, "-loop", "1", "-i", str(mask_png), "-filter_complex", fc, "-map", "[vout]", "-t", f"{dur:.4f}", *V_ENC, str(out_p)],
                        check=True,
                    )
                else:
                    if pad_full and c.layoutMode != "full":
                        vf.append(f"pad={W}:{H}:{bx}:{by}:color=#0E0E10")
                    vf.append("format=yuv420p")
                    subprocess.run(
                        ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", src, "-vf", ",".join(vf), "-t", f"{dur:.4f}", *V_ENC, str(out_p)],
                        check=True,
                    )
            else:
                spd = max(0.25, min(4.0, c.speed))
                raw_dur = dur * spd + 0.15
                in_prefix = ["-noautorotate"] if c.ignoreRotation else []
                if c.fitMode == "blur" and c.layoutMode == "full" and not mask_png:
                    pre = f"setpts={1.0/spd:.6f}*PTS,fps={FPS}" + ("," + ",".join(rot_filters) if rot_filters else "")
                    post = ("," + ",".join(color_filters) if color_filters else "") + ("," + ",".join(fade_filters) if fade_filters else "") + ",format=yuv420p"
                    fc = (
                        f"[0:v]{pre},split=2[bg][fg];"
                        f"[bg]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=28,eq=brightness=-0.18:saturation=0.75[bgb];"
                        f"[fg]scale={W}:{H}:force_original_aspect_ratio=decrease[fgm];"
                        f"[bgb][fgm]overlay=(W-w)/2:(H-h)/2{post}[vout]"
                    )
                    subprocess.run(
                        ["ffmpeg", "-y", "-v", "error", *in_prefix, "-ss", f"{c.inPoint:.3f}", "-i", src, "-t", f"{raw_dur:.3f}", "-filter_complex", fc, "-map", "[vout]", "-t", f"{dur:.4f}", *V_ENC, str(out_p)],
                        check=True,
                    )
                else:
                    fit_vf = f"scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh}" if c.fitMode == "cover" else f"scale={bw}:{bh}:force_original_aspect_ratio=decrease,pad={bw}:{bh}:(ow-iw)/2:(oh-ih)/2:color=#0E0E10"
                    vf = [f"setpts={1.0/spd:.6f}*PTS", *rot_filters, fit_vf, f"fps={FPS}", *color_filters, *fade_filters]
                    if mask_png and pad_full:
                        pad_step = f",pad={W}:{H}:{bx}:{by}:color=#0E0E10" if c.layoutMode != "full" else ""
                        fc = (
                            f"[0:v]{','.join(vf)},format=rgba[fg];"
                            f"[1:v]format=gray[mk];"
                            f"[fg][mk]alphamerge[masked];"
                            f"color=c=#0E0E10:s={bw}x{bh}:r={FPS}:d={dur:.4f}[bg];"
                            f"[bg][masked]overlay=0:0:shortest=1{pad_step},format=yuv420p[vout]"
                        )
                        subprocess.run(
                            ["ffmpeg", "-y", "-v", "error", *in_prefix, "-ss", f"{c.inPoint:.3f}", "-i", src, "-t", f"{raw_dur:.3f}", "-loop", "1", "-i", str(mask_png), "-filter_complex", fc, "-map", "[vout]", "-t", f"{dur:.4f}", *V_ENC, str(out_p)],
                            check=True,
                        )
                    else:
                        if pad_full and c.layoutMode != "full":
                            vf.append(f"pad={W}:{H}:{bx}:{by}:color=#0E0E10")
                        vf.append("format=yuv420p")
                        subprocess.run(
                            ["ffmpeg", "-y", "-v", "error", *in_prefix, "-ss", f"{c.inPoint:.3f}", "-i", src, "-t", f"{raw_dur:.3f}", "-vf", ",".join(vf), "-t", f"{dur:.4f}", *V_ENC, str(out_p)],
                            check=True,
                        )

        def render_v1_piece(idx: int, item: Dict[str, Any]) -> Path:
            out_p = work / f"v1_{idx:03d}.mp4"
            if item["gap"]:
                dur = max(0.05, item["duration"])
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=#0E0E10:s={W}x{H}:r={FPS}:d={dur:.4f}", "-vf", "format=yuv420p", *V_ENC, str(out_p)],
                    check=True,
                )
            else:
                render_visual_clip(item["clip"], out_p, W, H, pad_full=True)
            return out_p

        job["stage"] = f"并行渲染 V1 主视频轨 ({len(v_plan)} 段)"
        with ThreadPoolExecutor(max_workers=4) as ex:
            v1_paths = list(ex.map(lambda p: render_v1_piece(p[0], p[1]), enumerate(v_plan)))
        job["progress"] = 45

        v_cat = work / "v1_concat.txt"
        v_cat.write_text("\n".join(f"file '{str(p).replace(chr(92), '/')}'" for p in v1_paths), encoding="utf-8")
        v_cur = work / "v1_base.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(v_cat), "-c", "copy", str(v_cur)], check=True)

        # Overlay V2 (PiP / Split / Masked Blend) clips if any
        if v2_clips:
            job["stage"] = f"合成 V2 画中画与蒙板叠层 ({len(v2_clips)} 段)"
            job["progress"] = 58
            v2_rendered = []
            for idx, vc in enumerate(v2_clips):
                bw, bh, bx, by = layout_box(vc.layoutMode, W, H)
                vp = work / f"v2_{idx:02d}.mp4"
                render_visual_clip(vc, vp, bw, bh, pad_full=False)
                mp = vp.with_suffix(".mask.png") if (vc.maskShape and vc.maskShape != "none") else None
                v2_rendered.append((vc, vp, mp, bx, by))

            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(v_cur)]
            fc_parts = []
            prev = "[0:v]"
            in_cursor = 1
            for idx, (vc, vp, mp, bx, by) in enumerate(v2_rendered):
                cmd += ["-itsoffset", f"{vc.start:.3f}", "-i", str(vp)]
                v_idx = in_cursor
                in_cursor += 1
                t0, t1 = vc.start, vc.start + vc.duration
                nxt = f"[vo{idx}]"
                if mp and mp.exists():
                    cmd += ["-loop", "1", "-i", str(mp)]
                    m_idx = in_cursor
                    in_cursor += 1
                    fc_parts.append(f"[{v_idx}:v]format=rgba[v2fg{idx}];[{m_idx}:v]format=gray[v2mk{idx}];[v2fg{idx}][v2mk{idx}]alphamerge[v2m{idx}]")
                    fc_parts.append(f"{prev}[v2m{idx}]overlay={bx}:{by}:enable='between(t,{t0:.3f},{t1:.3f})':shortest=0{nxt}")
                else:
                    fc_parts.append(f"{prev}[{v_idx}:v]overlay={bx}:{by}:enable='between(t,{t0:.3f},{t1:.3f})'{nxt}")
                prev = nxt
            fc_parts[-1] = fc_parts[-1].rsplit("[", 1)[0] + ",format=yuv420p[vout]"
            v_next = work / "v_with_v2.mp4"
            cmd += ["-filter_complex", ";".join(fc_parts), "-map", "[vout]", "-t", f"{total_dur:.4f}", *V_ENC, str(v_next)]
            subprocess.run(cmd, check=True)
            v_cur = v_next

        # Overlay T1 text / scrolling text cards
        if t_clips:
            job["stage"] = f"合成 T1 文字与滚字轨 ({len(t_clips)} 条)"
            job["progress"] = 70
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(v_cur)]
            fc_parts = []
            prev = "[0:v]"
            for idx, tc in enumerate(t_clips):
                png_p = work / f"txt_{idx:02d}.png"
                img_h = render_text_card_png(tc, W, H, png_p)
                cmd += ["-loop", "1", "-i", str(png_p)]
                in_i = idx + 1
                t0, t1 = tc.start, tc.start + tc.duration
                nxt = f"[vt{idx}]"
                if tc.scrollText:
                    travel = max(1, img_h - H + int(H * 0.25))
                    y_expr = f"H*0.65-({travel:.1f})*(t-{t0:.3f})/{max(0.1, tc.duration):.3f}"
                    fc_parts.append(f"{prev}[{in_i}:v]overlay=0:'{y_expr}':enable='between(t,{t0:.3f},{t1:.3f})'{nxt}")
                else:
                    fc_parts.append(f"{prev}[{in_i}:v]overlay=0:0:enable='between(t,{t0:.3f},{t1:.3f})'{nxt}")
                prev = nxt
            fc_parts[-1] = fc_parts[-1].rsplit("[", 1)[0] + ",format=yuv420p[vout]"
            v_next = work / "v_with_t1.mp4"
            cmd += ["-filter_complex", ";".join(fc_parts), "-map", "[vout]", "-t", f"{total_dur:.4f}", *V_ENC, str(v_next)]
            subprocess.run(cmd, check=True)
            v_cur = v_next

        # Mix Multi-Track Audio with Volume Keyframes
        job["stage"] = "多轨音频混音与包络处理"
        job["progress"] = 82
        audio_sources: List[ExportClip] = []
        for vc in v1_clips + v2_clips:
            media = MEDIA_ITEMS.get(vc.mediaId or "")
            if vc.kind == "video" and not vc.muted and vc.volume > 0.001 and media and media.get("hasAudio"):
                audio_sources.append(vc)
        audio_sources.extend([ac for ac in a_clips if ac.volume > 0.001])

        a_mix = work / "a_mix.m4a"
        if not audio_sources:
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-t", f"{total_dur:.4f}", "-i", "anullsrc=r=44100:cl=stereo", "-c:a", "aac", "-b:a", "192k", str(a_mix)],
                check=True,
            )
        else:
            cmd = ["ffmpeg", "-y", "-v", "error"]
            fc_parts = []
            labels = []
            for ac in audio_sources:
                media = MEDIA_ITEMS.get(ac.mediaId or "")
                if not media:
                    continue
                spd = max(0.5, min(2.0, ac.speed))
                raw_dur = ac.duration * spd + 0.1
                cmd += ["-ss", f"{ac.inPoint:.3f}", "-t", f"{raw_dur:.3f}", "-i", media["path"]]
                in_i = len(labels)
                delay_ms = int(round(ac.start * 1000))
                af = [f"atempo={spd:.4f}", f"atrim=0:{ac.duration:.4f}", "asetpts=PTS-STARTPTS"]
                if ac.loudnorm:
                    af.append("loudnorm=I=-16:TP=-2:LRA=11")
                if ac.fadeIn > 0.01:
                    af.append(f"afade=t=in:st=0:d={min(ac.fadeIn, ac.duration):.3f}")
                if ac.fadeOut > 0.01:
                    af.append(f"afade=t=out:st={max(0, ac.duration - ac.fadeOut):.3f}:d={min(ac.fadeOut, ac.duration):.3f}")
                vol_expr = build_volume_expr(ac)
                af.append(f"volume={vol_expr}:eval=frame" if ac.volumeKeyframes else f"volume={vol_expr}")
                af.append("aresample=44100,aformat=channel_layouts=stereo")
                if delay_ms > 0:
                    af.append(f"adelay={delay_ms}|{delay_ms}")
                lbl = f"[a{in_i}]"
                fc_parts.append(f"[{in_i}:a]{','.join(af)}{lbl}")
                labels.append(lbl)

            if not labels:
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-t", f"{total_dur:.4f}", "-i", "anullsrc=r=44100:cl=stereo", "-c:a", "aac", "-b:a", "192k", str(a_mix)],
                    check=True,
                )
            else:
                if len(labels) == 1:
                    fc_parts.append(f"{labels[0]}apad=whole_dur={total_dur:.4f},alimiter=limit=0.95:level=false[aout]")
                else:
                    fc_parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,apad=whole_dur={total_dur:.4f},atrim=0:{total_dur:.4f},alimiter=limit=0.95:level=false[aout]")
                cmd += ["-filter_complex", ";".join(fc_parts), "-map", "[aout]", "-t", f"{total_dur:.4f}", "-c:a", "aac", "-b:a", "256k", "-ar", "44100", "-ac", "2", str(a_mix)]
                subprocess.run(cmd, check=True)

        job["stage"] = "封装最终 MP4"
        job["progress"] = 93
        safe_name = re.sub(r'[\\/:*?"<>|]+', "_", req.projectName.strip() or "Unseen_Export")
        out_file = EXPORT_DIR / f"{safe_name}_{job_id[:6]}.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(v_cur), "-i", str(a_mix), "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-movflags", "+faststart", str(out_file)],
            check=True,
        )
        job["status"] = "done"
        job["progress"] = 100
        job["stage"] = f"导出完成 ({enc_label})"
        job["outputPath"] = str(out_file)
        job["filename"] = out_file.name
        job["sizeMB"] = round(out_file.stat().st_size / (1024 * 1024), 2)
        job["duration"] = total_dur
    except Exception as e:
        job["status"] = "error"
        job["error"] = str(e)
        job["stage"] = f"导出失败: {e}"
    finally:
        shutil.rmtree(work, ignore_errors=True)


@app.post("/api/export")
def start_export(req: ExportReq):
    job_id = uuid.uuid4().hex[:10]
    EXPORT_JOBS[job_id] = {"id": job_id, "status": "running", "progress": 5, "stage": "初始化导出任务", "createdAt": time.time()}
    threading.Thread(target=run_export_job, args=(job_id, req), daemon=True).start()
    return {"jobId": job_id}


@app.get("/api/export/{job_id}")
def get_export_status(job_id: str):
    job = EXPORT_JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Export job not found")
    return job


@app.get("/api/export/{job_id}/download")
def download_export(job_id: str):
    job = EXPORT_JOBS.get(job_id)
    if not job or job.get("status") != "done":
        raise HTTPException(404, "Export file not ready")
    return FileResponse(job["outputPath"], media_type="video/mp4", filename=job["filename"])


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8788)
