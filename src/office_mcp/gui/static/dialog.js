/* WPE 统一对话框：替代原生 prompt/confirm，主题跟随 body.dark，Enter/Esc 快捷键。
   wpeDialog.show({title, message, fields, buttons, danger}) -> Promise<{button, values}>
   wpeDialog.confirm(message, opts) -> Promise<boolean>
   wpeDialog.prompt(label, opts) -> Promise<string|null> */

window.wpeDialog = (() => {
  const css = `
  .wpe-dlg-overlay { position: fixed; inset: 0; z-index: 500; background: rgba(15,18,24,.45);
    display: flex; align-items: center; justify-content: center;
    animation: wpeDlgFade .16s ease; }
  .wpe-dlg { background: #fff; color: #23272f; border-radius: 14px; min-width: 340px; max-width: 460px;
    padding: 22px 24px 18px; box-shadow: 0 18px 60px rgba(0,0,0,.35);
    animation: wpeDlgPop .18s cubic-bezier(.2,.9,.3,1.2); }
  body.dark .wpe-dlg { background: #232a33; color: #d8dee8; }
  .wpe-dlg h3 { font