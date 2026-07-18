"""原生 x2t 转换端点：替代浏览器内 wasm 转换（打开/保存提速的核心）.

契约与组件的 X2tConverter 对齐：
入参 multipart: params(JSON: fileFrom/fileTo) + data(文件字节) + media.<name>(可选多个)
返回 JSON: {ok, output: b64, media: {name: b64}, themes: {name: b64}}
"""

from __future__ import annotations

import asyncio
import base64
import json
import shutil
import tempfile
from pathlib import Path

from fastapi import Request

X2T_CANDIDATES = [
    Path("/Applications/ONLYOFFICE.app/Contents/Resources/converter/x2t"),
    # Windows：装了 ONLYOFFICE Desktop 就能吃到原生转换速度；没装则自动回退 wasm
    Path("C:/Program Files/ONLYOFFICE/DesktopEditors/converter/x2t.exe"),
    Path.home() / "AppData" / "Local" / "Programs" / "ONLYOFFICE" / "DesktopEditors" / "converter" / "x2t.exe",
]
# ONLYOFFICE 桌面版首次运行生成的系统字体缓存（含 AllFonts.js/font_selection.bin）
_FONT_CANDIDATES = [
    Path.home() / "Library" / "Application Support" / "asc.onlyoffice.ONLYOFFICE" / "data" / "fonts",
    Path.home() / "AppData" / "Local" / "ONLYOFFICE" / "DesktopEditors" / "data" / "fonts",
]
FONT_DIR = next((p for p in _FONT_CANDIDATES if p.exists()), _FONT_CANDIDATES[0])
X2T_TIMEOUT = 120


def find_x2t() -> Path | None:
    for candidate in X2T_CANDIDATES:
        if candidate.exists():
            return candidate
    return None


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


# OOXML 明文是 ZIP(PK)；加密后是 OLE 复合文档容器
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# AVS 格式码（x2t params.xml 的 m_nFormatTo）
_FORMAT_CODES = {"docx": 65, "xlsx": 257, "pptx": 129, "pdf": 513}
_CANVAS_BY_FAMILY = {
    "docx": 8193, "doc": 8193, "odt": 8193, "txt": 8193,
    "xlsx": 8194, "xls": 8194, "ods": 8194, "csv": 8194,
    "pptx": 8195, "ppt": 8195, "odp": 8195,
}


def _format_to_code(file_from: str, file_to: str) -> int:
    to_ext = Path(file_to).suffix.lstrip(".").lower()
    if to_ext == "bin":
        return _CANVAS_BY_FAMILY.get(Path(file_from).suffix.lstrip(".").lower(), 8193)
    return _FORMAT_CODES.get(to_ext, 65)


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


