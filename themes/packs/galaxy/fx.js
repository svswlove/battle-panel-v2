// 星河巡礼（galaxy）高性能宇宙特效驱动：背景节流 + 闲置跳过 clearRect + 复用对象（零裸色、零 shadowBlur）
import { createStarshipGame } from './assets/starship.js';
import { disc, ring, seg } from './assets/starship_draw.js';

const clampScale = (s) => Math.max(0.45, Math.min(1, Number(s) || 1));
let reducedMql = null;
const isReduced = () => { try { if (typeof window === 'undefined' || !window.matchMedia) return false; if (!reducedMql) reducedMql = window.matchMedia('(prefers-reduced-motion: reduce)'); return !!reducedMql?.matches; } catch { return false; } };
const isHidden = () => { try { return typeof document !== 'undefined' && document.hidden === true; } catch { return false; } };

export function createThemeFx({ width = 0, height = 0, getAnchors, onCruiseEnd } = {}) {
  let w = width, h = height, stars = [], meteor = null, nextMeteorAt = 4.5, warp = null, novas = [], tailDust = [], seededVivid = false;
  let lastBgT = -99, lastPx = 0, lastPy = 0, burstDirty = true;
  let ptX = -9999, ptY = -9999, pVx = 0, pVy = 0, smAcc = 0, spawnAcc = 0;
  const starCols = ['', '', '', ''], shipCols = { fg: '', accent: '', cyan: '', warn: '', up: '', down: '', card: '', bg: '' };
  const starship = createStarshipGame({ getAnchors, onCruiseEnd });

  function seedStars(isVivid) {
    seededVivid = !!isVivid;
    const frac = (v) => v - Math.floor(v);
    stars = Array.from({ length: isVivid ? 72 : 48 }, (_, i) => {
      const rz = frac(Math.sin(i * 39.425 + 7.89) * 15731.7431);
      return { rx: frac(Math.sin(i * 12.9898 + 1.23) * 43758.5453), ry: frac(Math.sin(i * 78.233 + 4.56) * 24634.6345), d: 0.35 + rz * 0.65, r: 0.65 + rz * 1.3, spd: 1.1 + (i % 7) * 0.34, ph: rz * Math.PI * 2, c: i & 3, sp: (i & 7) === 0 };
    });
    lastBgT = -99;
  }

  function onEnter({ bw, bh, isVivid, perfScale = 1 } = {}) {
    if (isReduced()) return;
    const vw = bw || w || 1280, vh = bh || h || 720, n = Math.max(18, Math.round((isVivid ? 44 : 32) * clampScale(perfScale)));
    warp = { age: 0, ttl: 0.56, streaks: Array.from({ length: n }, (_, i) => ({ a: (Math.PI * 2 * i) / n + (Math.random() - 0.5) * 0.14, r0: 16 + Math.random() * 44, spd: Math.max(vw, vh) * 0.52 * (0.7 + Math.random() * 0.65), len: 24 + Math.random() * 54, c: i & 3 })) };
    burstDirty = true;
  }

  function onClick({ x, y, isVivid, palette, perfScale = 1 } = {}) {
    starship.onInteract('click');
    if (isReduced()) return;
    const n = Math.max(8, Math.round((isVivid ? 24 : 16) * clampScale(perfScale)));
    const fg = palette?.fg || 'currentColor', acc = palette?.accent || fg;
    const cols = [fg, palette?.warn || acc, acc, palette?.cyan || acc, palette?.up || acc];
    novas.push({
      x, y, age: 0, ttl: 0.52, maxR: isVivid ? 88 : 66, core: fg, inner: cols[1], outer: acc,
      sparks: Array.from({ length: n }, (_, i) => {
        const a = (Math.PI * 2 * i) / n + (Math.random() - 0.5) * 0.28, sp = 72 + Math.random() * (isVivid ? 140 : 100);
        return { x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, r: 1.3 + Math.random() * 1.3, col: cols[i % 5], st: i % 3 === 0 };
      }),
    });
    if (novas.length > 3) novas.shift();
    burstDirty = true;
  }

  function drawComet(ctx, dt, t, isVivid, pointer, cols, scale, red) {
    const [fg, acc, cyan, warn] = cols;
    const ptrOk = !!(pointer?.vInside && !pointer.suppress && pointer.vx > -500);
    const maxP = Math.max(8, Math.round((isVivid ? 26 : 18) * scale));
    if (ptrOk && !red) {
      const cx = pointer.vx, cy = pointer.vy;
      if (ptX > -5000 && dt > 0.001) {
        const dx = cx - ptX, dy = cy - ptY, dist = Math.hypot(dx, dy);
        const ivx = dx / dt, ivy = dy / dt;
        const accel = Math.hypot(ivx - pVx, ivy - pVy) / dt;
        const clampedAcc = Math.min(28000, accel);
        smAcc += (clampedAcc - smAcc) * Math.min(1, dt * 10);
        pVx = ivx * 0.45 + pVx * 0.55;
        pVy = ivy * 0.45 + pVy * 0.55;
        if (dist >= 1.8) {
          spawnAcc += dist;
          const spd = Math.hypot(dx, dy) / dt;
          const ux = dx / dist, uy = dy / dist;
          const tier = (smAcc >= 11500 || spd >= 920) ? 2 : (smAcc >= 4200 || spd >= 360) ? 1 : 0;
          const step = tier === 2 ? 7 : tier === 1 ? 10 : 14;
          if (spawnAcc >= step && tailDust.length < maxP) {
            spawnAcc = 0;
            const count = Math.min(maxP - tailDust.length, tier === 2 ? 3 : tier === 1 ? 2 : 1);
            for (let k = 0; k < count; k += 1) {
              const spread = tier === 2 ? 0.85 : tier === 1 ? 0.55 : 0.35;
              const back = tier === 2 ? (38 + Math.random() * 68) : tier === 1 ? (18 + Math.random() * 34) : (6 + Math.random() * 14);
              const px = -uy * (Math.random() - 0.5) * 2 * spread;
              const py = ux * (Math.random() - 0.5) * 2 * spread;
              const col = tier === 2 ? (k === 0 ? warn : k === 1 ? fg : cyan) : tier === 1 ? (k === 0 ? cyan : acc) : (Math.random() > 0.4 ? fg : cyan);
              tailDust.push({
                x: cx + (Math.random() - 0.5) * (tier === 2 ? 5 : 3),
                y: cy + (Math.random() - 0.5) * (tier === 2 ? 5 : 3),
                vx: (-ux + px) * back,
                vy: (-uy + py) * back,
                r: tier === 2 ? (1.1 + Math.random() * 1.1) : tier === 1 ? (0.9 + Math.random() * 0.7) : (0.75 + Math.random() * 0.5),
                age: 0,
                ttl: tier === 2 ? 0.36 : tier === 1 ? 0.30 : 0.28,
                col,
                kind: tier === 2 && k === 0 ? 2 : tier === 1 ? 1 : 0,
              });
            }
          }
        } else {
          smAcc *= Math.exp(-8 * dt);
        }
      }
      ptX = cx; ptY = cy;
    } else {
      ptX = -9999; ptY = -9999; pVx = 0; pVy = 0; smAcc = 0; spawnAcc = 0;
    }
    const drag = Math.pow(0.90, dt * 60);
    for (let i = tailDust.length - 1; i >= 0; i -= 1) {
      const d = tailDust[i];
      if ((d.age += dt) >= d.ttl) { tailDust.splice(i, 1); continue; }
      d.x += d.vx * dt; d.y += d.vy * dt;
      d.vx *= drag; d.vy *= drag;
      const p = d.age / d.ttl, lf = 1 - p;
      const a = lf * (d.kind === 2 ? 0.85 : d.kind === 1 ? 0.62 : 0.42);
      const sz = Math.max(0.6, d.r * (0.45 + 0.55 * lf));
      if (d.kind === 2) {
        const arm = sz * 2.2;
        ctx.globalAlpha = a; ctx.fillStyle = d.col;
        ctx.fillRect(d.x - arm, d.y - 0.45, arm * 2, 0.9);
        ctx.fillRect(d.x - 0.45, d.y - arm, 0.9, arm * 2);
      } else if (d.kind === 1) {
        ctx.globalAlpha = a; ctx.fillStyle = d.col;
        ctx.fillRect(d.x - sz, d.y - sz, sz * 2, sz * 2);
      } else {
        disc(ctx, d.x, d.y, sz, d.col, a);
      }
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
      ring(ctx, cx, cy, 8.8 + (red ? 0 : Math.sin(t * 6) * 1.1), cyan, 0.48, 1.15);
      ctx.save(); ctx.translate(cx, cy); if (!red) ctx.rotate(t * 2.4); ctx.globalAlpha = 0.90; ctx.fillStyle = fg;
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
    const p = m.age / m.ttl, dist = m.tr * (1 - Math.pow(1 - p, 1.45));
    const mx = m.x + m.ux * dist, my = m.y + m.uy * dist;
    const fade = p < 0.16 ? p / 0.16 : Math.pow(Math.max(0, 1 - (p - 0.16) / 0.84), 1.35);
    const tl = Math.min(dist, m.tr * 0.36 * Math.pow(Math.sin(p * Math.PI), 0.65));
    if (tl <= 1.5 || fade <= 0.02) return;
    const tx = mx - m.ux * tl, ty = my - m.uy * tl, nx = -m.uy, ny = m.ux, ba = fade * (isVivid ? 0.78 : 0.56), ws = 0.45 + 0.55 * fade;
    let g = tint;
    if (typeof ctx.createLinearGradient === 'function') { g = ctx.createLinearGradient(mx, my, tx, ty); g.addColorStop(0, tint); g.addColorStop(0.38, tint); g.addColorStop(1, 'transparent'); }
    const wedge = (hw, a, style) => {
      ctx.globalAlpha = a; ctx.fillStyle = style;
      ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(mx + nx * hw, my + ny * hw); ctx.lineTo(mx + m.ux * hw * 1.35, my + m.uy * hw * 1.35); ctx.lineTo(mx - nx * hw, my - ny * hw); ctx.closePath(); ctx.fill();
    };
    wedge(2.0 * ws, ba * 0.34, g); wedge(0.85 * ws, ba * 0.94, fg);
    disc(ctx, mx, my, Math.max(1.2, 2.4 * fade), tint, ba * 0.24);
    disc(ctx, mx, my, Math.max(0.8, 1.15 * ws), fg, ba * 0.98);
  }

  function render({ bgCtx, burstCtx, width: cw, height: ch, bw, bh, dpr, dt, t, isVivid, pointer, palette, perfScale = 1, foreground = true, idleSec = 30 }) {
    if (isHidden()) return;
    dt = Math.max(0, Math.min(0.05, Number(dt) || 0));
    if (cw !== w || ch !== h) { w = cw; h = ch; lastBgT = -99; }
    if (!stars.length || seededVivid !== !!isVivid) seedStars(isVivid);
    const fg = palette?.fg || 'currentColor', acc = palette?.accent || fg, cyan = palette?.cyan || acc, warn = palette?.warn || acc;
    starCols[0] = fg; starCols[1] = acc; starCols[2] = cyan; starCols[3] = warn;
    shipCols.fg = fg; shipCols.accent = acc; shipCols.cyan = cyan; shipCols.warn = warn;
    shipCols.up = palette?.up || acc; shipCols.down = palette?.down || cyan; shipCols.card = palette?.card || palette?.bg || fg; shipCols.bg = palette?.bg || fg;
    const scale = clampScale(perfScale), red = isReduced();

    if (bgCtx && w > 0 && h > 0) {
      const px = pointer?.inside && pointer.sx > -500 ? (pointer.sx / w - 0.5) * 8 : 0;
      const py = pointer?.inside && pointer.sy > -500 ? (pointer.sy / h - 0.5) * 8 : 0;
      const hadMeteor = !!meteor;
      if (red) meteor = null;
      else if (!meteor && t >= nextMeteorAt) {
        const dir = Math.random() > 0.35 ? 1 : -1, pitch = (28 + Math.random() * 16) * (Math.PI / 180);
        meteor = { x: w * ((dir > 0 ? 0.14 : 0.34) + Math.random() * 0.52), y: h * (0.05 + Math.random() * 0.26), ux: dir * Math.cos(pitch), uy: Math.sin(pitch), tr: Math.max(150, Math.min(w, h) * (0.30 + Math.random() * 0.16)), age: 0, ttl: 0.72 + Math.random() * 0.16, warm: Math.random() > 0.62 };
        nextMeteorAt = t + 5.5 + Math.random() * 4.5;
      }
      if (meteor && (meteor.age += dt) >= meteor.ttl) meteor = null;
      const needBg = !!meteor || hadMeteor || lastBgT < 0 || Math.abs(t - lastBgT) >= 0.065 || Math.abs(px - lastPx) >= 0.4 || Math.abs(py - lastPy) >= 0.4;
      if (needBg) {
        lastBgT = t; lastPx = px; lastPy = py;
        bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0); bgCtx.clearRect(0, 0, w, h);
        for (let i = 0, act = Math.max(16, Math.round(stars.length * scale)); i < act; i += 1) {
          const s = stars[i], sx = s.rx * w - px * s.d, sy = s.ry * h - py * s.d;
          const tw = red ? 0.75 : 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * s.spd + s.ph));
          const a = (isVivid ? 0.68 : 0.48) * tw * (0.55 + s.d * 0.45);
          if (s.sp && tw > 0.62) { const arm = s.r * 3.1; bgCtx.fillStyle = starCols[s.c]; bgCtx.globalAlpha = a * 0.42; bgCtx.fillRect(sx - arm, sy - 0.5, arm * 2, 1); bgCtx.fillRect(sx - 0.5, sy - arm, 1, arm * 2); }
          disc(bgCtx, sx, sy, s.r, starCols[s.c], a);
        }
        if (meteor) drawBgMeteor(bgCtx, meteor, isVivid, fg, meteor.warm ? warn : cyan);
        bgCtx.globalAlpha = 1;
      }
    }

    if (burstCtx) {
      const ptrOk = !!(pointer?.vInside && !pointer.suppress && pointer.vx > -500);
      const hasWork = !!(warp || novas.length || tailDust.length || ptrOk || starship.isCruising());
      if (!hasWork && !burstDirty) return;
      burstDirty = hasWork;
      const vw = bw || w, vh = bh || h;
      burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0); burstCtx.clearRect(0, 0, vw, vh);
      if (warp) {
        if ((warp.age += dt) >= warp.ttl) warp = null;
        else {
          const p = warp.age / warp.ttl, ease = 1 - Math.pow(1 - p, 3), fade = p < 0.2 ? p / 0.2 : 1 - (p - 0.2) / 0.8, cx = vw * 0.5, cy = vh * 0.5;
          burstCtx.lineCap = 'round';
          for (const st of warp.streaks) {
            const r1 = st.r0 + st.spd * ease, r0 = Math.max(st.r0, r1 - st.len * (0.4 + 0.8 * fade)), ca = Math.cos(st.a), sa = Math.sin(st.a);
            seg(burstCtx, cx + ca * r0, cy + sa * r0, cx + ca * r1, cy + sa * r1, starCols[st.c], fade * (isVivid ? 0.62 : 0.45), 1.2 + fade * 0.9);
          }
          ring(burstCtx, cx, cy, 24 + Math.min(vw, vh) * 0.42 * ease, acc, fade * 0.26, 1.5);
        }
      }
      const drag = Math.pow(0.89, dt * 60);
      for (let i = novas.length - 1; i >= 0; i -= 1) {
        const nv = novas[i];
        if ((nv.age += dt) >= nv.ttl) { novas.splice(i, 1); continue; }
        const p = nv.age / nv.ttl, lf = 1 - p, ease = 1 - Math.pow(1 - p, 3);
        if (p < 0.34) {
          const cf = 1 - p / 0.34, ray = (12 + 22 * (1 - cf)) * (isVivid ? 1.15 : 0.95);
          burstCtx.fillStyle = nv.core; burstCtx.globalAlpha = cf * 0.85;
          burstCtx.fillRect(nv.x - ray, nv.y - 0.9, ray * 2, 1.8); burstCtx.fillRect(nv.x - 0.9, nv.y - ray, 1.8, ray * 2);
          disc(burstCtx, nv.x, nv.y, 4 + 7 * cf, nv.core, cf * 0.85);
        }
        ring(burstCtx, nv.x, nv.y, 6 + nv.maxR * 0.72 * ease, nv.inner, lf * 0.62, 1.9 * lf + 0.5);
        ring(burstCtx, nv.x, nv.y, 10 + nv.maxR * ease, nv.outer, lf * 0.44, 1.4 * lf + 0.4);
        for (const sp of nv.sparks) {
          const px0 = sp.x, py0 = sp.y;
          sp.x += sp.vx * dt; sp.y += sp.vy * dt; sp.vx *= drag; sp.vy *= drag;
          if (sp.st) seg(burstCtx, px0, py0, sp.x, sp.y, sp.col, lf * 0.86, Math.max(0.8, sp.r * lf));
          else disc(burstCtx, sp.x, sp.y, Math.max(0.7, sp.r * lf), sp.col, lf * 0.86);
        }
      }
      if (!starship.updateAndRender({ ctx: burstCtx, vw, vh, dt, t, isVivid, pointer, cols: shipCols, scale, foreground, idleSec })) drawComet(burstCtx, dt, t, isVivid, pointer, starCols, scale, red);
      burstCtx.globalAlpha = 1;
    }
  }

  return {
    resize(nw, nh) { w = nw; h = nh; lastBgT = -99; if (!stars.length) seedStars(seededVivid); },
    onEnter, onClick, render,
    launchCruise({ x, y, bw, bh, isVivid, palette, perfScale = 1 } = {}) { onEnter({ bw, bh, isVivid, perfScale }); starship.launchNow({ x, y, vw: bw || w || 1280, vh: bh || h || 720, cols: { warn: palette?.warn || palette?.accent || 'currentColor' } }); burstDirty = true; },
    onInteract(reason) { starship.onInteract(reason); },
    isCruising() { return starship.isCruising(); },
    destroy() { starship.destroy(); stars = []; meteor = null; warp = null; novas = []; tailDust = []; ptX = -9999; ptY = -9999; pVx = 0; pVy = 0; smAcc = 0; spawnAcc = 0; burstDirty = false; },
  };
}
