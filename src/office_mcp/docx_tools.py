"""Word (.docx) 工具."""

from __future__ import annotations

from docx import Document
from docx.text.paragraph import Paragraph
from pydantic import BaseModel, ConfigDict, Field

from .app import fail, mcp, prepare_output, resolve_path
from .mdconv import docx_to_md, ensure_cjk_font, md_to_docx

_MD_HELP = (
    "支持的 Markdown 子集：#/##/### 标题、普通段落、- 无序列表、1. 有序列表、"
    "| 竖线表格 |、**加粗**、*斜体*"
)


class DocxCreateInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")
    path: str = Field(..., description="输出 .docx 的绝对路径，如 /Users/leo/Desktop/报告.docx")
    content: str = Field(..., description=f"文档内容（Markdown）。{_MD_HELP}")
    overwrite: bool = Field(default=False, description="目标文件已存在时是否覆盖")


class DocxPathInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".docx 文件的绝对路径")


class DocxAppendInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")
    path: str = Field(..., description="要追加内容的 .docx 绝对路径")
    content: str = Field(..., description=f"要追加到文末的内容（Markdown）。{_MD_HELP}")


class DocxReplaceInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")
    path: str = Field(..., description=".docx 文件的绝对路径")
    find: str = Field(..., min_length=1, description="要查找的文本（精确匹配，含标点）")
    replace: str = Field(..., description="替换为的文本，可为空字符串表示删除")


class DocxSetTableCellInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=False, extra="forbid")
    path: str = Field(..., description=".docx 文件的绝对路径")
    table_index: int = Field(..., ge=0, description="表格序号，从 0 开始（docx_read 输出中的 [表格 N]）")
    row: int = Field(..., ge=0, description="行号，从 0 开始")
    col: int = Field(..., ge=0, description="列号，从 0 开始")
    text: str = Field(..., description="写入单元格的文本（覆盖原内容）")


def _replace_in_paragraph(para: Paragraph, find: str, replace: str) -> tuple[int, int]:
    """在单个段落内替换，返回 (替换次数, 因超链接跳过的次数).

    三种情形分别处理，确保替换只基于原始文本计算一次（不会把替换结果再替换一遍）：
    1. 所有匹配都完整落在单个 run 内 -> 逐 run 替换，保留行内格式；
    2. 匹配跨 run 且段落内容全部由 runs 构成 -> 用原文一次性重写整段（该段行内格式拉平）；
    3. 段落含超链接等 runs 之外的文本 -> 只做安全的 run 内替换，其余匹配跳过并报告。
    """
    total = para.text.count(find)
    if total == 0:
        return 0, 0
    run_level = sum(run.text.count(find) for run in para.runs)
    if run_level == total:
        for run in para.runs:
            if find in run.text:
                run.text = run.text.replace(find, replace)
        return total, 0
    if "".join(run.text for run in para.runs) != para.text:
        for run in para.runs:
            if find in run.text:
                run.text = run.text.replace(find, replace)
        return run_level, total - run_level
    new_text = para.text.replace(find, replace)
    for run in para.runs:
        run.text = ""
    if para.runs:
        para.runs[0].text = new_text
    else:
        para.add_run(new_text)
    return total, 0


def _walk_table_paragraphs(tables, seen_tc: set[int]):
    """深度遍历表格（含嵌套表格）中的所有段落；合并单元格只访问一次."""
    for table in tables:
        for row in table.rows:
            for cell in row.cells:
                if id(cell._tc) in seen_tc:
                    continue
                seen_tc.add(id(cell._tc))
                yield from cell.paragraphs
                yield from _walk_table_paragraphs(cell.tables, seen_tc)


