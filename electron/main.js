/* WPE Electron 壳：文件关联、拖拽打开、原生菜单栏、Cmd+S。
   启动时拉起 Python 后端（uvicorn），窗口加载本地服务。 */

const { app, BrowserWindow, Menu, ShareMenu, clipboard, dialog, ipcMain, shell } = require("electron");
const { pathToFileURL } = require("url");

// GPU 加速开关：只在 macOS 上开（实测安全）。
// Windows 上强制 Vulkan/绕过驱动黑名单会在部分核显驱动上导致整窗白屏——Windows 用
// Chromium 默认策略；显卡驱动实在有问题时用包里的"白屏修复启动.bat"（--disable-gpu）。
if (process.platform === "darwin") {
  app.commandLine.appendSwitch("ignore-gpu-blocklist");
  app.commandLine.appendSwitch("enable-gpu-rasterization");
  app.commandLine.appendSwitch("enable-zero-copy");
  app.commandLine.appendSwitch("enable-features", "CanvasOopRasterization,Vulkan");
  app.commandLine.appendSwitch("canvas-msaa-sample-count", "0");
}
const { spawn } = require("child_process");
const net = require("net");
const path = require("path");
const fs = require("fs");

const UV = process.env.WPE_UV || "/Users/leo/.local/bin/uv";
const PROJECT = process.env.WPE_PROJECT_DIR || "/Users/leo/ClaudeLab/office-mcp";

// Windows 便携版目录结构（绿色版 zip）：
//   <root>/WPE/WPE.exe（本进程） <root>/runtime/python/python.exe  <root>/app/src/...
function portablePaths() {
  const root = path.resolve(path.dirname(process.execPath), "..");
  const py = path.join(root, "runtime", "python", "python.exe");
  const appDir = path.join(root, "app");
  if (fs.existsSync(py) && fs.existsSync(appDir)) return { root, py, appDir };
  return null;
}
const PORTABLE = process.platform === "win32" ? portablePaths() : null;

// ---------- 日志系统：后端全部输出与崩溃原因落盘，出问题发日志文件即可远程定位 ----------
const os = require("os");
const LOG_DIR = PORTABLE
  ? path.join(PORTABLE.root, "logs")
  : path.join(os.homedir(), ".wpe", "logs");
let logStream = null;
let logFile = "";
function initLog() {
  try {
    fs.mkdirSync(LOG_DIR, { recursive: true });
    // 只保留最近 10 份
    const old = fs.readdirSync(LOG_DIR).filter((f) => f.startsWith("wpe-")).sort();
    for (const f of old.slice(0, Math.max(0, old.length - 9))) {
      try { fs.unlinkSync(path.join(LOG_DIR, f)); } catch { /* 忽略 */ }
    }
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    logFile = path.join(LOG_DIR, `wpe-${ts}.log`);
    logStream = fs.createWriteStream(logFile, { flags: "a" });
    log(`WPE 启动 | 平台=${process.platform} | electron=${process.versions.electron} | 便携=${!!PORTABLE}`);
    if (PORTABLE) log(`便携根目录=${PORTABLE.root}`);
  } catch { /* 日志失败不阻塞主流程 */ }
}
function log(msg) {
  try { logStream?.write(`[${new Date().toISOString()}] ${msg}\n`); } catch { /* 忽略 */ }
}
initLog();

let serverProc = null;
let serverPort = 0;
let mainWindow = null;
const pendingOpens = [];

function freePort() {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.listen(0, "127.0.0.1", () => {
      const port = srv.address().port;
      srv.close(() => resolve(port));
    });
  });
}

async function waitServer(port) {
  for (let i = 0; i < 120; i++) {
    try {
      const resp = await fetch(`http://127.0.0.1:${port}/api/recent`);
      if (resp.ok) return true;
    } catch { /* 还没起来 */ }
    await new Promise((r) => setTimeout(r, 150));
  }
  return false;
}

