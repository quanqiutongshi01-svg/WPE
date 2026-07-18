"""DS智能体后端：Claude Code CLI 框架 × DeepSeek 引擎。

原理：DeepSeek 官方提供 Anthropic 兼容端点（api.deepseek.com/anthropic），
Claude Code CLI 官方支持 ANTHROPIC_BASE_URL/AUTH_TOKEN 自定义接入点——
两个官方能力拼起来 = 用 DeepSeek 的额度驱动 Claude Code 的完整智能体框架
（规划/多轮工具循环/自我纠错），工具面仍限定为 office-mcp（安全可控）。

隔离：CLAUDE_CONFIG_DIR=~/.wpe/claude-ds，与用户日常 ~/.claude 登录态完全无关。
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

from .claude_runtime import CONFIG_DIR, find_claude, seed_skills

DS_ANTHROPIC_URL = "https://api.deepseek.com/anthropic"
MODEL = "deepseek-chat"
TIMEOUT = 600


def _mcp_config() -> str:
    """office-mcp 的启动命令：Windows 便携版用内置 Python，其余用 uv。"""
    portable_py = os.environ.get("WPE_PORTABLE_PY")
    if portable_py and Path(portable_py).exists():
        server = {"command": portable_py,
                  "args": ["-c", "from office_mcp.server import main; main()"]}
    else:
        server = {"command": "/Users/leo/.local/bin/uv",
                  "args": ["--directory", "/Users/leo/ClaudeLab/office-mcp", "run", "office-mcp"]}
    return json.dumps({"mcpServers": {"office-mcp": server}})


MCP_CONFIG = None  # 运行时构建（见 _mcp_config）

# 与内置 DeepSeek 后端共用一份中文动作名
from .ai_deepseek import TOOL_LABELS  # noqa: E402


_AGENT_TOOL_LABELS = {
    "Skill": "调用官方技能", "Bash": "执行脚本", "Read": "读取文件",
    "Write": "写入文件", "Edit": "编辑文件", "TodoWrite": "规划步骤",
}


def _step_label(tool_name: str) -> str:
    short = tool_name.removeprefix("mcp__office-mcp__")
    return TOOL_LABELS.get(short) or _AGENT_TOOL_LABELS.get(short, short)


async def run_dsagent_events(prompt: str, doc_path: str, session_id: str, api_key: str):
    """流式执行：逐行解析 claude stream-json，产出 step/done 事件（契约同 run_deepseek_events）。"""
    claude_bin = find_claude()
    if not claude_bin:
        yield {"type": "done", "ok": False, "message": "未找到 claude CLI（DS智能体依赖 Claude Code）"}
        return
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    seed_skills()  # 便携版：首次把内置官方技能播种到 CONFIG_DIR/skills

    # 便携版用内置 Python 跑技能脚本（都在 sys.path 里），开发机用 uv 临时装依赖
    portable_py = os.environ.get("WPE_PORTABLE_PY")
    skill_hint = (
        f"运行技能脚本用 `\"{portable_py}\" 脚本.py`（依赖已内置）。"
        if portable_py else
        "运行技能脚本时若系统 python3 缺库，用 "
        "`/Users/leo/.local/bin/uv run --with python-pptx,python-docx,openpyxl,pillow python 脚本`。"
    )

    context = (
        f"当前在 WPE 中打开的文档：{doc_path}\n\n任务：{prompt}\n\n"
        "请直接完成任务（读取/修改的就是这个文档本身）。"
    ) if doc_path else f"任务：{prompt}\n\n"
    full = context + (
        "简单读写用 office-mcp 工具（填表空位优先 docx_replace_text 精准替换，"
        "不要整格覆盖；改后用 read 复核）。复杂的文档制作/精排版/美化任务，"
        "优先用你已安装的 docx/pptx/xlsx/pdf 技能（Skill 工具）。" + skill_hint +
        "完成后用一两句话汇报并给出产物路径，不要贴大段文档内容。"
    )

    cmd = [
        claude_bin, "-p", full,
        "--model", MODEL,
        "--output-format", "stream-json", "--verbose",
        "--mcp-config", _mcp_config(),
        # 用户拍板：DeepSeek 同样放开技能执行权（Skill+文件+Bash），与 Claude 引擎同权；
        # WebFetch 原生可用，开放式搜索走 office-mcp 的 web_search（DeepSeek 端点不支持
        # Anthropic 服务端 WebSearch）
        "--allowedTools", "mcp__office-mcp,Skill,Read,Write,Edit,Bash,WebFetch",
        "--max-turns", "60",
    ]
    if session_id:
        cmd += ["--resume", session_id]

    env = {
        **os.environ,
        "CLAUDE_CONFIG_DIR": str(CONFIG_DIR),
        "ANTHROPIC_BASE_URL": DS_ANTHROPIC_URL,
        "ANTHROPIC_AUTH_TOKEN": api_key,
        "ANTHROPIC_SMALL_FAST_MODEL": MODEL,
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        cwd=str(Path.home()), env=env,
        limit=4 * 1024 * 1024,  # stream-json 单行可能很大（工具结果内联），默认 64KB 会炸
    )
    got_result = False
    try:
        async with asyncio.timeout(TIMEOUT):
            yield {"type": "step", "text": "思考中…"}
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = raw.decode(errors="replace").strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get("type") == "assistant":
                    for block in (ev.get("message") or {}).get("content", []):
                        if block.get("type") == "tool_use":
                            inp = block.get("input") or {}
                            # office-mcp 的入参包在 params 里
                            path = str(inp.get("path") or (inp.get("params") or {}).get("path", ""))
                            target = path.split("/")[-1]
                            yield {"type": "step",
                                   "text": f"{_step_label(block.get('name', ''))}{'：' + target if target else ''}"}
                elif ev.get("type") == "result":
                    got_result = True
                    yield {
                        "type": "done",
                        "ok": not ev.get("is_error"),
                        "result": str(ev.get("result", ""))[:4000] or "（已完成）",
                        "message": str(ev.get("result", ""))[:600],
                        "session_id": ev.get("session_id", ""),
                    }
    except TimeoutError:
        yield {"type": "done", "ok": False, "message": f"DS智能体执行超时（{TIMEOUT // 60} 分钟）"}
    finally:
        if proc.returncode is None:
            proc.kill()
    if not got_result and proc.returncode not in (None, 0):
        err = (await proc.stderr.read()).decode(errors="replace")[:400] if proc.stderr else ""
        yield {"type": "done", "ok": False, "message": err or "DS智能体异常退出"}
