"""GUI 后端：HTTP API 直接复用 office_mcp 的工具函数（与 AI 走同一套代码）."""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import convert_tools as C
from .. import docx_tools as D
from .. import pdf_edit_tools as E
from .. import pdf_tools as P
from .. import pptx_tools as S
from .. import xlsx_tools as X

STATIC = Path(__file__).parent / "static"
RECENT_FILE = Path.home() / ".wpe" / "recent.json"
DEFAULT_DIR = Path.home() / "Documents" / "WPE"
RECENT_LIMIT = 30

# 编辑内核：装了 ONLYOFFICE 就用它打开文档，否则回落到系统默认关联（WPS 等）
ONLYOFFICE_APP = Path("/Applications/ONLYOFFICE.app")
EDITOR_EXTS = {".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt",
               ".odt", ".ods", ".odp", ".csv", ".pdf"}

# 内嵌编辑器（M1）：ONLYOFFICE 静态 SDK 从 vendor/ 托管，路径约定与组件默认一致
VENDOR_PACKAGES = Path(__file__).resolve().parents[3] / "vendor" / "packages"
# 内嵌编辑器支持的格式；其余仍走系统/外部应用
EMBED_EXTS = {".docx", ".xlsx", ".pptx"}

app = FastAPI(title="WPE")

if VENDOR_PACKAGES.exists():
    app.mount("/packages", StaticFiles(directory=str(VENDOR_PACKAGES)), name="packages")


# ---------- 最近文档 ----------

