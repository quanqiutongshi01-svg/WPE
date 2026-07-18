import {
  OnlyOfficeManager,
  FILE_TYPE,
  OFFICE_THEME,
  ONLYOFFICE_CONTAINER_CONFIG,
} from "/static/onlyoffice-web-comp.js";

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(location.search);
const path = params.get("path");
// 是否运行在 WPE 多标签外壳里（否则是独立整页模式）
const EMBEDDED = window.self !== window.top;

const EXT_TYPE = { docx: FILE_TYPE.DOCX, xlsx: FILE_TYPE.XLSX, pptx: FILE_TYPE.PPTX };
// 老格式/其他格式：引擎按对应新格式编辑，保存时另存为同名新格式文件（不改写原文件）
const OLD_EXT_MAP = {
  doc: "docx", xls: "xlsx", ppt: "pptx",
  odt: "docx", ods: "xlsx", odp: "pptx",
  csv: "xlsx", txt: "docx",
};

let manager = null;
let dirty = false;
let saving = false;
let savePath = path;  // 老格式打开时会指向另存的新格式路径
let SETTINGS = { autosave_seconds: 30, dark: "auto" };
let IS_DARK = false;
let docPassword = "";  // 加密文档的打开密码（保存时用来重新加密）

function setStatus(text) { $("ed-status").textContent = text; }

function notifyDirty(value) {
  if (EMBEDDED) window.parent.postMessage({ type: "dirty", path, value }, "*");
}

function markDirty() {
  if (dirty) return;
  dirty = true;
  setStatus("有未保存的修改");
  notifyDirty(true);
}

// ---------- 轻量结果提示（带"打开"动作，模仿首页 toast）----------
function toast(message, output, isError) {
  const t = $("ed-toast");
  t.classList.remove("hidden");
  t.classList.toggle("error", !!isError);
  $("ed-toast-msg").textContent = message;
  const actions = $("ed-toast-actions");
  actions.innerHTML = "";
  if (output) {
    const open = document.createElement("a");
    open.textContent = "打开";
    open.onclick = () => openPath(output);
    actions.appendChild(open);
  }
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => t.classList.add("hidden"), 12000);
}

function openPath(p) {
  if (EMBEDDED) {
    window.parent.postMessage({ type: "open", path: p }, "*");
    return;
  }
  location.href = `/static/editor.html?path=${encodeURIComponent(p)}`;
}

