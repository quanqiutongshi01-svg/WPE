"""DeepSeek AI 后端：OpenAI 兼容 function-calling 循环，直接调用 office-mcp 工具函数。

与 Claude 后端（驱动本机 claude CLI + MCP）不同，这里在服务端跑一个轻量代理循环：
DeepSeek 返回 tool_calls → 本地执行对应工具 → 结果回传 → 直到给出最终答复。
多轮会话保存在内存（进程生命周期内有效）。API Key 存 ~/.wpe/settings.json。
"""

from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from pathlib import Path

import httpx

from .. import convert_tools as C
from .. import docx_tools as D
from .. import pdf_tools as PDF
from .. import pptx_tools as P
from .. import web_tools as W
from .. import xlsx_tools as X
from .x2t_native import find_x2t, run_x2t_xml

DEEPSEEK_URL = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-chat"
MAX_ROUNDS = 25          # 单次任务最多工具轮数
REQUEST_TIMEOUT = 120.0  # 单次 API 请求超时（秒）
MAX_SESSIONS = 40        # 内存里最多保留的会话数

_SESSIONS: dict[str, list] = {}

_SYSTEM = """你是 WPE（免费办公套件）内置的 AI 助手，通过工具直接读写用户的 Word/Excel/PPT/PDF 文档。

规则：
- 所有 path 参数用绝对路径。用户消息里会给出"当前文档"路径，没特别说明时就操作它。
- 修改文档前先用对应的 read 工具了解现状（填表格先 docx_read 看 [表格 N] 索引和行列）。
- **填空优先用 docx_replace_text**：表格里"____日"、"（企业名称：__________）"这类模板空位，
  用替换把空位换成值（如 "____日"→"17日"），绝不要用 docx_set_table_cell 整格覆盖——
  医院/政府表格大量使用合并单元格和长模板文本，整格覆盖会毁内容。
  docx_set_table_cell 只用于往**空格子**里填独立的值；遇到«合并»标记的位置不要写。
- 每次修改后用 read 工具复核改动处，确认没有误伤再汇报完成。
- 老格式 .doc/.xls/.ppt 可以直接传给工具。读取用的是内部临时转换，不产生任何新文件，
  不要向用户提转换的事。只有**写入**会在同目录生成同名新格式文件（如 .doc → .docx）
  并在新文件上修改（原文件不动）——工具结果里出现这种提示时才告知用户新文件路径，
  WPE 会自动打开它。
- 完成后用一两句话汇报做了什么；不要把整篇文档内容贴回来。
- **翻译任务**：先 read 原文，再用 docx_create 生成译文副本（原文件名加"_译文"后缀，
  存同目录），保持标题/列表/表格结构，绝不覆盖原文。长文档分段处理，逐段完整翻译。
- **PPT 美化流程**：①pptx_style_deck 一键定主题（选一个预设即可）；②要点多的页面
  精简文字（每页 ≤6 条、每条 ≤20 字，多余内容拆页或放备注）；③流程/步骤类内容用
  pptx_add_flowchart（新开一页只放标题+流程图，效果最好）；④数据用 pptx_add_chart；
  ⑤强调元素用 pptx_add_shape；⑥做完可用 pptx_add_transitions 给全套页面加翻页切换动效（如 fade/push）。图形坐标都是画布百分比（0-100）。
- 需要实时资料/数据时用 web_search 搜索、web_read 抓正文，写进文档要注明来源；
  没查到的不要编造。文案/翻译类任务尽管发挥。用中文回复。"""

# ---- 老格式透明处理：.doc/.xls/.ppt 自动经 x2t 转成新格式再操作 ----

LEGACY_MAP = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
# 只读工具：转到临时文件上读，无任何副作用
_READ_TOOLS = {"docx_read", "xlsx_read", "xlsx_list_sheets", "pptx_read"}


async def _x2t_convert(src: Path, dst: Path) -> bool:
    """src → bin → dst 两步转换（与解密管线同套路，x2t 原生，毫秒级）."""
    x2t = find_x2t()
    if x2t is None:
        return False
    work = Path(tempfile.mkdtemp(prefix="wpe-ai-conv-"))
    try:
        mid = work / "mid.bin"
        if await run_x2t_xml(x2t, src, mid, work) != 0 or not mid.exists():
            return False
        if await run_x2t_xml(x2t, mid, dst, work) != 0:
            return False
        return dst.exists()
    finally:
        shutil.rmtree(work, ignore_errors=True)