def _load_recent() -> list[dict]:
    try:
        return json.loads(RECENT_FILE.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return []


def _add_recent(path: Path) -> None:
    items = [i for i in _load_recent() if i.get("path") != str(path)]
    items.insert(0, {"name": path.name, "path": str(path), "ts": time.time()})
    RECENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    RECENT_FILE.write_text(json.dumps(items[:RECENT_LIMIT], ensure_ascii=False), "utf-8")


def _open_with_system(path: Path) -> None:
    if sys.platform == "darwin":
        if path.suffix.lower() in EDITOR_EXTS and ONLYOFFICE_APP.exists():
            subprocess.run(["open", "-a", str(ONLYOFFICE_APP), str(path)], check=True)
            return
        subprocess.run(["open", str(path)], check=True)
    elif sys.platform == "win32":
        import os
        os.startfile(str(path))  # noqa: S606
    else:
        subprocess.run(["xdg-open", str(path)], check=True)


def _result(message: str, output: str | None = None) -> dict:
    return {"ok": not message.startswith("Error"), "message": message, "output": output}


def _stamp() -> str:
    return time.strftime("%m%d-%H%M%S")


# ---------- 请求模型 ----------

class PathIn(BaseModel):
    path: str


class NewIn(BaseModel):
    kind: str  # word | excel | ppt
    name: str = ""


class MergeIn(BaseModel):
    paths: list[str]


class SplitIn(BaseModel):
    path: str
    pages: str


class ConvertIn(BaseModel):
    path: str
    to: str = "pdf"


class ReplaceIn(BaseModel):
    path: str
    find: str
    replace: str


# ---------- 页面与基础 ----------

@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/static/{name:path}")
async def static_file(name: str) -> FileResponse:
    target = (STATIC / name).resolve()
    # 防目录穿越：解析后必须仍在 static 目录内。
    # 用 Path.relative_to 跨平台判断（旧代码用 startswith(...+"/") 在 Windows 反斜杠下恒 False → 全 404）
    try:
        target.relative_to(STATIC.resolve())
    except ValueError:
        return FileResponse(STATIC / "index.html", status_code=404)
    if not target.is_file():
        return FileResponse(STATIC / "index.html", status_code=404)
    return FileResponse(target)


@app.get("/api/recent")
async def recent() -> dict:
    items = [i for i in _load_recent() if Path(i.get("path", "")).exists()]
    items.sort(key=lambda i: (not i.get("starred"), -(i.get("ts") or 0)))  # 星标置顶，其余按时间
    return {"items": items}


@app.post("/api/open")
async def open_file(body: PathIn) -> dict:
    p = Path(body.path).expanduser()
    if not p.exists():
        return _result(f"Error: 文件不存在: {p}")
    try:
        _open_with_system(p)
    except Exception as e:
        return _result(f"Error: 打开失败: {e}")
    _add_recent(p)
    return _result(f"已用系统关联应用打开 {p.name}")


@app.post("/api/reveal")
async def reveal(body: PathIn) -> dict:
    p = Path(body.path).expanduser()
    if not p.exists():
        return _result(f"Error: 文件不存在: {p}")
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", str(p)], check=False)
    elif sys.platform == "win32":
        subprocess.run(["explorer", "/select,", str(p)], check=False)
    else:
        _open_with_system(p.parent)
    return _result("已在文件夹中显示")


@app.post("/api/new")
async def new_doc(body: NewIn) -> dict:
    new_dir = Path(_load_settings().get("new_doc_dir") or DEFAULT_DIR).expanduser()
    try:
        new_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        new_dir = DEFAULT_DIR
        new_dir.mkdir(parents=True, exist_ok=True)
    base = body.name.strip() or f"未命名-{_stamp()}"
    base = base.replace("/", "-")
    if body.kind == "pdf":
        # 与文字/表格/演示并列的空白 PDF（A4 单页），后续编辑走 PDF 阅读器工具栏
        import fitz

        out = new_dir / f"{base}.pdf"
        if out.exists():
            return _result(f"Error: 文件已存在: {out}")
        doc = fitz.open()
        doc.new_page(width=595, height=842)
        doc.save(str(out))
        doc.close()
        _add_recent(out)
        return _result(f"已创建 {out.name}", str(out))
    if body.kind == "word":
        out = new_dir / f"{base}.docx"
        msg = await D.docx_create(D.DocxCreateInput(path=str(out), content=f"# {base}\n"))
    elif body.kind == "excel":
        out = new_dir / f"{base}.xlsx"
        msg = await X.xlsx_create(X.XlsxCreateInput(path=str(out), sheets={"Sheet1": []}))
    elif body.kind == "ppt":
        out = new_dir / f"{base}.pptx"
        msg = await S.pptx_create(S.PptxCreateInput(path=str(out), slides=[S.SlideSpec(title=base)]))
    else:
        return _result(f"Error: 未知类型 {body.kind}")
    if msg.startswith("Error"):
        return _result(msg)
    _add_recent(out)
    # 不再外部打开：前端会导航到内嵌编辑器页
    return _result(f"已创建 {out.name}", str(out))


# ---------- 原生 x2t 转换（M3 性能）----------

from .x2t_native import x2t_convert_endpoint


@app.post("/api/x2t")
async def x2t_convert(request: Request) -> dict:
    return await x2t_convert_endpoint(request)


@app.post("/api/pick")
async def pick_files(body: dict) -> dict:
    """原生文件选择对话框（osascript），不依赖窗口壳的桥接能力."""
    multiple = bool(body.get("multiple"))
    clause = "with multiple selections allowed" if multiple else ""
    script = (
        'set fs to choose file with prompt "选择文件" ' + clause + "\n"
        "set out to \"\"\n"
        "try\n  repeat with f in fs\n    set out to out & POSIX path of f & linefeed\n  end repeat\n"
        "on error\n  set out to POSIX path of fs & linefeed\nend try\nout"
    )
    proc = await asyncio.create_subprocess_exec(
        "osascript", "-e", script,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    paths = [line.strip() for line in stdout.decode().splitlines() if line.strip()]
    return {"ok": bool(paths), "paths": paths}


# ---------- AI 助手（M5）：驱动本机 claude CLI，可用 office-mcp 全部工具 ----------

import shutil as _shutil_which

CLAUDE_BIN = (
    "/Users/leo/.local/bin/claude"
    if Path("/Users/leo/.local/bin/claude").exists()
    else (_shutil_which.which("claude") or "claude")
)
AI_TIMEOUT = 600


# ---------- 远程更新与日志上报（M26）----------

from . import updater as _updater


@app.get("/api/update/check")
async def update_check() -> dict:
    return await _updater.check_update()


@app.post("/api/update/apply")
async def update_apply(body: dict) -> dict:
    url = str(body.get("url") or "")
    if not url.startswith("https://"):
        return {"ok": False, "message": "非法的更新地址"}
    return await _updater.apply_update(url)


@app.post("/api/log/report")
async def log_report(body: dict) -> dict:
    return await _updater.report_log(str(body.get("note") or "")[:500])


@app.get("/api/version")
async def version() -> dict:
    return {"ok": True, "version": _updater.current_version()}


@app.post("/api/ai/stream")
async def ai_stream(body: dict):
    """AI 流式执行：NDJSON 逐行推送 step/done 事件（前端实时显示进度）。

    provider=deepseek（内置工具循环）或 dsagent（Claude Code 框架 × DeepSeek 引擎）。
    """
    from fastapi.responses import StreamingResponse

    prompt = (body.get("prompt") or "").strip()
    doc_path = (body.get("doc_path") or "").strip()
    session_id = (body.get("session_id") or "").strip()
    provider = (body.get("provider") or "deepseek").lower()
    key = str(_load_settings().get("deepseek_api_key") or "")

    async def gen():
        if not prompt:
            yield json.dumps({"type": "done", "ok": False, "message": "指令为空"}) + "\n"
            return
        if not key:
            yield json.dumps({"type": "done", "ok": False, "message": "未配置 DeepSeek API Key，请到 设置 页填入"}) + "\n"
            return
        if provider == "dsagent":
            from .ai_dsagent import run_dsagent_events as runner
        else:
            from .ai_deepseek import run_deepseek_events as runner
        async for ev in runner(prompt, doc_path, session_id, key):
            yield json.dumps(ev, ensure_ascii=False) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


@app.post("/api/ai/run")
async def ai_run(body: dict) -> dict:
    prompt = (body.get("prompt") or "").strip()
    if not prompt:
        return {"ok": False, "message": "指令为空"}
    doc_path = (body.get("doc_path") or "").strip()
    session_id = (body.get("session_id") or "").strip()
    if (body.get("provider") or "").lower() == "deepseek":
        from .ai_deepseek import run_deepseek

        key = str(_load_settings().get("deepseek_api_key") or "")
        if not key:
            return {"ok": False, "message": "未配置 DeepSeek API Key，请到 设置 页填入"}
        return await run_deepseek(prompt, doc_path, session_id, key)
    if not Path(CLAUDE_BIN).exists():
        return {"ok": False, "message": "未找到 claude CLI（AI 助手依赖 Claude Code）"}
    full = (
        f"当前在 WPE 中打开的文档：{doc_path}\n\n任务：{prompt}\n\n"
        "请直接完成任务（读取/修改的就是这个文档本身）。简单读写用 office-mcp 工具；"
        "复杂的文档制作/精排版/美化任务，优先使用你的 docx/pptx/xlsx/pdf 官方技能"
        "（Skill 工具），产物存到文档所在目录并告知路径。"
        "完成后用一两句话汇报做了什么，不要贴大段文档内容。"
    ) if doc_path else prompt
    cmd = [
        CLAUDE_BIN, "-p", full,
        "--output-format", "json",
        # 放开官方 Office 技能所需的工具面：Skill 调技能，Read/Write/Edit/Bash 跑技能脚本。
        # 仅 Claude 引擎放开（等同用户本人在终端跑 claude 的权限）；DeepSeek 引擎不放 shell。
        "--allowedTools", "mcp__office-mcp,Skill,Read,Write,Edit,Bash,WebSearch,WebFetch",
        "--max-turns", "60",
    ]
    if session_id:
        cmd += ["--resume", session_id]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        cwd=str(Path.home()),
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), AI_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        return {"ok": False, "message": "AI 执行超时（10 分钟）"}
    try:
        data = json.loads(stdout.decode())
    except ValueError:
        detail = (stderr.decode(errors="replace") or stdout.decode(errors="replace")).strip()
        return {"ok": False, "message": detail[:600] or "AI 无输出"}
    if data.get("is_error"):
        return {"ok": False, "message": str(data.get("result", "执行出错"))[:600]}
    return {"ok": True, "result": data.get("result", ""), "session_id": data.get("session_id", "")}


# ---------- 文档缩略图（M6：首页预览）----------

THUMB_DIR = Path.home() / ".wpe" / "thumbs"
_THUMB_MEM: dict[str, bytes] = {}


def _render_thumb(path: Path) -> bytes | None:
    """渲染文档首页/首屏为 JPEG 缩略图（宽 320）。docx/xlsx/pptx 先转 PDF 再取首页."""
    import fitz

    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            pdf_path = path
            cleanup = None
        else:
            # 用 LibreOffice 转 PDF 到临时目录，取首页
            import subprocess
            import tempfile

            from ..app import find_soffice

            soffice = find_soffice()
            if soffice is None:
                return None
            tmpdir = tempfile.mkdtemp(prefix="wpe-thumb-")
            profile = tempfile.mkdtemp(prefix="wpe-thumb-lo-")
            r = subprocess.run(
                [soffice, "--headless", "--norestore",
                 f"-env:UserInstallation=file://{profile}",
                 "--convert-to", "pdf", "--outdir", tmpdir, str(path)],
                capture_output=True, timeout=60,
            )
            pdf_path = Path(tmpdir) / f"{path.stem}.pdf"
            cleanup = (tmpdir, profile)
            if not pdf_path.exists():
                return None
        with fitz.open(str(pdf_path)) as doc:
            if not doc.page_count:
                return None
            page = doc[0]
            zoom = 320 / page.rect.width
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            data = pix.tobytes("jpg", jpg_quality=82)
        if suffix != ".pdf" and cleanup:
            import shutil

            for d in cleanup:
                shutil.rmtree(d, ignore_errors=True)
        return data
    except Exception:
        return None


@app.get("/api/thumb")
async def thumb(path: str) -> Response:
    p = Path(path).expanduser()
    if not p.exists():
        return Response(status_code=404)
    key = f"{p}:{p.stat().st_mtime}"
    if key not in _THUMB_MEM:
        if len(_THUMB_MEM) > 100:
            _THUMB_MEM.clear()
        data = await asyncio.to_thread(_render_thumb, p)
        if data is None:
            return Response(status_code=404)
        _THUMB_MEM[key] = data
    return Response(content=_THUMB_MEM[key], media_type="image/jpeg",
                    headers={"Cache-Control": "max-age=600"})


# ---------- 备份管理（M6）----------

BACKUP_DIR = Path.home() / ".wpe" / "backups"


@app.get("/api/backups")
async def list_backups() -> dict:
    if not BACKUP_DIR.exists():
        return {"ok": True, "items": [], "total_kb": 0}
    items = []
    total = 0
    for f in sorted(BACKUP_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if f.is_file():
            st = f.stat()
            total += st.st_size
            items.append({"name": f.name, "path": str(f), "kb": st.st_size // 1024, "ts": st.st_mtime})
    return {"ok": True, "items": items[:200], "total_kb": total // 1024}


@app.post("/api/backups/clear")
async def clear_backups() -> dict:
    import shutil

    freed = 0
    if BACKUP_DIR.exists():
        for f in BACKUP_DIR.iterdir():
            if f.is_file():
                freed += f.stat().st_size
                f.unlink()
    for cache in (THUMB_DIR,):
        if cache.exists():
            shutil.rmtree(cache, ignore_errors=True)
    return _result(f"已清理 {freed // 1024} KB 备份缓存")


# ---------- 加密文档（M9）----------

from .x2t_native import OLE_MAGIC, find_x2t, run_x2t_xml
import tempfile as _tempfile
import shutil as _shutil


_LEGACY_OLE_EXTS = {".doc", ".xls", ".ppt"}


@app.get("/api/file/info")
async def file_info(path: str) -> dict:
    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "message": "文件不存在"}
    with open(p, "rb") as fh:
        magic = fh.read(8)
    encrypted = False
    if magic == OLE_MAGIC:
        if p.suffix.lower() in _LEGACY_OLE_EXTS:
            # 老格式 .doc/.xls/.ppt 本身就是 OLE 容器，魔数不能说明加密。
            # 用 x2t 空密码试探：rc==90（需要密码）才是真加密。
            x2t = find_x2t()
            if x2t is not None:
                work = Path(_tempfile.mkdtemp(prefix="wpe-probe-"))
                try:
                    rc = await run_x2t_xml(x2t, p, work / "probe.bin", work, password="")
                    encrypted = rc == 90
                finally:
                    _shutil.rmtree(work, ignore_errors=True)
        else:
            # OOXML（docx/xlsx/pptx）明文是 zip（PK 头）；OLE 容器 ⇒ 加密
            encrypted = True
    return {"ok": True, "encrypted": encrypted, "size": p.stat().st_size}


@app.post("/api/file/check-password")
async def check_password(body: dict) -> dict:
    """快速验证加密文档密码（x2t 转 bin 试探，60ms 级）."""
    p = Path(str(body.get("path", ""))).expanduser()
    password = str(body.get("password") or "")
    x2t = find_x2t()
    if not p.exists() or x2t is None:
        return {"ok": False, "message": "文件或转换器不可用"}
    work = Path(_tempfile.mkdtemp(prefix="wpe-pwcheck-"))
    try:
        rc = await run_x2t_xml(x2t, p, work / "probe.bin", work, password=password)
        if rc == 0:
            return {"ok": True}
        if rc == 91:
            return {"ok": False, "wrongPassword": True, "message": "密码错误"}
        return {"ok": False, "message": f"验证失败（rc={rc}）"}
    finally:
        _shutil.rmtree(work, ignore_errors=True)


async def _decrypt_to_plain(src: Path, password: str) -> bytes | None:
    """把加密 Office 文档解密为明文同格式字节（加密 docx → 明文 docx）."""
    x2t = find_x2t()
    if x2t is None:
        return None
    work = Path(_tempfile.mkdtemp(prefix="wpe-dec-"))
    try:
        # 加密 → 内部 bin（带密码）→ 明文同格式
        binp = work / "mid.bin"
        rc = await run_x2t_xml(x2t, src, binp, work, password=password)
        if rc != 0 or not binp.exists():
            return None
        plain = work / f"plain{src.suffix.lower()}"
        rc2 = await run_x2t_xml(x2t, binp, plain, work)
        if rc2 != 0 or not plain.exists():
            return None
        return plain.read_bytes()
    finally:
        _shutil.rmtree(work, ignore_errors=True)


@app.get("/api/file/decrypted")
async def file_decrypted(path: str, password: str):
    """返回加密文档的明文字节（供内嵌引擎加载；引擎自身不支持密码）."""
    p = Path(path).expanduser()
    if not p.exists():
        return _result("Error: 文件不存在")
    plain = await _decrypt_to_plain(p, password)
    if plain is None:
        return _result("Error: 解密失败（密码错误或格式不支持）")
    from fastapi.responses import Response as _Resp
    return _Resp(content=plain, media_type="application/octet-stream")


async def _encrypt_bytes(plain: bytes, suffix: str, password: str) -> bytes | None:
    """把明文 Office 字节用 x2t 加密（m_sSavePassword），返回加密字节."""
    x2t = find_x2t()
    if x2t is None:
        return None
    work = Path(_tempfile.mkdtemp(prefix="wpe-enc-"))
    try:
        src = work / f"plain{suffix}"
        src.write_bytes(plain)
        dst = work / f"enc{suffix}"
        rc = await run_x2t_xml(x2t, src, dst, work, save_password=password)
        if rc != 0 or not dst.exists():
            return None
        return dst.read_bytes()
    finally:
        _shutil.rmtree(work, ignore_errors=True)


# ---------- 内嵌编辑器的文件管线（M1）----------

@app.post("/api/file/save-as")
async def file_save_as(request: Request) -> dict:
    """另存为：字节 + 目标路径（前端先用 osascript 选好保存位置）."""
    target = request.query_params.get("path", "")
    p = Path(target).expanduser()
    if p.suffix.lower() not in EMBED_EXTS and p.suffix.lower() != ".pdf":
        return _result(f"Error: 不支持的类型: {p.suffix}")
    body = await request.body()
    expected = b"%PDF" if p.suffix.lower() == ".pdf" else b"PK"
    if len(body) < 8 or not body.startswith(expected):
        return _result("Error: 导出数据无效")
    # 另存为时可选设置打开密码
    password = request.query_params.get("password", "")
    if password and p.suffix.lower() != ".pdf":
        encrypted = await _encrypt_bytes(body, p.suffix.lower(), password)
        if encrypted is None:
            return _result("Error: 设置密码失败，未写入")
        body = encrypted
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(body)
    _add_recent(p)
    return _result(f"已另存为 {p.name}" + ("（已设置打开密码）" if password else ""), str(p))


@app.post("/api/save-dialog")
async def save_dialog(body: dict) -> dict:
    """原生保存位置对话框（osascript），返回用户选择的路径."""
    default_name = (body.get("default_name") or "文档").replace('"', "")
    script = (
        f'set f to choose file name with prompt "另存为" default name "{default_name}"\n'
        "POSIX path of f"
    )
    proc = await asyncio.create_subprocess_exec(
        "osascript", "-e", script,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate()
    path = stdout.decode().strip()
    return {"ok": bool(path), "path": path}


@app.get("/api/file/raw")
async def file_raw(path: str):
    p = Path(path).expanduser()
    if not p.exists():
        return _result(f"Error: 文件不存在: {p}")
    _add_recent(p)
    return FileResponse(p, filename=p.name)


@app.post("/api/file/save")
async def file_save(path: str, request: Request) -> dict:
    """内嵌编辑器/PDF 标注保存：完整文件字节覆盖原文件（原子替换 + 滚动备份）."""
    p = Path(path).expanduser()
    suffix = p.suffix.lower()
    if suffix not in EMBED_EXTS and suffix != ".pdf":
        return _result(f"Error: 不支持保存该类型: {p.suffix}")
    body = await request.body()
    # 魔数校验防止把损坏的导出写坏原文件：Office 是 ZIP(PK)，PDF 是 %PDF
    expected_magic = b"%PDF" if suffix == ".pdf" else b"PK"
    if len(body) < 8 or not body.startswith(expected_magic):
        return _result("Error: 导出数据不是有效的文件内容，已放弃写入（原文件未动）")
    # 加密文档：保存前用原密码重新加密，保持文件的加密状态不变
    password = request.query_params.get("password", "")
    if password and suffix != ".pdf":
        encrypted = await _encrypt_bytes(body, suffix, password)
        if encrypted is None:
            return _result("Error: 重新加密失败，已放弃写入（原文件未动）")
        body = encrypted
    if p.exists():
        backup_dir = Path.home() / ".wpe" / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"{p.stem}-{_stamp()}{p.suffix}"
        backup.write_bytes(p.read_bytes())
    tmp = p.with_suffix(p.suffix + ".wpe-tmp")
    tmp.write_bytes(body)
    tmp.replace(p)
    _add_recent(p)
    return _result(f"已保存 {p.name}（{len(body) // 1024} KB）", str(p))


# ---------- PDF 阅读器：页面渲染为 PNG（引擎无关，无插件依赖）----------

from fastapi.responses import Response

_PDF_PAGE_CACHE: dict[tuple, bytes] = {}


@app.get("/api/pdf/info")
async def pdf_info(path: str) -> dict:
    import fitz

    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "message": f"Error: 文件不存在: {p}"}
    with fitz.open(str(p)) as doc:
        sizes = [{"w": round(pg.rect.width), "h": round(pg.rect.height)} for pg in doc]
        return {"ok": True, "pages": doc.page_count, "sizes": sizes}


@app.get("/api/pdf/page")
async def pdf_page(path: str, n: int, scale: float = 1.5) -> Response:
    """渲染 PDF 第 n 页（0 起）为 JPEG（比 PNG 小数倍，滚动加载更流畅）。带缓存."""
    import fitz

    p = Path(path).expanduser()
    scale = max(0.5, min(scale, 4.0))
    key = (str(p), p.stat().st_mtime, n, scale)
    if key not in _PDF_PAGE_CACHE:
        if len(_PDF_PAGE_CACHE) > 300:
            _PDF_PAGE_CACHE.clear()
        with fitz.open(str(p)) as doc:
            if n < 0 or n >= doc.page_count:
                return Response(status_code=404)
            pix = doc[n].get_pixmap(matrix=fitz.Matrix(scale, scale))
            _PDF_PAGE_CACHE[key] = pix.tobytes("jpg", jpg_quality=85)
    return Response(content=_PDF_PAGE_CACHE[key], media_type="image/jpeg",
                    headers={"Cache-Control": "max-age=3600"})


# ---------- PDF 增值操作（M4）----------

from . import pdf_ops


class PdfPagesIn(BaseModel):
    path: str
    pages: str = ""


class PdfRotateIn(BaseModel):
    path: str
    pages: str = ""
    degrees: int = 90


@app.post("/api/pdf/ocr")
async def pdf_ocr(body: PdfPagesIn) -> dict:
    return await asyncio.to_thread(pdf_ops.ocr_pdf, body.path, body.pages)


@app.post("/api/pdf/to-images")
async def pdf_to_images(body: PathIn) -> dict:
    return await asyncio.to_thread(pdf_ops.pdf_to_images, body.path)


@app.post("/api/pdf/to-xlsx")
async def pdf_to_xlsx(body: PathIn) -> dict:
    return await asyncio.to_thread(pdf_ops.pdf_to_xlsx, body.path)


@app.post("/api/pdf/rotate")
async def pdf_rotate(body: PdfRotateIn) -> dict:
    return await asyncio.to_thread(pdf_ops.pdf_rotate, body.path, body.pages, body.degrees)


@app.post("/api/pdf/delete-pages")
async def pdf_delete_pages(body: PdfPagesIn) -> dict:
    if not body.pages:
        return _result("Error: 请指定要删除的页码")
    return await asyncio.to_thread(pdf_ops.pdf_delete_pages, body.path, body.pages)


# ---------- 最近文档管理与设置（M4）----------

SETTINGS_FILE = Path.home() / ".wpe" / "settings.json"
DEFAULT_SETTINGS = {
    "autosave_seconds": 30, "dark": "auto", "new_doc_dir": str(DEFAULT_DIR),
    "deepseek_api_key": "",
}


def _load_settings() -> dict:
    try:
        return {**DEFAULT_SETTINGS, **json.loads(SETTINGS_FILE.read_text("utf-8-sig"))}
    except (OSError, ValueError):
        return dict(DEFAULT_SETTINGS)


@app.get("/api/settings")
async def get_settings() -> dict:
    # has_claude：前端"自动"引擎据此决定走 DS智能体还是内置 DeepSeek（Windows 上通常没有 claude）
    has_claude = Path(CLAUDE_BIN).exists() or bool(_shutil_which.which("claude"))
    return {"ok": True, "has_claude": has_claude, **_load_settings()}


@app.post("/api/settings")
async def save_settings(body: dict) -> dict:
    merged = {**_load_settings(), **{k: v for k, v in body.items() if k in DEFAULT_SETTINGS}}
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(merged, ensure_ascii=False), "utf-8")
    return {"ok": True, **merged}


class StarIn(BaseModel):
    path: str
    starred: bool


class RenameIn(BaseModel):
    path: str
    new_name: str


@app.post("/api/recent/star")
async def recent_star(body: StarIn) -> dict:
    items = _load_recent()
    for item in items:
        if item.get("path") == body.path:
            item["starred"] = body.starred
    RECENT_FILE.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
    return _result("已更新星标")


@app.post("/api/recent/remove")
async def recent_remove(body: PathIn) -> dict:
    items = [i for i in _load_recent() if i.get("path") != body.path]
    RECENT_FILE.parent.mkdir(parents=True, exist_ok=True)
    RECENT_FILE.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
    return _result("已从最近列表移除（文件本身未动）")


@app.post("/api/file/rename")
async def file_rename(body: RenameIn) -> dict:
    p = Path(body.path).expanduser()
    if not p.exists():
        return _result(f"Error: 文件不存在: {p}")
    new_name = body.new_name.strip().replace("/", "-")
    if not new_name:
        return _result("Error: 新名称不能为空")
    if "." not in new_name:
        new_name += p.suffix
    target = p.parent / new_name
    if target.exists():
        return _result(f"Error: 已存在同名文件: {new_name}")
    p.rename(target)
    items = _load_recent()
    for item in items:
        if item.get("path") == str(p):
            item["path"] = str(target)
            item["name"] = target.name
    RECENT_FILE.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
    return _result(f"已重命名为 {target.name}", str(target))


@app.post("/api/file/trash")
async def file_trash(body: PathIn) -> dict:
    """移到废纸篓（可从废纸篓恢复，不做永久删除）."""
    p = Path(body.path).expanduser()
    if not p.exists():
        return _result(f"Error: 文件不存在: {p}")
    if sys.platform == "darwin":
        script = f'tell application "Finder" to delete POSIX file "{p}"'
        proc = await asyncio.create_subprocess_exec(
            "osascript", "-e", script,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            return _result(f"Error: 移动失败: {stderr.decode(errors='replace')[:200]}")
    else:
        # 非 macOS：安全降级——移入 WPE 自己的回收目录（可手动找回）
        import time as _time

        trash = Path.home() / ".wpe" / "trash"
        trash.mkdir(parents=True, exist_ok=True)
        p.replace(trash / f"{int(_time.time())}-{p.name}")
    await recent_remove(body)
    return _result(f"已把 {p.name} 移到废纸篓")


# ---------- PDF 工具箱 ----------

@app.post("/api/pdf/merge")
async def pdf_merge(body: MergeIn) -> dict:
    paths = [p.strip() for p in body.paths if p.strip()]
    if len(paths) < 2:
        return _result("Error: 请至少选择两个 PDF 文件")
    out = str(Path(paths[0]).expanduser().parent / f"合并-{_stamp()}.pdf")
    msg = await P.pdf_merge(P.PdfMergeInput(paths=paths, output_path=out, overwrite=True))
    return _result(msg, out if not msg.startswith("Error") else None)


@app.post("/api/pdf/split")
async def pdf_split(body: SplitIn) -> dict:
    src = Path(body.path).expanduser()
    out = str(src.parent / f"{src.stem}-节选-{_stamp()}.pdf")
    msg = await P.pdf_extract_pages(
        P.PdfExtractInput(path=body.path, pages=body.pages, output_path=out, overwrite=True)
    )
    return _result(msg, out if not msg.startswith("Error") else None)


@app.post("/api/pdf/to-word")
async def pdf_to_word(body: PathIn) -> dict:
    src = Path(body.path).expanduser()
    out = str(src.parent / f"{src.stem}-转换-{_stamp()}.docx")
    msg = await E.pdf_to_docx(E.PdfToDocxInput(path=body.path, output_path=out, overwrite=True))
    return _result(msg, out if not msg.startswith("Error") else None)


@app.post("/api/pdf/replace")
async def pdf_replace(body: ReplaceIn) -> dict:
    msg = await E.pdf_replace_text(
        E.PdfReplaceTextInput(path=body.path, find=body.find, replace=body.replace)
    )
    ok = not msg.startswith("Error") and "未找到" not in msg
    return _result(msg, body.path if ok else None)


@app.post("/api/convert")
async def convert(body: ConvertIn) -> dict:
    msg = await C.office_convert(C.ConvertInput(path=body.path, to=body.to))
    output = None
    if not msg.startswith("Error"):
        src = Path(body.path).expanduser()
        output = str(src.parent / f"{src.stem}.{body.to.lower().lstrip('.')}")
    return _result(msg, output)
