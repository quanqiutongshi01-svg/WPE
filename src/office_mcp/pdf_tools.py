"""PDF 工具（纯 Python 实现：读取、合并、抽取页面）."""

from __future__ import annotations

from pypdf import PdfReader, PdfWriter
from pydantic import BaseModel, ConfigDict, Field

from .app import fail, mcp, prepare_output, resolve_path

_PAGES_HELP = '页码表达式（1 起），如 "1-3,7,10-12"'


def parse_pages(expr: str, total: int) -> list[int]:
    """解析页码表达式为 0 起的页索引列表（保持书写顺序、去重）."""
    result: list[int] = []
    seen: set[int] = set()
    for part in expr.replace(" ", "").split(","):
        if not part:
            continue
        try:
            if "-" in part:
                lo_s, _, hi_s = part.partition("-")
                lo, hi = int(lo_s), int(hi_s)
            else:
                lo = hi = int(part)
        except ValueError:
            raise ValueError(f'页码表达式 “{part}” 无法解析，应形如 "1-3,7,10-12"（页码从 1 开始）')
        if lo < 1 or hi > total or lo > hi:
            raise ValueError(f"页码范围 “{part}” 无效：文档共 {total} 页")
        for page in range(lo - 1, hi):
            if page not in seen:
                seen.add(page)
                result.append(page)
    if not result:
        raise ValueError(f"页码表达式 “{expr}” 未匹配任何页面")
    return result


class PdfReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pdf 文件的绝对路径")
    pages: str = Field(default="", description=f"{_PAGES_HELP}；缺省读取全部页")
    max_chars: int = Field(default=20000, ge=100, le=200000, description="最多返回的字符数")


class PdfMergeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paths: list[str] = Field(..., min_length=2, description="要按顺序合并的 PDF 绝对路径列表")
    output_path: str = Field(..., description="合并结果的输出绝对路径（.pdf）")
    overwrite: bool = Field(default=False, description="输出文件已存在时是否覆盖")


class PdfExtractInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description="源 PDF 的绝对路径")
    pages: str = Field(..., description=f"要抽取的{_PAGES_HELP}")
    output_path: str = Field(..., description="抽取结果的输出绝对路径（.pdf）")
    overwrite: bool = Field(default=False, description="输出文件已存在时是否覆盖")


@mcp.tool(
    name="pdf_read",
    annotations={
        "title": "读取 PDF 文本",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def pdf_read(params: PdfReadInput) -> str:
    """提取 PDF 的文本内容（按页标注）。

    仅适用于含文字层的 PDF；扫描件会返回空文本（OCR 功能后续版本提供）。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pdf")
        import fitz  # PyMuPDF：对中文与各类字体编码的提取兼容性远好于 pypdf

        with fitz.open(str(p)) as doc:
            total = doc.page_count
            indexes = parse_pages(params.pages, total) if params.pages else list(range(total))
            header = f"{p.name}：共 {total} 页，读取 {len(indexes)} 页\n"
            chunks: list[str] = [header]
            used = len(header)
            for idx in indexes:
                text = doc[idx].get_text().strip()
                piece = f"--- 第 {idx + 1} 页 ---\n{text if text else '（本页无文字层，可能是扫描件）'}"
                if used + len(piece) + 2 > params.max_chars:
                    chunks.append(f"（已达 max_chars={params.max_chars} 上限，其余页面截断）")
                    break
                chunks.append(piece)
                used += len(piece) + 2
        return "\n\n".join(chunks)
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pdf_merge",
    annotations={
        "title": "合并 PDF",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pdf_merge(params: PdfMergeInput) -> str:
    """把多个 PDF 按给定顺序合并为一个文件（WPS 此功能需要会员，这里无限免费）。"""
    try:
        out = prepare_output(params.output_path, params.overwrite, expect_suffix=".pdf")
        writer = PdfWriter()
        total_pages = 0
        for raw in params.paths:
            src = resolve_path(raw, must_exist=True, expect_suffix=".pdf")
            reader = PdfReader(str(src))
            writer.append(reader)
            total_pages += len(reader.pages)
        with open(out, "wb") as f:
            writer.write(f)
        return f"已合并 {len(params.paths)} 个 PDF（共 {total_pages} 页）→ {out}"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pdf_extract_pages",
    annotations={
        "title": "抽取 PDF 页面",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pdf_extract_pages(params: PdfExtractInput) -> str:
    """从 PDF 抽取指定页面另存为新文件（即拆分 PDF；源文件不变）。"""
    try:
        src = resolve_path(params.path, must_exist=True, expect_suffix=".pdf")
        out = prepare_output(params.output_path, params.overwrite, expect_suffix=".pdf")
        reader = PdfReader(str(src))
        indexes = parse_pages(params.pages, len(reader.pages))
        writer = PdfWriter()
        for idx in indexes:
            writer.add_page(reader.pages[idx])
        with open(out, "wb") as f:
            writer.write(f)
        return f"已从 {src.name} 抽取 {len(indexes)} 页 → {out}"
    except Exception as e:
        return fail(e)