# ---- 工具定义（OpenAI function 格式）与本地分发 ----

def _t(name: str, desc: str, props: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": desc,
            "parameters": {"type": "object", "properties": props, "required": required},
        },
    }


_PATH = {"type": "string", "description": "文件绝对路径"}
_STR = {"type": "string"}
_INT = {"type": "integer"}
_ROWS = {"type": "array", "items": {"type": "array", "items": {}},
         "description": "二维数组，每行一个数组；'=' 开头的字符串按公式写入"}

TOOLS = [
    _t("docx_read", "读取 Word 文档，输出 Markdown（表格带 [表格 N] 索引）", {"path": _PATH}, ["path"]),
    _t("docx_create", "用 Markdown 创建新 Word 文档（支持标题/列表/表格语法）",
       {"path": _PATH, "content": {"type": "string", "description": "Markdown 内容"},
        "overwrite": {"type": "boolean", "default": False}}, ["path", "content"]),
    _t("docx_append", "向已有 Word 文档末尾追加 Markdown 内容",
       {"path": _PATH, "content": _STR}, ["path", "content"]),
    _t("docx_replace_text", "在 Word 正文与表格中查找替换所有匹配文本",
       {"path": _PATH, "find": _STR, "replace": _STR}, ["path", "find", "replace"]),
    _t("docx_set_table_cell", "向 Word 表格的空单元格写入文本（覆盖整格！填模板空位请改用 docx_replace_text；索引 0 起；«合并»位置禁写）",
       {"path": _PATH, "table_index": _INT, "row": _INT, "col": _INT, "text": _STR},
       ["path", "table_index", "row", "col", "text"]),
    _t("xlsx_list_sheets", "列出 Excel 工作表名", {"path": _PATH}, ["path"]),
    _t("xlsx_read", "读取 Excel 区域内容",
       {"path": _PATH, "sheet": {"type": "string", "description": "工作表名，省略=第一个"},
        "cell_range": {"type": "string", "description": "如 A1:D20，省略=全部"},
        "max_rows": {"type": "integer", "default": 60}}, ["path"]),
    _t("xlsx_write", "向 Excel 写入二维数组数据（从 start_cell 起覆盖）",
       {"path": _PATH, "sheet": _STR, "start_cell": {"type": "string", "default": "A1"},
        "rows": _ROWS}, ["path", "sheet", "rows"]),
    _t("xlsx_create", "创建新 Excel：sheets 为 {表名: 二维数组}",
       {"path": _PATH,
        "sheets": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "array", "items": {}}}},
        "overwrite": {"type": "boolean", "default": False}}, ["path", "sheets"]),
    _t("pptx_read", "读取 PPT 大纲（每页标题与要点）", {"path": _PATH}, ["path"]),
    _t("pptx_create", "创建新 PPT（16:9）：slides 为 [{title, bullets[], notes?}]",
       {"path": _PATH,
        "slides": {"type": "array", "items": {"type": "object", "properties": {
            "title": _STR, "bullets": {"type": "array", "items": _STR}, "notes": _STR},
            "required": ["title"]}},
        "subtitle": _STR, "overwrite": {"type": "boolean", "default": False}}, ["path", "slides"]),
    _t("pptx_add_slide", "向已有 PPT 追加一页",
       {"path": _PATH, "title": _STR, "bullets": {"type": "array", "items": _STR}, "notes": _STR},
       ["path", "title"]),
    _t("pptx_replace_text", "在 PPT 所有页（标题/正文/文本框/表格）查找替换文本",
       {"path": _PATH, "find": _STR, "replace": _STR}, ["path", "find", "replace"]),
    _t("pptx_set_slide", "改写 PPT 指定页的标题和/或正文要点（正文整体替换；页码 0 起）",
       {"path": _PATH, "slide_index": _INT, "title": _STR,
        "bullets": {"type": "array", "items": _STR}}, ["path", "slide_index"]),
    _t("pptx_delete_slide", "删除 PPT 指定页（页码 0 起，先 pptx_read 确认）",
       {"path": _PATH, "slide_index": _INT}, ["path", "slide_index"]),
    _t("pptx_style_deck", "一键美化整套 PPT：背景/标题/正文配色+标题强调条。preset: 深蓝科技/清爽浅色/墨绿商务/暖阳米白/紫罗兰，或 custom+自定义色",
       {"path": _PATH, "preset": _STR, "bg": _STR, "title_color": _STR, "body_color": _STR, "accent": _STR}, ["path"]),
    _t("pptx_add_shape", "PPT 加形状（rect/rounded_rect/oval/diamond/hexagon/right_arrow/chevron/star/callout 等），坐标为画布百分比",
       {"path": _PATH, "slide_index": _INT, "shape": _STR,
        "x": {"type": "number"}, "y": {"type": "number"}, "w": {"type": "number"}, "h": {"type": "number"},
        "text": _STR, "fill": _STR, "line": _STR, "font_size": _INT, "font_color": _STR},
       ["path", "slide_index", "shape", "x", "y", "w", "h"]),
    _t("pptx_add_flowchart", "PPT 自动生成流程图：给 2-8 个步骤文字即可，自动排框+箭头（direction: horizontal/vertical）",
       {"path": _PATH, "slide_index": _INT, "steps": {"type": "array", "items": _STR},
        "direction": _STR, "center": {"type": "number"}, "box_fill": _STR, "text_color": _STR, "arrow_color": _STR},
       ["path", "slide_index", "steps"]),
    _t("pptx_add_chart", "PPT 插入原生图表（column/bar/line/pie/doughnut），categories+series 直接给数据",
       {"path": _PATH, "slide_index": _INT, "chart_type": _STR,
        "categories": {"type": "array", "items": _STR},
        "series": {"type": "object", "additionalProperties": {"type": "array", "items": {"type": "number"}}},
        "x": {"type": "number"}, "y": {"type": "number"}, "w": {"type": "number"}, "h": {"type": "number"},
        "title": _STR},
       ["path", "slide_index", "categories", "series"]),
    _t("pptx_add_image", "PPT 插入图片（宽为画布百分比，高自动）",
       {"path": _PATH, "slide_index": _INT, "image_path": {"type": "string", "description": "图片绝对路径"},
        "x": {"type": "number"}, "y": {"type": "number"}, "w": {"type": "number"}},
       ["path", "slide_index", "image_path"]),
    _t("pptx_add_transitions", "给 PPT 加翻页切换动效（fade/push/wipe/cover/cut/split/dissolve 等），默认全套页面统一。注意只是页面间切换，非元素入场动画",
       {"path": _PATH, "effect": _STR, "speed": _STR, "direction": _STR, "slide_index": _INT},
       ["path"]),
    _t("pdf_read", "读取 PDF 文本", {"path": _PATH, "pages": {"type": "string", "description": "如 1-3,7，省略=全部"}}, ["path"]),
    _t("office_to_pdf", "把 Word/Excel/PPT（含老格式 doc/xls/ppt）转换为 PDF",
       {"path": _PATH, "output_path": {"type": "string", "description": "输出 PDF 路径，省略=同目录同名 .pdf"},
        "overwrite": {"type": "boolean", "default": False}}, ["path"]),
    _t("web_search", "互联网搜索（DuckDuckGo 免费），返回标题/链接/摘要，用于补充实时资料",
       {"query": _STR, "max_results": _INT}, ["query"]),
    _t("web_read", "抓取网页正文纯文本（配合 web_search 使用）",
       {"url": _STR, "max_chars": _INT}, ["url"]),
]


