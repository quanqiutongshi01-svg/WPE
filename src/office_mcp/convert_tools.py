"""格式转换工具（调用本机 LibreOffice 无头模式）."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from .app import fail, find_soffice, mcp, resolve_path

SUPPORTED_TARGETS = {"pdf", "docx", "xlsx", "pptx", "odt", "ods", "odp", "html", "txt", "csv"}
CONVERT_TIMEOUT_SECONDS = 180


class ConvertInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(..., description="源文件的绝对路径（docx/xlsx/pptx/odt/doc/xls/ppt 等）")
    to: str = Field(..., description=f"目标格式，可选：{', '.join(sorted(SUPPORTED_TARGETS))}")
    output_dir: Optional[str] = Field(
        default=None, description="输出目录（缺省与源文件同目录）"
    )


@mcp.tool(
    name="office_convert",
    annotations={
        "title": "文档格式转换",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def office_convert(params: ConvertInput) -> str:
    """把办公文档转换为其他格式（最常用：docx/xlsx/pptx → PDF）。

    由本机 LibreOffice 无头模式执行，完全离线、无页数限制、无水印。
    注意：PDF 作为源文件的转换质量差（PDF→Word 请等专用工具），不建议使用。
    """
    try:
        soffice = find_soffice()
        if soffice is None:
            return (
                "Error: 未找到 LibreOffice。请安装后重试：brew install --cask libreoffice，"
                "或从 https://www.libreoffice.org 下载"
            )
        target = params.to.lower().lstrip(".")
        if target not in SUPPORTED_TARGETS:
            return f"Error: 不支持的目标格式 “{params.to}”。可选：{', '.join(sorted(SUPPORTED_TARGETS))}"
        src = resolve_path(params.path, must_exist=True)
        out_dir = resolve_path(params.output_dir) if params.output_dir else src.parent
        out_dir.mkdir(parents=True, exist_ok=True)

        warning = ""
        if src.suffix.lower() == ".pdf":
            warning = "\n提示：以 PDF 为源的转换保真度很低，仅供参考。"

        expected = out_dir / f"{src.stem}.{target}"
        # 记录转换前的状态：同名旧文件存在时，不能把旧文件误报成本次转换的产物
        before_mtime = expected.stat().st_mtime if expected.exists() else None

        # 每次调用用独立的 LibreOffice 用户配置目录，避免单实例锁导致并发转换失败
        profile_dir = tempfile.mkdtemp(prefix="office-mcp-lo-")
        try:
            proc = await asyncio.create_subprocess_exec(
                soffice, "--headless", "--norestore",
                f"-env:UserInstallation=file://{profile_dir}",
                "--convert-to", target, "--outdir", str(out_dir), str(src),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(proc.communicate(), CONVERT_TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                proc.kill()
                return f"Error: 转换超时（>{CONVERT_TIMEOUT_SECONDS}s）。文件可能过大或 LibreOffice 卡住。"
        finally:
            shutil.rmtree(profile_dir, ignore_errors=True)

        produced = expected.exists() and (
            before_mtime is None or expected.stat().st_mtime != before_mtime
        )
        if produced and proc.returncode == 0:
            return f"已转换 {src.name} → {expected}{warning}"
        detail = (stderr.decode(errors="replace") or stdout.decode(errors="replace")).strip()
        stale = "（目标位置的同名文件是旧文件，并非本次产物）" if expected.exists() and not produced else ""
        return f"Error: 转换失败{stale}。LibreOffice 输出：{detail[:500] or '（无输出）'}"
    except Exception as e:
        return fail(e)
