"""
Unseen MCP Server (Model Context Protocol — JSON-RPC 2.0 over stdio)
Zero extra pip dependencies: uses Python standard library to bridge
Antigravity / Codex / Claude Code / Cursor directly into a live Unseen workbench!

Usage:
  Start Unseen backend first: `python server.py` (default http://127.0.0.1:8788)
  Register this script as an MCP server in your AI Coding Agent:
    command: python
    args: ["<path-to-Unseen>/mcp_server.py"]
"""

import os
import sys
import json
import time
import urllib.request
import urllib.error
from typing import Any, Dict, List

UNSEEN_URL = os.environ.get("UNSEEN_URL", "http://127.0.0.1:8788").rstrip("/")
PROTOCOL_VERSION = "2024-11-05"


def http_json(method: str, path: str, body: Any = None, timeout: int = 30) -> Any:
    url = f"{UNSEEN_URL}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Unseen API HTTP {e.code}: {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Cannot reach Unseen server at {UNSEEN_URL}. Is `python server.py` running? ({e})")


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "unseen_scan_folder",
        "description": "Scan a local folder of videos, images, and audio into the Unseen Media Pool (auto-extracts metadata, thumbnails, waveforms, duplicate flags, and 720p proxies).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "folder": {"type": "string", "description": "Absolute local directory path, e.g. D:\\footage"},
                "recursive": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 60},
            },
            "required": ["folder"],
        },
    },
    {
        "name": "unseen_list_media",
        "description": "List all media items currently indexed in the Unseen Media Pool (with id, name, kind, duration, resolution, fps, bpm, isDuplicate, aiTags, and transcript).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["all", "video", "image", "audio"], "default": "all"},
            },
        },
    },
    {
        "name": "unseen_analyze_bpm",
        "description": "Analyze kick-drum BPM and beat-grid timestamps for an audio or video item in the Media Pool.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "media_id": {"type": "string", "description": "Media item ID from unseen_list_media"},
            },
            "required": ["media_id"],
        },
    },
    {
        "name": "unseen_transcribe",
        "description": "Extract timestamped speech/highlight segments from an audio or video item.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "media_id": {"type": "string", "description": "Media item ID from unseen_list_media"},
            },
            "required": ["media_id"],
        },
    },
    {
        "name": "unseen_get_timeline",
        "description": "Read the live Unseen timeline state (rev, projectName, clips across T1/V2/V1/A1/A2, bpm, beats, playhead) currently open in the user's browser.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "unseen_set_timeline",
        "description": "Replace or update the live Unseen timeline clips. Changes hot-sync into the user's open browser UI within 1 second (with Ctrl+Z undo preserved).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "clips": {
                    "type": "array",
                    "description": "Full array of clip objects (each with id, mediaId, track [T1|V2|V1|A1|A2], kind [video|image|audio|text], name, start, duration, inPoint, speed, layoutMode, maskShape, etc.)",
                    "items": {"type": "object"},
                },
                "project_name": {"type": "string"},
                "bpm": {"type": "number"},
                "beats": {"type": "array", "items": {"type": "number"}},
            },
            "required": ["clips"],
        },
    },
    {
        "name": "unseen_run_command",
        "description": "Run a high-level editing command on the live timeline (e.g. '做成左屏花絮右屏滚字', '全部加晚霞电影调色', '镜头加叠化转场', '音乐自动闪避', '在播放头插入2秒黑屏留白切歌') and hot-sync the result to the browser.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Natural-language editing instruction"},
                "playhead": {"type": "number", "description": "Optional playhead timestamp in seconds"},
            },
            "required": ["prompt"],
        },
    },
    {
        "name": "unseen_export_video",
        "description": "Render and export the current live Unseen timeline to MP4 using FFmpeg (auto GPU NVENC/QSV/AMF). Waits for completion and returns output file path and size.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "width": {"type": "integer", "default": 1920},
                "height": {"type": "integer", "default": 1080},
                "fps": {"type": "integer", "default": 24},
                "quality": {"type": "string", "enum": ["high", "standard", "light"], "default": "standard"},
                "use_gpu": {"type": "boolean", "default": True},
            },
        },
    },
]


