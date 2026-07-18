"""联网工具：网页搜索 + 网页正文抓取（免费 DuckDuckGo，无需任何 API Key）."""

from __future__ import annotations

import re

import httpx
from pydantic import BaseModel, ConfigDict, Field

from .app import fail, mcp

_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


class WebSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(..., min_length=1, description="搜索关键词（中英文皆可）")
    max_results: int = Field(default=6, ge=1, le=15, description="返回条数")


class WebReadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(..., description="要抓取正文的网页 URL")
    max_chars: int = Field(default=6000, ge=500, le=20000, description="正文截断长度")


@mcp.tool(
    name="web_search",
    annotations={
        "title": "网页搜索",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
async def web_search(params: WebSearchInput) -> str:
    """互联网搜索（DuckDuckGo，免费无 Key）。返回标题/链接/摘要列表。

    用途：为文档写作补充实时资料。拿到结果后可用 web_read 抓取具体页面正文。
    """
    try:
        from ddgs import DDGS

        rows = list(DDGS().text(params.query, max_results=params.max_results))
        if not rows:
            return "（无搜索结果，换个关键词试试）"
        out = []
        for i, r in enumerate(rows, 1):
            out.append(f"{i}. {r.get('title', '')}\n   {r.get('href', '')}\n   {r.get('body', '')[:160]}")
        return "\n".join(out)
    except Exception as e:
        return fail(e)


def _strip_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    html = html.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    return re.sub(r"[ \t\r\f]+", " ", re.sub(r"\n\s*\n+", "\n", html)).strip()


@mcp.tool(
    name="web_read",
    annotations={
        "title": "抓取网页正文",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    },
)
async def web_read(params: WebReadInput) -> str:
    """抓取网页并提取纯文本正文（去脚本/样式/标签），用于引用与写作素材。"""
    try:
        async with httpx.AsyncClient(timeout=25, follow_redirects=True,
                                     headers={"User-Agent": _UA}) as client:
            resp = await client.get(params.url)
        if resp.status_code != 200:
            return f"Error: HTTP {resp.status_code}"
        text = _strip_html(resp.text)
        if not text:
            return "（页面无可提取正文，可能是纯 JS 渲染站点）"
        return text[: params.max_chars]
    except Exception as e:
        return fail(e)
