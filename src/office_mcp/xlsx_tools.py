"""Excel (.xlsx) 工具."""

from __future__ import annotations

from typing import Any, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.utils.cell import coordinate_from_string, column_index_from_string
from pydantic import BaseModel, ConfigDict, Field

from .app import fail, mcp, prepare_output, resolve_path

CellValue = Any  # str/int/float/bool/None；以 "=" 开头的字符串会作为公式写入


class XlsxCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description="输出 .xlsx 的绝对路径")
    sheets: dict[str, list[list[CellValue]]] = Field(
        ...,
        description=(
            '工作表名到二维数组的映射，如 {"汇总": [["姓名","金额"],["张三",100]]}。'
            '以 "=" 开头的字符串会写为公式，如 "=SUM(B2:B10)"'
        ),
    )
    overwrite: bool = Field(default=False, description="目标文件已存在时是否覆盖")


class XlsxReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".xlsx 文件的绝对路径")
    sheet: Optional[str] = Field(default=None, description="工作表名；缺省读取第一个工作表")
    cell_range: Optional[str] = Field(
        default=None, description='读取范围，如 "A1:D20"；缺省读取整个已用区域'
    )
    max_rows: int = Field(default=60, ge=1, le=1000, description="最多返回的行数（超出会截断并提示）")


class XlsxWriteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".xlsx 文件的绝对路径（不存在则自动创建新工作簿）")
    sheet: str = Field(..., description="工作表名（不存在则自动创建）")
    start_cell: str = Field(default="A1", description='写入起始单元格，如 "A1"、"C5"')
    rows: list[list[CellValue]] = Field(
        ..., description='要写入的二维数组，从 start_cell 起向右向下铺开；"=" 开头写为公式'
    )


class XlsxPathInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description=".xlsx 文件的绝对路径")


def _check_sheet_names(names: list[str]) -> str | None:
    """Excel 硬限制：表名最长 31 个字符。超长直接报错，绝不静默截断."""
    bad = [n for n in names if len(n) > 31]
    if bad:
        return (
            f"Error: 工作表名超过 Excel 的 31 字符上限：{'、'.join(bad)}。"
            "请改用更短的表名。"
        )
    return None


def _display_value(cached: Any, raw: Any) -> str:
    value = cached if cached is not None else raw
    if value is None:
        return ""
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def _sheet_to_markdown(ws_raw, ws_cached, cell_range: str | None, max_rows: int) -> str:
    if cell_range:
        min_col, min_row, max_col, max_row = range_boundaries(cell_range)
        # 列式范围 "A:B" / 行式范围 "1:3" 的缺省边界，以及反写范围 "Z9:A1" 的归正
        min_col = 1 if min_col is None else min_col
        max_col = ws_raw.max_column if max_col is None else max_col
        min_row = 1 if min_row is None else min_row
        max_row = ws_raw.max_row if max_row is None else max_row
        if min_col > max_col:
            min_col, max_col = max_col, min_col
        if min_row > max_row:
            min_row, max_row = max_row, min_row
    else:
        min_col, min_row, max_col, max_row = 1, 1, ws_raw.max_column, ws_raw.max_row

    total_rows = max_row - min_row + 1
    shown_rows = min(total_rows, max_rows)
    lines: list[str] = []
    header = [""] + [get_column_letter(c) for c in range(min_col, max_col + 1)]
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|" * len(header))
    for i in range(shown_rows):
        r = min_row + i
        cells = [
            _display_value(
                ws_cached.cell(row=r, column=c).value if ws_cached is not None else None,
                ws_raw.cell(row=r, column=c).value,
            )
            for c in range(min_col, max_col + 1)
        ]
        lines.append("| " + " | ".join([str(r)] + cells) + " |")
    if shown_rows < total_rows:
        lines.append(f"\n（已截断：共 {total_rows} 行，仅显示前 {shown_rows} 行；"
                     f"可用 cell_range 或调大 max_rows 读取其余部分）")
    return "\n".join(lines)


