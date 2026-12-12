// 琉璃暗夜（dark）专属特效驱动：细腻星尘慢漂 + 光标冷蓝柔晕 + 冰蓝点击微扩散波纹（零裸色）

export function createThemeFx({ width = 0, height = 0 } = {}) {
  let w = width; let h = height;
  let motes = []; let rings = []; let sparks = [];

  function seed(isVivid) {
    motes = [];
    if (!(w > 0 && h > 0)) return;
    const n = isVivid ? 34 : 20;
    for (let i = 0; i < n; i += 1) {
      motes.push({
        x: Math.random() * w, y: Math.random() * h,
        vx: (Math.random() - 0.5) * 14, vy: -5 - Math.random() * 10,
        r: 0.9 + Math.random() * 1.4, ph: Math.random() * Math.PI * 2, alt: i % 3 === 0,
      });
    }
  }

  function resize(nw, nh) { w = nw; h = nh; seed(false); }

  function onClick({ x, y, isVivid, palette }) {
    const acc = palette?.accent || 'currentColor';
    const cyan = palette?.midColors?.[1] || acc;
    rings.push({ x, y, r: 5, maxR: isVivid ? 74 : 56, life: 1, col: acc });
    const cnt = isVivid ? 10 : 6;
    for (let i = 0; i < cnt; i += 1) {
      const a = (Math.PI * 2 * i) / cnt + (Math.random() - 0.5) * 0.4;
      const sp = 44 + Math.random() * (isVivid ? 74 : 52);
      sparks.push({ x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, r: 1.6 + Math.random() * 1.1, life: 1, col: i % 2 ? cyan : acc });
    }
    if (rings.length > 6) rings.shift();
  }

  function render({ bgCtx, burstCtx, width: cw, height: ch, bw, bh, dpr, dt, t, isVivid, palette }) {
    if (cw !== w || ch !== h) { w = cw; h = ch; seed(isVivid); }
    if (!motes.length && w > 0) seed(isVivid);
    const acc = palette?.accent || 'currentColor';
    const cyan = palette?.midColors?.[1] || acc;

    if (bgCtx) {
      bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      bgCtx.clearRect(0, 0, w, h);
      for (let i = 0; i < motes.length; i += 1) {
        const m = motes[i];
        m.x += m.vx * dt; m.y += m.vy * dt;
        if (m.x < -10) m.x = w + 10; else if (m.x > w + 10) m.x = -10;
        if (m.y < -10) m.y = h + 10; else if (m.y > h + 10) m.y = -10;
        const pulse = 0.5 + 0.5 * Math.sin(t * 1.8 + m.ph);
        bgCtx.globalAlpha = (isVivid ? 0.34 : 0.22) * pulse;
        bgCtx.fillStyle = m.alt ? cyan : acc;
        bgCtx.beginPath(); bgCtx.arc(m.x, m.y, m.r, 0, Math.PI * 2); bgCtx.fill();
      }
      bgCtx.globalAlpha = 1;
    }

    if (burstCtx) {
      const vw = bw || w; const vh = bh || h;
      burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      burstCtx.clearRect(0, 0, vw, vh);
      const decay = Math.pow(0.90, dt * 60);
      for (let i = rings.length - 1; i >= 0; i -= 1) {
        const rg = rings[i];
        rg.r += (rg.maxR - rg.r) * Math.min(0.35, dt * 8.5);
        rg.life *= decay;
        if (rg.life < 0.03) { rings.splice(i, 1); continue; }
        burstCtx.globalAlpha = rg.life * 0.56;
        burstCtx.strokeStyle = rg.col; burstCtx.lineWidth = 1.7;
        burstCtx.beginPath(); burstCtx.arc(rg.x, rg.y, rg.r, 0, Math.PI * 2); burstCtx.stroke();
      }
      for (let i = sparks.length - 1; i >= 0; i -= 1) {
        const sp = sparks[i];
        sp.x += sp.vx * dt; sp.y += sp.vy * dt; sp.vx *= decay; sp.vy *= decay; sp.life *= decay;
        if (sp.life < 0.04) { sparks.splice(i, 1); continue; }
        burstCtx.globalAlpha = sp.life * 0.78;
        burstCtx.fillStyle = sp.col;
        burstCtx.beginPath(); burstCtx.arc(sp.x, sp.y, sp.r * sp.life, 0, Math.PI * 2); burstCtx.fill();
      }
      burstCtx.globalAlpha = 1;
    }
  }

  return { resize, onClick, render, destroy() { motes = []; rings = []; sparks = []; } };
}
