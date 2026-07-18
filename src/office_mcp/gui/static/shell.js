/* WPE 外壳：WPS 式多标签管理。每个标签一个独立 iframe（首页固定，文档可关闭）。 */

const tabsBox = document.getElementById("tabs");
const framesBox = document.getElementById("frames");
const tabs = new Map(); // id -> {path, tabEl, frameEl, dirty}
let activeId = null;

const ICON = {
  docx: ["ti-word", "W"], doc: ["ti-word", "W"], odt: ["ti-word", "W"], txt: ["ti-word", "T"],
  xlsx: ["ti-excel", "X"], xls: ["ti-excel", "X"], ods: ["ti-excel", "X"], csv: ["ti-excel", "C"],
  pptx: ["ti-ppt", "P"], ppt: ["ti-ppt", "P"], odp: ["ti-ppt", "P"],
  pdf: ["ti-pdf", "P"],
};

function activate(id) {
  if (!tabs.has(id)) return;
  activeId = id;
  for (const [tid, t] of tabs) {
    t.tabEl.classList.toggle("active", tid === id);
    t.frameEl.classList.toggle("active", tid === id);
  }
  const t = tabs.get(id);
  document.title = id === "home" ? "WPE" : `${(t.path || "").split("/").pop()} — WPE`;
  updateAiDoc?.();
}

function addTab({ id, name, iconClass, iconLetter, src, closable }) {
  const tabEl = document.createElement("div");
  tabEl.className = "tab";
  tabEl.innerHTML = `<span class="tab-icon ${iconClass}">${iconLetter}</span>
    <span class="tab-name"></span><span class="tab-dirty">●</span>`;
  tabEl.querySelector(".tab-name").textContent = name;
  // 拖拽排序（首页标签固定不动）
  if (closable) {
    tabEl.draggable = true;
    tabEl.addEventListener("dragstart", (e) => {
      e.dataTransfer.setData("text/tab-id", id);
      e.dataTransfer.effectAllowed = "move";
    });
  }
  tabEl.addEventListener("dragover", (e) => {
    if (!closable) return;  // 不允许拖到首页前面
    e.preventDefault();
  });
  tabEl.addEventListener("drop", (e) => {
    e.preventDefault();
    const dragId = e.dataTransfer.getData("text/tab-id");
    if (!dragId || dragId === id || !tabs.has(dragId) || !closable) return;
    const dragged = tabs.get(dragId).tabEl;
    const rect = tabEl.getBoundingClientRect();
    if (e.clientX < rect.left + rect.width / 2) tabsBox.insertBefore(dragged, tabEl);
    else tabsBox.insertBefore(dragged, tabEl.nextSibling);
  });
  if (closable) {
    const close = document.createElement("button");
    close.className = "tab-close";
    close.textContent = "×";
    close.title = "关闭标签页";
    close.onclick = (e) => { e.stopPropagation(); closeTab(id); };
    tabEl.appendChild(close);
  }
  tabEl.onclick = () => activate(id);
  if (closable) tabEl.oncontextmenu = (e) => { e.preventDefault(); tabContextMenu(e.clientX, e.clientY, id); };
  tabsBox.appendChild(tabEl);

  const frameEl = document.createElement("iframe");
  frameEl.src = src;
  framesBox.appendChild(frameEl);

  tabs.set(id, { path: null, tabEl, frameEl, dirty: false });
  return tabs.get(id);
}

function openDoc(path) {
  for (const [tid, t] of tabs) {
    if (t.path === path) { activate(tid); return; }  // 已打开：切过去
  }
  const name = decodeURIComponent(path.split("/").pop());
  const ext = (name.split(".").pop() || "").toLowerCase();
  const [iconClass, iconLetter] = ICON[ext] || ["ti-home", "?"];
  const id = "doc-" + Date.now() + Math.random().toString(36).slice(2, 6);
  const tab = addTab({
    id, name, iconClass, iconLetter, closable: true,
    src: `/static/editor.html?path=${encodeURIComponent(path)}`,
  });
  tab.path = path;
  activate(id);
}

const closedStack = [];  // 最近关闭的文档路径（⌘⇧T 恢复）
const closeWaiters = new Map();

