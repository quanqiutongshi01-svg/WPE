/* WPE 共享 UI 库：自绘 SVG 图标 + 自定义对话框（取代 prompt/confirm/alert）。
   在 app.js / editor.js / shell.js 之前引入。 */

// ---------- 图标系统（统一 1.75 线宽、圆角线条风格） ----------
const WPE_ICONS = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20h5v-6h4v6h5V9.5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  gear: '<circle cx="12" cy="12" r="3.2"/><path d="M12 2.5v3M12 18.5v3M21.5 12h-3M5.5 12h-3M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1M18.4 18.4l-2.1-2.1M7.7 7.7 5.6 5.6"/>',
  ai: '<rect x="4.5" y="7" width="15" height="11" rx="3"/><path d="M9 3.5v3.5M15 3.5v3.5M2.5 12h2M19.5 12h2"/><circle cx="9.2" cy="12.3" r="1.1" fill="currentColor" stroke="none"/><circle cx="14.8" cy="12.3" r="1.1" fill="currentColor" stroke="none"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m20 20-3.6-3.6"/>',
  open: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  star: '<path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 17.9 6.8 20.6l1-5.8L3.5 9.7l5.9-.9z"/>',
  grid: '<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  save: '<path d="M5 3h11l3 3v13a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M8 3v5h7V3M8 21v-7h8v7"/>',
  print: '<path d="M7 9V3h10v6M7 18H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2M7 14h10v7H7z"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/>',
  rename: '<path d="M4 20h16M4 20v-4L15 5l4 4L8 20z"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v4h-4"/>',
  back: '<path d="M15 5 8 12l7 7"/>',
  more: '<circle cx="5" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="19" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
  send: '<path d="M4 12 20 4l-6 16-3-7z"/>',
  broom: '<path d="M14 3 21 10M11 6l7 7M4 20l6-2 6-6-4-4-6 6z"/>',
};

// 文件类型图标：字母牌 + 品牌色，比纯色块精致（圆角、书脊折角）
const FILE_TYPE = {
  docx: { c: "#2b5ce6", t: "W" }, doc: { c: "#2b5ce6", t: "W" },
  xlsx: { c: "#1f9d55", t: "X" }, xls: { c: "#1f9d55", t: "X" },
  pptx: { c: "#e8582d", t: "P" }, ppt: { c: "#e8582d", t: "P" },
  pdf: { c: "#d93a3a", t: "PDF" },
  odt: { c: "#2b5ce6", t: "W" }, txt: { c: "#5b6573", t: "T" },
  ods: { c: "#1f9d55", t: "X" }, csv: { c: "#1f9d55", t: "C" },
  odp: { c: "#e8582d", t: "P" },
};