async function api(url, body) {
  const resp = await fetch(url, {
    method: body === undefined ? "GET" : "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return resp.json();
}

async function runBtn(btn, fn) {
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "处理中…";
  try { await fn(); } finally { btn.disabled = false; btn.textContent = old; }
}

async function pickFiles(multiple) {
  // Electron 壳优先用原生对话框（Windows 便携版没有 osascript）；否则后端 osascript
  if (window.wpeShell?.pickOpen) {
    const p = await window.wpeShell.pickOpen();
    return p ? [p] : [];
  }
  const data = await api("/api/pick", { multiple });
  return data.ok ? data.paths : [];
}

// ---------- Office 文档保存 ----------
async function save() {
  if (!manager || saving) return;
  saving = true;
  const btn = $("btn-save");
  btn.disabled = true;
  setStatus("保存中…");
  try {
    const result = await manager.exportAsBlob();
    const pwParam = docPassword ? `&password=${encodeURIComponent(docPassword)}` : "";
    const resp = await fetch(`/api/file/save?path=${encodeURIComponent(savePath)}${pwParam}`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: result.blob,
    });
    const data = await resp.json();
    if (data.ok) {
      dirty = false;
      setStatus(`已保存 ${new Date().toLocaleTimeString("zh-CN")}`);
      notifyDirty(false);
      if (savePath !== path) toast(`老格式已另存为 ${savePath.split("/").pop()}（原文件未改动）`, savePath);
    } else setStatus(data.message || "保存失败");
    return data.ok;
  } catch (e) {
    setStatus("保存失败: " + e);
    return false;
  } finally {
    saving = false;
    btn.disabled = false;
  }
}

// ---------- macOS 皮肤注入（M11）----------
// 把 /static/oo-theme.css 注入 ONLYOFFICE 编辑器的每一层同源 iframe 文档，
// 通过覆盖引擎的 CSS 变量主题系统，把内层界面换成 macOS 风格。纯 CSS，不改引擎。
function installMacTheme() {
  const LINK_ID = "wpe-mac-theme";
  const injectInto = (doc) => {
    if (!doc || doc.getElementById(LINK_ID)) return;
    try {
      const link = doc.createElement("link");
      link.id = LINK_ID;
      link.rel = "stylesheet";
      link.href = "/static/oo-theme.css";
      (doc.head || doc.documentElement).appendChild(link);
    } catch { /* 该文档不可写，跳过 */ }
  };
  const walk = (win, depth) => {
    if (depth > 4 || !win) return;
    try { injectInto(win.document); } catch { /* 跨源，跳过 */ }
    let frames;
    try { frames = win.frames; } catch { return; }
    for (let i = 0; i < frames.length; i++) {
      try { walk(frames[i], depth + 1); } catch { /* 跨源 */ }
    }
  };
  // 编辑器 iframe 异步创建内层结构，轮询注入一段时间，覆盖后续新建的 iframe
  let n = 0;
  const timer = setInterval(() => {
    const host = document.querySelector(".ed-host iframe");
    if (host) { try { walk(host.contentWindow, 0); } catch { /* 忽略 */ } }
    if (++n > 30) clearInterval(timer);  // 约 15 秒，足够覆盖编辑器完全加载
  }, 500);
}

// ---------- 字体下拉修复（M9）----------
// 根因：自定义字体（我们注册的宋体/楷体/黑体/苹方等）在 store 里的 imgidx 指向 sprite
// 图集不存在的行，滚动到它们时 getImage 越界抛 RangeError，弹"文档出错"。
// 修法（纯数据 + 自建监听，不改引擎文件、不包裹引擎方法）：
//   1) 把自定义字体的 imgidx 钳到合法行 0 —— 彻底消除崩溃；
//   2) 自建 scroll/DOM 监听，在引擎画完 tile 后，用真实字体把自定义字体的
//      canvas 重绘成正确名字（否则它们会显示成第 0 行字体的预览）。
const WPE_CUSTOM_FONT = /^(SimSun|NSimSun|STSong|Songti SC|Kaiti SC|Heiti SC|STHeiti|SimHei|PingFang SC|楷体-简|楷体_GB2312|楷体|KaiTi|STKaiti|宋体-简|黑体-简|苹方|苹方-简|微软雅黑|Microsoft YaHei|仿宋|FangSong|方正|FZXiaoBiaoSong|Songti SC Regular|Kaiti SC Regular|Heiti SC Medium|PingFang SC Regular|FangSong_GB2312|KaiTi_GB2312)/i;

function installFontDropdownFix() {
  const started = Date.now();
  const timer = setInterval(() => {
    if (Date.now() - started > 20000) { clearInterval(timer); return; }
    const win = document.querySelector(".ed-host iframe")?.contentWindow;
    const app = win && (win.DE || win.SSE || win.PE);
    if (!app) return;
    let combo = null;
    try {
      const tb = app.getController("Toolbar");
      combo = tb && (tb.toolbar || (tb.getView && tb.getView("Toolbar")))?.cmbFontName;
    } catch { /* 工具栏还没就绪 */ }
    if (!combo || !combo.store || combo.__wpeFontFixed) return;
    clearInterval(timer);
    combo.__wpeFontFixed = true;

    // 1) 钳 imgidx，消除崩溃
    const custom = new Set();
    for (const m of combo.store.models) {
      if (WPE_CUSTOM_FONT.test(m.get("name"))) { m.set("imgidx", 0, { silent: true }); custom.add(m); }
    }

    // 文字色按字体菜单的实际背景亮度取（菜单恒为深色，与文档主题无关）
    const textColor = () => {
      const menu = win.document.querySelector(".dropdown-menu.scrollable-menu");
      const bg = menu ? win.getComputedStyle(menu).backgroundColor : "rgb(51,51,51)";
      const m = bg.match(/\d+/g) || [51, 51, 51];
      const lum = (0.299 * +m[0] + 0.587 * +m[1] + 0.114 * +m[2]);
      return lum < 140 ? "#e8ebf0" : "#26282c";
    };
    // 2) 自建监听：引擎画完 tile 后把自定义字体 canvas 重绘为正确名字
    const overlay = () => {
      const recs = combo.store.models, tiles = combo.tiles;
      if (!tiles) return;
      const color = textColor();
      for (let i = 0; i < recs.length; i++) {
        if (!custom.has(recs[i])) continue;
        const canvas = tiles[i];
        if (!canvas || !canvas.getContext) continue;
        const nm = recs[i].get("name");
        const ctx = canvas.getContext("2d");
        const H = canvas.height;
        ctx.clearRect(0, 0, canvas.width, H);
        ctx.fillStyle = color;
        ctx.textBaseline = "middle";
        ctx.font = `${Math.round(H * 0.46)}px "${nm}", Arial, "PingFang SC", sans-serif`;
        ctx.fillText(nm, 12, H * 0.54);
      }
    };
    // 菜单打开/滚动/悬停都可能重画 tile；DOM 变化后防抖 overlay，并补一次延迟重绘盖住 hover 重绘
    let raf = 0;
    const schedule = () => {
      if (!raf) raf = win.requestAnimationFrame(() => { raf = 0; try { overlay(); } catch { /* 忽略 */ } });
      win.setTimeout(() => { try { overlay(); } catch { /* 忽略 */ } }, 60);
    };
    const attach = () => {
      const menu = combo.cmpEl?.[0]?.querySelector?.(".dropdown-menu")
        || win.document.querySelector(".dropdown-menu.scrollable-menu");
      if (!menu || menu.__wpeObserved) return;
      menu.__wpeObserved = true;
      menu.addEventListener("scroll", schedule, { passive: true, capture: true });
      new win.MutationObserver(schedule).observe(menu, { childList: true, subtree: true });
    };
    // 首次可能菜单未建，轮询挂几次
    let tries = 0;
    const at = setInterval(() => { attach(); if (++tries > 40) clearInterval(at); }, 500);
  }, 400);
}

// ---------- Office 编辑模式（docx/xlsx/pptx）----------
async function bootOffice(name, fileType) {
  $("office-actions").classList.remove("hidden");

  const host = $("ed-host");
  host.classList.add(ONLYOFFICE_CONTAINER_CONFIG.PARENT_CLASS_NAME);
  host.setAttribute("data-onlyoffice-container-id", "wpe-editor");

  // 加密文档：先探测，让用户输入密码，服务端解密为明文再喂给引擎
  const info = await api(`/api/file/info?path=${encodeURIComponent(path)}`);
  let fileUrl = `/api/file/raw?path=${encodeURIComponent(path)}`;
  if (info.ok && info.encrypted) {
    while (true) {
      // 注意：Electron 不支持 window.prompt（会直接抛异常），必须用自家对话框
      const pw = await window.WPE.wpePrompt(`「${name}」已加密`, "", "请输入打开密码");
      if (pw === null) { $("ed-loading").textContent = "已取消（文档已加密）"; return; }
      const chk = await api("/api/file/check-password", { path, password: pw });
      if (chk.ok) { docPassword = pw; break; }
      if (!chk.wrongPassword) { $("ed-loading").textContent = chk.message || "验证失败"; return; }
    }
    fileUrl = `/api/file/decrypted?path=${encodeURIComponent(path)}&password=${encodeURIComponent(docPassword)}`;
  }
  const resp = await fetch(fileUrl);
  if (!resp.ok) { $("ed-loading").textContent = "读取文件失败"; return; }
  const blob = await resp.blob();
  const file = new File([blob], name, { type: blob.type });

  try {
    manager = await OnlyOfficeManager.createWithFile(
      { containerId: "wpe-editor", fileType, defaultFileName: name, readOnly: false },
      file,
    );
  } catch (e) {
    $("ed-loading").innerHTML = `编辑引擎启动失败：${String(e).slice(0, 300)}`;
    return;
  }
  $("ed-loading").remove();
  if (docPassword) setStatus("就绪 · 🔒 已加密，保存时保持密码");
  else setStatus(savePath !== path ? `就绪 · 老格式，保存时另存为 ${savePath.split("/").pop()}` : "就绪");
  if (IS_DARK) {
    try { await manager.setTheme(OFFICE_THEME.DARK); } catch { /* 主题失败不影响编辑 */ }
  }
  installFontDropdownFix();
  installMacTheme();

  window.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      save();
    }
  }, true);
  // 引擎原生修改信号：frameEditor 会 postMessage onDocumentStateChange。
  // 只认 data:true（data:false 是引擎内部自动保存的复位，不代表已写回磁盘）
  window.addEventListener("message", (e) => {
    if (typeof e.data !== "string") return;
    try {
      const msg = JSON.parse(e.data);
      if (msg.event === "onDocumentStateChange" && msg.data === true) markDirty();
    } catch { /* 非 JSON 消息，忽略 */ }
  });
  if (!EMBEDDED) {
    window.addEventListener("beforeunload", (e) => {
      if (dirty) { e.preventDefault(); e.returnValue = ""; }
    });
  }
  // 自动保存：有未保存修改时按设置间隔静默落盘（0 = 关闭）
  const autosaveMs = (SETTINGS.autosave_seconds ?? 30) * 1000;
  if (autosaveMs > 0) setInterval(() => { if (dirty && !saving) save(); }, autosaveMs);

  $("btn-save").onclick = save;
  $("btn-save-as").onclick = (e) => runBtn(e.target, async () => {
    let dlg;
    if (window.wpeShell?.pickSave) {
      const p = await window.wpeShell.pickSave(name);
      dlg = { ok: !!p, path: p };
    } else {
      dlg = await api("/api/save-dialog", { default_name: name });
    }
    if (!dlg.ok || !dlg.path) return;
    // 保证扩展名与当前编辑类型一致
    let target = dlg.path;
    const wantExt = "." + savePath.split(".").pop().toLowerCase();
    if (!target.toLowerCase().endsWith(wantExt)) target += wantExt;
    const result = await manager.exportAsBlob();
    const resp = await fetch(`/api/file/save-as?path=${encodeURIComponent(target)}`, {
      method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: result.blob,
    });
    const data = await resp.json();
    toast(data.message, data.output, !data.ok);
  });
  // 外壳（菜单栏 ⌘S / AI 完成后）可要求保存
  window.addEventListener("message", (e) => {
    if ((e.data || {}).type === "save") save();
  });
  // PPT：放映按钮（触发引擎自带的全屏放映）
  if ((savePath.split(".").pop() || "").toLowerCase() === "pptx") {
    $("btn-present").classList.remove("hidden");
    $("btn-present").onclick = () => {
      const inner = document.querySelector(".ed-host iframe")?.contentWindow?.document;
      const btn = inner?.querySelector("#slot-status-btn-preview button, #slot-status-btn-preview");
      if (btn) btn.click();
      else toast("放映入口未就绪，可点编辑器底部左侧的 ▶", null, true);
    };
  }
  $("btn-print").onclick = (e) => runBtn(e.target, async () => {
    if (dirty) { const ok = await save(); if (ok === false) return; }
    const data = await api("/api/convert", { path: savePath, to: "pdf" });
    if (!data.ok || !data.output) { toast(data.message, null, true); return; }
    // Electron 壳：原生打印对话框直出；否则退回"PDF 标签 + ⌘P"
    if (window.wpeShell?.printPdf) {
      const r = await window.wpeShell.printPdf(data.output);
      if (!r?.ok && r?.message !== "打印取消") toast(r?.message || "打印失败", null, true);
    } else {
      openPath(data.output);
      toast("已生成打印版 PDF，在新标签中按 ⌘P 打印", data.output);
    }
  });
  // 仿 WPS：文档工具栏直接提供"输出为PDF"（先保存当前修改，再转换）
  $("btn-to-pdf").onclick = (e) => runBtn(e.target, async () => {
    if (dirty || !manager) { const ok = await save(); if (ok === false) return; }
    const data = await api("/api/convert", { path, to: "pdf" });
    toast(data.message, data.output, !data.ok);
  });
}