async def run_x2t_xml(x2t: Path, src: Path, dst: Path, work: Path,
                      password: str = "", save_password: str = "") -> int:
    """params.xml 模式运行 x2t（密码场景必须走这个模式）。返回进程码：0 成功 / 90 需密码 / 91 密码错."""
    parts = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<TaskQueueDataConvert xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">',
        f"  <m_sFileFrom>{_xml_escape(str(src))}</m_sFileFrom>",
        f"  <m_sFileTo>{_xml_escape(str(dst))}</m_sFileTo>",
        f"  <m_nFormatTo>{_format_to_code(src.name, dst.name)}</m_nFormatTo>",
        f"  <m_sTempDir>{_xml_escape(str(work / 'tmp'))}</m_sTempDir>",
    ]
    if FONT_DIR.exists():
        parts.append(f"  <m_sFontDir>{_xml_escape(str(FONT_DIR))}</m_sFontDir>")
    if password:
        parts.append(f"  <m_sPassword>{_xml_escape(password)}</m_sPassword>")
    if save_password:
        parts.append(f"  <m_sSavePassword>{_xml_escape(save_password)}</m_sSavePassword>")
    parts.append("</TaskQueueDataConvert>")
    (work / "tmp").mkdir(exist_ok=True)
    xml_path = work / "params.xml"
    xml_path.write_text("\n".join(parts), "utf-8")
    proc = await asyncio.create_subprocess_exec(
        str(x2t), str(xml_path),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        await asyncio.wait_for(proc.communicate(), X2T_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        return -1
    return proc.returncode or 0


_PICT_RE = None  # 延迟编译


def _vml_headers_to_drawingml(docx_bytes: bytes) -> bytes:
    """把 docx 页眉/页脚里的 VML 图片（w:pict + v:imagedata）改写为 DrawingML 内联图。

    背景：老 .doc 转出的页眉图片是纯 VML，引擎的 docx 读取器不渲染（整个页眉丢失）。
    只在喂引擎显示的路径上做（磁盘文件不动）；任何异常都返回原字节（fail-open）。
    """
    global _PICT_RE
    import io
    import re
    import zipfile

    if not docx_bytes.startswith(b"PK"):
        return docx_bytes
    if _PICT_RE is None:
        _PICT_RE = re.compile(r"<w:pict>.*?</w:pict>", re.S)
    try:
        zin = zipfile.ZipFile(io.BytesIO(docx_bytes))
        targets = [n for n in zin.namelist()
                   if re.fullmatch(r"word/(header|footer)\d*\.xml", n)
                   and b"<w:pict" in zin.read(n)]
        if not targets:
            return docx_bytes

        counter = [1000]

        def convert_pict(m: "re.Match[str]") -> str:
            block = m.group(0)
            rid = re.search(r'<v:imagedata[^>]*r:id="(rId\d+)"', block)
            if not rid:
                return block  # 不是图片（线条/形状等），保持原样
            w = re.search(r"width:([\d.]+)pt", block)
            h = re.search(r"height:([\d.]+)pt", block)
            cx = round(float(w.group(1)) * 12700) if w else 457200
            cy = round(float(h.group(1)) * 12700) if h else 457200
            counter[0] += 1
            n = counter[0]
            return (
                f'<w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0" '
                f'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
                f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="Picture {n}"/>'
                f'<a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                f'<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                f'<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                f'<pic:nvPicPr><pic:cNvPr id="{n}" name="Picture {n}"/><pic:cNvPicPr/></pic:nvPicPr>'
                f'<pic:blipFill><a:blip r:embed="{rid.group(1)}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
                f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
                f"</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing>"
            )

        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename in targets:
                    data = _PICT_RE.sub(convert_pict, data.decode("utf-8")).encode("utf-8")
                zout.writestr(item, data)
        return out.getvalue()
    except Exception:
        return docx_bytes


async def x2t_convert_endpoint(request: Request) -> dict:
    x2t = find_x2t()
    if x2t is None:
        return {"ok": False, "unavailable": True, "message": "native x2t not found"}

    form = await request.form()
    try:
        params = json.loads(form["params"])
    except (KeyError, ValueError):
        return {"ok": False, "message": "bad params"}
    file_from = Path(str(params.get("fileFrom", "input.docx"))).name
    file_to = Path(str(params.get("fileTo", "Editor.bin"))).name

    work = Path(tempfile.mkdtemp(prefix="wpe-x2t-"))
    try:
        src = work / file_from
        data_bytes = await form["data"].read()
        # 显示路径（docx→bin）：把页眉/页脚里的 VML 图片转写为引擎认识的 DrawingML
        if file_from.lower().endswith(".docx") and file_to.lower().endswith(".bin"):
            data_bytes = _vml_headers_to_drawingml(data_bytes)
        src.write_bytes(data_bytes)
        media_dir = work / "media"
        for key in form:
            if key.startswith("media."):
                name = Path(key[len("media."):]).name
                media_dir.mkdir(exist_ok=True)
                (media_dir / name).write_bytes(await form[key].read())

        dst = work / file_to
        password = str(params.get("password") or "")

        if password:
            # 密码文档必须走 params.xml 模式
            rc = await run_x2t_xml(x2t, src, dst, work, password=password)
            if rc == 90:
                return {"ok": False, "needPassword": True, "message": "文档已加密，需要密码"}
            if rc == 91:
                return {"ok": False, "wrongPassword": True, "message": "密码错误"}
        else:
            cmd = [str(x2t), str(src), str(dst)]
            if FONT_DIR.exists():
                # 简单 CLI 形式的第三参数是字体选择文件
                selection = FONT_DIR / "font_selection.bin"
                if selection.exists():
                    cmd.append(str(selection))
            proc = await asyncio.create_subprocess_exec(
                *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), X2T_TIMEOUT)
            except asyncio.TimeoutError:
                proc.kill()
                return {"ok": False, "message": "x2t timeout"}
            with open(src, "rb") as fh:
                src_magic = fh.read(8)
            if proc.returncode == 90 or (not dst.exists() and src_magic == OLE_MAGIC):
                return {"ok": False, "needPassword": True, "message": "文档已加密，需要密码"}

        if not dst.exists():
            return {"ok": False, "message": "x2t produced no output"}

        media_out: dict[str, str] = {}
        if media_dir.exists():
            for f in media_dir.iterdir():
                if f.is_file():
                    media_out[f"media/{f.name}"] = _b64(f.read_bytes())
        themes_out: dict[str, str] = {}
        themes_dir = work / "themes"
        if themes_dir.exists():
            for f in themes_dir.rglob("*"):
                if f.is_file():
                    themes_out[f"themes/{f.relative_to(themes_dir)}"] = _b64(f.read_bytes())

        return {"ok": True, "output": _b64(dst.read_bytes()), "media": media_out, "themes": themes_out}
    finally:
        shutil.rmtree(work, ignore_errors=True)