@mcp.tool(
    name="docx_create",
    annotations={
        "title": "创建 Word 文档",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def docx_create(params: DocxCreateInput) -> str:
    """用 Markdown 内容创建一个新的 Word (.docx) 文档。

    适用：生成报告、周报、合同草稿、说明文档等。中文字体已自动配置（宋体）。
    返回：成功信息与内容统计，或 "Error: ..."。
    """
    try:
        out = prepare_output(params.path, params.overwrite, expect_suffix=".docx")
        doc = Document()
        ensure_cjk_font(doc)
        stats = md_to_docx(doc, params.content)
        doc.save(str(out))
        return (
            f"已创建 {out}（标题 {stats['headings']}，段落 {stats['paragraphs']}，"
            f"列表项 {stats['list_items']}，表格 {stats['tables']}）"
        )
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="docx_read",
    annotations={
        "title": "读取 Word 文档",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def docx_read(params: DocxPathInput) -> str:
    """读取 .docx 内容，输出为 Markdown 文本（保持原始顺序，表格带 [表格 N] 索引标注）。

    表格索引可直接用于 docx_set_table_cell 定位单元格。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".docx")
        text = docx_to_md(Document(str(p)))
        return text if text else "（文档为空）"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="docx_append",
    annotations={
        "title": "追加 Word 内容",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def docx_append(params: DocxAppendInput) -> str:
    """向已有 .docx 文末追加 Markdown 内容（不改动已有内容）。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".docx")
        doc = Document(str(p))
        stats = md_to_docx(doc, params.content)
        doc.save(str(p))
        total = stats["paragraphs"] + stats["headings"] + stats["list_items"]
        return f"已追加到 {p.name}（新增 {total} 个段落/标题/列表项，{stats['tables']} 个表格）"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="docx_replace_text",
    annotations={
        "title": "查找替换 Word 文本",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def docx_replace_text(params: DocxReplaceInput) -> str:
    """在 .docx 正文与表格（含嵌套表格）中查找并替换所有匹配项。

    范围说明：不含页眉页脚；超链接内的文字不会被改动（会在结果中报告跳过数）。
    注意：当匹配文本跨越多个格式片段时，该段落的行内格式（加粗等）会被拉平。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".docx")
        doc = Document(str(p))
        count = 0
        skipped = 0
        seen_tc: set[int] = set()
        paragraphs = list(doc.paragraphs) + list(_walk_table_paragraphs(doc.tables, seen_tc))
        for para in paragraphs:
            replaced, missed = _replace_in_paragraph(para, params.find, params.replace)
            count += replaced
            skipped += missed
        if count == 0 and skipped == 0:
            return f"未找到 “{params.find}”，文件未改动。可先用 docx_read 查看实际文本。"
        if count:
            doc.save(str(p))
        note = f"；另有 {skipped} 处位于超链接内，为避免损坏链接未改动" if skipped else ""
        return f"已在 {p.name} 中替换 {count} 处{note}"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="docx_set_table_cell",
    annotations={
        "title": "写入 Word 表格单元格",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def docx_set_table_cell(params: DocxSetTableCellInput) -> str:
    """向 .docx 中指定表格的指定单元格写入文本（覆盖原内容）——用于填表。

    先用 docx_read 查看 [表格 N] 索引和行列结构，再逐格填写。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".docx")
        doc = Document(str(p))
        if not doc.tables:
            return "Error: 该文档没有表格。可先用 docx_create/docx_append 以 Markdown 表格语法创建。"
        if params.table_index >= len(doc.tables):
            return f"Error: 表格索引超界：文档只有 {len(doc.tables)} 个表格（索引 0-{len(doc.tables) - 1}）"
        table = doc.tables[params.table_index]
        if params.row >= len(table.rows) or params.col >= len(table.columns):
            return (
                f"Error: 单元格超界：[表格 {params.table_index}] 为 "
                f"{len(table.rows)}×{len(table.columns)}（行×列，0 起）"
            )
        # 合并单元格保护：延伸位与主格共享同一底层 tc，向延伸位写会覆盖主格、
        # 毁掉整个合并区的内容。只允许写主格（该 tc 首次出现的网格位置）。
        target = table.cell(params.row, params.col)
        master_pos = None
        for r in range(len(table.rows)):
            for c in range(len(table.columns)):
                if table.cell(r, c)._tc is target._tc:
                    master_pos = (r, c)
                    break
            if master_pos:
                break
        if master_pos != (params.row, params.col):
            preview = target.text.strip().replace("\n", " ")[:60]
            return (
                f"Error: ({params.row},{params.col}) 是合并单元格的延伸位（docx_read 里显示为«合并»），"
                f"直接写入会毁掉整个合并区。主格在 {master_pos}，当前内容：“{preview}…”。"
                f"若只是填空（如把 ____ 填上值），请改用 docx_replace_text 精准替换，不要覆盖整格。"
            )
        old_text = target.text.strip()
        if len(old_text) > 60 and params.text.strip() not in old_text:
            return (
                f"Error: 该格现有内容较长（{len(old_text)} 字，以“{old_text[:40]}…”开头），"
                f"整格覆盖很可能误删模板内容。若只需填空，请用 docx_replace_text 替换其中的空位文本；"
                f"确要整格覆盖，请先 docx_replace_text 把原文全文替换为新文。"
            )
        target.text = params.text
        doc.save(str(p))
        return f"已写入 {p.name} [表格 {params.table_index}] ({params.row},{params.col})"
    except Exception as e:
        return fail(e)