// ---------- PDF 阅读模式（PDF.js：文字可选中、划词批注、搜索、打印）----------
async function bootPdf(name) {
  $("pdf-actions").classList.remove("hidden");
  $("ed-loading").remove();
  setStatus("加载中…");

  const frame = document.createElement("iframe");
  frame.style.cssText = "position:absolute;inset:0;width:100%;height:100%;border:0";
  // PDF.js v6 不解码 file 参数，改走官方 API：viewer 初始化后 open() 加载
  const load = () => {
    frame.src = `/static/pdfjs/web/viewer.html?file=&r=${Date.now()}`;
  };
  frame.addEventListener("load", async () => {
    try {
      const viewerApp = frame.contentWindow.PDFViewerApplication;
      await viewerApp.initializedPromise;
      await viewerApp.open({ url: `/api/file/raw?path=${encodeURIComponent(path)}&t=${Date.now()}` });
      setStatus("就绪 · 文字可选中，工具栏可高亮/手写批注");
    } catch (e) {
      setStatus("PDF 加载失败: " + String(e).slice(0, 120));
    }
  });
  load();
  $("ed-host").appendChild(frame);

  // 保存标注：从 PDF.js 取含批注的完整 PDF 字节，原子写回原文件
  $("btn-pdf-save").onclick = (e) => runBtn(e.target, async () => {
    try {
      const viewerApp = frame.contentWindow.PDFViewerApplication;
      if (!viewerApp?.pdfDocument) { toast("阅读器尚未就绪", null, true); return; }
      const bytes = await viewerApp.pdfDocument.saveDocument();
      const resp = await fetch(`/api/file/save?path=${encodeURIComponent(path)}`, {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: bytes,
      });
      const data = await resp.json();
      toast(data.message, null, !data.ok);
    } catch (err) {
      toast("保存失败: " + err, null, true);
    }
  });

  // "更多"下拉
  const menu = $("pdf-more-menu");
  $("btn-pdf-more").onclick = (e) => { e.stopPropagation(); menu.classList.toggle("hidden"); };
  window.addEventListener("click", () => menu.classList.add("hidden"));

  const act = (fn) => async (e) => { menu.classList.add("hidden"); await runBtn($("btn-pdf-more"), fn); };

  $("btn-pdf-to-word").onclick = (e) => runBtn(e.target, async () => {
    const data = await api("/api/pdf/to-word", { path });
    toast(data.message, data.output, !data.ok);
  });
  $("btn-pdf-ocr").onclick = (e) => runBtn(e.target, async () => {
    setStatus("正在识别文字（首次运行需加载模型，稍等）…");
    const data = await api("/api/pdf/ocr", { path });
    toast(data.message, null, !data.ok);
    if (data.ok) load();
    setStatus("就绪");
  });
  $("btn-pdf-to-xlsx").onclick = act(async () => {
    const data = await api("/api/pdf/to-xlsx", { path });
    toast(data.message, data.output, !data.ok);
  });
  $("btn-pdf-to-images").onclick = act(async () => {
    const data = await api("/api/pdf/to-images", { path });
    if (data.ok && data.output) api("/api/reveal", { path: data.output + "/第001页.png" });
    toast(data.message, null, !data.ok);
  });
  $("btn-pdf-extract").onclick = act(async () => {
    const pages = await window.WPE.wpePrompt("抽取页面", "", "要抽取的页码，如 1-3,7");
    if (!pages) return;
    const data = await api("/api/pdf/split", { path, pages });
    toast(data.message, data.output, !data.ok);
  });
  $("btn-pdf-merge").onclick = act(async () => {
    const files = await pickFiles(true);
    if (!files || !files.length) return;
    const data = await api("/api/pdf/merge", { paths: [path, ...files] });
    toast(data.message, data.output, !data.ok);
  });
  $("btn-pdf-replace").onclick = act(async () => {
    const find = await window.WPE.wpePrompt("查找替换", "", "查找文本（需与 PDF 文字完全一致）");
    if (!find) return;
    const replace = await window.WPE.wpePrompt("替换为", "", "替换为（留空 = 删除）");
    if (replace === null) return;
    const data = await api("/api/pdf/replace", { path, find, replace });
    toast(data.message, null, !data.ok);
    if (data.ok) load();
  });
  $("btn-pdf-rotate").onclick = act(async () => {
    const pages = await window.WPE.wpePrompt("旋转页面", "", "要旋转的页码，如 1-3（留空 = 全部）");
    if (pages === null) return;
    const data = await api("/api/pdf/rotate", { path, pages, degrees: 90 });
    toast(data.message, null, !data.ok);
    if (data.ok) load();
  });
  $("btn-pdf-delete").onclick = act(async () => {
    const pages = await window.WPE.wpePrompt("删除页面", "", "要删除的页码，如 2,5");
    if (!pages) return;
    const c = await window.WPE.wpeConfirm("删除页面", `确定删除第 ${pages} 页吗？会自动备份到 ~/.wpe/backups。`, { okLabel: "删除", danger: true });
    if (c !== "ok") return;
    const data = await api("/api/pdf/delete-pages", { path, pages });
    toast(data.message, null, !data.ok);
    if (data.ok) load();
  });
}

