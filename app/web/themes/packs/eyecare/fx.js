// 松烟暖纸（eyecare）专属特效驱动：极轻缓暖尘 + 静谧单圈淡墨晕（低刺激护眼，零裸色）
export function createThemeFx({ width = 0, height = 0 } = {}) {
  let w = width, h = height, dust = [], rings = [];
  function seed(isVivid) {
    dust = [];
    if (!(w > 0 && h > 0)) return;
    for (let i = 0, n = isVivid ? 12 : 7; i < n; i += 1) {
      dust.push({ x: Math.random() * w, y: Math.random() * h, vx: (Math.random() - 0.5) * 6, vy: (Math.random() - 0.5) * 5, r: 1.4 + Math.random() * 1.4, ph: Math.random() * Math.PI * 2 });
    }
  }
  const resize = (nw, nh) => { w = nw; h = nh; seed(false); };
  function onClick({ x, y, isVivid, palette }) {
    rings.push({ x, y, r: 4, maxR: isVivid ? 48 : 38, life: 1, col: palette?.accent || 'currentColor' });
    if (rings.length > 5) rings.shift();
  }
  function render({ bgCtx, burstCtx, width: cw, height: ch, bw, bh, dpr, dt, t, isVivid, palette }) {
    if (cw !== w || ch !== h) { w = cw; h = ch; seed(isVivid); }
    if (!dust.length && w > 0) seed(isVivid);
    const acc = palette?.accent || 'currentColor';
    if (bgCtx) {
      bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0); bgCtx.clearRect(0, 0, w, h);
      for (const d of dust) {
        d.x += d.vx * dt; d.y += d.vy * dt;
        if (d.x < -12) d.x = w + 12; else if (d.x > w + 12) d.x = -12;
        if (d.y < -12) d.y = h + 12; else if (d.y > h + 12) d.y = -12;
        bgCtx.globalAlpha = (isVivid ? 0.14 : 0.08) * (0.5 + 0.5 * Math.sin(t * 0.9 + d.ph));
        bgCtx.fillStyle = acc;
        bgCtx.beginPath(); bgCtx.arc(d.x, d.y, d.r, 0, Math.PI * 2); bgCtx.fill();
      }
      bgCtx.globalAlpha = 1;
    }
    if (burstCtx) {
      burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0); burstCtx.clearRect(0, 0, bw || w, bh || h);
      const decay = Math.pow(0.90, dt * 60);
      for (let i = rings.length - 1; i >= 0; i -= 1) {
        const rg = rings[i];
        rg.r += (rg.maxR - rg.r) * Math.min(0.28, dt * 7.0); rg.life *= decay;
        if (rg.life < 0.03) { rings.splice(i, 1); continue; }
        burstCtx.globalAlpha = rg.life * 0.38; burstCtx.strokeStyle = rg.col; burstCtx.lineWidth = 1.4;
        burstCtx.beginPath(); burstCtx.arc(rg.x, rg.y, rg.r, 0, Math.PI * 2); burstCtx.stroke();
      }
      burstCtx.globalAlpha = 1;
    }
  }
  return { resize, onClick, render, destroy() { dust = []; rings = []; } };
}
