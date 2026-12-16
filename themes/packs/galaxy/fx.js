// 星河巡礼（galaxy）宇宙特效驱动：闪烁星空 + 彗核针尖与尾迹 + 星空展开 + 超新星点击 + 星河巡航（零裸色、零 shadowBlur）
import { createStarshipGame } from './assets/starship.js';

const disc = (ctx, x, y, r, col, a) => { ctx.globalAlpha = a; ctx.fillStyle = col; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill(); };
const ring = (ctx, x, y, r, col, a, lw) => { ctx.globalAlpha = a; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.stroke(); };
const seg = (ctx, x0, y0, x1, y1, col, a, lw) => { ctx.globalAlpha = a; ctx.strokeStyle = col; ctx.lineWidth = lw; ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke(); };
const clampScale = (s) => Math.max(0.45, Math.min(1, Number(s) || 1));

export function createThemeFx({ width = 0, height = 0, getAnchors, onCruiseEnd } = {}) {
  let w = width, h = height, stars = [], meteor = null, nextMeteorAt = 4.5, warp = null, novas = [], trail = [], tailDust = [], seededVivid = false;
  const starship = createStarshipGame({ getAnchors, onCruiseEnd });

  function seedStars(isVivid) {
    seededVivid = !!isVivid;
    const frac = (v) => v - Math.floor(v);
    stars = Array.from({ length: isVivid ? 92 : 56 }, (_, i) => {
      const rz = frac(Math.sin(i * 39.425 + 7.89) * 15731.7431);
      return { rx: frac(Math.sin(i * 12.9898 + 1.23) * 43758.5453), ry: frac(Math.sin(i * 78.233 + 4.56) * 24634.6345), depth: 0.35 + rz * 0.65, r: 0.65 + rz * 1.35, speed: 1.1 + (i % 7) * 0.34, phase: rz * Math.PI * 2, cIdx: i % 4, sparkle: i % 8 === 0 };
    });
  }

  function onEnter({ bw, bh, isVivid, perfScale = 1 } = {}) {
    const vw = bw || w || 1280, vh = bh || h || 720, count = Math.max(24, Math.round((isVivid ? 56 : 42) * clampScale(perfScale)));
    warp = {
      age: 0, ttl: 0.58,
      streaks: Array.from({ length: count }, (_, i) => ({ ang: (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.14, startR: 16 + Math.random() * 44, speed: Math.max(vw, vh) * 0.52 * (0.7 + Math.random() * 0.65), len: 26 + Math.random() * 58, cIdx: i % 4 })),
    };
  }

  function onClick({ x, y, isVivid, palette, perfScale = 1 } = {}) {
    starship.onInteract('click');
    const count = Math.max(10, Math.round((isVivid ? 28 : 18) * clampScale(perfScale)));
    const fg = palette?.fg || 'currentColor', acc = palette?.accent || fg;
    const cols = [fg, palette?.warn || acc, acc, palette?.cyan || acc, palette?.up || acc];
    const sparks = Array.from({ length: count }, (_, i) => {
      const ang = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.28, spd = 72 + Math.random() * (isVivid ? 148 : 106);
      return { x, y, vx: Math.cos(ang) * spd, vy: Math.sin(ang) * spd, r: 1.3 + Math.random() * 1.4, col: cols[i % cols.length], streak: i % 3 === 0 };
    });
    novas.push({ x, y, age: 0, ttl: 0.54, maxR: isVivid ? 92 : 68, coreCol: fg, innerCol: cols[1], outerCol: acc, sparks });
    if (novas.length > 4) novas.shift();
  }

  function drawComet(ctx, dt, t, isVivid, pointer, cols, scale) {
    const [fg, acc, cyan, warn] = cols;
    const ptrOk = !!(pointer?.vInside && !pointer.suppress && pointer.vx > -500);
    if (ptrOk) {
      const last = trail[trail.length - 1], dist = last ? Math.hypot(pointer.vx - last.x, pointer.vy - last.y) : 99;
      if (dist >= 2.2) {
        trail.push({ x: pointer.vx, y: pointer.vy, age: 0 });
        if (trail.length > (isVivid ? 24 : 18)) trail.shift();
        if (tailDust.length < Math.max(8, Math.round((isVivid ? 24 : 14) * scale)) && dist >= 4.5) {
          tailDust.push({ x: pointer.vx + (Math.random() - 0.5) * 4, y: pointer.vy + (Math.random() - 0.5) * 4, vx: (Math.random() - 0.5) * 28, vy: (Math.random() - 0.5) * 28, r: 0.8 + Math.random() * 1.1, age: 0, ttl: 0.34, col: cols[tailDust.length % cols.length] });
        }
      }
    }
    for (let i = trail.length - 1; i >= 0; i -= 1) if ((trail[i].age += dt) >= 0.26) trail.splice(i, 1);
    if (trail.length >= 2) {
      ctx.lineCap = 'round';
      for (let i = 0, tn = trail.length - 1; i < tn; i += 1) {
        const a = trail[i], b = trail[i + 1], u = (i + 1) / tn, life = Math.max(0, 1 - a.age / 0.26);
        seg(ctx, a.x, a.y, b.x, b.y, i % 2 === 0 ? acc : cyan, life * u * (isVivid ? 0.26 : 0.20), 0.6 + u * (isVivid ? 5.8 : 4.6));
        seg(ctx, a.x, a.y, b.x, b.y, fg, life * u * 0.72, 0.35 + u * 1.85);
      }
    }
    for (let i = tailDust.length - 1; i >= 0; i -= 1) {
      const d = tailDust[i];
      if ((d.age += dt) >= d.ttl) { tailDust.splice(i, 1); continue; }
      d.x += d.vx * dt; d.y += d.vy * dt;
      const lf = 1 - d.age / d.ttl;
      disc(ctx, d.x, d.y, Math.max(0.5, d.r * lf), d.col, lf * 0.68);
    }
    if (!ptrOk) return;
    const cx = pointer.vx, cy = pointer.vy;
    if (pointer.onChart) {
      ring(ctx, cx, cy, 10.5, acc, 0.36, 1.05);
      ctx.globalAlpha = 0.84; ctx.strokeStyle = fg; ctx.lineWidth = 1.0; ctx.beginPath();
      ctx.moveTo(cx - 12.5, cy); ctx.lineTo(cx - 4.5, cy); ctx.moveTo(cx + 4.5, cy); ctx.lineTo(cx + 12.5, cy);
      ctx.moveTo(cx, cy - 12.5); ctx.lineTo(cx, cy - 4.5); ctx.moveTo(cx, cy + 4.5); ctx.lineTo(cx, cy + 12.5); ctx.stroke();
      disc(ctx, cx, cy, 1.7, cyan, 0.96);
    } else if (pointer.interactive) {
      ring(ctx, cx, cy, 8.8 + Math.sin(t * 6) * 1.1, cyan, 0.48, 1.15);
      ctx.save(); ctx.translate(cx, cy); ctx.rotate(t * 2.4); ctx.globalAlpha = 0.90; ctx.fillStyle = fg;
      for (let r = 0; r < 2; r += 1) { ctx.rotate(Math.PI * 0.5); ctx.beginPath(); ctx.moveTo(0, -9.5); ctx.lineTo(1.7, 0); ctx.lineTo(0, 9.5); ctx.lineTo(-1.7, 0); ctx.closePath(); ctx.fill(); }
      ctx.restore(); disc(ctx, cx, cy, 2.2, warn, 0.98);
    } else {
      disc(ctx, cx, cy, 5.2, acc, 0.24);
      ctx.globalAlpha = 0.52; ctx.fillStyle = fg; ctx.fillRect(cx - 5.2, cy - 0.5, 10.4, 1); ctx.fillRect(cx - 0.5, cy - 5.2, 1, 10.4);
      ctx.save(); ctx.translate(cx, cy);
      ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(13, 6.2); ctx.lineTo(6.4, 7.2); ctx.lineTo(4.4, 14.2); ctx.closePath();
      ctx.globalAlpha = 0.46; ctx.fillStyle = acc; ctx.fill(); ctx.globalAlpha = 0.94; ctx.strokeStyle = fg; ctx.lineWidth = 1.15; ctx.stroke();
      ctx.restore(); disc(ctx, cx, cy, 2.0, fg, 0.98);
    }
  }

  function drawBgMeteor(ctx, m, isVivid, fg, tint) {
    const prog = m.age / m.ttl, dist = m.travel * (1 - Math.pow(1 - prog, 1.45));
    const mx = m.x + m.ux * dist, my = m.y + m.uy * dist;
    const fade = prog < 0.16 ? prog / 0.16 : Math.pow(Math.max(0, 1 - (prog - 0.16) / 0.84), 1.35);
    const tailLen = Math.min(dist, m.travel * 0.36 * Math.pow(Math.sin(prog * Math.PI), 0.65));
    if (tailLen <= 1.5 || fade <= 0.02) return;
    const tx = mx - m.ux * tailLen, ty = my - m.uy * tailLen, nx = -m.uy, ny = m.ux, baseA = fade * (isVivid ? 0.78 : 0.56), ws = 0.45 + 0.55 * fade;
    const fillWedge = (hw, alpha, c0, c1) => {
      let style = c0;
      if (typeof ctx.createLinearGradient === 'function') { const g = ctx.createLinearGradient(mx, my, tx, ty); g.addColorStop(0, c0); g.addColorStop(0.38, c1); g.addColorStop(1, 'transparent'); style = g; }
      ctx.globalAlpha = alpha; ctx.fillStyle = style;
      ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(mx + nx * hw, my + ny * hw); ctx.lineTo(mx + m.ux * hw * 1.35, my + m.uy * hw * 1.35); ctx.lineTo(mx - nx * hw, my - ny * hw); ctx.closePath(); ctx.fill();
    };
    fillWedge(2.0 * ws, baseA * 0.34, tint, tint); fillWedge(0.85 * ws, baseA * 0.94, fg, tint);
    disc(ctx, mx, my, Math.max(1.2, 2.4 * fade), tint, baseA * 0.24);
    disc(ctx, mx, my, Math.max(0.8, 1.15 * ws), fg, baseA * 0.98);
  }

  function render({ bgCtx, burstCtx, width: cw, height: ch, bw, bh, dpr, dt, t, isVivid, pointer, palette, perfScale = 1, foreground = true, idleSec = 30 }) {
    if (cw !== w || ch !== h) { w = cw; h = ch; }
    if (!stars.length || seededVivid !== !!isVivid) seedStars(isVivid);
    const fg = palette?.fg || 'currentColor', acc = palette?.accent || fg, cyan = palette?.cyan || acc, warn = palette?.warn || acc;
    const starCols = [fg, acc, cyan, warn], scale = clampScale(perfScale);
    const shipCols = { fg, accent: acc, cyan, warn, up: palette?.up || acc, down: palette?.down || cyan, card: palette?.card || palette?.bg || fg, bg: palette?.bg || fg };

    if (bgCtx && w > 0 && h > 0) {
      bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0); bgCtx.clearRect(0, 0, w, h);
      const px = pointer?.inside && pointer.sx > -500 ? (pointer.sx / w - 0.5) * 8 : 0;
      const py = pointer?.inside && pointer.sy > -500 ? (pointer.sy / h - 0.5) * 8 : 0;
      for (let i = 0, active = Math.max(20, Math.round(stars.length * scale)); i < active; i += 1) {
        const s = stars[i], sx = s.rx * w - px * s.depth, sy = s.ry * h - py * s.depth;
        const tw = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * s.speed + s.phase)), alpha = (isVivid ? 0.68 : 0.48) * tw * (0.55 + s.depth * 0.45);
        if (s.sparkle && tw > 0.62) { const arm = s.r * 3.1; bgCtx.fillStyle = starCols[s.cIdx]; bgCtx.globalAlpha = alpha * 0.42; bgCtx.fillRect(sx - arm, sy - 0.5, arm * 2, 1); bgCtx.fillRect(sx - 0.5, sy - arm, 1, arm * 2); }
        disc(bgCtx, sx, sy, s.r, starCols[s.cIdx], alpha);
      }
      if (!meteor && t >= nextMeteorAt) {
        const dir = Math.random() > 0.35 ? 1 : -1, pitch = (28 + Math.random() * 16) * (Math.PI / 180);
        meteor = { x: w * ((dir > 0 ? 0.14 : 0.34) + Math.random() * 0.52), y: h * (0.05 + Math.random() * 0.26), ux: dir * Math.cos(pitch), uy: Math.sin(pitch), travel: Math.max(150, Math.min(w, h) * (0.30 + Math.random() * 0.16)), age: 0, ttl: 0.72 + Math.random() * 0.16, warm: Math.random() > 0.62 };
        nextMeteorAt = t + 5.5 + Math.random() * 4.5;
      }
      if (meteor) { if ((meteor.age += dt) >= meteor.ttl) meteor = null; else drawBgMeteor(bgCtx, meteor, isVivid, fg, meteor.warm ? warn : cyan); }
      bgCtx.globalAlpha = 1;
    }

    if (burstCtx) {
      const vw = bw || w, vh = bh || h;
      burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0); burstCtx.clearRect(0, 0, vw, vh);
      if (warp) {
        if ((warp.age += dt) >= warp.ttl) warp = null;
        else {
          const p = warp.age / warp.ttl, ease = 1 - Math.pow(1 - p, 3), fade = p < 0.2 ? p / 0.2 : 1 - (p - 0.2) / 0.8, cx = vw * 0.5, cy = vh * 0.5;
          burstCtx.lineCap = 'round';
          for (const st of warp.streaks) {
            const r1 = st.startR + st.speed * ease, r0 = Math.max(st.startR, r1 - st.len * (0.4 + 0.8 * fade)), ca = Math.cos(st.ang), sa = Math.sin(st.ang);
            seg(burstCtx, cx + ca * r0, cy + sa * r0, cx + ca * r1, cy + sa * r1, starCols[st.cIdx], fade * (isVivid ? 0.62 : 0.45), 1.2 + fade * 0.9);
          }
          ring(burstCtx, cx, cy, 24 + Math.min(vw, vh) * 0.42 * ease, acc, fade * 0.26, 1.5);
        }
      }
      const drag = Math.pow(0.89, dt * 60);
      for (let i = novas.length - 1; i >= 0; i -= 1) {
        const nv = novas[i];
        if ((nv.age += dt) >= nv.ttl) { novas.splice(i, 1); continue; }
        const p = nv.age / nv.ttl, life = 1 - p, ease = 1 - Math.pow(1 - p, 3);
        if (p < 0.34) {
          const cf = 1 - p / 0.34, ray = (12 + 22 * (1 - cf)) * (isVivid ? 1.15 : 0.95);
          burstCtx.fillStyle = nv.coreCol; burstCtx.globalAlpha = cf * 0.85;
          burstCtx.fillRect(nv.x - ray, nv.y - 0.9, ray * 2, 1.8); burstCtx.fillRect(nv.x - 0.9, nv.y - ray, 1.8, ray * 2);
          disc(burstCtx, nv.x, nv.y, 4 + 7 * cf, nv.coreCol, cf * 0.85);
        }
        ring(burstCtx, nv.x, nv.y, 6 + nv.maxR * 0.72 * ease, nv.innerCol, life * 0.62, 1.9 * life + 0.5);
        ring(burstCtx, nv.x, nv.y, 10 + nv.maxR * ease, nv.outerCol, life * 0.44, 1.4 * life + 0.4);
        for (const sp of nv.sparks) {
          const px0 = sp.x, py0 = sp.y;
          sp.x += sp.vx * dt; sp.y += sp.vy * dt; sp.vx *= drag; sp.vy *= drag;
          if (sp.streak) seg(burstCtx, px0, py0, sp.x, sp.y, sp.col, life * 0.86, Math.max(0.8, sp.r * life));
          else disc(burstCtx, sp.x, sp.y, Math.max(0.7, sp.r * life), sp.col, life * 0.86);
        }
      }
      if (!starship.updateAndRender({ ctx: burstCtx, vw, vh, dt, t, isVivid, pointer, cols: shipCols, scale, foreground, idleSec })) drawComet(burstCtx, dt, t, isVivid, pointer, starCols, scale);
      burstCtx.globalAlpha = 1;
    }
  }

  return {
    resize(nw, nh) { w = nw; h = nh; if (!stars.length) seedStars(seededVivid); },
    onEnter, onClick, render,
    launchCruise({ x, y, bw, bh, isVivid, palette, perfScale = 1 } = {}) { onEnter({ bw, bh, isVivid, perfScale }); starship.launchNow({ x, y, vw: bw || w || 1280, vh: bh || h || 720, cols: { warn: palette?.warn || palette?.accent || 'currentColor' } }); },
    onInteract(reason) { starship.onInteract(reason); },
    isCruising() { return starship.isCruising(); },
    destroy() { starship.destroy(); stars = []; meteor = null; warp = null; novas = []; trail = []; tailDust = []; },
  };
}
