"""PowerPoint (.pptx) 工具."""

from __future__ import annotations

from typing import Optional

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.oxml import parse_xml
from pptx.oxml.ns import nsmap, qn
from pptx.util import Inches, Pt
from pydantic import BaseModel, ConfigDict, Field

from .app import fail, mcp, prepare_output, resolve_path

_BULLET_HELP = (
    "每条要点一个字符串；行首每 2 个空格表示缩进一级，如 \"  子要点\"。"
    "要点为空列表时该页为纯标题页"
)


class SlideSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(..., description="幻灯片标题")
    bullets: list[str] = Field(default_factory=list, description=_BULLET_HELP)
    notes: Optional[str] = Field(default=None, description="演讲者备注（可选）")


class PptxCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description="输出 .pptx 的绝对路径")
    slides: list[SlideSpec] = Field(..., min_length=1, description="幻灯片列表，按顺序生成")
    subtitle: Optional[str] = Field(
        default=None, description="封面副标题（可选；第一页会作为封面页，副标题显示在标题下方）"
    )
    overwrite: bool = Field(default=False, description="目标文件已存在时是否覆盖")


class PptxPathInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")


class PptxAddSlideInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description="要追加幻灯片的 .pptx 绝对路径")
    title: str = Field(..., description="幻灯片标题")
    bullets: list[str] = Field(default_factory=list, description=_BULLET_HELP)
    notes: Optional[str] = Field(default=None, description="演讲者备注（可选）")


class PptxReplaceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    find: str = Field(..., min_length=1, description="要查找的文本（区分大小写）")
    replace: str = Field(..., description="替换为的文本（可为空字符串=删除）")


class PptxSetSlideInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    slide_index: int = Field(..., ge=0, description="要改写的页码（0 起；先用 pptx_read 查看）")
    title: Optional[str] = Field(default=None, description="新标题（省略=保持原标题）")
    bullets: Optional[list[str]] = Field(default=None, description="新正文要点，整体替换原正文（省略=保持原正文）")


class PptxDeleteSlideInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    slide_index: int = Field(..., ge=0, description="要删除的页码（0 起；先用 pptx_read 确认）")


def _open_pptx(p) -> Presentation:
    try:
        return Presentation(str(p))
    except Exception as e:
        raise ValueError(f"{p.name} 不是有效的 .pptx 文件（可能已损坏或不是 PowerPoint 格式）") from e


