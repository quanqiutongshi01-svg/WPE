# WPE（Word · PPT · Excel）

免费办公套件：WPS 式图形界面 + ONLYOFFICE 编辑内核 + 面向 AI 的 MCP 工具层。
文档能力同时开放给**人**（WPE.app）和**任何支持 MCP 协议的 AI 智能体**（Claude、Codex、
MiniMax、Cherry Studio……）。完全本地运行，无网络依赖、无广告、无会员、无限制。

- **WPE.app**（/Applications/WPE.app）：首页（最近文档）/ 新建 / PDF 工具箱 / **内嵌编辑器**
- **内嵌编辑器（M1 已上线）**：docx/xlsx/pptx 直接在 WPE 自己的窗口里打开、编辑、保存回原文件
  （引擎：ONLYOFFICE sdkjs+web-apps 9.4 静态 SDK + x2t-wasm，无服务端、纯本地；
  集成层基于 [onlyoffice-web-comp](https://github.com/electroluxcode/onlyoffice-web-comp)，AGPL）。
  Ribbon 界面与 MS Office / WPS 同范式，零迁移成本。保存走原子替换，旧版本自动备份到 ~/.wpe/backups/
- **内嵌 PDF 阅读器**：PDF 与 Word/Excel/PPT 并列，在 WPE 窗口内打开（PyMuPDF 服务端
  渲染分页视图）；仿 WPS 布局，转换按钮长在阅读器工具栏上——转为Word / 抽取页面 /
  合并PDF / 查找替换。Office 文档工具栏则有"输出为PDF"。没有独立的"PDF 工具箱"页面
- **MCP 服务器**（office-mcp）：28 个文档工具，见下表

## 工具清单（28 个）

| 类别 | 工具 | 说明 |
|---|---|---|
| Word | `docx_create` / `docx_read` / `docx_append` | 用 Markdown 创建/读取/追加 .docx |
| | `docx_replace_text` | 正文+表格查找替换（超链接安全跳过） |
| | `docx_set_table_cell` | 按表格索引+行列填单元格（填表） |
| Excel | `xlsx_create` / `xlsx_read` / `xlsx_write` | 多表创建/区域读取/区域写入，支持公式（`=SUM(...)`） |
| | `xlsx_list_sheets` | 列出工作表 |
| PPT | `pptx_create` / `pptx_read` / `pptx_add_slide` | 16:9 演示文稿创建/大纲读取/追加页 |
| | `pptx_replace_text` / `pptx_set_slide` / `pptx_delete_slide` | 全文查找替换 / 改写指定页 / 删除页 |
| PPT 美化 | `pptx_style_deck` / `pptx_add_flowchart` | 一键主题（5 预设/自定义色）/ 自动流程图 |
| | `pptx_add_shape` / `pptx_add_chart` / `pptx_add_image` | 形状箭头 / 原生图表 / 插图（百分比坐标） |
| PDF | `pdf_read` / `pdf_merge` / `pdf_extract_pages` | 文本提取 / 合并 / 拆分抽页 |
| PDF 编辑 | `pdf_replace_text` / `pdf_add_text` / `pdf_highlight` | 原位查找替换（擦除+重写）/ 指定位置写字 / 高亮标注 |
| 转换 | `pdf_to_docx` | PDF → Word，无页数限制（复杂版式为可编辑草稿级） |
| | `office_convert` | docx/xlsx/pptx → PDF 等（依赖本机 LibreOffice，无页数限制无水印） |

所有 `path` 参数请传**绝对路径**（支持 `~`）。

## 图形界面（WPE.app）

双击 /Applications/WPE.app 即可（或命令行 `uv run --directory /Users/leo/ClaudeLab/office-mcp office-app`）。

WPS 式布局：首页（最近文档）/ 新建（Word·Excel·PPT）/ PDF 工具箱（转 Word、转 PDF、
合并、拆分、查找替换编辑）。界面按钮和 AI 调用走的是同一套经过测试的工具代码。
新建的文档保存在 `~/Documents/WPE/`，自动用 ONLYOFFICE 打开编辑（未安装时回落系统默认应用）。

图标：`assets/make_icon.py` 生成（macOS 26+ squircle 风格），改完跑
`uv run --with pillow python assets/make_icon.py` 再按 iconset 流程重打 .icns。

## 环境要求

- [uv](https://docs.astral.sh/uv/)（Python 包管理器）；首次运行会自动安装依赖
- 可选：[LibreOffice](https://www.libreoffice.org)（仅 `office_convert` 需要）

## 接入各 AI 客户端

服务器以 stdio 方式启动，启动命令统一为：

```
/Users/leo/.local/bin/uv --directory /Users/leo/ClaudeLab/office-mcp run office-mcp
```

> Windows 上把命令换成 uv.exe 的路径、目录换成本仓库路径即可，其余相同。

### Claude Code

```bash
claude mcp add --scope user office-mcp -- /Users/leo/.local/bin/uv --directory /Users/leo/ClaudeLab/office-mcp run office-mcp
```

### Claude Desktop

编辑 `~/Library/Application Support/Claude/claude_desktop_config.json`：

```json
{
  "mcpServers": {
    "office-mcp": {
      "command": "/Users/leo/.local/bin/uv",
      "args": ["--directory", "/Users/leo/ClaudeLab/office-mcp", "run", "office-mcp"]
    }
  }
}
```

### Codex CLI

编辑 `~/.codex/config.toml`：

```toml
[mcp_servers.office-mcp]
command = "/Users/leo/.local/bin/uv"
args = ["--directory", "/Users/leo/ClaudeLab/office-mcp", "run", "office-mcp"]
```

### MiniMax / Cherry Studio / 其他支持 MCP 的客户端

绝大多数客户端使用与 Claude Desktop 相同的 `mcpServers` JSON 格式，照抄上面的 JSON 片段即可；个别客户端在图形界面里配置时，"命令"填 uv 路径、"参数"填 `--directory /Users/leo/ClaudeLab/office-mcp run office-mcp`。

## 开发

```bash
uv sync                       # 安装依赖
uv run python tests/smoke.py  # 协议级冒烟测试（走真实 MCP stdio 连接）
```

代码结构：`src/office_mcp/app.py` 共享实例与路径处理，`mdconv.py` Markdown↔docx 转换，其余按 `docx/xlsx/pptx/pdf/convert` 分模块注册工具。

## 路线图

- [x] PDF→Word 专用转换管线（pdf2docx）
- [x] PDF 编辑：原位替换 / 添加文本 / 高亮
- [x] 图形界面第一版（首页 / 新建 / PDF 工具箱）
- [x] WPE.app 打包（含 macOS 26+ 风格图标）
- [x] ONLYOFFICE 编辑内核安装与打开路由
- [x] **M1 真集成**：docx/xlsx/pptx 在 WPE 窗口内打开/编辑/保存（不再弹出第二个应用）
- [x] **M2 多标签**：WPS 式顶部标签栏，多文档同开互不干扰；未保存修改在标签上亮橙点
  （侦测走引擎原生 onDocumentStateChange 事件），关闭脏标签有确认；底部留白修复
- [x] **M3 性能与日常**：原生 x2t 转换（/api/x2t，打开/保存 60ms 级，比 wasm 快 20-50 倍，
  失败自动回退 wasm）；窗口壳切换 Chrome 应用模式（Chromium 渲染，滚动帧率解决，
  WPE_FORCE_WEBVIEW=1 可回退）；PDF 页面 JPEG+懒加载+占位（长文档滚动流畅）；
  自动保存（30 秒）；打印（PDF 直接 ⌘P，Office 一键转 PDF 打印）；老格式 .doc/.xls/.ppt
  直接打开（保存自动另存新格式，原文件不动）；原生文件对话框（osascript，不依赖壳）；
  外壳内编辑器顶栏精简
- [x] **M4 PDF 深度与桌面体验**：PDF 阅读器升级为 PDF.js v6（文字可选中复制、
  工具栏划词高亮/手写/文字批注、搜索、打印、文档大纲），"保存标注"写回原文件；
  中文 OCR（RapidOCR，扫描件识别后以隐形文字层写回，从此可搜索复制）；
  PDF 转 Excel（表格提取）/转图片；页面旋转/删除；首页搜索、星标置顶、
  右键菜单（重命名/Finder 显示/移除/废纸篓）；设置页（保存目录/自动保存/外观）；
  深色模式（含编辑器引擎主题）；标签拖拽排序；关于页（AGPL/ONLYOFFICE 归属声明）
- [x] **M5 完全体（v0.3）**：Electron 壳——Finder 双击/右键"打开方式"直达 WPE（文件
  关联已注册）、拖文件进窗口任意位置打开、原生中文菜单栏（⌘O 打开/⌘S 保存）；
  **AI 助手侧栏**（🤖 按钮）——感知当前标签文档，用自然语言指挥 AI 读改文档
  （驱动本机 Claude Code + office-mcp 工具，任务完成自动刷新文档视图）
- [x] **M6 界面装修（v0.4）**：自绘 SVG 图标系统（ui.js，界面线条图标 + 书脊折角文件类型图标，
  取代字母色块和 emoji）；自定义对话框组件（wpePrompt/wpeConfirm/wpeSavePrompt/wpeContextMenu，
  彻底取代系统 prompt/confirm/alert，带模糊遮罩+弹入动效）；全局过渡动效；首页改版
  （问候区、星标/今天/昨天/更早分组、列表↔网格切换、真实文档缩略图 /api/thumb、类型筛选）；
  另存为（原生保存对话框 /api/save-dialog + /api/file/save-as）；关闭未保存文档三选一
  （保存/不保存/取消）；标签右键菜单（关闭其他/右侧/复制路径/Finder）；快捷键（⌘W 关标签、
  ⌘1-9 切标签、⌘⇧T 恢复关闭）；窗口标题跟随活动文档；设置页备份管理 + 一键清缓存（免费）
- [x] **M7 字体与插图（v0.5）**：系统中文字体接入引擎——宋体/楷体/黑体/苹方四款从
  macOS 系统字库提取（fontTools 拆 TTC）、转 catalog 线格式（ttf-to-catalog-font.mjs）、
  注册进 AllFonts.js（微软雅黑映射到苹方）；已验证引擎按需拉取 catalog、应用后字体名
  正确落盘 docx。插图流实测通过：拖放图片入文档 → 引擎渲染 → 原生 x2t 管线携带
  media 正确打包进 docx（unzip 验证 word/media + wp:inline）
  - 已知边界：①"宋体/黑体"等引擎回退链核心名不能注册（会污染既有渲染，实测触发
    怪字后回滚，改用 SimSun/Songti SC 等安全别名）；②追加字体后字体下拉列表的
    缩略图渲染错位（引擎 sprite 机制缺陷，输入字体名应用不受影响，预置字体同样存在）
- [x] **M8 Golden Gate 皮肤与高频功能（v0.6）**：Liquid Glass 全套改造（玻璃材质
  token/同心圆角/胶囊控件/linear() 弹簧动效/环境渐变/prefers-reduced-* 降级，
  对齐 macOS 27，深浅双主题）；PPT 一键放映（顶栏 ▶，引擎全屏放映实测可用）；
  直接打印（Electron 隐藏窗口加载 PDF → 原生打印对话框，非 Electron 回退 PDF 标签
  ⌘P）；CSV/TXT/ODF 直接打开（另存新格式机制，CSV 含逗号转义实测）；
  加密 PDF 查看（PDF.js 密码对话框，实测解锁）
- [x] **M9 加密文档（v0.7）**：加密 Office 文档全链路——打开时探测（OLE 魔数）→ 弹密码框
  → x2t 校验 → 解密为明文喂引擎；编辑后保存自动用原密码重新加密写回（round-trip 验证：
  解密可读/改后仍加密/密码不变/内容正确）；错误密码拒绝；另存为可选设置打开密码。
  加密 PDF 查看沿用 M8 的 PDF.js 密码框
- [x] **M10 字体下拉修复（v0.8）**：根因定位——自定义字体在引擎 store 里的 imgidx 指向
  sprite 图集不存在的行，滚动到它们时 getImage 越界抛 RangeError 并弹"文档出错"。
  纯运行时修复（editor.js installFontDropdownFix，零引擎文件改动）：①把自定义字体
  imgidx 钳到合法行 0 → 消除崩溃；②自建 scroll/MutationObserver 监听，引擎画完 tile 后
  用真实字体把自定义字体 canvas 重绘为正确名字。验证：滚动无崩溃无弹窗、宋体/楷体/黑体/
  苹方等全部显示正确名字并以自身字形渲染。经两次失败（改模板/包裹引擎方法均因
  绑定引用或引号冲突失败）后走通此路
- [x] **M11 观感与性能（v0.9）**：Electron 开满 GPU 加速（gpu-rasterization/zero-copy/
  CanvasOopRasterization + 失焦不降帧）；ONLYOFFICE 内层界面 macOS 换皮——发现引擎用
  CSS 变量主题系统（:root 306 个变量），static/oo-theme.css 覆盖之（macOS 蓝 #0a84ff、
  圆角、苹方/SF 界面字体、深浅双主题），editor.js 注入所有同源 iframe，零引擎文件改动
- [x] **M12 DeepSeek 接入 + .doc 修复（v1.0）**：
  - **修复 M9 回归**：老格式 .doc/.xls/.ppt 天生是 OLE 容器，被"OLE 魔数=加密"误判 →
    走密码流程 → Electron 不支持 window.prompt 直接抛异常 → 无限转圈。修法：
    /api/file/info 对老格式改用 x2t 空密码试探（rc==90 才是真加密）；密码框换自家
    wpePrompt；bootOffice 全程 try/catch 兜底，任何失败都显示错误不再转圈
  - **DeepSeek AI 后端**（gui/ai_deepseek.py）：OpenAI 兼容 function-calling 服务端代理
    循环，直调 office-mcp 的 13 个工具（Word 读写/替换/填表、Excel 读写/建表、PPT
    读取/生成/加页、PDF 读取），多轮会话内存保持；API Key 存本机 ~/.wpe/settings.json
    （设置页可改），不进代码仓库。实测：改文+填表+多轮追问生成 3 页 PPT 全部通过；
    **老格式透明处理**——.doc/.xls/.ppt 直接丢给 AI：读取自动临时转换（无副作用），
    写入自动在同目录生成同名新格式文件并在其上修改（原文件不动、有同名冲突保护），
    新文件自动开进标签页
  - **界面**：AI 侧栏顶部 DeepSeek/Claude 供应商切换（各自独立会话）；右下角 🐳 小鲸鱼
    悬浮宠物（可拖动、位置记忆、点击呼出 DeepSeek 助手、面板打开时自动让位）
- [x] **M13 分享与打磨（v1.1）**："文件→下载为"面板 Win8 色块换 macOS 卡片；
  DeepSeek 新增 office_to_pdf（LibreOffice 管线，老格式直接吃，产物自动开标签）；
  **一键分享**——编辑器顶栏"分享"：系统分享面板（AirDrop/邮件/微信/Telegram 等
  装了分享扩展的应用，Electron ShareMenu）、复制文件本体（聊天框 ⌘V 直接粘贴）、
  按住拖拽出窗（startDrag）、Finder 显示；分享前自动保存，老格式优先分享新格式产物
- [x] **M17-18 流式与 DS智能体（v1.3）**：AI 侧栏流式进度（NDJSON step/done，实时显示
  正在调用的工具与目标文件）；翻译规约（生成 _译文 副本，绝不覆盖原文）；
  **⚡DS智能体第三后端**——DeepSeek 官方 Anthropic 端点 × Claude Code CLI 官方自定义
  接入点，用 DeepSeek 额度驱动完整智能体框架（CLAUDE_CONFIG_DIR 独立隔离，
  不碰用户日常 Claude 登录态；工具面仍限 office-mcp）。侧栏三后端：
  🐳DeepSeek（快）/ ⚡DS智能体（复杂任务）/ 🤖Claude（最强）
- [ ] 历史遗留（暂缓/需专门环境）：
  - **拼写检查**：协议已逆向清楚（SockJS WebSocket + {type:init/spellCheck} + spellCheckData
    的 usrWords/usrCorrect/usrSuggest + LCID 语言码；hunspell 词典在 ONLYOFFICE.app 内）。
    但无服务器模式下引擎从不设置 SpellCheckUrl，启用需注入 URL + 起协议精确的 WS 服务
    + 装 spylls/词典——多日工程，诚实推迟
  - **Windows 打包**：需 Windows 机器

## Windows 打包（待有 Windows 环境时执行）

1. 装 [uv](https://docs.astral.sh/uv/) 与 Node.js，克隆本仓库，`uv sync`
2. `electron/main.js` 顶部的 `WPE_UV` / `WPE_PROJECT_DIR` 用环境变量或改成 Windows 路径
3. `cd electron && npm install && npx electron-builder --win`（fileAssociations 同 mac 配置）
4. LibreOffice / ONLYOFFICE 的 Windows 版装好后，convert 与 x2t 路径在
   `convert_tools.py` / `x2t_native.py` 里已含 Windows 候选或按机器补充

## 许可证

本项目采用 AGPL-3.0（依赖 PyMuPDF/pdf2docx 为 AGPL 系）。永久免费、无广告、无会员。
