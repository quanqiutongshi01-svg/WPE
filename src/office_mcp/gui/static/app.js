const $ = (id) => document.getElementById(id);
// ui.js 的这些函数已是全局声明（function ...），直接调用，不能再 const 重声明（普通 script 共享顶层词法作用域会冲突）

hydrateIcons();

// ---------- 视图切换 ----------
document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".nav-item").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
    btn.classList.add("active");
    $("view-" + btn.dataset.view).classList.add("active");
    if (btn.dataset.view === "home") loadRecent();
    if (btn.dataset.view === "settings") loadBackups();
  });
});

// ---------- API ----------
async function api(path, body) {
  try {
    const res = await fetch(path, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    return await res.json();
  } catch (e) {
    return { ok: false, message: "Error: 无法连接本地服务 " + e };
  }
}

// ---------- 结果提示 ----------
function toast(result) {
  const t = $("toast");
  t.classList.remove("hidden");
  t.classList.toggle("error", !result.ok);
  $("toast-msg").textContent = result.message;
  const actions = $("toast-actions");
  actions.innerHTML = "";
  if (result.ok && result.output) {
    const open = document.createElement("a");
    open.textContent = "打开";
    open.onclick = () => openPath(result.output);
    const reveal = document.createElement("a");
    reveal.textContent = "所在文件夹";
    reveal.onclick = () => api("/api/reveal", { path: result.output });
    actions.append(open, reveal);
  }
  clearTimeout(toast._timer);
  toast._timer = setTimeout(() => t.classList.add("hidden"), 12000);
}
$("toast-close").onclick = () => $("toast").classList.add("hidden");

async function run(btn, path, body) {
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.textContent = "处理中…";
  const result = await api(path, body);
  btn.disabled = false;
  btn.innerHTML = old;
  toast(result);
  return result;
}

async function pickFiles(multiple) {
  // Electron 壳优先用原生对话框（Windows 便携版没有 osascript）；否则退回后端 osascript
  const shell = window.wpeShell || window.parent?.wpeShell;
  if (shell?.pickOpen) {
    const p = await shell.pickOpen();
    return p ? [p] : null;
  }
  const data = await api("/api/pick", { multiple });
  return data.ok ? data.paths : null;
}

// ---------- 打开路由 ----------
const EMBED_EXTS = new Set(["docx", "xlsx", "pptx", "doc", "xls", "ppt",
                            "odt", "ods", "odp", "csv", "txt", "pdf"]);
function openPath(p) {
  const ext = p.split(".").pop().toLowerCase();
  if (EMBED_EXTS.has(ext)) {
    if (window.parent !== window) window.parent.postMessage({ type: "open", path: p }, "*");
    else location.href = `/static/editor.html?path=${encodeURIComponent(p)}`;
    return Promise.resolve({ ok: true, message: "" });
  }
  return api("/api/open", { path: p });
}

// 外壳消息 & 拖拽
window.addEventListener("message", (e) => {
  const t = (e.data || {}).type;
  if (t === "show-new") document.querySelector('[data-view="new"]')?.click();
  if (t === "show-about") $("about-modal").classList.remove("hidden");
});
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault();
  if (!window.wpeShell) return;
  for (const f of e.dataTransfer.files) {
    const p = window.wpeShell.pathForFile(f);
    if (p) openPath(p);
  }
});