async def _dispatch(name: str, args: dict, converted: list | None = None) -> str:
    # office_to_pdf：复用 LibreOffice 转换管线（与"输出为PDF"按钮同一条路，老格式直接吃），
    # 不走下面的老格式拦截。x2t 的 DoctRenderer 在本机缺渲染配置，转 PDF 不可用。
    if name == "office_to_pdf":
        src = Path(str(args.get("path") or "")).expanduser().resolve()
        if not src.exists():
            return f"Error: 文件不存在：{src}"
        out = Path(str(args.get("output_path") or src.with_suffix(".pdf"))).expanduser().resolve()
        if out.exists() and not args.get("overwrite"):
            return f"Error: {out.name} 已存在。如确认覆盖请传 overwrite=true"
        msg = await C.office_convert(C.ConvertInput(path=str(src), to="pdf", output_dir=str(out.parent)))
        if msg.startswith("Error"):
            return msg
        produced = out.parent / f"{src.stem}.pdf"
        if produced != out and produced.exists():
            produced.replace(out)
        if converted is not None and out.exists():
            converted.append(str(out))
        return f"已转换为 {out}"

    # 老格式透明处理：读→临时转换后读；写→同目录生成同名新格式，在新文件上改
    src_str = args.get("path")
    if isinstance(src_str, str) and (new_ext := LEGACY_MAP.get(Path(src_str).suffix.lower())):
        src = Path(src_str).expanduser()
        if not src.exists():
            return f"Error: 文件不存在：{src}"
        if name in _READ_TOOLS:
            tmpdir = Path(tempfile.mkdtemp(prefix="wpe-ai-read-"))
            try:
                tmp = tmpdir / (src.stem + new_ext)
                if not await _x2t_convert(src, tmp):
                    return f"Error: 老格式转换失败（{src.name}），文件可能已损坏或加密"
                return await _dispatch(name, {**args, "path": str(tmp)})
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)
        sibling = src.with_suffix(new_ext)
        if sibling.exists():
            return (
                f"Error: {src.name} 是老格式，同目录已存在 {sibling.name}（内容可能与 .doc 不同步）。"
                f"请与用户确认：直接操作已有的 {sibling.name}，还是以老文件为准覆盖它。"
            )
        if not await _x2t_convert(src, sibling):
            return f"Error: 老格式转换失败（{src.name}）"
        if converted is not None:
            converted.append(str(sibling))
        result = await _dispatch(name, {**args, "path": str(sibling)})
        return f"（{src.name} 是老格式，已自动转换为 {sibling.name}，修改发生在新文件上，原文件未动）\n{result}"
    try:
        if name == "docx_read":
            return await D.docx_read(D.DocxPathInput(**args))
        if name == "docx_create":
            return await D.docx_create(D.DocxCreateInput(**args))
        if name == "docx_append":
            return await D.docx_append(D.DocxAppendInput(**args))
        if name == "docx_replace_text":
            return await D.docx_replace_text(D.DocxReplaceInput(**args))
        if name == "docx_set_table_cell":
            return await D.docx_set_table_cell(D.DocxSetTableCellInput(**args))
        if name == "xlsx_list_sheets":
            return await X.xlsx_list_sheets(X.XlsxPathInput(**args))
        if name == "xlsx_read":
            return await X.xlsx_read(X.XlsxReadInput(**args))
        if name == "xlsx_write":
            return await X.xlsx_write(X.XlsxWriteInput(**args))
        if name == "xlsx_create":
            return await X.xlsx_create(X.XlsxCreateInput(**args))
        if name == "pptx_read":
            return await P.pptx_read(P.PptxPathInput(**args))
        if name == "pptx_create":
            return await P.pptx_create(P.PptxCreateInput(**args))
        if name == "pptx_add_slide":
            return await P.pptx_add_slide(P.PptxAddSlideInput(**args))
        if name == "pptx_replace_text":
            return await P.pptx_replace_text(P.PptxReplaceInput(**args))
        if name == "pptx_set_slide":
            return await P.pptx_set_slide(P.PptxSetSlideInput(**args))
        if name == "pptx_delete_slide":
            return await P.pptx_delete_slide(P.PptxDeleteSlideInput(**args))
        if name == "pptx_style_deck":
            return await P.pptx_style_deck(P.PptxStyleDeckInput(**args))
        if name == "pptx_add_shape":
            return await P.pptx_add_shape(P.PptxAddShapeInput(**args))
        if name == "pptx_add_flowchart":
            return await P.pptx_add_flowchart(P.PptxFlowchartInput(**args))
        if name == "pptx_add_chart":
            return await P.pptx_add_chart(P.PptxChartInput(**args))
        if name == "pptx_add_image":
            return await P.pptx_add_image(P.PptxAddImageInput(**args))
        if name == "pptx_add_transitions":
            return await P.pptx_add_transitions(P.PptxTransitionInput(**args))
        if name == "pdf_read":
            return await PDF.pdf_read(PDF.PdfReadInput(**args))
        if name == "web_search":
            return await W.web_search(W.WebSearchInput(**args))
        if name == "web_read":
            return await W.web_read(W.WebReadInput(**args))
        return f"Error: 未知工具 {name}"
    except Exception as e:  # 参数校验失败等，回传给模型自行纠正
        return f"Error: {e}"


