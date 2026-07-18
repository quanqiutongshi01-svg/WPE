const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("wpeShell", {
  onOpen: (cb) => ipcRenderer.on("wpe-open", (_e, p) => cb(p)),
  onSave: (cb) => ipcRenderer.on("wpe-save", () => cb()),
  onAbout: (cb) => ipcRenderer.on("wpe-about", () => cb()),
  // 拖拽的 File 对象 → 绝对路径（仅 Electron 提供此能力）
  pathForFile: (file) => {
    try { return webUtils.getPathForFile(file); } catch { return null; }
  },
  // 原生打印对话框直出（隐藏窗口加载 PDF 后 print）
  printPdf: (pdfPath) => ipcRenderer.invoke("wpe-print-pdf", pdfPath),
  // 一键分享三通道（系统分享面板仅 macOS；Windows 端前端按 platform 隐藏）
  platform: process.platform,
  // 原生文件对话框（Windows 便携版没有 osascript，全平台统一走这里）
  pickOpen: () => ipcRenderer.invoke("wpe-pick-open"),
  pickSave: (name) => ipcRenderer.invoke("wpe-pick-save", name),
  relaunch: () => ipcRenderer.send("wpe-relaunch"),
  shareFile: (p) => ipcRenderer.invoke("wpe-share-file", p),
  copyFile: (p) => ipcRenderer.invoke("wpe-copy-file", p),
  dragFile: (p) => ipcRenderer.send("wpe-drag-file", p),
});
