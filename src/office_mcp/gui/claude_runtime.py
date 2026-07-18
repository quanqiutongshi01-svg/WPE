"""Claude Code CLI 运行时定位 + 官方技能播种（跨平台，含 Windows 便携版内置 claude）。

Windows 便携包布局：<root>/runtime/claude/claude.exe + <root>/runtime/claude/skills/
（skills 首次运行时播种到 ~/.wpe/claude-ds/skills，供 DS智能体/Claude 引擎的官方技能使用）。
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

CONFIG_DIR = Path.home() / ".wpe" / "claude-ds"


def _portable_root() -> Path | None:
    app = os.environ.get("WPE_PORTABLE_APP")
    return Path(app).parent if app and Path(app).exists() else None


def find_claude() -> str | None:
    """返回可用的 claude 可执行路径；找不到返回 None。

    顺序：Windows 便携内置 → 开发机固定路径 → PATH 中的 claude。
    """
    root = _portable_root()
    if root is not None:
        for name in ("claude.exe", "claude"):
            cand = root / "runtime" / "claude" / name
            if cand.exists():
                return str(cand)
    dev = Path("/Users/leo/.local/bin/claude")
    if dev.exists():
        return str(dev)
    return shutil.which("claude")


def has_claude() -> bool:
    return find_claude() is not None


def seed_skills() -> None:
    """把内置官方技能（便携包 runtime/claude/skills）播种到 CONFIG_DIR/skills（缺失才拷）。"""
    root = _portable_root()
    if root is None:
        return
    src = root / "runtime" / "claude" / "skills"
    if not src.is_dir():
        return
    dst = CONFIG_DIR / "skills"
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir() and not target.exists():
            try:
                shutil.copytree(item, target)
            except OSError:
                pass
