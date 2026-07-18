"""对抗测试发现问题的回归测试：直接调用工具函数验证修复.

用法: uv run python tests/regression.py
"""

import asyncio
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from office_mcp import convert_tools, docx_tools, pdf_tools, pptx_tools, xlsx_tools
from office_mcp.pdf_tools import parse_pages

WORK = Path(tempfile.mkdtemp(prefix="office-mcp-reg-"))
PASSED, FAILED = [], []


def check(name: str, cond: bool, detail: str = "") -> None:
    (PASSED if cond else FAILED).append(name)
    print(f"[{'ok' if cond else 'FAIL'}] {name}" + ("" if cond else f" — {detail}"))


def add_hyperlink(paragraph, text: str, url: str) -> None:
    r_id = paragraph.part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = text
    run.append(t)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


async def test_docx() -> None:
    D = docx_tools

    # 1. 替换结果包含查找词：不得二次替换
    p1 = str(WORK / "r1.docx")
    await D.docx_create(D.DocxCreateInput(path=p1, content="营收增长明显。"))
    msg = await D.docx_replace_text(D.DocxReplaceInput(path=p1, find="增长", replace="快速增长"))
    text = Document(p1).paragraphs[0].text
    check("replace 不二次替换", text == "营收快速增长明显。" and "1 处" in msg, f"text={text!r} msg={msg}")

    # 2. 超链接段落：不得损坏，报告跳过
    p2 = str(WORK / "r2.docx")
    doc = Document()
    para = doc.add_paragraph("请访问 ")
    add_hyperlink(para, "官网首页", "https://example.com")
    para.add_run(" 了解详情")
    doc.save(p2)
    msg = await D.docx_replace_text(D.DocxReplaceInput(path=p2, find="官网首页", replace="公司网站"))
    text = Document(p2).paragraphs[0].text
    check("超链接段落不损坏", text == "请访问 官网首页 了解详情" and "超链接" in msg, f"text={text!r} msg={msg}")

    # 3. 转义竖线表格 + 读写往返
    p3 = str(WORK / "r3.docx")
    await D.docx_create(D.DocxCreateInput(path=p3, content="| 名称 | 备注 |\n|---|---|\n| 管道 | 含\\|竖线 |"))
    t = Document(p3).tables[0]
    check("表格转义竖线", len(t.columns) == 2 and t.cell(1, 1).text == "含|竖线",
          f"cols={len(t.columns)} cell={t.cell(1, 1).text!r}")
    read1 = await D.docx_read(D.DocxPathInput(path=p3))
    p3b = str(WORK / "r3b.docx")
    await D.docx_create(D.DocxCreateInput(path=p3b, content=read1))
    t2doc = Document(p3b)
    check("表格读写往返", len(t2doc.tables) == 1 and len(t2doc.tables[0].columns) == 2
          and t2doc.tables[0].cell(1, 1).text == "含|竖线"
          and not any("[表格" in par.text for par in t2doc.paragraphs),
          (await D.docx_read(D.DocxPathInput(path=p3b)))[:200])

    # 4. 字面星号不被吃掉
    p4 = str(WORK / "r4.docx")
    await D.docx_create(D.DocxCreateInput(path=p4, content="公式 3 * 4 * 5 = 60"))
    text = Document(p4).paragraphs[0].text
    check("字面星号保留", text == "公式 3 * 4 * 5 = 60", f"text={text!r}")

    # 5. 嵌套表格可见、可替换
    p5 = str(WORK / "r5.docx")
    doc = Document()
    outer = doc.add_table(rows=1, cols=2)
    outer.style = "Table Grid"
    outer.cell(0, 0).text = "外层甲"
    inner = outer.cell(0, 1).add_table(rows=1, cols=1)
    inner.cell(0, 0).text = "内层数据"
    doc.save(p5)
    read5 = await D.docx_read(D.DocxPathInput(path=p5))
    check("嵌套表格可见", "内层数据" in read5, read5[:200])
    msg = await D.docx_replace_text(D.DocxReplaceInput(path=p5, find="内层数据", replace="改后"))
    check("嵌套表格可替换", "1 处" in msg and "改后" in await D.docx_read(D.DocxPathInput(path=p5)), msg)

    # 6. 合并单元格：只替换一次
    p6 = str(WORK / "r6.docx")
    doc = Document()
    t6 = doc.add_table(rows=2, cols=3)
    t6.cell(0, 0).merge(t6.cell(0, 1)).text = "合并头"
    doc.save(p6)
    msg = await D.docx_replace_text(D.DocxReplaceInput(path=p6, find="合并头", replace="合并头X"))
    merged_text = Document(p6).tables[0].cell(0, 0).text
    check("合并单元格替换一次", merged_text == "合并头X" and "1 处" in msg, f"text={merged_text!r} msg={msg}")

    # 7. 加粗往返
    p7 = str(WORK / "r7.docx")
    await D.docx_create(D.DocxCreateInput(path=p7, content="本**季度**表现好"))
    read7 = await D.docx_read(D.DocxPathInput(path=p7))
    check("加粗标记往返", "**季度**" in read7, read7[:100])

    # 8. 无表格文档的填表错误提示
    msg = await D.docx_set_table_cell(D.DocxSetTableCellInput(path=p4, table_index=0, row=0, col=0, text="x"))
    check("无表格错误提示", "没有表格" in msg, msg)

    # 9. 中文顿号列表
    p9 = str(WORK / "r9.docx")
    await D.docx_create(D.DocxCreateInput(path=p9, content="1、无空格项"))
    para9 = Document(p9).paragraphs[0]
    check("顿号列表识别", para9.style.name.startswith("List Number") and para9.text == "无空格项",
          f"style={para9.style.name} text={para9.text!r}")