# 工具名 → 侧栏进度里显示的中文动作
TOOL_LABELS = {
    "docx_read": "读取 Word 文档", "docx_create": "创建 Word 文档", "docx_append": "追加 Word 内容",
    "docx_replace_text": "查找替换（Word）", "docx_set_table_cell": "填写表格单元格",
    "xlsx_list_sheets": "查看工作表", "xlsx_read": "读取 Excel", "xlsx_write": "写入 Excel",
    "xlsx_create": "创建 Excel", "pptx_read": "读取 PPT 大纲", "pptx_create": "生成 PPT",
    "pptx_add_slide": "追加幻灯片", "pptx_replace_text": "查找替换（PPT）",
    "pptx_set_slide": "改写幻灯片", "pptx_delete_slide": "删除幻灯片",
    "pdf_read": "读取 PDF", "office_to_pdf": "转换为 PDF",
}


async def run_deepseek_events(prompt: str, doc_path: str, session_id: str, api_key: str):
    """执行 DeepSeek 任务并逐步产出事件：{type:"step"|"done", ...}。最后一个事件必为 done。"""
    if session_id and session_id in _SESSIONS:
        messages = _SESSIONS[session_id]
    else:
        session_id = uuid.uuid4().hex[:12]
        messages = [{"role": "system", "content": _SYSTEM}]
        _SESSIONS[session_id] = messages
        while len(_SESSIONS) > MAX_SESSIONS:  # 简单淘汰最老会话
            _SESSIONS.pop(next(iter(_SESSIONS)))

    user_msg = f"当前文档：{doc_path}\n\n任务：{prompt}" if doc_path else prompt
    messages.append({"role": "user", "content": user_msg})

    tool_rounds = 0
    converted: list[str] = []  # 本次任务中老格式自动转换出的新文件（前端自动打开）
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        while True:
            yield {"type": "step", "text": "思考中…"}
            try:
                resp = await client.post(
                    DEEPSEEK_URL,
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={"model": MODEL, "messages": messages, "tools": TOOLS},
                )
            except httpx.HTTPError as e:
                yield {"type": "done", "ok": False, "message": f"DeepSeek 网络错误：{e}"}
                return
            if resp.status_code == 401:
                yield {"type": "done", "ok": False, "message": "DeepSeek API Key 无效（401），请在设置里检查"}
                return
            if resp.status_code != 200:
                yield {"type": "done", "ok": False, "message": f"DeepSeek 返回 {resp.status_code}：{resp.text[:300]}"}
                return
            msg = resp.json()["choices"][0]["message"]
            calls = msg.get("tool_calls")
            if not calls:
                messages.append({"role": "assistant", "content": msg.get("content") or ""})
                out = {"type": "done", "ok": True, "result": msg.get("content") or "（已完成）", "session_id": session_id}
                if converted:
                    out["open_paths"] = converted
                yield out
                return
            messages.append(msg)
            tool_rounds += 1
            if tool_rounds > MAX_ROUNDS:
                yield {"type": "done", "ok": False, "message": f"超过最大工具轮数（{MAX_ROUNDS}），任务可能过于复杂，请拆小步骤"}
                return
            for call in calls:
                fn = call["function"]
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                label = TOOL_LABELS.get(fn["name"], fn["name"])
                target = str(args.get("path", "")).split("/")[-1]
                yield {"type": "step", "text": f"{label}{'：' + target if target else ''}"}
                result = await _dispatch(fn["name"], args, converted)
                if isinstance(result, str) and result.startswith("Error"):
                    yield {"type": "step", "text": f"↳ 遇到问题，正在调整：{result[7:60]}…"}
                messages.append({
                    "role": "tool", "tool_call_id": call["id"],
                    "content": str(result)[:8000],
                })


async def run_deepseek(prompt: str, doc_path: str, session_id: str, api_key: str) -> dict:
    """非流式兼容入口：聚合事件流，返回与 claude 后端相同的 {ok, result, session_id} 结构。"""
    last: dict = {"ok": False, "message": "无输出"}
    async for ev in run_deepseek_events(prompt, doc_path, session_id, api_key):
        if ev.get("type") == "done":
            last = {k: v for k, v in ev.items() if k != "type"}
    return last