def handle_tool_call(name: str, args: Dict[str, Any]) -> Any:
    if name == "unseen_scan_folder":
        return http_json("POST", "/api/scan-folder", {
            "folder": args["folder"],
            "recursive": bool(args.get("recursive", False)),
            "limit": int(args.get("limit", 60)),
        }, timeout=60)

    if name == "unseen_list_media":
        kind = args.get("kind", "all")
        items = http_json("GET", "/api/media").get("items", [])
        if kind != "all":
            items = [x for x in items if x.get("kind") == kind]
        # Strip heavy waveform arrays for concise LLM context
        slim = [{k: v for k, v in x.items() if k != "peaks"} for x in items]
        return {"count": len(slim), "items": slim}

    if name == "unseen_analyze_bpm":
        return http_json("POST", f"/api/analyze-bpm/{args['media_id']}", {}, timeout=45)

    if name == "unseen_transcribe":
        return http_json("POST", f"/api/transcribe/{args['media_id']}", {}, timeout=60)

    if name == "unseen_get_timeline":
        return http_json("GET", "/api/workspace/state?since_rev=0")

    if name == "unseen_set_timeline":
        payload: Dict[str, Any] = {"clips": args["clips"], "updatedBy": "mcp-agent"}
        if "project_name" in args and args["project_name"] is not None:
            payload["projectName"] = args["project_name"]
        if "bpm" in args and args["bpm"] is not None:
            payload["bpm"] = args["bpm"]
        if "beats" in args and args["beats"] is not None:
            payload["beats"] = args["beats"]
        return http_json("POST", "/api/workspace/state", payload)

    if name == "unseen_run_command":
        ws = http_json("GET", "/api/workspace/state?since_rev=0")
        res = http_json("POST", "/api/ai-command", {
            "prompt": args["prompt"],
            "clips": ws.get("clips", []),
            "playhead": float(args.get("playhead", ws.get("playhead", 0.0))),
            "bpm": ws.get("bpm"),
            "beats": ws.get("beats", []),
        }, timeout=60)
        synced = http_json("POST", "/api/workspace/state", {
            "clips": res["clips"],
            "updatedBy": "mcp-agent",
        })
        return {"summary": res.get("summary"), "rev": synced.get("rev"), "clipCount": len(res["clips"])}

    if name == "unseen_export_video":
        ws = http_json("GET", "/api/workspace/state?since_rev=0")
        if not ws.get("clips"):
            raise RuntimeError("Live timeline is empty; add clips before exporting.")
        exp = http_json("POST", "/api/export", {
            "projectName": ws.get("projectName", "Unseen_Export"),
            "width": int(args.get("width", 1920)),
            "height": int(args.get("height", 1080)),
            "fps": int(args.get("fps", 24)),
            "quality": args.get("quality", "standard"),
            "useGpu": bool(args.get("use_gpu", True)),
            "clips": ws["clips"],
        })
        jid = exp["jobId"]
        for _ in range(240):
            time.sleep(0.5)
            st = http_json("GET", f"/api/export/{jid}")
            if st.get("status") in ("done", "error"):
                return st
        return {"status": "running", "jobId": jid, "note": "Export still running; poll /api/export/" + jid}

    raise RuntimeError(f"Unknown tool: {name}")


def send_msg(obj: Dict[str, Any]):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue

        req_id = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {}

        # Notifications have no id and expect no response
        if req_id is None:
            continue

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "unseen-nle", "version": "3.1.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                t_name = params.get("name", "")
                t_args = params.get("arguments") or {}
                out = handle_tool_call(t_name, t_args)
                result = {
                    "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, indent=2)}],
                    "isError": False,
                }
            else:
                send_msg({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
                continue
            send_msg({"jsonrpc": "2.0", "id": req_id, "result": result})
        except Exception as e:
            if method == "tools/call":
                send_msg({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True},
                })
            else:
                send_msg({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(e)}})


if __name__ == "__main__":
    main()
