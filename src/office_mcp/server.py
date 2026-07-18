"""office-mcp 服务器入口：导入各工具模块完成注册，然后以 stdio 运行."""

from .app import mcp
from . import convert_tools, docx_tools, pdf_edit_tools, pdf_tools, pptx_tools, web_tools, xlsx_tools  # noqa: F401


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
