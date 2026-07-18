"""PDF 增值操作：OCR（中文）、转图片、转 Excel、页面旋转/删除.

OCR 采用 RapidOCR（PaddleOCR 模型的 ONNX 版，Apache-2.0，中文效果最好的开源方案），
识别结果以"隐形文字层"写回 PDF —— 扫描件从此可搜索、可选中复制。
"""

from __future__ import annotations

import time
from pathlib import Path

import fitz  # PyMuPDF

_OCR_ENGINE = None


def _get_ocr():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _parse_pages_1based(expr: str, total: int) -> list[int]:
    from ..pdf_tools import parse_pages

    return parse_pages(expr, total) if expr else list(range(total))


def _save_inplace(doc: fitz.Document, src: Path) -> None:
    backup_dir = Path.home() / ".wpe" / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    (backup_dir / f"{src.stem}-{time.strftime('%m%d-%H%M%S')}{src.suffix}").write_bytes(src.read_bytes())
    tmp = src.with_suffix(".pdf.tmp")
    doc.save(str(tmp), garbage=3, deflate=True)
    doc.close()
    tmp.replace(src)


def ocr_pdf(path: str, pages: str = "") -> dict:
    """对（扫描版）PDF 做中文 OCR，把识别文字作为隐形文字层写回原文件."""
    src = Path(path).expanduser()
    engine = _get_ocr()
    doc = fitz.open(str(src))
    indexes = _parse_pages_1based(pages, doc.page_count)
    scale = 2.0
    total_lines = 0
    preview: list[str] = []
    for idx in indexes:
        page = doc[idx]
        if page.get_text().strip():
            continue  # 已有文字层的页面跳过
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
        import numpy as np

        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        if pix.n == 4:
            img = img[:, :, :3]
        result, _ = engine(img)
        if not result:
            continue
        for box, text, _score in result:
            if not text.strip():
                continue
            # box 是图片坐标（scale 倍），换算回 PDF 坐标；文字以隐形模式写入原位置
            xs = [p[0] / scale for p in box]
            ys = [p[1] / scale for p in box]
            rect = fitz.Rect(min(xs), min(ys), max(xs), max(ys))
            font_size = max(rect.height * 0.85, 4)
            page.insert_text(
                fitz.Point(rect.x0, rect.y1 - rect.height * 0.15), text,
                fontname="china-ss", fontsize=font_size, render_mode=3,
            )
            total_lines += 1
            if len(preview) < 8:
                preview.append(text)
    if total_lines == 0:
        doc.close()
        return {"ok": False, "message": "未识别到文字（页面可能已有文字层，或图像不清晰）"}
    _save_inplace(doc, src)
    return {
        "ok": True,
        "message": f"OCR 完成：写入 {total_lines} 行隐形文字，扫描件现在可搜索可复制。开头内容：" + "；".join(preview[:3]),
        "output": str(src),
    }


def pdf_to_images(path: str, scale: float = 2.0) -> dict:
    src = Path(path).expanduser()
    out_dir = src.parent / f"{src.stem}-图片-{time.strftime('%H%M%S')}"
    out_dir.mkdir(parents=True, exist_ok=True)
    with fitz.open(str(src)) as doc:
        for i, page in enumerate(doc):
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
            pix.save(str(out_dir / f"第{i + 1:03d}页.png"))
        count = doc.page_count
    return {"ok": True, "message": f"已导出 {count} 张图片 → {out_dir.name}/", "output": str(out_dir)}


def pdf_to_xlsx(path: str) -> dict:
    import pdfplumber
    from openpyxl import Workbook

    src = Path(path).expanduser()
    out = src.parent / f"{src.stem}-表格-{time.strftime('%H%M%S')}.xlsx"
    wb = Workbook()
    wb.remove(wb.active)
    table_count = 0
    with pdfplumber.open(str(src)) as pdf:
        for page_no, page in enumerate(pdf.pages, start=1):
            for t_no, table in enumerate(page.extract_tables(), start=1):
                ws = wb.create_sheet(title=f"第{page_no}页表{t_no}"[:31])
                for row in table:
                    ws.append([cell if cell is not None else "" for cell in row])
                table_count += 1
    if table_count == 0:
        return {"ok": False, "message": "未在该 PDF 中检测到表格（无边框表格的识别能力有限）"}
    wb.save(str(out))
    return {"ok": True, "message": f"已提取 {table_count} 个表格 → {out.name}", "output": str(out)}


def pdf_rotate(path: str, pages: str, degrees: int) -> dict:
    src = Path(path).expanduser()
    doc = fitz.open(str(src))
    indexes = _parse_pages_1based(pages, doc.page_count)
    for idx in indexes:
        page = doc[idx]
        page.set_rotation((page.rotation + degrees) % 360)
    _save_inplace(doc, src)
    return {"ok": True, "message": f"已旋转 {len(indexes)} 页", "output": str(src)}


def pdf_delete_pages(path: str, pages: str) -> dict:
    src = Path(path).expanduser()
    doc = fitz.open(str(src))
    indexes = _parse_pages_1based(pages, doc.page_count)
    if len(indexes) >= doc.page_count:
        doc.close()
        return {"ok": False, "message": "不能删除全部页面"}
    doc.delete_pages(indexes)
    _save_inplace(doc, src)
    return {"ok": True, "message": f"已删除 {len(indexes)} 页，剩余 {fitz.open(str(src)).page_count} 页", "output": str(src)}