// ---------- 入口 ----------
async function main() {
  if (!path) { $("ed-loading").textContent = "缺少文件路径参数"; return; }
  if (EMBEDDED) document.body.classList.add("embedded");  // 外壳内精简顶栏（标签栏已有品牌和文件名）
  try {
    SETTINGS = await api("/api/settings");
    IS_DARK = SETTINGS.dark === "dark" ||
      (SETTINGS.dark === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
    document.body.classList.toggle("dark", IS_DARK);
  } catch { /* 设置读取失败用默认值 */ }
  const name = decodeURIComponent(path.split("/").pop());
  document.title = `${name} — WPE`;
  $("ed-title").textContent = name;

  let ext = (name.split(".").pop() || "").toLowerCase();
  if (ext === "pdf") { bootPdf(name); return; }

  if (OLD_EXT_MAP[ext]) {
    const newExt = OLD_EXT_MAP[ext];
    savePath = path.replace(/\.[^.]+$/, "." + newExt);
    ext = newExt;
    setStatus(`兼容格式 · 保存时另存为 .${newExt}`);
  }
  const fileType = EXT_TYPE[ext];
  if (!fileType) { $("ed-loading").textContent = `暂不支持在 WPE 内打开 .${ext}`; return; }
  try {
    await bootOffice(name, fileType);
  } catch (e) {
    // 任何未捕获异常都要落到可见错误，绝不允许无限转圈
    const el = $("ed-loading");
    if (el) el.textContent = `打开失败：${String(e && e.message || e).slice(0, 200)}`;
  }
}

// Electron 壳里把文件拖到编辑区也能打开
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault();
  if (!window.wpeShell) return;
  for (const f of e.dataTransfer.files) {
    const p = window.wpeShell.pathForFile(f);
    if (p) openPath(p);
  }
});

