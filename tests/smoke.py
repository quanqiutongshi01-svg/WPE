"""协议级冒烟测试：通过真实 MCP stdio 连接调用每一类工具.

用法: uv run python tests/smoke.py [工作目录]
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT = Path(__file__).resolve().parent.parent


def get_text(result) -> str:
    return "\n".join(c.text for c in result.content if getattr(c, "type", "") == "text")


async def call(session: ClientSession, name: str, params: dict) -> str:
    result = await session.call_tool(name, {"params": params})
    text = get_text(result)
    status = "FAIL" if (result.isError or text.startswith("Error:")) else "ok"
    print(f"[{status}] {name}: {text.splitlines()[0] if text else '(empty)'}")
    if status == "FAIL":
        FAILURES.append(f"{name}: {text[:300]}")
    return text


FAILURES: list[str] = []


async def main() -> None:
    workdir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="office-mcp-smoke-"))
    workdir.mkdir(parents=True, exist_ok=True)
    print(f"工作目录: {workdir}\n")

    server = StdioServerParameters(
        command="uv", args=["--directory", str(PROJECT), "run", "office-mcp"]
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print(f"发现 {len(tools.tools)} 个工具: {', '.join(t.name for t in tools.tools)}\n")
            assert len(tools.tools) >= 13, "工具数量不足"

            docx = str(workdir / "测试报告.docx")
            await call(session, "docx_create", {
                "path": docx,
                "content": "# 季度总结\n\n本季度**营收增长**明显。\n\n"
                           "| 项目 | 金额 |\n|---|---|\n| 收入 | 100 |\n| 支出 | 60 |\n\n"
                           "- 要点一\n- 要点二\n\n1. 第一步\n2. 第二步",
            })
            read_back = await call(session, "docx_read", {"path": docx})
            assert "季度总结" in read_back and "[表格 0]" in read_back, "docx 回读内容缺失"
            await call(session, "docx_replace_text", {"path": docx, "find": "营收增长", "replace": "利润增长"})
            await call(session, "docx_set_table_cell", {"path": docx, "table_index": 0, "row": 1, "col": 1, "text": "120"})
            read_back2 = await call(session, "docx_read", {"path": docx})
            assert "利润增长" in read_back2 and "120" in read_back2, "docx 编辑未生效"
            await call(session, "docx_append", {"path": docx, "content": "## 附录\n\n补充说明。"})

            xlsx = str(workdir / "测试台账.xlsx")
            await call(session, "xlsx_create", {
                "path": xlsx,
                "sheets": {"台账": [["姓名", "金额"], ["张三", 100], ["李四", 250],
                                    ["合计", "=SUM(B2:B3)"]]},
            })
            await call(session, "xlsx_write", {"path": xlsx, "sheet": "台账", "start_cell": "A6", "rows": [["王五", 300]]})
            sheet_text = await call(session, "xlsx_read", {"path": xlsx})
            assert "张三" in sheet_text and "王五" in sheet_text, "xlsx 回读内容缺失"
            await call(session, "xlsx_list_sheets", {"path": xlsx})

            pptx = str(workdir / "测试汇报.pptx")
            await call(session, "pptx_create", {
                "path": pptx, "subtitle": "2026 Q2",
                "slides": [
                    {"title": "季度汇报"},
                    {"title": "业绩", "bullets": ["收入 100 万", "  同比 +20%"], "notes": "强调增长"},
                ],
            })
            await call(session, "pptx_add_slide", {"path": pptx, "title": "下一步", "bullets": ["扩大投放"]})
            outline = await call(session, "pptx_read", {"path": pptx})
            assert "业绩" in outline and "下一步" in outline, "pptx 回读内容缺失"

            convert_out = await call(session, "office_convert", {"path": docx, "to": "pdf"})
            pdf_path = str(workdir / "测试报告.pdf")
            if not convert_out.startswith("Error"):
                await call(session, "pdf_read", {"path": pdf_path})
                merged = str(workdir / "合并.pdf")
                await call(session, "pdf_merge", {"paths": [pdf_path, pdf_path], "output_path": merged})
                await call(session, "pdf_extract_pages", {"path": merged, "pages": "1", "output_path": str(workdir / "抽取.pdf")})

            # 错误路径也要走一遍：应返回友好 Error 而不是崩溃
            err = await session.call_tool("docx_read", {"params": {"path": str(workdir / "不存在.docx")}})
            err_text = get_text(err)
            assert "Error" in err_text, f"错误处理异常: {err_text}"
            print("[ok] 错误处理: 缺失文件返回友好提示")
            FAILURES[:] = [f for f in FAILURES if "docx_read: Error: 文件不存在" not in f]

    print(f"\n{'=' * 40}")
    if FAILURES:
        print(f"共 {len(FAILURES)} 个失败:")
        for f in FAILURES:
            print(f"  - {f}")
        sys.exit(1)
    print(f"全部通过。产物在 {workdir}")
    print(json.dumps({"workdir": str(workdir)}))


if __name__ == "__main__":
    asyncio.run(main())