// ---------- 设置 ----------
function applyDark(mode) {
  const dark = mode === "dark" || (mode === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.body.classList.toggle("dark", dark);
}
async function loadSettings() {
  const s = await api("/api/settings");
  applyDark(s.dark);
  $("set-dir").value = s.new_doc_dir || "";
  $("set-autosave").value = s.autosave_seconds ?? 30;
  $("set-dark").value = s.dark || "auto";
  $("set-dskey").value = s.deepseek_api_key || "";
  $("new-dir-hint").textContent = `新文件保存在 ${s.new_doc_dir}（可在设置中修改），创建后在新标签页中打开。`;
}
$("btn-save-settings").onclick = async (e) => {
  const result = await run(e.target, "/api/settings", {
    new_doc_dir: $("set-dir").value.trim(),
    autosave_seconds: Math.max(0, parseInt($("set-autosave").value || "0", 10)),
    dark: $("set-dark").value,
    deepseek_api_key: $("set-dskey").value.trim(),
  });
  if (result.ok) { loadSettings(); toast({ ok: true, message: "设置已保存" }); }
};
$("about-link").onclick = () => $("about-modal").classList.remove("hidden");
$("about-close").onclick = () => $("about-modal").classList.add("hidden");

// ---------- 软件更新 & 日志上报 ----------
let pendingPackUrl = "";
let notifiedVersion = "";  // 已经弹过提示的版本，避免每次定期检查都重复打扰
function markUpdateBadge(latest) {
  // 在"设置"导航项上挂一个红点 + 文案，运行中也能一眼看到有更新
  const nav = document.querySelector('.nav-item[data-view="settings"]');
  if (nav && !nav.querySelector(".update-badge")) {
    const dot = document.createElement("span");
    dot.className = "update-badge";
    dot.title = `发现新版本 v${latest}`;
    nav.appendChild(dot);
  }
}
async function checkUpdate(silent) {
  const info = $("update-info");
  try {
    const v = await api("/api/version");
    const d = await api("/api/update/check");
    if (!d.ok) {
      if (!silent) info.textContent = `当前版本：v${v.version} · ${d.message}`;
      return;
    }
    if (d.has_update) {
      pendingPackUrl = d.pack_url;
      info.textContent = `当前版本：v${d.current} → 发现新版本 v${d.latest}（更新包 ${d.pack_size_mb}MB）`;
      $("btn-do-update").classList.toggle("hidden", !d.pack_url);
      markUpdateBadge(d.latest);
      // 定期检查时只在版本变化时弹一次提示，点提示直接跳到设置页
      if (silent && notifiedVersion !== d.latest) {
        notifiedVersion = d.latest;
        toast({ ok: true, message: `发现新版本 v${d.latest} — 请到"设置"页点"下载并安装"` });
      }
    } else {
      info.textContent = `当前版本：v${d.current} · 已是最新`;
    }
  } catch { if (!silent) info.textContent = "检查更新失败（网络？）"; }
}
$("btn-check-update").onclick = () => checkUpdate(false);
$("btn-do-update").onclick = async (e) => {
  if (!pendingPackUrl) return;
  const r = await run(e.target, "/api/update/apply", { url: pendingPackUrl });
  if (r.ok) {
    $("btn-do-update").classList.add("hidden");
    $("btn-relaunch").classList.remove("hidden");
    $("update-info").textContent = r.message;
  }
};
$("btn-relaunch").onclick = () => {
  const shell = window.wpeShell || window.parent?.wpeShell;
  if (shell?.relaunch) shell.relaunch();
  else toast({ ok: true, message: "请手动关闭并重新打开 WPE" });
};
$("btn-report-log").onclick = async (e) => {
  const note = await wpePrompt("上传日志求助", "", "补充一句遇到了什么问题（可留空）");
  if (note === null) return;
  toast(await run(e.target, "/api/log/report", { note }));
};
// 启动时静默检查一次；之后每 3 小时自动再查——你一发布新版，运行中的 WPE 就会提示
setTimeout(() => checkUpdate(true), 2500);
setInterval(() => checkUpdate(true), 3 * 60 * 60 * 1000);

// ---------- 备份管理 ----------
async function loadBackups() {
  const d = await api("/api/backups");
  $("backup-info").textContent = d.ok
    ? `共 ${d.items.length} 个自动备份，占用 ${(d.total_kb / 1024).toFixed(1)} MB。每次保存/编辑 PDF 前会自动备份到 ~/.wpe/backups。`
    : "无法读取备份信息";
}
$("btn-open-backups").onclick = () => api("/api/reveal", { path: (window.__backupDir || "") });
$("btn-clear-cache").onclick = async (e) => {
  const r = await wpeConfirm("清理缓存", "将删除全部自动备份和缩略图缓存，释放磁盘空间。文档本身不受影响。", { okLabel: "清理", danger: true });
  if (r !== "ok") return;
  toast(await run(e.target, "/api/backups/clear"));
  loadBackups();
};

// ---------- 最近文档 ----------
let ALL_ITEMS = [];
let VIEW_MODE = localStorage.getItem("wpe-view") || "list";
let FILTER_EXTS = "";

function greeting() {
  const h = new Date().getHours();
  return h < 6 ? "夜深了" : h < 12 ? "上午好" : h < 14 ? "中午好" : h < 18 ? "下午好" : "晚上好";
}
function fmtTime(ts) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return sameDay ? `今天 ${hm}` : `${d.getMonth() + 1}月${d.getDate()}日 ${hm}`;
}
function groupOf(ts) {
  const d = new Date(ts * 1000), now = new Date();
  if (d.toDateString() === now.toDateString()) return "今天";
  const yes = new Date(now); yes.setDate(now.getDate() - 1);
  if (d.toDateString() === yes.toDateString()) return "昨天";
  if (ts * 1000 > now - 7 * 864e5) return "更早（7 天内）";
  return "更久之前";
}

