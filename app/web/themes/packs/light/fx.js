// 晴雪丝绸（light）专属特效驱动：极淡晴空柔和光斑呼吸 + 双层清透水波涟漪（零裸色）

export function createThemeFx({ width = 0, height = 0 } = {}) {
  let w = width; let h = height;
  let orbs = []; let ripples = [];

  function seed(isVivid) {
    orbs = [];
    if (!(w > 0 && h > 0)) return;
    const n = isVivid ? 14 : 9;
    for (let i = 0; i < n; i += 1) {
      orbs.push({
        x: Math.random() * w, y: Math.random() * h,
        vx: (Math.random() - 0.5) * 9, vy: (Math.random() - 0.5) * 7,
        r: 22 + Math.random() * 44, ph: Math.random() * Math.PI * 2, alt: i % 2 === 0,
      });
    }
  }

  function resize(nw, nh) { w = nw; h = nh; seed(false); }

  function onClick({ x, y, isVivid, palette }) {
    const acc = palette?.accent || 'currentColor';
    const cyan = palette?.midColors?.[1] || acc;
    ripples.push({ x, y, r: 4, maxR: isVivid ? 70 : 54, life: 1, col: acc, lw: 1.6 });
    ripples.push({ x, y, r: 1, maxR: isVivid ? 44 : 32, life: 0.84, col: cyan, lw: 1.2 });
    if (ripples.length > 10) ripples.splice(0, 2);
  }

  function render({ bgCtx, burstCtx, width: cw, height: ch, bw, bh, dpr, dt, t, isVivid, palette }) {
    if (cw !== w || ch !== h) { w = cw; h = ch; seed(isVivid); }
    if (!orbs.length && w > 0) seed(isVivid);
    const acc = palette?.accent || 'currentColor';
    const cyan = palette?.midColors?.[1] || acc;

    if (bgCtx) {
      bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      bgCtx.clearRect(0, 0, w, h);
      for (let i = 0; i < orbs.length; i += 1) {
        const o = orbs[i];
        o.x += o.vx * dt; o.y += o.vy * dt;
        if (o.x < -60) o.x = w + 60; else if (o.x > w + 60) o.x = -60;
        if (o.y < -60) o.y = h + 60; else if (o.y > h + 60) o.y = -60;
        const pulse = 0.55 + 0.45 * Math.sin(t * 1.1 + o.ph);
        bgCtx.globalAlpha = (isVivid ? 0.042 : 0.026) * pulse;
        bgCtx.fillStyle = o.alt ? acc : cyan;
        bgCtx.beginPath(); bgCtx.arc(o.x, o.y, o.r, 0, Math.PI * 2); bgCtx.fill();
      }
      bgCtx.globalAlpha = 1;
    }

    if (burstCtx) {
      const vw = bw || w; const vh = bh || h;
      burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      burstCtx.clearRect(0, 0, vw, vh);
      const decay = Math.pow(0.91, dt * 60);
      for (let i = ripples.length - 1; i >= 0; i -= 1) {
        const rp = ripples[i];
        rp.r += (rp.maxR - rp.r) * Math.min(0.32, dt * 7.8);
        rp.life *= decay;
        if (rp.life < 0.03) { ripples.splice(i, 1); continue; }
        burstCtx.globalAlpha = rp.life * 0.52;
        burstCtx.strokeStyle = rp.col; burstCtx.lineWidth = rp.lw;
        burstCtx.beginPath(); burstCtx.arc(rp.x, rp.y, rp.r, 0, Math.PI * 2); burstCtx.stroke();
      }
      burstCtx.globalAlpha = 1;
    }
  }

  return { resize, onClick, render, destroy() { orbs = []; ripples = []; } };
}