async def test_xlsx() -> None:
    X = xlsx_tools

    p = str(WORK / "x1.xlsx")
    await X.xlsx_create(X.XlsxCreateInput(path=p, sheets={"表": [["a", "b"], [1, 2]]}))
    # 1. None 清空单元格
    await X.xlsx_write(X.XlsxWriteInput(path=p, sheet="表", start_cell="A1", rows=[[None, "新"]]))
    from openpyxl import load_workbook
    ws = load_workbook(p)["表"]
    check("None 清空单元格", ws["A1"].value is None and ws["B1"].value == "新",
          f"A1={ws['A1'].value!r} B1={ws['B1'].value!r}")

    # 2. 超长表名报错而非截断（40 字符，明确超过 31 上限）
    long_name = "长" * 40
    msg = await X.xlsx_create(X.XlsxCreateInput(path=str(WORK / "x2.xlsx"), sheets={long_name: [[1]]}))
    check("超长表名报错(create)", msg.startswith("Error") and "31" in msg, msg)
    msg = await X.xlsx_write(X.XlsxWriteInput(path=p, sheet=long_name, rows=[[1]]))
    check("超长表名报错(write)", msg.startswith("Error") and "31" in msg, msg)

    # 3. 反写范围与列式范围
    p3 = str(WORK / "x3.xlsx")
    await X.xlsx_create(X.XlsxCreateInput(path=p3, sheets={"s": [["a", "b"], ["c", "d"]]}))
    out = await X.xlsx_read(X.XlsxReadInput(path=p3, sheet="s", cell_range="B2:A1"))
    check("反写范围归正", "a" in out and "d" in out, out[:200])
    out = await X.xlsx_read(X.XlsxReadInput(path=p3, sheet="s", cell_range="A:B"))
    check("列式范围支持", "a" in out and "d" in out and not out.startswith("Error"), out[:200])