function reallyClose(id) {
  const t = tabs.get(id);
  if (!t) return;
  if (t.path) closedStack.push(t.path);
  t.tabEl.remove();
  t.frameEl.remove();
  tabs.delete(id);
  if (activeId === id) activate([...tabs.keys()].pop() || "home");
}

async function closeTab(id) {
  const t = tabs.get(id);
  if (!t || id === "home") return;
  if (t.dirty) {
    // 让编辑器 iframe 弹"保存/不保存/取消"三选一并处理保存
    const reqId = "c" + Date.now();
    const decision = await new Promise((resolve) => {
      closeWaiters.set(reqId, resolve);
      t.frameEl.contentWindow.postMessage({ type: "confirm-close", id: reqId }, "*");
      setTimeout(() => { if (closeWaiters.has(reqId)) { closeWaiters.delete(reqId); resolve("discard"); } }, 120000);
    });
    if (decision === "cancel") return;
  }
  reallyClose(id);
}

function tabContextMenu(x, y, id) {
  window.WPE.wpeContextMenu(x, y, [
    { label: "关闭标签", icon: "close", fn: () => closeTab(id) },
    { label: "关闭其他标签", fn: () => [...tabs.keys()].filter((k) => k !== id && k !== "home").forEach(closeTab) },
    { label: "关闭右侧标签", fn: () => {
        const ids = [...tabs.keys()]; const i = ids.indexOf(id);
        ids.slice(i + 1).filter((k) => k !== "home").forEach(closeTab);
      } },
    { sep: true },
    { label: "复制文件路径", icon: "rename", fn: () => navigator.clipboard?.writeText(tabs.get(id)?.path || "") },
    { label: "在 Finder 中显示", icon: "folder", fn: () => fetch("/api/reveal", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: tabs.get(id)?.path }) }) },
  ]);
}

// 首页固定标签
addTab({ id: "home", name: "首页", iconClass: "ti-home", iconLetter: "⌂", src: "/static/home.html", closable: false });
activate("home");

