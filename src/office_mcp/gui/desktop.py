"""桌面入口：启动本地 API 服务并打开窗口（uv run office-app）.

窗口壳优先级：Chrome 应用模式（Chromium 渲染，canvas 滚动帧率远优于 WKWebView）
→ 回退 pywebview（WKWebView）。设 WPE_FORCE_WEBVIEW=1 可强制走 pywebview。
"""

from __future__ import annotations

import os
import socket
import subprocess
import threading
import time
from pathlib import Path

import uvicorn

from .server import app

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_server() -> int:
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    return port


def _find_chrome() -> str | None:
    if os.environ.get("WPE_FORCE_WEBVIEW"):
        return None
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def main() -> None:
    port = _start_server()
    url = f"http://127.0.0.1:{port}/"

    chrome = _find_chrome()
    if chrome:
        profile = Path.home() / ".wpe" / "chrome-profile"
        profile.mkdir(parents=True, exist_ok=True)
        # --app 模式：无地址栏/标签栏的独立窗口；独立 profile 不影响用户自己的浏览器
        subprocess.run([
            chrome,
            f"--app={url}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-sync",
            "--window-size=1280,840",
        ], check=False)
        return

    # 回退：pywebview 原生窗口（文件对话框走后端 /api/pick，同样可用）
    import webview

    webview.create_window("WPE", url, width=1280, height=840, min_size=(940, 620))
    webview.start()


if __name__ == "__main__":
    main()
