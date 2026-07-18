"""远程更新 + 日志上报。

更新：GitHub Releases 作为分发源——latest release 里名为 wpe-update-*.zip 的资产
是增量更新包（只含 app/src、WPE/resources/app、VERSION 等小件），便携端下载后
覆盖到根目录，重启生效。完整包 wpe-full-*.zip 供全新安装。

日志上报：最新日志上传到 0x0.st（匿名文件床，保留≥30天）→ 把链接推送到
ntfy.sh 的私有主题（Leo 手机/浏览器订阅即达）。全程无需任何账号。
"""

from __future__ import annotations

import io
import os
import shutil
import zipfile
from pathlib import Path

import httpx

_ROOT = Path(__file__).resolve().parents[3]  # 仓库根 / 便携版 app 目录
NTFY_TOPIC = "wpe-leo-x9k2m7qe4t"  # 私有随机主题：订阅 https://ntfy.sh/wpe-leo-x9k2m7qe4t
_UA = {"User-Agent": "WPE-Updater/1.0"}


def current_version() -> str:
    try:
        return (_ROOT / "VERSION").read_text().strip()
    except OSError:
        return "0.0.0"


def _repo() -> str:
    r = os.environ.get("WPE_UPDATE_REPO", "").strip()
    if not r:
        try:
            r = (_ROOT / "update_repo.txt").read_text().strip()
        except OSError:
            r = ""
    return r


def _ver_tuple(v: str) -> tuple:
    try:
        return tuple(int(x) for x in v.lstrip("v").split(".")[:3])
    except ValueError:
        return (0, 0, 0)


async def check_update() -> dict:
    repo = _repo()
    if not repo or "PENDING" in repo:
        return {"ok": False, "message": "更新源未配置"}
    try:
        async with httpx.AsyncClient(timeout=20, headers=_UA, follow_redirects=True) as c:
            r = await c.get(f"https://api.github.com/repos/{repo}/releases/latest")
        if r.status_code != 200:
            return {"ok": False, "message": f"检查失败（HTTP {r.status_code}）"}
        rel = r.json()
        latest = str(rel.get("tag_name", "")).lstrip("v")
        pack = next((a for a in rel.get("assets", [])
                     if a.get("name", "").startswith("wpe-update-")), None)
        cur = current_version()
        return {
            "ok": True,
            "current": cur,
            "latest": latest,
            "has_update": _ver_tuple(latest) > _ver_tuple(cur),
            "notes": (rel.get("body") or "")[:600],
            "pack_url": pack.get("browser_download_url") if pack else "",
            "pack_size_mb": round(pack.get("size", 0) / 1048576, 1) if pack else 0,
        }
    except httpx.HTTPError as e:
        return {"ok": False, "message": f"网络错误：{e}"}


# 更新包里允许覆盖的路径前缀（zip-slip 防护 + 白名单双保险）
_ALLOWED_PREFIXES = ("app/", "WPE/resources/app/", "VERSION", "使用说明.txt", "诊断工具.bat")


async def apply_update(pack_url: str) -> dict:
    """下载增量包并覆盖到便携根目录（仅便携模式；开发机请走 git）。"""
    portable_app = os.environ.get("WPE_PORTABLE_APP", "")
    if portable_app:
        root = Path(portable_app).parent
    elif (_ROOT / ".git").exists():
        return {"ok": False, "message": "开发机请用 git pull 更新"}
    else:
        root = _ROOT.parent if (_ROOT.parent / "WPE").exists() else None
        if root is None:
            return {"ok": False, "message": "未识别的安装布局，无法自动更新"}
    try:
        async with httpx.AsyncClient(timeout=600, headers=_UA, follow_redirects=True) as c:
            r = await c.get(pack_url)
        if r.status_code != 200:
            return {"ok": False, "message": f"下载失败（HTTP {r.status_code}）"}
        zf = zipfile.ZipFile(io.BytesIO(r.content))
        applied = 0
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if info.is_dir():
                continue
            # 防 zip-slip + 白名单
            if name.startswith("/") or ".." in name.split("/"):
                continue
            if not any(name == p or name.startswith(p) for p in _ALLOWED_PREFIXES):
                continue
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            applied += 1
        if applied == 0:
            return {"ok": False, "message": "更新包内容为空或格式不符"}
        return {"ok": True, "message": f"已更新 {applied} 个文件，重启 WPE 后生效", "applied": applied}
    except (httpx.HTTPError, zipfile.BadZipFile, OSError) as e:
        return {"ok": False, "message": f"更新失败：{e}"}


def _latest_log() -> Path | None:
    candidates = []
    portable_app = os.environ.get("WPE_PORTABLE_APP", "")
    if portable_app:
        candidates.append(Path(portable_app).parent / "logs")
    candidates.append(Path.home() / ".wpe" / "logs")
    for d in candidates:
        if d.is_dir():
            logs = sorted(d.glob("wpe-*.log"))
            if logs:
                return logs[-1]
    return None


async def report_log(note: str = "") -> dict:
    """把最新日志传到 0x0.st，链接推送到 ntfy 主题（Leo 订阅即达）。"""
    log = _latest_log()
    if log is None:
        return {"ok": False, "message": "没有找到日志文件"}
    data = log.read_bytes()[-512 * 1024:]  # 最多传 512KB 尾部
    link = ""
    try:
        async with httpx.AsyncClient(timeout=60, headers=_UA) as c:
            up = await c.post("https://0x0.st",
                              files={"file": (log.name, data, "text/plain")})
            if up.status_code == 200:
                link = up.text.strip()
    except httpx.HTTPError:
        pass  # 文件床失败就只发尾部摘要
    tail = data[-1500:].decode("utf-8", "replace")
    body = (f"版本 {current_version()} | {os.name}\n"
            + (f"用户留言：{note}\n" if note else "")
            + (f"完整日志：{link}\n" if link else "（文件床上传失败，以下为日志尾部）\n")
            + "----\n" + tail)
    try:
        async with httpx.AsyncClient(timeout=30, headers=_UA) as c:
            r = await c.post(f"https://ntfy.sh/{NTFY_TOPIC}",
                             content=body.encode("utf-8"),
                             headers={**_UA, "Title": "WPE error report",
                                      "Tags": "warning", "Priority": "high"})
        if r.status_code != 200:
            return {"ok": False, "message": f"通知推送失败（HTTP {r.status_code}）"}
        return {"ok": True, "message": "日志已上报，Leo 会收到通知" + (f"（{link}）" if link else "")}
    except httpx.HTTPError as e:
        return {"ok": False, "message": f"上报失败：{e}。也可以手动把 logs 目录里的文件发给 Leo"}