def _clean_bullet(bullet: str) -> tuple[int, str]:
    """返回 (缩进级别, 去掉 '- '/'* ' 前缀的文本)。每 2 个前导空格升一级，上限 8."""
    stripped = bullet.lstrip(" ")
    level = min((len(bullet) - len(stripped)) // 2, 8)
    text = stripped[2:] if stripped.startswith(("- ", "* ")) else stripped
    return level, text


def _auto_font_size(bullets: list[str]) -> int:
    """按内容量选正文字号，防止文字溢出版面."""
    n = len(bullets)
    total = sum(len(b) for b in bullets)
    if n <= 5 and total <= 220:
        return 20
    if n <= 7 and total <= 380:
        return 17
    if n <= 10 and total <= 560:
        return 14
    return 12


def _fill_bullets(slide, bullets: list[str]) -> None:
    body = None
    for placeholder in slide.placeholders:
        if placeholder.placeholder_format.idx == 1:
            body = placeholder
            break
    if body is None or not bullets:
        return
    tf = body.text_frame
    tf.word_wrap = True
    size = _auto_font_size(bullets)
    for i, bullet in enumerate(bullets):
        level, text = _clean_bullet(bullet)
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = text
        para.level = level
        for run in para.runs:
            run.font.size = Pt(max(size - level, 11))


def _add_content_slide(prs: Presentation, title: str, bullets: list[str], notes: str | None) -> None:
    layout = prs.slide_layouts[1] if bullets else prs.slide_layouts[5]
    slide = prs.slides.add_slide(layout)
    if slide.shapes.title is not None:
        slide.shapes.title.text = title
    _fill_bullets(slide, bullets)
    if notes:
        slide.notes_slide.notes_text_frame.text = notes


@mcp.tool(
    name="pptx_create",
    annotations={
        "title": "创建 PPT 演示文稿",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pptx_create(params: PptxCreateInput) -> str:
    """创建新的 PowerPoint (.pptx，16:9)。第一页自动作为封面页，其余为标题+要点页。

    适用：汇报、总结、方案陈述等。生成后可用 office_convert 转 PDF。
    """
    try:
        out = prepare_output(params.path, params.overwrite, expect_suffix=".pptx")
        prs = Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)

        cover_spec = params.slides[0]
        cover = prs.slides.add_slide(prs.slide_layouts[0])
        if cover.shapes.title is not None:
            cover.shapes.title.text = cover_spec.title
        # 副标题与封面要点都保留：副标题在上，要点逐行跟在后面（不再静默丢弃任何内容）
        subtitle_lines = ([params.subtitle] if params.subtitle else []) + [
            _clean_bullet(b)[1] for b in cover_spec.bullets
        ]
        for placeholder in cover.placeholders:
            if placeholder.placeholder_format.idx == 1:
                placeholder.text = "\n".join(subtitle_lines)
                # 封面副标题防溢出：按行数缩字号
                tf = placeholder.text_frame
                tf.word_wrap = True
                sub_size = 22 if len(subtitle_lines) <= 3 else 17 if len(subtitle_lines) <= 6 else 14
                for para in tf.paragraphs:
                    for run in para.runs:
                        run.font.size = Pt(sub_size)
                break
        if cover_spec.notes:
            cover.notes_slide.notes_text_frame.text = cover_spec.notes

        for spec in params.slides[1:]:
            _add_content_slide(prs, spec.title, spec.bullets, spec.notes)
        prs.save(str(out))
        return f"已创建 {out}（共 {len(params.slides)} 页，16:9）"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pptx_read",
    annotations={
        "title": "读取 PPT 大纲",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def pptx_read(params: PptxPathInput) -> str:
    """读取 .pptx 的文字大纲：每页的标题、正文要点和演讲者备注。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        lines: list[str] = [f"{p.name}：共 {len(prs.slides)} 页\n"]
        for i, slide in enumerate(prs.slides, start=1):
            title_shape = slide.shapes.title
            title = title_shape.text if title_shape is not None else "（无标题）"
            # 注意用底层 XML 元素判等：slide.shapes.title 每次访问返回新包装对象，is 恒为 False
            title_el = title_shape._element if title_shape is not None else None
            lines.append(f"## 第 {i} 页：{title}")
            for shape in slide.shapes:
                if not shape.has_text_frame or shape._element is title_el:
                    continue
                for para in shape.text_frame.paragraphs:
                    text = para.text.strip()
                    if text:
                        lines.append(f"{'  ' * para.level}- {text}")
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    lines.append(f"  （备注：{notes}）")
            lines.append("")
        return "\n".join(lines).strip()
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pptx_add_slide",
    annotations={
        "title": "追加 PPT 幻灯片",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pptx_add_slide(params: PptxAddSlideInput) -> str:
    """向已有 .pptx 末尾追加一页（标题+要点，可带备注）。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        _add_content_slide(prs, params.title, params.bullets, params.notes)
        prs.save(str(p))
        return f"已在 {p.name} 追加第 {len(prs.slides)} 页：{params.title}"
    except Exception as e:
        return fail(e)


def _iter_text_frames(slide):
    """遍历一页里所有文本框（含标题、正文、普通文本框）与表格单元格的 text_frame."""
    for shape in slide.shapes:
        if shape.has_text_frame:
            yield shape.text_frame
        if getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                for cell in row.cells:
                    yield cell.text_frame


def _replace_in_text_frame(tf, find: str, replace: str) -> int:
    """在 text_frame 中替换。优先逐 run 替换（保格式）；跨 run 匹配时拉平该段格式."""
    count = 0
    for para in tf.paragraphs:
        hit_in_run = False
        for run in para.runs:
            if find in run.text:
                count += run.text.count(find)
                run.text = run.text.replace(find, replace)
                hit_in_run = True
        if not hit_in_run:
            joined = "".join(run.text for run in para.runs)
            if find in joined and para.runs:
                count += joined.count(find)
                para.runs[0].text = joined.replace(find, replace)
                for run in para.runs[1:]:
                    run.text = ""
    return count


@mcp.tool(
    name="pptx_replace_text",
    annotations={
        "title": "查找替换 PPT 文本",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pptx_replace_text(params: PptxReplaceInput) -> str:
    """在 .pptx 所有页的标题、正文、文本框和表格中查找替换文本。

    匹配整体落在同一格式片段内时保留原格式；跨片段匹配时该段行内格式会被拉平。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        count = 0
        for slide in prs.slides:
            for tf in _iter_text_frames(slide):
                count += _replace_in_text_frame(tf, params.find, params.replace)
        if count == 0:
            return f"未找到 “{params.find}”，文件未改动。可先用 pptx_read 查看实际文本。"
        prs.save(str(p))
        return f"已在 {p.name} 中替换 {count} 处"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pptx_set_slide",
    annotations={
        "title": "改写 PPT 指定页",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def pptx_set_slide(params: PptxSetSlideInput) -> str:
    """改写指定页的标题和/或正文要点（正文为整体替换）。只改局部文字请用 pptx_replace_text。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        if params.slide_index >= len(prs.slides):
            return f"Error: 页码超界：共 {len(prs.slides)} 页（索引 0-{len(prs.slides) - 1}）"
        slide = prs.slides[params.slide_index]
        changed = []
        if params.title is not None:
            if slide.shapes.title is None:
                return "Error: 该页没有标题占位符，无法设置标题。可用 pptx_replace_text 修改现有文字。"
            slide.shapes.title.text = params.title
            changed.append("标题")
        if params.bullets is not None:
            body = None
            for placeholder in slide.placeholders:
                if placeholder.placeholder_format.idx == 1:
                    body = placeholder
                    break
            if body is None:
                return "Error: 该页没有正文占位符，无法整体替换正文。可用 pptx_replace_text 修改现有文字。"
            tf = body.text_frame
            tf.clear()
            for i, bullet in enumerate(params.bullets):
                level, text = _clean_bullet(bullet)
                para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                para.text = text
                para.level = level
            changed.append(f"正文（{len(params.bullets)} 条）")
        if not changed:
            return "Error: title 和 bullets 至少提供一个"
        prs.save(str(p))
        return f"已改写 {p.name} 第 {params.slide_index + 1} 页的" + "、".join(changed)
    except Exception as e:
        return fail(e)


# ---------- 美化与图形套件（M20）：坐标一律用画布百分比（0-100） ----------

_THEMES = {
    "深蓝科技": {"bg": "0E1730", "title": "FFFFFF", "body": "C9D4E8", "accent": "4B7BFF"},
    "清爽浅色": {"bg": "F7F8FB", "title": "1F2430", "body": "3A4356", "accent": "3B6CF0"},
    "墨绿商务": {"bg": "0F241E", "title": "F2F7F4", "body": "BFD4CB", "accent": "35C28F"},
    "暖阳米白": {"bg": "FBF6EE", "title": "3A2E20", "body": "5C4F3D", "accent": "E8843C"},
    "紫罗兰": {"bg": "181030", "title": "F4F0FF", "body": "CBC0E8", "accent": "9B6BFF"},
}

_SHAPES = {
    "rect": MSO_SHAPE.RECTANGLE, "rounded_rect": MSO_SHAPE.ROUNDED_RECTANGLE,
    "oval": MSO_SHAPE.OVAL, "diamond": MSO_SHAPE.DIAMOND, "hexagon": MSO_SHAPE.HEXAGON,
    "right_arrow": MSO_SHAPE.RIGHT_ARROW, "left_arrow": MSO_SHAPE.LEFT_ARROW,
    "up_arrow": MSO_SHAPE.UP_ARROW, "down_arrow": MSO_SHAPE.DOWN_ARROW,
    "chevron": MSO_SHAPE.CHEVRON, "star": MSO_SHAPE.STAR_5_POINT,
    "callout": MSO_SHAPE.ROUNDED_RECTANGULAR_CALLOUT,
}


def _rgb(hex_str: str) -> RGBColor:
    return RGBColor.from_string(hex_str.lstrip("#").upper())


def _pct(v: float, total: int) -> int:
    return int(total * v / 100)


def _get_slide(prs: Presentation, index: int):
    if index >= len(prs.slides):
        raise ValueError(f"页码超界：共 {len(prs.slides)} 页（索引 0-{len(prs.slides) - 1}）")
    return prs.slides[index]


def _style_text_box(shape, text: str, font_size: int, color: str, bold: bool = False) -> None:
    tf = shape.text_frame
    tf.word_wrap = True
    tf.text = text
    for para in tf.paragraphs:
        para.alignment = 2  # PP_ALIGN.CENTER
        for run in para.runs:
            run.font.size = Pt(font_size)
            run.font.color.rgb = _rgb(color)
            run.font.bold = bold


def _add_arrow_connector(slide, x1: int, y1: int, x2: int, y2: int, color: str, width_pt: float = 2.2):
    conn = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x1, y1, x2, y2)
    conn.line.color.rgb = _rgb(color)
    conn.line.width = Pt(width_pt)
    ln = conn.line._get_or_add_ln()  # noqa: SLF001 — python-pptx 未暴露箭头，落到 XML
    tail = ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})
    ln.append(tail)


class PptxStyleDeckInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    preset: str = Field(default="深蓝科技", description=f"主题预设：{'/'.join(_THEMES)}；或传 custom 并给出各颜色")
    bg: Optional[str] = Field(default=None, description="自定义背景色 HEX（preset=custom 时用）")
    title_color: Optional[str] = Field(default=None, description="自定义标题色 HEX")
    body_color: Optional[str] = Field(default=None, description="自定义正文色 HEX")
    accent: Optional[str] = Field(default=None, description="自定义强调色 HEX")


@mcp.tool(
    name="pptx_style_deck",
    annotations={
        "title": "一键美化 PPT 主题",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def pptx_style_deck(params: PptxStyleDeckInput) -> str:
    """整套应用主题：全部页面的背景色、标题/正文颜色，非封面页标题下加强调色条。

    预设：深蓝科技 / 清爽浅色 / 墨绿商务 / 暖阳米白 / 紫罗兰；也可 preset=custom 自定义颜色。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        theme = dict(_THEMES.get(params.preset, _THEMES["深蓝科技"]))
        for key, val in (("bg", params.bg), ("title", params.title_color),
                         ("body", params.body_color), ("accent", params.accent)):
            if val:
                theme[key] = val.lstrip("#")
        prs = _open_pptx(p)
        sw, sh = prs.slide_width, prs.slide_height
        for i, slide in enumerate(prs.slides):
            slide.background.fill.solid()
            slide.background.fill.fore_color.rgb = _rgb(theme["bg"])
            title_el = slide.shapes.title._element if slide.shapes.title is not None else None
            for shape in slide.shapes:
                if not shape.has_text_frame:
                    continue
                is_title = shape._element is title_el
                for para in shape.text_frame.paragraphs:
                    for run in para.runs:
                        run.font.color.rgb = _rgb(theme["title"] if is_title else theme["body"])
                        if is_title:
                            run.font.bold = True
            # 非封面页：标题下加一条强调色短条
            if i > 0 and title_el is not None:
                bar = slide.shapes.add_shape(
                    MSO_SHAPE.ROUNDED_RECTANGLE,
                    _pct(6, sw), _pct(21, sh), _pct(9, sw), _pct(1.2, sh))
                bar.fill.solid()
                bar.fill.fore_color.rgb = _rgb(theme["accent"])
                bar.line.fill.background()
        prs.save(str(p))
        return f"已为 {p.name} 应用主题「{params.preset}」（{len(prs.slides)} 页：背景/标题/正文/强调条）"
    except Exception as e:
        return fail(e)


class PptxAddShapeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    slide_index: int = Field(..., ge=0, description="页码（0 起）")
    shape: str = Field(..., description=f"形状：{'/'.join(_SHAPES)}")
    x: float = Field(..., ge=0, le=100, description="左上角 X（画布宽度百分比 0-100）")
    y: float = Field(..., ge=0, le=100, description="左上角 Y（画布高度百分比）")
    w: float = Field(..., gt=0, le=100, description="宽（百分比）")
    h: float = Field(..., gt=0, le=100, description="高（百分比）")
    text: str = Field(default="", description="形状内文字（可空）")
    fill: str = Field(default="4B7BFF", description="填充色 HEX")
    line: str = Field(default="none", description="边框色 HEX，none=无边框")
    font_size: int = Field(default=14, ge=8, le=60)
    font_color: str = Field(default="FFFFFF")


@mcp.tool(
    name="pptx_add_shape",
    annotations={
        "title": "PPT 添加形状",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pptx_add_shape(params: PptxAddShapeInput) -> str:
    """在指定页添加一个形状（矩形/圆/菱形/箭头/星形等），可带文字。坐标用画布百分比。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        if params.shape not in _SHAPES:
            return f"Error: 未知形状 {params.shape}。可选：{'/'.join(_SHAPES)}"
        prs = _open_pptx(p)
        slide = _get_slide(prs, params.slide_index)
        sw, sh = prs.slide_width, prs.slide_height
        shape = slide.shapes.add_shape(
            _SHAPES[params.shape],
            _pct(params.x, sw), _pct(params.y, sh), _pct(params.w, sw), _pct(params.h, sh))
        shape.fill.solid()
        shape.fill.fore_color.rgb = _rgb(params.fill)
        if params.line.lower() == "none":
            shape.line.fill.background()
        else:
            shape.line.color.rgb = _rgb(params.line)
        if params.text:
            _style_text_box(shape, params.text, params.font_size, params.font_color)
        prs.save(str(p))
        return f"已在第 {params.slide_index + 1} 页添加 {params.shape}（{params.x:.0f}%,{params.y:.0f}%）"
    except Exception as e:
        return fail(e)


class PptxFlowchartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    slide_index: int = Field(..., ge=0, description="页码（0 起）")
    steps: list[str] = Field(..., min_length=2, max_length=8, description="流程步骤文字，2-8 步")
    direction: str = Field(default="horizontal", description="horizontal=横向 / vertical=纵向")
    center: float = Field(default=55, ge=10, le=95, description="流程带中心位置（横向=Y%，纵向=X%）")
    box_fill: str = Field(default="4B7BFF", description="步骤框填充色 HEX")
    text_color: str = Field(default="FFFFFF")
    arrow_color: str = Field(default="8FA8E8", description="箭头颜色 HEX")


@mcp.tool(
    name="pptx_add_flowchart",
    annotations={
        "title": "PPT 添加流程图",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pptx_add_flowchart(params: PptxFlowchartInput) -> str:
    """在指定页自动排版一条流程图（圆角步骤框 + 箭头连接），只需给步骤文字。

    横向适合 2-5 步；步骤多或文字长用 vertical。自动均分布局与缩放字号。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        slide = _get_slide(prs, params.slide_index)
        sw, sh = prs.slide_width, prs.slide_height
        n = len(params.steps)
        font = 15 if max(len(s) for s in params.steps) <= 8 else 12
        boxes = []
        if params.direction == "vertical":
            gap, span = 3.5, 86.0
            box_h = (span - gap * (n - 1)) / n
            box_w, x = 34.0, params.center - 17.0
            for i, _ in enumerate(params.steps):
                y = 7.0 + i * (box_h + gap)
                boxes.append((x, y, box_w, box_h))
        else:
            gap, span = 3.0, 84.0
            box_w = (span - gap * (n - 1)) / n
            box_h, y = 15.0, params.center - 7.5
            for i, _ in enumerate(params.steps):
                x = 8.0 + i * (box_w + gap)
                boxes.append((x, y, box_w, box_h))
        for (x, y, w, h), text in zip(boxes, params.steps):
            shape = slide.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE, _pct(x, sw), _pct(y, sh), _pct(w, sw), _pct(h, sh))
            shape.fill.solid()
            shape.fill.fore_color.rgb = _rgb(params.box_fill)
            shape.line.fill.background()
            shape.shadow.inherit = False
            _style_text_box(shape, text, font, params.text_color, bold=True)
        for i in range(n - 1):
            x1, y1, w1, h1 = boxes[i]
            x2, y2, _, _ = boxes[i + 1]
            if params.direction == "vertical":
                _add_arrow_connector(slide, _pct(x1 + w1 / 2, sw), _pct(y1 + h1, sh),
                                     _pct(x2 + w1 / 2, sw), _pct(y2, sh), params.arrow_color)
            else:
                _add_arrow_connector(slide, _pct(x1 + w1, sw), _pct(y1 + h1 / 2, sh),
                                     _pct(x2, sw), _pct(y2 + h1 / 2, sh), params.arrow_color)
        prs.save(str(p))
        return f"已在第 {params.slide_index + 1} 页生成 {n} 步{('纵' if params.direction == 'vertical' else '横')}向流程图"
    except Exception as e:
        return fail(e)


class PptxChartInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    slide_index: int = Field(..., ge=0, description="页码（0 起）")
    chart_type: str = Field(default="column", description="column=柱状 / bar=条形 / line=折线 / pie=饼图 / doughnut=环形")
    categories: list[str] = Field(..., min_length=1, description="类别（X 轴/扇区标签）")
    series: dict[str, list[float]] = Field(..., description="数据系列：{系列名: [数值...]}，数值个数须与类别一致")
    x: float = Field(default=16, ge=0, le=100)
    y: float = Field(default=28, ge=0, le=100)
    w: float = Field(default=68, gt=0, le=100)
    h: float = Field(default=58, gt=0, le=100)
    title: str = Field(default="", description="图表标题（可空）")


@mcp.tool(
    name="pptx_add_chart",
    annotations={
        "title": "PPT 添加图表",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pptx_add_chart(params: PptxChartInput) -> str:
    """在指定页插入原生可编辑图表（柱状/条形/折线/饼图/环形），数据直接给即可。"""
    try:
        from pptx.chart.data import CategoryChartData
        from pptx.enum.chart import XL_CHART_TYPE

        types = {"column": XL_CHART_TYPE.COLUMN_CLUSTERED, "bar": XL_CHART_TYPE.BAR_CLUSTERED,
                 "line": XL_CHART_TYPE.LINE, "pie": XL_CHART_TYPE.PIE,
                 "doughnut": XL_CHART_TYPE.DOUGHNUT}
        if params.chart_type not in types:
            return f"Error: 未知图表类型 {params.chart_type}。可选：{'/'.join(types)}"
        for name, vals in params.series.items():
            if len(vals) != len(params.categories):
                return f"Error: 系列“{name}”有 {len(vals)} 个数值，但类别有 {len(params.categories)} 个"
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        slide = _get_slide(prs, params.slide_index)
        sw, sh = prs.slide_width, prs.slide_height
        data = CategoryChartData()
        data.categories = params.categories
        for name, vals in params.series.items():
            data.add_series(name, vals)
        gframe = slide.shapes.add_chart(
            types[params.chart_type],
            _pct(params.x, sw), _pct(params.y, sh), _pct(params.w, sw), _pct(params.h, sh), data)
        chart = gframe.chart
        chart.has_legend = len(params.series) > 1 or params.chart_type in ("pie", "doughnut")
        if chart.has_legend:
            chart.legend.include_in_layout = False
        if params.title:
            chart.has_title = True
            chart.chart_title.text_frame.text = params.title
        prs.save(str(p))
        return f"已在第 {params.slide_index + 1} 页插入{params.chart_type}图表（{len(params.series)} 系列 × {len(params.categories)} 类别）"
    except Exception as e:
        return fail(e)


class PptxAddImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    slide_index: int = Field(..., ge=0, description="页码（0 起）")
    image_path: str = Field(..., description="图片文件绝对路径（png/jpg）")
    x: float = Field(default=60, ge=0, le=100)
    y: float = Field(default=25, ge=0, le=100)
    w: float = Field(default=32, gt=0, le=100, description="宽（百分比），高按图片比例自动")


@mcp.tool(
    name="pptx_add_image",
    annotations={
        "title": "PPT 插入图片",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def pptx_add_image(params: PptxAddImageInput) -> str:
    """向指定页插入图片，宽度按画布百分比给定，高度按图片比例自动。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        img = resolve_path(params.image_path, must_exist=True)
        prs = _open_pptx(p)
        slide = _get_slide(prs, params.slide_index)
        sw, sh = prs.slide_width, prs.slide_height
        slide.shapes.add_picture(str(img), _pct(params.x, sw), _pct(params.y, sh), width=_pct(params.w, sw))
        prs.save(str(p))
        return f"已在第 {params.slide_index + 1} 页插入图片 {img.name}"
    except Exception as e:
        return fail(e)


# ---------- 页面切换动效（M31）：往 slide XML 注入 <p:transition> ----------

_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
# 每种切换的内层元素（dir 支持方向的会用 {dir} 占位）
_TRANSITIONS = {
    "fade": "<p:fade/>",
    "push": '<p:push dir="{dir}"/>',
    "wipe": '<p:wipe dir="{dir}"/>',
    "cover": '<p:cover dir="{dir}"/>',
    "cut": "<p:cut/>",
    "split": '<p:split orient="horz" dir="out"/>',
    "random": "<p:random/>",
    "dissolve": "<p:dissolve/>",
    "circle": "<p:circle/>",
    "wedge": "<p:wedge/>",
}
_DIR_MAP = {"left": "l", "right": "r", "up": "u", "down": "d", "l": "l", "r": "r", "u": "u", "d": "d"}


class PptxTransitionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".pptx 文件的绝对路径")
    effect: str = Field(default="fade", description=f"切换效果：{'/'.join(_TRANSITIONS)}")
    speed: str = Field(default="med", description="速度：slow / med / fast")
    direction: str = Field(default="left", description="方向（push/wipe/cover 用）：left/right/up/down")
    slide_index: Optional[int] = Field(default=None, description="只给某页加（0 起）；省略=全部页")


@mcp.tool(
    name="pptx_add_transitions",
    annotations={
        "title": "PPT 添加页面切换动效",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def pptx_add_transitions(params: PptxTransitionInput) -> str:
    """给幻灯片添加翻页切换动效（淡入/推移/擦除/覆盖等）。默认全套页面统一应用。

    注意：这是"页面之间的切换"动画；元素逐个入场的动画本工具不支持。
    """
    try:
        if params.effect not in _TRANSITIONS:
            return f"Error: 未知效果 {params.effect}。可选：{'/'.join(_TRANSITIONS)}"
        if params.speed not in ("slow", "med", "fast"):
            return f"Error: speed 只能是 slow/med/fast"
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        d = _DIR_MAP.get(params.direction.lower(), "l")
        inner = _TRANSITIONS[params.effect].format(dir=d)
        xml = f'<p:transition xmlns:p="{_P}" spd="{params.speed}">{inner}</p:transition>'

        slides = list(prs.slides)
        if params.slide_index is not None:
            if params.slide_index >= len(slides):
                return f"Error: 页码超界：共 {len(slides)} 页"
            slides = [slides[params.slide_index]]
        n = 0
        for slide in slides:
            sld = slide._element  # noqa: SLF001 — CT_Slide 元素
            for old in sld.findall(qn("p:transition")):
                sld.remove(old)
            trans = parse_xml(xml)
            # 架构顺序：cSld, clrMapOvr, transition, timing —— 插到 timing 前，否则追加
            timing = sld.find(qn("p:timing"))
            if timing is not None:
                timing.addprevious(trans)
            else:
                sld.append(trans)
            n += 1
        prs.save(str(p))
        scope = f"第 {params.slide_index + 1} 页" if params.slide_index is not None else f"全部 {n} 页"
        return f"已为 {p.name} 的{scope}添加「{params.effect}」切换动效（速度 {params.speed}）"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="pptx_delete_slide",
    annotations={
        "title": "删除 PPT 指定页",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def pptx_delete_slide(params: PptxDeleteSlideInput) -> str:
    """删除指定页（0 起）。python-pptx 无官方删页 API，走底层 XML，已含关系清理。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".pptx")
        prs = _open_pptx(p)
        if params.slide_index >= len(prs.slides):
            return f"Error: 页码超界：共 {len(prs.slides)} 页（索引 0-{len(prs.slides) - 1}）"
        title_shape = prs.slides[params.slide_index].shapes.title
        title = title_shape.text if title_shape is not None else "（无标题）"
        sld_ids = prs.slides._sldIdLst  # noqa: SLF001
        entry = list(sld_ids)[params.slide_index]
        rid = entry.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
        prs.part.drop_rel(rid)
        sld_ids.remove(entry)
        prs.save(str(p))
        return f"已删除 {p.name} 第 {params.slide_index + 1} 页（{title}），剩余 {len(prs.slides)} 页"
    except Exception as e:
        return fail(e)