// ---------- 一键分享（Electron 三通道 + Finder 兜底）----------
(() => {
  const menu = $("share-menu");
  const shell = window.wpeShell;
  // 非 Electron 壳（开发浏览器/Chrome 模式）：只留 Finder 显示
  if (!shell?.shareFile) ["share-system", "share-copy", "share-drag"].forEach((id) => $(id).classList.add("hidden"));
  // 系统分享面板是 macOS 专属能力；Windows 版 Electron 自动隐藏该项（复制/拖拽仍可用）
  else if (shell.platform && shell.platform !== "darwin") $("share-system").classList.add("hidden");

  // 分享目标：老格式编辑过的话优先分享另存出的新格式文件（内容最新）
  async function shareTarget() {
    if (savePath !== path) {
      try {
        const info = await api(`/api/file/info?path=${encodeURIComponent(savePath)}`);
        if (info.ok) return savePath;
      } catch { /* 探测失败就用原文件 */ }
    }
    return path;
  }

  $("btn-share").onclick = async (e) => {
    e.stopPropagation();
    // 有未保存修改先落盘，保证分享出去的是最新内容
    if (dirty && !saving && typeof save === "function") { try { await save(); } catch { /* 保存失败仍可分享旧版 */ } }
    menu.classList.toggle("hidden");
  };
  window.addEventListener("click", () => menu.classList.add("hidden"));

  $("share-system").onclick = async () => {
    menu.classList.add("hidden");
    const r = await shell.shareFile(await shareTarget());
    if (!r?.ok) toast(r?.message || "分享菜单打开失败", null, true);
  };
  $("share-copy").onclick = async () => {
    menu.classList.add("hidden");
    const r = await shell.copyFile(await shareTarget());
    toast(r?.ok ? "文件已复制 — 去微信/Telegram 聊天框 ⌘V 粘贴即可" : (r?.message || "复制失败"), null, !r?.ok);
  };
  $("share-drag").addEventListener("dragstart", async (e) => {
    e.preventDefault();  // 交给 Electron 原生拖拽
    shell.dragFile(await shareTarget());
    menu.classList.add("hidden");
  });
  $("share-reveal").onclick = async () => {
    menu.classList.add("hidden");
    await api("/api/reveal", { path: await shareTarget() });
  };
})();

$("btn-back").onclick = async () => {
  if (EMBEDDED) {
    // 多标签外壳里：只是切回首页标签，文档保持打开，无需确认
    window.parent.postMessage({ type: "go-home" }, "*");
    return;
  }
  if (dirty) {
    const r = await window.WPE.wpeSavePrompt(decodeURIComponent(path.split("/").pop()));
    if (r === "cancel") return;
    if (r === "save") { const ok = await save(); if (ok === false) return; }
  }
  location.href = "/";
};

// 外壳关闭脏标签时请求"保存/不保存/取消"决策
window.addEventListener("message", async (e) => {
  if ((e.data || {}).type !== "confirm-close") return;
  let decision = "discard";
  if (dirty) {
    const r = await window.WPE.wpeSavePrompt(decodeURIComponent(path.split("/").pop()));
    if (r === "cancel") decision = "cancel";
    else if (r === "save") { const ok = await save(); decision = ok === false ? "cancel" : "discard"; }
  }
  window.parent.postMessage({ type: "close-decision", id: e.data.id, decision }, "*");
});
$("ed-toast-close").onclick = () => $("ed-toast").classList.add("hidden");

main();