// 深色模式（跟随设置；标签栏本身已是深色，这里处理内容区底色）
let hasClaude = true;  // Windows 便携版通常没有 claude CLI，自动引擎据此降级到内置 DeepSeek
fetch("/api/settings").then((r) => r.json()).then((s) => {
  const dark = s.dark === "dark" || (s.dark === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.body.classList.toggle("dark", dark);
  hasClaude = s.has_claude !== false;
}).catch(() => {});

// ---------- AI 助手侧栏 ----------
const aiPanel = document.getElementById("ai-panel");
const aiLog = document.getElementById("ai-log");
const aiInput = document.getElementById("ai-input");
const aiSend = document.getElementById("ai-send");
// ---------- 统一 AI 助手：一个对话，引擎在幕后自动路由 ----------
// 后端三通道（用户无感）：dsagent=Claude Code 框架×DeepSeek（默认主力）、
// deepseek=内置轻量循环（极速）、claude=Claude 模型（手动选，用 Anthropic 额度）
const aiSessions = { claude: "", deepseek: "", dsagent: "" };
let aiEngine = localStorage.getItem("wpe-ai-engine") || "auto";
let convBackend = null;  // 本轮对话已锁定的后端（避免多轮中途换引擎丢上下文）

const engineSel = document.getElementById("ai-engine");
engineSel.value = aiEngine;
engineSel.onchange = () => {
  aiEngine = engineSel.value;
  localStorage.setItem("wpe-ai-engine", aiEngine);
  convBackend = null;  // 手动换引擎 = 从下一句起用新引擎
};

// 简单任务走极速通道，复杂任务走智能体框架
const COMPLEX_HINT = /生成|翻译|整理|重组|重新组织|统计|分析|汇总|排版|检查|润色|扩写|缩写|大纲|所有|全部|每一?[页张行列]|做个?(PPT|表|文档|报告)/i;

function pickBackend(prompt) {
  if (convBackend) return convBackend;
  if (aiEngine === "fast") convBackend = "deepseek";
  else if (aiEngine === "claude") convBackend = "claude";
  else if (!hasClaude) convBackend = "deepseek";  // 无 claude CLI（如 Windows 便携版）→ 内置通道
  else convBackend = (prompt.length < 24 && !COMPLEX_HINT.test(prompt)) ? "deepseek" : "dsagent";
  return convBackend;
}

function activeDocPath() {
  const t = tabs.get(activeId);
  return activeId !== "home" && t ? t.path : "";
}

function updateAiDoc() {
  const el = document.getElementById("ai-doc");
  if (!el) return;
  const p = activeDocPath();
  el.textContent = "当前文档：" + (p ? p.split("/").pop() : "无（首页）");
  el.title = p || "";
}

function aiBubble(cls, text) {
  const div = document.createElement("div");
  div.className = "ai-msg " + cls;
  div.textContent = text;
  aiLog.appendChild(div);
  aiLog.scrollTop = aiLog.scrollHeight;
  return div;
}

document.getElementById("ai-toggle").onclick = () => { aiPanel.classList.toggle("hidden"); updateAiDoc(); };
document.getElementById("ai-close").onclick = () => aiPanel.classList.add("hidden");
document.getElementById("ai-new").onclick = () => {
  aiSessions.claude = aiSessions.deepseek = aiSessions.dsagent = "";
  convBackend = null;
  aiLog.innerHTML = "";
  aiBubble("ai", "新对话已开始。");
};

async function aiRun() {
  const prompt = aiInput.value.trim();
  if (!prompt || aiSend.disabled) return;
  aiInput.value = "";
  aiBubble("user", prompt);
  aiSend.disabled = true;
  const provider = pickBackend(prompt);  // 幕后路由，会话内保持同一后端
  const pet = document.getElementById("wpe-pet");
  pet?.classList.remove("happy", "sad");
  pet?.classList.add("working");
  const thinking = aiBubble("ai thinking", "🐳 正在执行…");
  let data;
  try {
    if (provider === "deepseek" || provider === "dsagent") {
      // 流式：NDJSON 逐行读取，实时把"正在做什么"写进气泡
      const resp = await fetch("/api/ai/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, doc_path: activeDocPath(), session_id: aiSessions[provider], provider }),
      });
      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      const steps = [];
      let buf = "";
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        let nl;
        while ((nl = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, nl).trim();
          buf = buf.slice(nl + 1);
          if (!line) continue;
          let ev;
          try { ev = JSON.parse(line); } catch { continue; }
          if (ev.type === "step") {
            if (ev.text === "思考中…") {
              thinking.textContent = steps.length
                ? `${steps.join("\n")}\n🐳 思考中…` : "🐳 思考中…";
            } else {
              steps.push(`✓ ${ev.text}`);
              thinking.textContent = steps.join("\n");
            }
            aiLog.scrollTop = aiLog.scrollHeight;
          } else if (ev.type === "done") {
            data = ev;
          }
        }
      }
      if (!data) data = { ok: false, message: "连接中断（服务可能重启了）" };
    } else {
      const resp = await fetch("/api/ai/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, doc_path: activeDocPath(), session_id: aiSessions[provider], provider }),
      });
      data = await resp.json();
    }
  } catch (e) {
    data = { ok: false, message: String(e) };
  }
  thinking.remove();
  // 桌宠情绪反馈：成功开心跳两下，失败垂头一会儿
  pet?.classList.remove("working");
  pet?.classList.add(data.ok ? "happy" : "sad");
  setTimeout(() => pet?.classList.remove("happy", "sad"), data.ok ? 1400 : 2600);
  if (data.ok) {
    aiSessions[provider] = data.session_id || aiSessions[provider];
    aiBubble("ai", data.result || "（已完成）");
    // 文档可能被 AI 修改：活动标签无未保存修改时自动刷新
    const t = tabs.get(activeId);
    if (activeId !== "home" && t && !t.dirty) t.frameEl.contentWindow.location.reload();
    // 老格式自动转换出的新文件：直接开进标签页
    (data.open_paths || []).forEach((p) => openDoc(p));
  } else {
    aiBubble("error", data.message || "执行失败");
  }
  aiSend.disabled = false;
  aiInput.focus();
}

aiSend.onclick = aiRun;
aiInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); aiRun(); }
});

