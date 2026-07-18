"""PDF 编辑与 PDF→Word 转换（基于 PyMuPDF / pdf2docx，AGPL 许可，与本项目开源路线一致）."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
from pydantic import BaseModel, ConfigDict, Field

from .app import fail, mcp, prepare_output, resolve_path
from .pdf_tools import parse_pages

_CJK_FONT = "china-ss"  # PyMuPDF 内置中文字体，覆盖简体中文场景


class PdfToDocxInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description="源 PDF 的绝对路径")
    output_path: Optional[str] = Field(
        default=None, description="输出 .docx 路径；缺省为源文件同目录同名 .docx"
    )
    pages: str = Field(default="", description='要转换的页码（1 起），如 "1-5"；缺省转换全部页')
    overwrite: bool = Field(default=False, description="输出文件已存在时是否覆盖")


class PdfReplaceTextInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")
    path: str = Field(..., description="要编辑的 PDF 绝对路径")
    find: str = Field(..., min_length=1, description="要查找的文本（须与 PDF 文字层完全一致）")
    replace: str = Field(..., description="替换为的文本；空字符串表示删除该文本")
    output_path: Optional[str] = Field(
        default=None, description="另存为路径；缺省直接修改原文件"
    )


class PdfAddTextInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")
    path: str = Field(..., description="要编辑的 PDF 绝对路径")
    page: int = Field(..., ge=1, description="页码（从 1 开始）")
    x: float = Field(..., ge=0, description="文本左下角 X 坐标（pt，原点在页面左上角）")
    y: float = Field(..., ge=0, description="文本基线 Y 坐标（pt，自页面顶部向下）")
    text: str = Field(..., min_length=1, description="要写入的文本")
    font_size: float = Field(default=12, gt=0, le=144, description="字号（pt）")
    output_path: Optional[str] = Field(
        default=None, description="另存为路径；缺省直接修改原文件"
    )


class PdfHighlightInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")
    path: str = Field(..., description="要标注的 PDF 绝对路径")
    find: str = Field(..., min_length=1, description="要高亮的文本")
    pages: str = Field(default="", description='限定页码（1 起），如 "1-3"；缺省全部页')


def _save_pdf(doc: fitz.Document, src: Path, output_path: str | None) -> Path:
    """保存编辑结果：另存或安全地原地覆盖（先写临时文件再替换）."""
    if output_path:
        out = prepare_output(output_path, overwrite=True, expect_suffix=".pdf")
        doc.save(str(out), garbage=3, deflate=True)
        return out
    tmp = src.with_suffix(".pdf.tmp")
    doc.save(str(tmp), garbage=3, deflate=True)
    doc.close()
    tmp.replace(src)
    return src


@mcp.tool(
    name="pdf_to_docx",
    annotations={
        "title": "PDF 转 Word",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def pdf_to_docx(params: PdfToDocxInput) -> str:
    """把 PDF 转换为可编辑的 Word (.docx)，无页数限制（WPS 免费版只给 5 页）。

    质量说明：单栏文字与规整表格效果好；复杂版式（多栏、艺术字、扫描件）为
    "可编辑草稿"级，需人工微调。扫描件（无文字层）会转出空文档。
    反方向（Word→PDF）请用 office_convert。
    """
    try:
        from pdf2docx import Converter

        src = resolve_path(params.path, must_exist=True, expect_suffix=".pdf")
        out_raw = params.output_path or str(src.with_suffix(".docx"))
        out = prepare_output(out_raw, params.overwrite, expect_suffix=".docx")

        page_indexes = None
        if params.pages:
            with fitz.open(str(src)) as probe:
                page_indexes = parse_pages(params.pages, probe.page_count)

        def _convert() -> None:
            cv = Converter(str(src))
            try:
                cv.convert(str(out), pages=page_indexes)
            finally:
                cv.close()

        await asyncio.to_thread(_convert)
        if not out.exists():
            return "Error: 转换未产出文件（该 PDF 可能损坏或受加密保护）"
        pages_note = f"第 {params.pages} 页" if params.pages else "全部页面"
        return f"已转换 {src.name}（{pages_note}）→ {out}。复杂版式建议打开后人工检查。"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pdf_replace_text",
    annotations={
        "title": "PDF 查找替换文本",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pdf_replace_text(params: PdfReplaceTextInput) -> str:
    """在 PDF 中查找文本并原位替换（WPS 的"PDF 编辑"付费功能）。

    实现方式为"擦除+重写"：先用涂销注解抹掉原文字，再在原位置用内置中文字体写入
    新文字。替换处的字体会变为内置字体，与周边原字体可能有细微差异；替换文本明显
    更长时会自动缩小字号排入原区域。仅对有文字层的 PDF 有效。
    """
    try:
        src = resolve_path(params.path, must_exist=True, expect_suffix=".pdf")
        doc = fitz.open(str(src))
        if doc.is_encrypted:
            return "Error: PDF 已加密，暂不支持编辑加密文档"
        total = 0
        for page in doc:
            rects = page.search_for(params.find)
            if not rects:
                continue
            total += len(rects)
            for rect in rects:
                page.add_redact_annot(rect)
            page.apply_redactions()
            if params.replace:
                for rect in rects:
                    font_size = max(rect.height * 0.72, 4)
                    while font_size >= 4:
                        # insert_textbox 返回负值表示排不下，缩小字号重试
                        leftover = page.insert_textbox(
                            rect, params.replace,
                            fontname=_CJK_FONT, fontsize=font_size, align=0,
                        )
                        if leftover >= 0:
                            break
                        font_size -= 1
        if total == 0:
            doc.close()
            return (
                f"未找到 “{params.find}”，文件未改动。"
                "注意需与 PDF 文字层完全一致，可先用 pdf_read 查看实际文本。"
            )
        out = _save_pdf(doc, src, params.output_path)
        return f"已在 {out.name} 中替换 {total} 处（替换处使用内置中文字体，可能与原字体有细微差异）"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pdf_add_text",
    annotations={
        "title": "PDF 添加文本",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pdf_add_text(params: PdfAddTextInput) -> str:
    """在 PDF 指定页面的指定位置写入文本（补充说明、日期、编号等）。

    坐标单位为 pt，原点在页面左上角；A4 页面约 595×842 pt。
    """
    try:
        src = resolve_path(params.path, must_exist=True, expect_suffix=".pdf")
        doc = fitz.open(str(src))
        if doc.is_encrypted:
            return "Error: PDF 已加密，暂不支持编辑加密文档"
        if params.page > doc.page_count:
            return f"Error: 页码超界：该 PDF 共 {doc.page_count} 页"
        page = doc[params.page - 1]
        page.insert_text(
            fitz.Point(params.x, params.y), params.text,
            fontname=_CJK_FONT, fontsize=params.font_size,
        )
        out = _save_pdf(doc, src, params.output_path)
        return f"已在 {out.name} 第 {params.page} 页 ({params.x:.0f}, {params.y:.0f}) 写入文本"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pdf_highlight",
    annotations={
        "title": "PDF 高亮标注",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pdf_highlight(params: PdfHighlightInput) -> str:
    """把 PDF 中所有匹配文本加上黄色高亮标注（标准 PDF 注解，任何阅读器可见/可删）。"""
    try:
        src = resolve_path(params.path, must_exist=True, expect_suffix=".pdf")
        doc = fitz.open(str(src))
        if doc.is_encrypted:
            return "Error: PDF 已加密，暂不支持标注加密文档"
        indexes = parse_pages(params.pages, doc.page_count) if params.pages else range(doc.page_count)
        total = 0
        for idx in indexes:
            page = doc[idx]
            rects = page.search_for(params.find)
            for rect in rects:
                page.add_highlight_annot(rect)
            total += len(rects)
        if total == 0:
            doc.close()
            return f"未找到 “{params.find}”，文件未改动。"
        out = _save_pdf(doc, src, None)
        return f"已在 {out.name} 中高亮 {total} 处"
    except Exception as e:
        return fail(e)
