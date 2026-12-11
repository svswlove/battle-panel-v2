// 可选：主题专属特效驱动模板（纯 ESM，零裸色值，所有颜色通过 palette 读取）。
// 删除本文件并移除 theme.json 中的 "fx" 字段即可回退默认轻动效。

export function createThemeFx({ width = 0, height = 0 } = {}) {
  let w = width; let h = height;
  let rings = [];

  function resize(nw, nh) { w = nw; h = nh; }

  function onClick({ x, y, isVivid, palette }) {
    const col = palette?.accent || 'currentColor';
    rings.push({ x, y, r: 4, maxR: isVivid ? 64 : 46, life: 1, col });
    if (rings.length > 6) rings.shift();
  }

  function render({ bgCtx, burstCtx, width: cw, height: ch, bw, bh, dpr, dt }) {
    if (cw !== w || ch !== h) { w = cw; h = ch; }
    if (bgCtx) { bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0); bgCtx.clearRect(0, 0, w, h); }
    if (!burstCtx) return;
    const vw = bw || w; const vh = bh || h;
    burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    burstCtx.clearRect(0, 0, vw, vh);
    const decay = Math.pow(0.90, dt * 60);
    for (let i = rings.length - 1; i >= 0; i -= 1) {
      const rg = rings[i];
      rg.r += (rg.maxR - rg.r) * Math.min(0.32, dt * 8);
      rg.life *= decay;
      if (rg.life < 0.03) { rings.splice(i, 1); continue; }
      burstCtx.globalAlpha = rg.life * 0.45;
      burstCtx.strokeStyle = rg.col; burstCtx.lineWidth = 1.4;
      burstCtx.beginPath(); burstCtx.arc(rg.x, rg.y, rg.r, 0, Math.PI * 2); burstCtx.stroke();
    }
    burstCtx.globalAlpha = 1;
  }

  return { resize, onClick, render, destroy() { rings = []; } };
}