function docContextMenu(x, y, item) {
  wpeContextMenu(x, y, [
    { label: "打开", icon: "open", fn: () => openPath(item.path) },
    { label: item.starred ? "取消星标" : "星标置顶", icon: "star", fn: async () => { await api("/api/recent/star", { path: item.path, starred: !item.starred }); loadRecent(); } },
    { label: "重命名…", icon: "rename", fn: async () => {
        const nn = await wpePrompt("重命名", item.name);
        if (!nn || nn === item.name) return;
        toast(await api("/api/file/rename", { path: item.path, new_name: nn })); loadRecent();
      } },
    { label: "在 Finder 中显示", icon: "folder", fn: () => api("/api/reveal", { path: item.path }) },
    { sep: true },
    { label: "从列表移除", icon: "close", fn: async () => { await api("/api/recent/remove", { path: item.path }); loadRecent(); } },
    { label: "移到废纸篓", icon: "trash", danger: true, fn: async () => {
        const r = await wpeConfirm("移到废纸篓", `把“${item.name}”移到废纸篓？可从废纸篓恢复。`, { okLabel: "移到废纸篓", danger: true });
        if (r !== "ok") return;
        toast(await api("/api/file/trash", { path: item.path })); loadRecent();
      } },
  ]);
}

function buildRow(item, grid) {
  const ext = item.name.split(".").pop().toLowerCase();
  const el = document.createElement("div");
  el.className = grid ? "doc-tile wpe-fade-in" : "recent-item wpe-fade-in";
  const thumb = `<img class="doc-thumb" loading="lazy" src="/api/thumb?path=${encodeURIComponent(item.path)}"
      onerror="this.replaceWith(Object.assign(document.createElement('span'),{innerHTML:WPE.fileTypeSVG('${ext}',${grid ? 46 : 34}),className:'thumb-fallback'}).firstChild)">`;
  if (grid) {
    el.innerHTML = `<div class="tile-thumb">${thumb}</div>
      <div class="tile-meta"><div class="tile-name"></div><div class="tile-time">${fmtTime(item.ts)}</div></div>
      <button class="recent-star ${item.starred ? "on" : ""}">${wpeIcon("star", 16)}</button>`;
  } else {
    el.innerHTML = `<span class="doc-icon-wrap">${fileTypeSVG(ext, 34)}</span>
      <span class="ri-body"><div class="recent-name"></div><div class="recent-path"></div></span>
      <button class="recent-star ${item.starred ? "on" : ""}">${wpeIcon("star", 17)}</button>
      <span class="recent-time">${fmtTime(item.ts)}</span>`;
  }
  el.querySelector(grid ? ".tile-name" : ".recent-name").textContent = item.name;
  if (!grid) el.querySelector(".recent-path").textContent = item.path;
  const star = el.querySelector(".recent-star");
  star.onclick = async (e) => { e.stopPropagation(); await api("/api/recent/star", { path: item.path, starred: !item.starred }); loadRecent(); };
  el.onclick = () => openPath(item.path);
  el.oncontextmenu = (e) => { e.preventDefault(); docContextMenu(e.clientX, e.clientY, item); };
  return el;
}

