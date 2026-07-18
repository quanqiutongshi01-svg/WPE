"""共享的 FastMCP 实例与通用工具函数."""

from __future__ import annotations

import shutil
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP(
    "office_mcp",
    instructions=(
        "本地办公文档工具集：创建/读取/编辑 Word (.docx)、Excel (.xlsx)、"
        "PowerPoint (.pptx)，PDF 读取与页面操作，以及格式转换（依赖本机 LibreOffice）。"
        "所有 path 参数建议使用绝对路径；支持 ~ 展开；相对路径将相对于用户主目录解析。"
    ),
)

# LibreOffice 命令行转换器的候选位置（office_convert 依赖它）
SOFFICE_CANDIDATES = [
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "C:\\Program Files\\LibreOffice\\program\\soffice.exe",
]


def find_soffice() -> str | None:
    found = shutil.which("soffice")
    if found:
        return found
    for candidate in SOFFICE_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


def resolve_path(raw: str, must_exist: bool = False, expect_suffix: str | None = None) -> Path:
    """解析用户/智能体传入的路径：展开 ~，相对路径落到主目录下."""
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = Path.home() / p
    if must_exist and not p.exists():
        raise FileNotFoundError(f"文件不存在: {p}（请检查路径，建议传绝对路径）")
    if expect_suffix and p.suffix.lower() != expect_suffix:
        raise ValueError(f"路径应以 {expect_suffix} 结尾，实际是: {p.name}")
    return p


def prepare_output(raw: str, overwrite: bool, expect_suffix: str | None = None) -> Path:
    """解析输出路径，创建父目录，并执行覆盖保护."""
    p = resolve_path(raw, expect_suffix=expect_suffix)
    if p.exists() and not overwrite:
        raise FileExistsError(f"文件已存在: {p}。若确要覆盖，请将 overwrite 设为 true。")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def fail(e: Exception) -> str:
    """统一的错误输出格式（供各工具 except 分支使用）."""
    if isinstance(e, (FileNotFoundError, FileExistsError, ValueError, IndexError, KeyError)):
        return f"Error: {e}"
    return f"Error: {type(e).__name__}: {e}"