async function startServer() {
  serverPort = await freePort();
  log(`启动后端，端口=${serverPort}`);
  const spawnOpts = { stdio: ["ignore", "pipe", "pipe"] };
  if (PORTABLE) {
    // 便携模式：内置 Python 直接起服务（sys.path 由 python312._pth 配好）
    serverProc = spawn(PORTABLE.py, [
      "-X", "faulthandler", "-m", "uvicorn", "office_mcp.gui.server:app",
      "--host", "127.0.0.1", "--port", String(serverPort), "--log-level", "info",
    ], {
      ...spawnOpts, cwd: PORTABLE.appDir, windowsHide: true,
      env: { ...process.env, WPE_PORTABLE_PY: PORTABLE.py, WPE_PORTABLE_APP: PORTABLE.appDir,
             PYTHONIOENCODING: "utf-8" },
    });
  } else {
    serverProc = spawn(UV, [
      "--directory", PROJECT, "run", "uvicorn", "office_mcp.gui.server:app",
      "--host", "127.0.0.1", "--port", String(serverPort), "--log-level", "warning",
    ], spawnOpts);
  }
  // 后端输出全部进日志（崩溃 traceback 就在这里）
  serverProc.stdout?.on("data", (d) => log(`[后端] ${String(d).trimEnd()}`));
  serverProc.stderr?.on("data", (d) => log(`[后端] ${String(d).trimEnd()}`));
  serverProc.on("error", (e) => log(`[后端] 进程启动失败: ${e.message}`));
  serverProc.on("exit", (code, sig) => log(`[后端] 进程退出 code=${code} signal=${sig}`));

  const up = await waitServer(serverPort);
  if (!up) {
    log("后端 30 秒内未就绪，启动失败");
    const r = dialog.showMessageBoxSync({
      type: "error", title: "WPE",
      message: "本地服务启动失败",
      detail: (PORTABLE
        ? "常见原因：①缺少微软 VC++ 运行库——请先双击包里的 runtime\\vc_redist.x64.exe 安装后重试；" +
          "②解压不完整（runtime、app 目录须与 WPE 文件夹并列）；③杀毒软件拦截。\n\n"
        : "请检查 uv 与项目目录。\n\n") +
        `详细原因已写入日志：\n${logFile}\n\n把这个日志文件发回来即可远程定位问题。`,
      buttons: ["打开日志位置", "关闭"],
    });
    if (r === 0 && logFile) shell.showItemInFolder(logFile);
    app.quit();
  } else {
    log("后端就绪");
  }
}

// 原生文件对话框（Windows 上没有 osascript，这里给全平台统一的原生对话框通道）
ipcMain.handle("wpe-pick-open", async () => {
  const r = await dialog.showOpenDialog(mainWindow, {
    properties: ["openFile"],
    filters: [
      { name: "文档", extensions: ["docx", "doc", "xlsx", "xls", "pptx", "ppt", "pdf", "csv", "txt", "odt", "ods", "odp"] },
      { name: "全部文件", extensions: ["*"] },
    ],
  });
  return r.canceled ? null : r.filePaths[0];
});
ipcMain.handle("wpe-pick-save", async (_e, defaultName) => {
  const r = await dialog.showSaveDialog(mainWindow, { defaultPath: defaultName || "未命名.docx" });
  return r.canceled ? null : r.filePath;
});

function sendOpen(filePath) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send("wpe-open", filePath);
    mainWindow.show();
  } else {
    pendingOpens.push(filePath);
  }
}

// Finder 双击关联文件 / 拖到 Dock 图标：ready 之前也可能触发
app.on("open-file", (event, filePath) => {
  event.preventDefault();
  sendOpen(filePath);
});

