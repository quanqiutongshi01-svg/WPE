/* WPE 图标系统：统一线条风格的 SVG（stroke 1.8 / 圆角端点），文件类型图标为品牌色实心。
   用法：WPE_ICONS.ui("search")  /  WPE_ICONS.file("docx") */

window.WPE_ICONS = (() => {
  const wrap = (inner) =>
    `<svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" ` +
    `stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${inner}</svg>`;

  const UI = {
    home: '<path d="M4 11l8-7 8 7"/><path d="M6 9.5V20h12V9.5"/><path d="M10 20v-5h4v5"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    newdoc: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M12 11v6M9 14h6"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M12 2.5l1.2 2.6 2.8-.5 1 2.7 2.7 1-.5 2.8 2.1 1.9-2.1 1.9.5 2.8-2.7 1-1 2.7-2.8-.5L12 21.5l-1.2-2.6-2.8.5-1-2.7-2.7-1 .5-2.8L2.7 12l2.1-1.9-.5-2.8 2.7-1 1-2.7 2.8.5z" stroke-width="1.2"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.5 4.5"/>',
    star: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z"/>',
    starFill: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z" fill="currentColor" stroke="none"/>',
    folder: '<path d="M3 6.5C3 5.7 3.7 5 4.5 5H9l2 2.5h8.5c.8 0 1.5.7 1.5 1.5V18c0 .8-.7 1.5-1.5 1.5h-15C3.7 19.5 3 18.8 3 18V6.5z"/>',
    ai: '<rect x="5" y="8" width="14" height="11" rx="3"/><circle cx="9.5" cy="13" r="1.2" fill="currentColor" stroke="none"/><circle cx="14.5" cy="13" r="1.2" fill="currentColor" stroke="none"/><path d="M9.5 16.5c1.5 1 3.5 1 5 0M12 8V5M12 5a1.5 1.5 0 10-.01 0"/>',
    close: '<path d="M6 6l12 12M18 6L6 18"/>',
    back: '<path d="M14 6l-6 6 6 6"/>',
    save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4"/><rect x="8" y="13" width="8" height="7"/>',
    saveAs: '<path d="M5 4h11l3 3v6"/><path d="M8 4v4h7V4"/><path d="M14.5 20.5l6-6-2-2-6 6-.5 2.5z"/>',
    print: '<path d="M7 8V3h10v5"/><rect x="4" y="8" width="16" height="8" rx="1.5"/><path d="M7 13h10v8H7z"/>',
    pdf: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/><path d="M9 15.5c2-.5 4.5-3 4-4.5-.4-1.2-2-.8-1.7.7.3 1.6 2.4 3.4 4.7 3.3"/>',
    grid: '<rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/>',
    list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="5" cy="6" r="1" fill="currentColor" stroke="none"/><circle cx="5" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="5" cy="18" r="1" fill="currentColor" stroke="none"/>',
    clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    trash: '<path d="M4.5 6.5h15M9.5 6.5V4.5h5v2M6.5 6.5l1 13.5h9l1-13.5"/><path d="M10 10.5v6M14 10.5v6"/>',
    pencil: '<path d="M4 20l.8-3.8L16.5 4.5a1.9 1.9 0 012.7 0l.3.3a1.9 1.9 0 010 2.7L7.8 19.2z"/>',
    reveal: '<path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    copy: '<rect x="9" y="9" width="11" height="11" rx="1.5"/><path d="M5 15V5a1 1 0 011-1h10"/>',
    chevD: '<path d="M6 9l6 6 6-6"/>',
    open: '<path d="M4 19V5c0-.6.4-1 1-1h5l2 2h7c.6 0 1 .4 1 1v3"/><path d="M4 19l2.5-8h15L19 19z"/>',
    empty: '<rect x="6" y="4" width="24" height="30" rx="2.5"/><path d="M12 12h12M12 17h12M12 22h7"/><circle cx="30" cy="30" r="8" fill="#fff"/><circle cx="30" cy="30" r="8"/><path d="M27 30h6M30 27v6"/>',
  };

  const FILE_COLORS = {
    docx: ["#2b5ce6", "W"], doc: ["#2b5ce6", "W"],
    xlsx: ["#1f9d55", "X"], xls: ["#1f9d55", "X"],
    pptx: ["#e8582d", "P"], ppt: ["#e8582d", "P"],
    pdf: ["#d93a3a", "PDF"],
  };

  return {
    ui(name) { return UI[name] ? wrap(UI[name]) : ""; },
    uiRaw: UI,
    file(ext, size = 24) {
      const [color, letter] = FILE_COLORS[(ext || "").toLowerCase()] || ["#8a94a3", "?"];
      const fs = letter.length > 1 ? 5.6 : 9;
      return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">` +
        `<path d="M5 3.5C5 2.7 5.7 2 6.5 2H14l5 5v13.5c0 .8-.7 1.5-1.5 1.5h-11C5.7 22 5 21.3 5 20.5v-17z" fill="${color}"/>` +
        `<path d="M14 2l5 5h-3.8c-.7 0-1.2-.5-1.2-1.2V2z" fill="#ffffff" fill-opacity=".4"/>` +
        `<text x="12" y="16.8" text-anchor="middle" font-size="${fs}" font-weight="800" fill="#fff" ` +
        `font-family="-apple-system,'PingFang SC',sans-serif">${letter}</text></svg>`;
    },
  };
})();