function wpeIcon(name, size = 20) {
  const body = WPE_ICONS[name] || "";
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none"
    stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"
    class="wpe-ic">${body}</svg>`;
}

function fileTypeSVG(ext, size = 40) {
  const spec = FILE_TYPE[(ext || "").toLowerCase()] || { c: "#8a94a3", t: "?" };
  const fs = spec.t.length > 1 ? size * 0.26 : size * 0.42;
  return `<svg viewBox="0 0 40 48" width="${size}" height="${size * 1.2}" class="wpe-file-ic">
    <path d="M6 2h20l8 8v34a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2z" fill="${spec.c}"/>
    <path d="M26 2v6a2 2 0 0 0 2 2h6" fill="rgba(255,255,255,.28)"/>
    <text x="20" y="34" font-size="${fs}" font-weight="800" fill="#fff"
      text-anchor="middle" font-family="-apple-system,sans-serif">${spec.t}</text>
  </svg>`;
}

function setIcon(el, name, size) { if (el) el.innerHTML = wpeIcon(name, size); }

// 页面里所有 [data-icon] 元素自动填充
function hydrateIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach((el) => {
    el.innerHTML = wpeIcon(el.dataset.icon, +el.dataset.iconSize || 20) + (el.dataset.label ? `<span>${el.dataset.label}</span>` : "");
  });
}

// ---------- 自定义对话框（替代 prompt / confirm / alert） ----------
function wpeModal({ title, body, actions }) {
  return new Promise((resolve) => {
    const back = document.createElement("div");
    back.className = "wpe-modal-back";
    const card = document.createElement("div");
    card.className = "wpe-modal-card";
    card.innerHTML = `<div class="wpe-modal-title">${title || ""}</div><div class="wpe-modal-body"></div><div class="wpe-modal-actions"></div>`;
    card.querySelector(".wpe-modal-body").append(body);
    const actionsEl = card.querySelector(".wpe-modal-actions");
    const close = (val) => { back.classList.remove("show"); setTimeout(() => back.remove(), 160); resolve(val); };
    for (const a of actions) {
      const btn = document.createElement("button");
      btn.className = "wpe-btn" + (a.primary ? " primary" : "") + (a.danger ? " danger" : "");
      btn.textContent = a.label;
      btn.onclick = () => close(a.value);
      actionsEl.appendChild(btn);
    }
    back.appendChild(card);
    back.onclick = (e) => { if (e.target === back) close(undefined); };
    document.body.appendChild(back);
    requestAnimationFrame(() => back.classList.add("show"));
    const firstInput = body.querySelector?.("input,textarea");
    if (firstInput) setTimeout(() => { firstInput.focus(); firstInput.select?.(); }, 60);
  });
}

async function wpePrompt(title, defaultValue = "", placeholder = "") {
  const wrap = document.createElement("div");
  const input = document.createElement("input");
  input.type = "text";
  input.className = "wpe-input";
  input.value = defaultValue;
  input.placeholder = placeholder;
  wrap.appendChild(input);
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") wrap.closest(".wpe-modal-card").querySelector(".wpe-btn.primary")?.click();
  });
  const ok = await wpeModal({
    title, body: wrap,
    actions: [{ label: "取消", value: false }, { label: "确定", value: true, primary: true }],
  });
  return ok ? input.value.trim() : null;
}

async function wpeConfirm(title, message, opts = {}) {
  const body = document.createElement("div");
  body.className = "wpe-modal-text";
  body.textContent = message;
  return wpeModal({
    title, body,
    actions: [
      { label: opts.cancelLabel || "取消", value: "cancel" },
      { label: opts.okLabel || "确定", value: "ok", primary: !opts.danger, danger: opts.danger },
    ],
  });
}

// 三选一：保存 / 不保存 / 取消
async function wpeSavePrompt(name) {
  const body = document.createElement("div");
  body.className = "wpe-modal-text";
  body.textContent = `“${name}” 有未保存的修改，是否保存？`;
  return wpeModal({
    title: "保存更改",
    body,
    actions: [
      { label: "取消", value: "cancel" },
      { label: "不保存", value: "discard", danger: true },
      { label: "保存", value: "save", primary: true },
    ],
  });
}

// 轻量右键菜单
function wpeContextMenu(x, y, entries) {
  document.querySelectorAll(".wpe-ctx").forEach((m) => m.remove());
  const menu = document.createElement("div");
  menu.className = "wpe-ctx";
  for (const e of entries) {
    if (e.sep) { const hr = document.createElement("div"); hr.className = "wpe-ctx-sep"; menu.appendChild(hr); continue; }
    const b = document.createElement("button");
    b.className = e.danger ? "danger" : "";
    b.innerHTML = (e.icon ? wpeIcon(e.icon, 15) : "") + `<span>${e.label}</span>`;
    b.onclick = (ev) => { ev.stopPropagation(); menu.remove(); e.fn(); };
    menu.appendChild(b);
  }
  document.body.appendChild(menu);
  const w = menu.offsetWidth, h = menu.offsetHeight;
  menu.style.left = Math.min(x, innerWidth - w - 8) + "px";
  menu.style.top = Math.min(y, innerHeight - h - 8) + "px";
  requestAnimationFrame(() => menu.classList.add("show"));
  const off = () => { menu.remove(); window.removeEventListener("click", off); };
  setTimeout(() => window.addEventListener("click", off), 0);
}

window.WPE = { wpeIcon, fileTypeSVG, setIcon, hydrateIcons, wpeModal, wpePrompt, wpeConfirm, wpeSavePrompt, wpeContextMenu };