@mcp.tool(
    name="xlsx_create",
    annotations={
        "title": "创建 Excel 工作簿",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
async def xlsx_create(params: XlsxCreateInput) -> str:
    """创建新的 Excel (.xlsx) 工作簿，可一次写入多个工作表的数据。

    以 "=" 开头的字符串按公式写入（如 "=SUM(B2:B10)"）。
    """
    try:
        out = prepare_output(params.path, params.overwrite, expect_suffix=".xlsx")
        if not params.sheets:
            return "Error: sheets 不能为空，至少提供一个工作表"
        name_error = _check_sheet_names(list(params.sheets))
        if name_error:
            return name_error
        wb = Workbook()
        wb.remove(wb.active)
        for name, rows in params.sheets.items():
            ws = wb.create_sheet(title=name)
            for row in rows:
                ws.append(row)
        wb.save(str(out))
        summary = "，".join(f"{name}({len(rows)}行)" for name, rows in params.sheets.items())
        return f"已创建 {out}：{summary}"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="xlsx_read",
    annotations={
        "title": "读取 Excel 数据",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def xlsx_read(params: XlsxReadInput) -> str:
    """读取 .xlsx 指定工作表/范围的数据，输出带行号和列字母的 Markdown 表格。

    公式单元格优先显示最近一次保存时的计算结果；若文件从未被 Excel/WPS 打开计算过，
    则显示公式本身。
    """
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".xlsx")
        wb_raw = load_workbook(str(p))
        wb_cached = load_workbook(str(p), data_only=True)
        sheet = params.sheet or wb_raw.sheetnames[0]
        if sheet not in wb_raw.sheetnames:
            return f"Error: 工作表 “{sheet}” 不存在。现有工作表：{', '.join(wb_raw.sheetnames)}"
        return (
            f"工作表 “{sheet}”（{p.name}）\n\n"
            + _sheet_to_markdown(wb_raw[sheet], wb_cached[sheet], params.cell_range, params.max_rows)
        )
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="xlsx_write",
    annotations={
        "title": "写入 Excel 数据",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def xlsx_write(params: XlsxWriteInput) -> str:
    """向 .xlsx 写入一块二维数据（从 start_cell 起向右向下铺开，覆盖原有单元格）。

    文件不存在会自动创建；工作表不存在会自动创建。适合填表、追加行、修改区域。
    值为 null 会清空对应单元格。
    注意（openpyxl 限制）：保存后工作簿中公式单元格的缓存计算值会失效，xlsx_read
    将显示公式本身而非数值；用 Excel/WPS 打开并保存一次即可恢复。
    """
    try:
        p = resolve_path(params.path, expect_suffix=".xlsx")
        name_error = _check_sheet_names([params.sheet])
        if name_error:
            return name_error
        if p.exists():
            wb = load_workbook(str(p))
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            wb = Workbook()
            wb.remove(wb.active)
        if params.sheet in wb.sheetnames:
            ws = wb[params.sheet]
        else:
            ws = wb.create_sheet(title=params.sheet)
        col_letter, start_row = coordinate_from_string(params.start_cell.upper())
        start_col = column_index_from_string(col_letter)
        cells_written = 0
        for i, row in enumerate(params.rows):
            for j, value in enumerate(row):
                # 不能走 ws.cell(value=...)：openpyxl 会忽略 value=None，导致 null 清不掉旧值
                ws.cell(row=start_row + i, column=start_col + j).value = value
                cells_written += 1
        wb.save(str(p))
        return f"已写入 {p.name} “{params.sheet}”：自 {params.start_cell.upper()} 起 {cells_written} 个单元格"
    except Exception as e:
        return fail(e)


@mcp.tool(
    name="xlsx_list_sheets",
    annotations={
        "title": "列出 Excel 工作表",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def xlsx_list_sheets(params: XlsxPathInput) -> str:
    """列出 .xlsx 的全部工作表及各自的已用区域大小。"""
    try:
        p = resolve_path(params.path, must_exist=True, expect_suffix=".xlsx")
        wb = load_workbook(str(p))
        lines = [
            f"- {name}：{wb[name].max_row} 行 × {wb[name].max_column} 列（{wb[name].dimensions}）"
            for name in wb.sheetnames
        ]
        return f"{p.name} 共 {len(lines)} 个工作表：\n" + "\n".join(lines)
    except Exception as e:
        return fail(e)