async def test_pptx_pdf_convert() -> None:
    P = pptx_tools

    p = str(WORK / "s1.pptx")
    await P.pptx_create(P.PptxCreateInput(
        path=p, subtitle="2026 Q2",
        slides=[P.SlideSpec(title="封面", bullets=["- 封面要点"]),
                P.SlideSpec(title="业绩", bullets=["收入 100 万"])],
    ))
    outline = await P.pptx_read(P.PptxPathInput(path=p))
    check("标题不重复为要点", outline.count("业绩") == 1, outline)
    # 大纲格式本身给每行加 "- " 前缀；若出现 "- - " 说明存进去的文本没剥掉原始前缀
    check("封面副标题与要点共存", "2026 Q2" in outline and "封面要点" in outline
          and "- - 封面要点" not in outline, outline)

    bad = WORK / "bad.pptx"
    bad.write_text("这不是pptx")
    msg = await P.pptx_read(P.PptxPathInput(path=str(bad)))
    check("损坏pptx友好报错", "不是有效的 .pptx" in msg, msg)

    # pdf 页码解析
    try:
        parse_pages("abc", 10)
        check("页码非法输入报错", False, "未抛出异常")
    except ValueError as e:
        check("页码非法输入报错", "1-3,7" in str(e), str(e))
    check("页码顺序保留", parse_pages("3,1,2", 5) == [2, 0, 1], str(parse_pages("3,1,2", 5)))

    # convert：陈旧同名文件不得报成功；并发转换都成功
    C = convert_tools
    d1 = str(WORK / "c1.docx")
    await docx_tools.docx_create(docx_tools.DocxCreateInput(path=d1, content="转换测试甲"))
    msg = await C.office_convert(C.ConvertInput(path=d1, to="pdf"))
    check("正常转换", msg.startswith("已转换"), msg)
    # 只读输出目录 + 目录内预置同名旧文件 => 转换必然失败，且不得把旧文件报成产物
    import os
    ro_dir = WORK / "ro_out"
    ro_dir.mkdir()
    stale = ro_dir / "c1.pdf"
    stale.write_bytes(b"%PDF-1.4 stale")
    os.chmod(ro_dir, 0o555)
    try:
        msg = await C.office_convert(C.ConvertInput(path=d1, to="pdf", output_dir=str(ro_dir)))
    finally:
        os.chmod(ro_dir, 0o755)
    check("陈旧文件不误报成功", msg.startswith("Error") and "旧文件" in msg, msg)

    d3, d4 = str(WORK / "c3.docx"), str(WORK / "c4.docx")
    await docx_tools.docx_create(docx_tools.DocxCreateInput(path=d3, content="并发甲"))
    await docx_tools.docx_create(docx_tools.DocxCreateInput(path=d4, content="并发乙"))
    r3, r4 = await asyncio.gather(
        C.office_convert(C.ConvertInput(path=d3, to="pdf")),
        C.office_convert(C.ConvertInput(path=d4, to="pdf")),
    )
    check("并发转换均成功", r3.startswith("已转换") and r4.startswith("已转换"), f"{r3} | {r4}")

    # pdf_read max_chars 上限
    out = await pdf_tools.pdf_read(pdf_tools.PdfReadInput(path=str(WORK / "c1.pdf"), max_chars=120))
    check("max_chars 生效", len(out) <= 220, f"len={len(out)}")


async def test_pdf_edit() -> None:
    from office_mcp import pdf_edit_tools as E

    src_docx = str(WORK / "e1.docx")
    await docx_tools.docx_create(docx_tools.DocxCreateInput(
        path=src_docx, content="# 协议\n\n甲方：某某科技有限公司\n\n金额：壹拾万元整"))
    await convert_tools.office_convert(convert_tools.ConvertInput(path=src_docx, to="pdf"))
    pdf = str(WORK / "e1.pdf")

    msg = await E.pdf_replace_text(E.PdfReplaceTextInput(path=pdf, find="壹拾万元", replace="贰拾万元"))
    txt = await pdf_tools.pdf_read(pdf_tools.PdfReadInput(path=pdf))
    check("pdf 原位替换", "1 处" in msg and "贰拾万元" in txt and "壹拾万元" not in txt, f"{msg} | {txt[-120:]}")

    msg = await E.pdf_replace_text(E.PdfReplaceTextInput(path=pdf, find="不存在的文本", replace="x"))
    check("pdf 替换未命中提示", "未找到" in msg, msg)

    msg = await E.pdf_add_text(E.PdfAddTextInput(path=pdf, page=1, x=400, y=800, text="已审核", font_size=10))
    txt = await pdf_tools.pdf_read(pdf_tools.PdfReadInput(path=pdf))
    check("pdf 添加文本", "已审核" in txt, f"{msg}")
    msg = await E.pdf_add_text(E.PdfAddTextInput(path=pdf, page=99, x=0, y=0, text="x"))
    check("pdf 添加文本页码超界", msg.startswith("Error") and "共 1 页" in msg, msg)

    msg = await E.pdf_highlight(E.PdfHighlightInput(path=pdf, find="金额"))
    check("pdf 高亮", "高亮 1 处" in msg, msg)

    out_docx = str(WORK / "e1-back.docx")
    msg = await E.pdf_to_docx(E.PdfToDocxInput(path=pdf, output_path=out_docx))
    back = await docx_tools.docx_read(docx_tools.DocxPathInput(path=out_docx))
    check("pdf 转 word", "贰拾万元" in back, f"{msg} | {back[:150]}")


async def main() -> None:
    print(f"工作目录: {WORK}\n")
    await test_docx()
    await test_xlsx()
    await test_pptx_pdf_convert()
    await test_pdf_edit()
    print(f"\n{'=' * 40}\n通过 {len(PASSED)}，失败 {len(FAILED)}")
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
