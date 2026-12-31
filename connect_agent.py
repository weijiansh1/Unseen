"""
Unseen Agent One-Click Connector (connect_agent.py)
Safely registers or disconnects `unseen-nle` MCP server in:
  - Antigravity  (~/.gemini/antigravity/mcp_config.json)
  - Codex        (~/.codex/config.toml)
  - Claude Code  (~/.claude.json)
  - DeepSeek / Generic MCP Harness (standard JSON snippet)

Always creates a `.bak` backup before modifying any config file.
Can be used both as a Python module (imported by server.py) and as a standalone CLI:
  python connect_agent.py --status
  python connect_agent.py --connect antigravity
  python connect_agent.py --connect all
"""

import os
import re
import sys
import json
import shutil
import argparse
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent
MCP_SCRIPT = str((BASE_DIR / "mcp_server.py").resolve()).replace("\\", "/")
UNSEEN_URL = os.environ.get("UNSEEN_URL", "http://127.0.0.1:8788")
SERVER_KEY = "unseen-nle"


def mcp_entry_dict() -> Dict[str, Any]:
    return {
        "command": "python",
        "args": [MCP_SCRIPT],
        "env": {"UNSEEN_URL": UNSEEN_URL},
    }


def client_paths() -> Dict[str, Path]:
    home = Path.home()
    return {
        "antigravity": home / ".gemini" / "antigravity" / "mcp_config.json",
        "codex": home / ".codex" / "config.toml",
        "claude_code": home / ".claude.json",
    }


def _backup(path: Path):
    if path.exists():
        bak = path.with_suffix(path.suffix + ".bak")
        if not bak.exists():
            shutil.copy2(path, bak)


def _is_json_connected(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return SERVER_KEY in (data.get("mcpServers") or {})
    except Exception:
        return False


def _is_codex_connected(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        txt = path.read_text(encoding="utf-8", errors="ignore")
        return f"[mcp_servers.{SERVER_KEY}]" in txt or f'[mcp_servers."{SERVER_KEY}"]' in txt
    except Exception:
        return False


def get_clients_status() -> Dict[str, Any]:
    paths = client_paths()
    snippet = json.dumps({"mcpServers": {SERVER_KEY: mcp_entry_dict()}}, ensure_ascii=False, indent=2)
    return {
        "mcpScript": MCP_SCRIPT,
        "snippet": snippet,
        "clients": [
            {
                "id": "antigravity",
                "name": "Antigravity",
                "configPath": str(paths["antigravity"]),
                "detected": paths["antigravity"].parent.exists(),
                "connected": _is_json_connected(paths["antigravity"]),
                "note": "写入 ~/.gemini/antigravity/mcp_config.json",
            },
            {
                "id": "codex",
                "name": "Codex",
                "configPath": str(paths["codex"]),
                "detected": paths["codex"].exists() or paths["codex"].parent.exists(),
                "connected": _is_codex_connected(paths["codex"]),
                "note": "写入 ~/.codex/config.toml",
            },
            {
                "id": "claude_code",
                "name": "Claude Code",
                "configPath": str(paths["claude_code"]),
                "detected": paths["claude_code"].exists(),
                "connected": _is_json_connected(paths["claude_code"]),
                "note": "写入 ~/.claude.json",
            },
            {
                "id": "deepseek_harness",
                "name": "DeepSeek Harness",
                "configPath": "通用 MCP JSON / DeepSeek API",
                "detected": True,
                "connected": False,
                "note": "一键复制标准 MCP 配置或直连 DeepSeek API",
            },
        ],
    }


def _connect_json_file(path: Path, disconnect: bool = False) -> Dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    data: Dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    servers = data.setdefault("mcpServers", {})
    if disconnect:
        servers.pop(SERVER_KEY, None)
    else:
        servers[SERVER_KEY] = mcp_entry_dict()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"path": str(path), "connected": not disconnect}


def _connect_codex_toml(path: Path, disconnect: bool = False) -> Dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup(path)
    txt = path.read_text(encoding="utf-8", errors="ignore") if path.exists() else ""

    # Remove existing [mcp_servers.unseen-nle] section (and optional .env subtable)
    pattern = re.compile(
        r"(?ms)^\[mcp_servers\.(?:\"unseen-nle\"|unseen-nle)(?:\.env)?\]\r?\n.*?(?=^\[|\Z)"
    )
    txt = re.sub(pattern, "", txt).rstrip()

    if not disconnect:
        block = (
            f"\n\n[mcp_servers.{SERVER_KEY}]\n"
            f'command = "python"\n'
            f'args = ["{MCP_SCRIPT}"]\n'
            f"\n[mcp_servers.{SERVER_KEY}.env]\n"
            f'UNSEEN_URL = "{UNSEEN_URL}"\n'
        )
        txt = (txt + block).lstrip("\n")
    else:
        txt = txt + "\n"

    path.write_text(txt, encoding="utf-8")
    return {"path": str(path), "connected": not disconnect}


def connect_client(client_id: str, disconnect: bool = False) -> Dict[str, Any]:
    paths = client_paths()
    if client_id in ("antigravity", "claude_code"):
        res = _connect_json_file(paths[client_id], disconnect=disconnect)
        return {"client": client_id, **res, "message": f"{'已断开' if disconnect else '已连接'} {client_id}（重启该 Agent 后生效）"}
    if client_id == "codex":
        res = _connect_codex_toml(paths["codex"], disconnect=disconnect)
        return {"client": client_id, **res, "message": f"{'已断开' if disconnect else '已连接'} Codex（重启 Codex 后生效）"}
    if client_id == "deepseek_harness":
        return {
            "client": client_id,
            "connected": True,
            "snippet": json.dumps({"mcpServers": {SERVER_KEY: mcp_entry_dict()}}, ensure_ascii=False, indent=2),
            "message": "已生成 DeepSeek / 通用 MCP Harness 标准配置 JSON",
        }
    raise ValueError(f"Unsupported client: {client_id}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Unseen MCP One-Click Agent Connector")
    ap.add_argument("--status", action="store_true", help="Show connection status for all agents")
    ap.add_argument("--connect", help="Connect client: antigravity | codex | claude_code | all")
    ap.add_argument("--disconnect", help="Disconnect client: antigravity | codex | claude_code | all")
    args = ap.parse_args()

    if args.connect:
        targets = ["antigravity", "codex", "claude_code"] if args.connect == "all" else [args.connect]
        for t in targets:
            print(json.dumps(connect_client(t, disconnect=False), ensure_ascii=False))
    elif args.disconnect:
        targets = ["antigravity", "codex", "claude_code"] if args.disconnect == "all" else [args.disconnect]
        for t in targets:
            print(json.dumps(connect_client(t, disconnect=True), ensure_ascii=False))
    else:
        print(json.dumps(get_clients_status(), ensure_ascii=False, indent=2))