function buildMenu() {
  const template = [
    {
      label: "WPE",
      submenu: [
        { label: "关于 WPE", click: () => mainWindow?.webContents.send("wpe-about") },
        { type: "separator" },
        { role: "hide", label: "隐藏 WPE" },
        { role: "quit", label: "退出 WPE" },
      ],
    },
    {
      label: "文件",
      submenu: [
        {
          label: "打开…",
          accelerator: "CmdOrCtrl+O",
          click: async () => {
            const r = await dialog.showOpenDialog(mainWindow, {
              properties: ["openFile", "multiSelections"],
              filters: [{ name: "文档", extensions: ["docx", "doc", "xlsx", "xls", "pptx", "ppt", "pdf"] }],
            });
            (r.filePaths || []).forEach(sendOpen);
          },
        },
        { label: "保存", accelerator: "CmdOrCtrl+S", click: () => mainWindow?.webContents.send("wpe-save") },
        { type: "separator" },
        { role: "close", label: "关闭窗口" },
      ],
    },
    {
      label: "编辑",
      submenu: [
        { role: "undo", label: "撤销" }, { role: "redo", label: "重做" },
        { type: "separator" },
        { role: "cut", label: "剪切" }, { role: "copy", label: "拷贝" },
        { role: "paste", label: "粘贴" }, { role: "selectAll", label: "全选" },
      ],
    },
    {
      label: "显示",
      submenu: [
        { role: "reload", label: "刷新" },
        { role: "togglefullscreen", label: "全屏" },
        { role: "zoomIn", label: "放大" }, { role: "zoomOut", label: "缩小" },
        { role: "resetZoom", label: "实际大小" },
        { type: "separator" },
        { role: "toggleDevTools", label: "开发者工具" },
      ],
    },
    { label: "窗口", submenu: [{ role: "minimize", label: "最小化" }, { role: "zoom", label: "缩放" }] },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1320, height: 860, minWidth: 940, minHeight: 620,
    title: "WPE",
    // Windows/Linux 任务栏图标（mac 用 icns）；便携包里随 app 附带 png
    ...(process.platform !== "darwin" && fs.existsSync(path.join(__dirname, "icon.png"))
      ? { icon: path.join(__dirname, "icon.png") } : {}),
    webPreferences: {
      preload: require("path").join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegrationInSubFrames: true,  // iframe 里也能拿到拖拽文件路径
      backgroundThrottling: false,       // 不因窗口失焦降帧
    },
  });
  // 渲染层诊断进日志：白屏/崩溃/前端报错都能在日志里看到
  mainWindow.webContents.on("render-process-gone", (_e, d) => log(`[渲染] 进程崩溃: ${d.reason}`));
  mainWindow.webContents.on("did-fail-load", (_e, code, desc, url) => log(`[渲染] 加载失败 ${code} ${desc} ${url}`));
  mainWindow.webContents.on("console-message", (_e, level, msg, line, src) => {
    if (level >= 2) log(`[渲染] ${String(msg).slice(0, 300)} (${src}:${line})`);
  });
  mainWindow.webContents.on("did-finish-load", () => log("[渲染] 页面加载完成"));
  await mainWindow.loadURL(`http://127.0.0.1:${serverPort}/`);
  pendingOpens.splice(0).forEach((p) => mainWindow.webContents.send("wpe-open", p));
}

// 直接打印：隐藏窗口加载 PDF → 原生打印对话框（比"开标签再 ⌘P"少两步）
ipcMain.handle("wpe-print-pdf", async (_e, pdfPath) => {
  return new Promise((resolve) => {
    const win = new BrowserWindow({ show: false, width: 900, height: 700 });
    const done = (ok, message) => { try { win.destroy(); } catch { /* 已关 */ } resolve({ ok, message }); };
    win.webContents.on("did-finish-load", () => {
      // 给内置 PDF 查看器一点渲染时间再唤起打印
      setTimeout(() => {
        win.webContents.print({ silent: false, printBackground: true }, (ok, reason) => {
          done(ok, ok ? "" : (reason || "打印取消"));
        });
      }, 800);
    });
    win.webContents.on("did-fail-load", () => done(false, "PDF 加载失败"));
    win.loadURL(pathToFileURL(pdfPath).toString());
    setTimeout(() => done(false, "打印超时"), 60000);
  });
});

// 一键分享：macOS 原生分享菜单（AirDrop / 邮件 / 微信 / Telegram 等装了分享扩展的应用）
ipcMain.handle("wpe-share-file", (event, filePath) => {
  try {
    const win = BrowserWindow.fromWebContents(event.sender) || mainWindow;
    new ShareMenu({ filePaths: [filePath] }).popup({ window: win });  // 不传坐标 = 跟随鼠标位置
    return { ok: true };
  } catch (e) {
    return { ok: false, message: String(e) };
  }
});

// 复制"文件本体"到剪贴板（不是路径文本）：微信/Telegram/Finder 里直接 ⌘V 粘贴
ipcMain.handle("wpe-copy-file", (_e, filePath) => {
  try {
    clipboard.writeBuffer("public.file-url", Buffer.from(pathToFileURL(filePath).href));
    return { ok: true };
  } catch (e) {
    return { ok: false, message: String(e) };
  }
});

// 应用更新后重启生效
ipcMain.on("wpe-relaunch", () => {
  log("用户触发重启（更新生效）");
  try { serverProc?.kill(); } catch { /* 忽略 */ }
  app.relaunch();
  app.exit(0);
});

// 把文件拖出 WPE 窗口（拖进微信/Telegram 对话框、桌面等）
ipcMain.on("wpe-drag-file", async (event, filePath) => {
  try {
    const icon = await app.getFileIcon(filePath, { size: "normal" });
    event.sender.startDrag({ file: filePath, icon });
  } catch { /* 拖拽失败静默，用户可用其他分享方式 */ }
});

app.whenReady().then(async () => {
  buildMenu();
  await startServer();
  await createWindow();
  app.on("activate", () => { if (BrowserWindow.getAllWindows().length === 0) createWindow(); });
});

app.on("window-all-closed", () => app.quit());
app.on("quit", () => { try { serverProc?.kill(); } catch { /* 忽略 */ } });