// ---------- 小鲸鱼宠物：悬浮 DeepSeek 入口（可拖动；点击开关 AI 面板） ----------
(() => {
  const pet = document.getElementById("wpe-pet");
  if (!pet) return;
  // 恢复上次位置
  try {
    const saved = JSON.parse(localStorage.getItem("wpe-pet-pos") || "null");
    if (saved) { pet.style.left = saved.x + "px"; pet.style.top = saved.y + "px"; pet.style.right = "auto"; pet.style.bottom = "auto"; }
  } catch { /* 位置数据坏了就用默认 */ }
  let drag = null;
  pet.addEventListener("pointerdown", (e) => {
    const r = pet.getBoundingClientRect();
    drag = { dx: e.clientX - r.left, dy: e.clientY - r.top, moved: false };
    pet.setPointerCapture(e.pointerId);
  });
  pet.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const x = e.clientX - drag.dx, y = e.clientY - drag.dy;
    if (!drag.moved && Math.hypot(e.movementX, e.movementY) < 2) return;
    drag.moved = true;
    pet.classList.add("dragging");
    const mx = Math.max(4, Math.min(innerWidth - 58, x));
    const my = Math.max(4, Math.min(innerHeight - 58, y));
    pet.style.left = mx + "px"; pet.style.top = my + "px";
    pet.style.right = "auto"; pet.style.bottom = "auto";
  });
  pet.addEventListener("pointerup", () => {
    if (!drag) return;
    const wasDrag = drag.moved;
    drag = null;
    pet.classList.remove("dragging");
    if (wasDrag) {
      const r = pet.getBoundingClientRect();
      localStorage.setItem("wpe-pet-pos", JSON.stringify({ x: r.left, y: r.top }));
      return;  // 拖动结束不触发点击
    }
    // 点击：开关 AI 助手面板
    aiPanel.classList.toggle("hidden");
    if (!aiPanel.classList.contains("hidden")) { updateAiDoc(); aiInput.focus(); }
  });
})();

// ---------- Electron 壳集成：文件关联 / 菜单 / 拖拽 ----------
if (window.wpeShell) {
  window.wpeShell.onOpen((p) => openDoc(p));
  window.wpeShell.onSave(() => {
    const t = tabs.get(activeId);
    if (t && activeId !== "home") t.frameEl.contentWindow.postMessage({ type: "save" }, "*");
  });
  window.wpeShell.onAbout(() => {
    activate("home");
    tabs.get("home").frameEl.contentWindow.postMessage({ type: "show-about" }, "*");
  });
}
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => {
  e.preventDefault();
  if (!window.wpeShell) return;
  for (const f of e.dataTransfer.files) {
    const p = window.wpeShell.pathForFile(f);
    if (p) openDoc(p);
  }
});

// ＋ 新建：切到首页并展开"新建"面板
document.getElementById("tab-add").onclick = () => {
  activate("home");
  tabs.get("home").frameEl.contentWindow.postMessage({ type: "show-new" }, "*");
};

// 子页面消息：打开文档 / 回首页 / 脏状态
window.addEventListener("message", (e) => {
  const msg = e.data || {};
  if (msg.type === "open" && msg.path) openDoc(msg.path);
  else if (msg.type === "go-home") activate("home");
  else if (msg.type === "close-decision" && closeWaiters.has(msg.id)) {
    closeWaiters.get(msg.id)(msg.decision);
    closeWaiters.delete(msg.id);
  }
  else if (msg.type === "dirty" && msg.path) {
    for (const t of tabs.values()) {
      if (t.path === msg.path) {
        t.dirty = !!msg.value;
        t.tabEl.classList.toggle("dirty", t.dirty);
      }
    }
  }
});

// ---------- 快捷键：⌘W 关标签 / ⌘1-9 切标签 / ⌘⇧T 恢复关闭 ----------
window.addEventListener("keydown", (e) => {
  if (!(e.metaKey || e.ctrlKey)) return;
  if (e.key.toLowerCase() === "w" && !e.shiftKey) {
    if (activeId !== "home") { e.preventDefault(); closeTab(activeId); }
  } else if (e.key.toLowerCase() === "t" && e.shiftKey) {
    e.preventDefault();
    const p = closedStack.pop();
    if (p) openDoc(p);
  } else if (/^[1-9]$/.test(e.key)) {
    const ids = [...tabs.keys()];
    if (ids[+e.key - 1]) { e.preventDefault(); activate(ids[+e.key - 1]); }
  }
});

window.addEventListener("beforeunload", (e) => {
  for (const t of tabs.values()) {
    if (t.dirty) { e.preventDefault(); e.returnValue = ""; return; }
  }
});
