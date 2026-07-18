"""Markdown 子集 <-> docx 的双向转换.

支持的 Markdown 子集：#/##/### 标题、普通段落、- 无序列表、1./1、有序列表、
| 竖线表格 |（\\| 表示字面竖线）、**加粗**、*斜体*、***粗斜体***。
"""

from __future__ import annotations

import re

from docx.document import Document as DocumentObject
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

# 行内格式：开闭星号内侧不允许空白，避免误伤 "3 * 4 * 5" 这类字面星号
_INLINE_RE = re.compile(
    r"(\*\*\*(?!\s).+?(?<!\s)\*\*\*"
    r"|\*\*(?!\s).+?(?<!\s)\*\*"
    r"|\*(?![\s*])[^*]+?(?<!\s)\*)"
)
_ORDERED_RE = re.compile(r"^\d+([.)]\s+|、\s*)")
_TABLE_NOTE_RE = re.compile(r"^\[表格 \d+\]")
_SEPARATOR_CELL_RE = re.compile(r":?-+:?")
_MERGED_MARK = "«合并»"


def ensure_cjk_font(doc: DocumentObject, east_asia: str = "宋体") -> None:
    """中文内容需要 eastAsia 字体声明，Word/WPS 才能正常显示宋体."""
    style = doc.styles["Normal"]
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), east_asia)


def _add_inline_runs(paragraph: Paragraph, text: str) -> None:
    for piece in _INLINE_RE.split(text):
        if not piece:
            continue
        if piece.startswith("***") and piece.endswith("***") and len(piece) > 6:
            run = paragraph.add_run(piece[3:-3])
            run.bold = True
            run.italic = True
        elif piece.startswith("**") and piece.endswith("**") and len(piece) > 4:
            paragraph.add_run(piece[2:-2]).bold = True
        elif piece.startswith("*") and piece.endswith("*") and len(piece) > 2:
            paragraph.add_run(piece[1:-1]).italic = True
        else:
            paragraph.add_run(piece)


def _flush_table(doc: DocumentObject, rows: list[list[str]]) -> None:
    if not rows:
        return
    cols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=cols)
    table.style = "Table Grid"
    for i, row in enumerate(rows):
        for j, cell_text in enumerate(row):
            _add_inline_runs(table.cell(i, j).paragraphs[0], cell_text)


def _parse_table_line(line: str) -> list[str]:
    """按未转义的 | 切分表格行；\\| 还原为字面竖线."""
    parts = re.split(r"(?<!\\)\|", line.strip())
    if parts and not parts[0].strip():
        parts = parts[1:]
    if parts and not parts[-1].strip():
        parts = parts[:-1]
    return [p.strip().replace("\\|", "|").replace("\\\\", "\\") for p in parts]


def _is_separator_row(cells: list[str]) -> bool:
    return any(cells) and all(_SEPARATOR_CELL_RE.fullmatch(c) for c in cells if c)


def md_to_docx(doc: DocumentObject, markdown: str) -> dict[str, int]:
    """把 Markdown 子集渲染进已有的 Document，返回统计信息."""
    stats = {"paragraphs": 0, "headings": 0, "tables": 0, "list_items": 0}
    table_buffer: list[list[str]] = []

    for raw_line in markdown.splitlines():
        stripped = raw_line.strip()

        if stripped.startswith("|"):
            cells = _parse_table_line(stripped)
            if not _is_separator_row(cells):
                table_buffer.append(cells)
            continue
        if table_buffer:
            _flush_table(doc, table_buffer)
            stats["tables"] += 1
            table_buffer = []

        # 跳过 docx_read 输出中的 [表格 N] 标注行，保证读出的内容可以原样喂回来
        if not stripped or _TABLE_NOTE_RE.match(stripped):
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        ordered = _ORDERED_RE.match(stripped)
        if heading:
            level = min(len(heading.group(1)), 3)
            para = doc.add_paragraph(style=f"Heading {level}")
            _add_inline_runs(para, heading.group(2))
            stats["headings"] += 1
        elif stripped.startswith(("- ", "* ")):
            para = doc.add_paragraph(style="List Bullet")
            _add_inline_runs(para, stripped[2:])
            stats["list_items"] += 1
        elif ordered:
            para = doc.add_paragraph(style="List Number")
            _add_inline_runs(para, stripped[ordered.end():])
            stats["list_items"] += 1
        else:
            para = doc.add_paragraph()
            _add_inline_runs(para, stripped)
            stats["paragraphs"] += 1

    if table_buffer:
        _flush_table(doc, table_buffer)
        stats["tables"] += 1
    return stats


def _marked(text: str, bold: bool, italic: bool) -> str:
    if not text.strip():
        return text
    if bold and italic:
        return f"***{text}***"
    if bold:
        return f"**{text}**"
    if italic:
        return f"*{text}*"
    return text


def para_to_md(para: Paragraph) -> str:
    """段落文本导出，尽量保留 **加粗**/*斜体* 标记."""
    runs_text = "".join(r.text for r in para.runs)
    if runs_text != para.text:
        # 段落含超链接等 runs 之外的内容，退回纯文本以免丢字
        return para.text
    pieces: list[list] = []  # [text, bold, italic]
    for r in para.runs:
        bold, italic = bool(r.bold), bool(r.italic)
        if pieces and pieces[-1][1] == bold and pieces[-1][2] == italic:
            pieces[-1][0] += r.text
        else:
            pieces.append([r.text, bold, italic])
    return "".join(_marked(t, b, i) for t, b, i in pieces)


def _cell_to_md(cell) -> str:
    text = cell.text.strip()
    for nested in cell.tables:
        nested_text = "；".join(
            c.text.strip() for row in nested.rows for c in row.cells if c.text.strip()
        )
        text = (f"{text} " if text else "") + f"〔嵌套表格：{nested_text}〕"
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def docx_to_md(doc: DocumentObject) -> str:
    """把 Document 按原始顺序导出为 Markdown 子集文本，表格带索引标注.

    合并单元格重复出现的位置以 «合并» 占位；嵌套表格内容以〔嵌套表格：…〕内联展示。
    """
    lines: list[str] = []
    table_index = 0
    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            text = para_to_md(block).strip()
            if not text:
                continue
            style = (block.style.name or "") if block.style else ""
            if style.startswith("Heading"):
                try:
                    level = int(style.split()[-1])
                except ValueError:
                    level = 1
                lines.append(f"{'#' * min(level, 6)} {text}")
            elif style.startswith("List Bullet"):
                lines.append(f"- {text}")
            elif style.startswith("List Number"):
                lines.append(f"1. {text}")
            else:
                lines.append(text)
            lines.append("")
        elif isinstance(block, Table):
            lines.append(f"[表格 {table_index}]（行×列 = {len(block.rows)}×{len(block.columns)}）")
            seen_tc: set[int] = set()
            for i, row in enumerate(block.rows):
                cells: list[str] = []
                for cell in row.cells:
                    if id(cell._tc) in seen_tc:
                        cells.append(_MERGED_MARK)
                        continue
                    seen_tc.add(id(cell._tc))
                    cells.append(_cell_to_md(cell))
                lines.append("| " + " | ".join(cells) + " |")
                if i == 0:
                    lines.append("|" + "---|" * len(cells))
            lines.append("")
            table_index += 1
    return "\n".join(lines).strip()