function renderRecent() {
  const keyword = ($("search").value || "").trim().toLowerCase();
  const exts = FILTER_EXTS ? FILTER_EXTS.split(",") : null;
  const list = $("recent-list");
  list.className = "recent-list" + (VIEW_MODE === "grid" ? " grid" : "");
  list.innerHTML = "";
  let items = ALL_ITEMS.filter((i) => {
    const ext = i.name.split(".").pop().toLowerCase();
    if (exts && !exts.includes(ext)) return false;
    return !keyword || i.name.toLowerCase().includes(keyword) || i.path.toLowerCase().includes(keyword);
  });
  if (!items.length) {
    list.innerHTML = `<div class="empty">${wpeIcon("folder", 40)}<div>${keyword || exts ? "没有匹配的文档" : "还没有最近文档。点右上角“打开”，或到“新建”里创建一个。"}</div></div>`;
    return;
  }
  const grid = VIEW_MODE === "grid";
  // 星标独立置顶组
  const starred = items.filter((i) => i.starred);
  const rest = items.filter((i) => !i.starred);
  const groups = [];
  if (starred.length) groups.push(["★ 星标", starred]);
  const byGroup = {};
  for (const it of rest) (byGroup[groupOf(it.ts)] ||= []).push(it);
  for (const g of ["今天", "昨天", "更早（7 天内）", "更久之前"]) if (byGroup[g]) groups.push([g, byGroup[g]]);

  for (const [title, arr] of groups) {
    const h = document.createElement("div");
    h.className = "group-head";
    h.textContent = `${title}  ·  ${arr.length}`;
    list.appendChild(h);
    const wrap = document.createElement("div");
    wrap.className = grid ? "tile-grid" : "row-group";
    arr.forEach((it) => wrap.appendChild(buildRow(it, grid)));
    list.appendChild(wrap);
  }
}

$("search").oninput = renderRecent;
document.querySelectorAll(".ftab").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".ftab").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); FILTER_EXTS = b.dataset.ext; renderRecent();
});
document.querySelectorAll(".vtoggle").forEach((b) => b.onclick = () => {
  document.querySelectorAll(".vtoggle").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); VIEW_MODE = b.dataset.mode; localStorage.setItem("wpe-view", VIEW_MODE); renderRecent();
});

async function loadRecent() {
  const data = await api("/api/recent");
  ALL_ITEMS = data.items || [];
  if (ALL_ITEMS[0]) window.__backupDir = null;
  renderRecent();
}

$("btn-open").onclick = async () => {
  const files = await pickFiles(false);
  if (files && files.length) { openPath(files[0]); setTimeout(loadRecent, 400); }
};

// ---------- 新建 ----------
document.querySelectorAll(".dc-ic").forEach((el) => el.innerHTML = fileTypeSVG(el.dataset.ext, 40));
document.querySelectorAll(".doc-card").forEach((card) => {
  card.addEventListener("click", async () => {
    const result = await run(card, "/api/new", { kind: card.dataset.kind, name: $("new-name").value });
    if (result.ok) { $("new-name").value = ""; if (result.output) await openPath(result.output); }
  });
});

// 应用初始化视图模式
document.querySelectorAll(".vtoggle").forEach((b) => b.classList.toggle("active", b.dataset.mode === VIEW_MODE));
$("greet").innerHTML = `<span class="greet-hi">${greeting()}</span><span class="greet-sub">继续你的工作，或开始一份新文档</span>`;

loadSettings();
loadRecent();
