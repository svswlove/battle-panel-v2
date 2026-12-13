// 星河巡礼（galaxy）宇宙特效驱动：闪烁星空 + 星芒彗核针尖与彗星尾迹 + 星空展开过场 + 超新星点击爆炸 + 星河巡航彩蛋（零裸色、零 shadowBlur）
import { createStarshipGame } from './assets/starship.js';

export function createThemeFx({ width = 0, height = 0, getAnchors, onCruiseEnd } = {}) {
  let w = width, h = height, stars = [], meteor = null, nextMeteorAt = 4.5;
  let warp = null, novas = [], trail = [], tailDust = [], seededVivid = false;
  const starship = createStarshipGame({ getAnchors, onCruiseEnd });

  function seedStars(isVivid) {
    stars = [];
    seededVivid = !!isVivid;
    const count = isVivid ? 92 : 56;
    for (let i = 0; i < count; i += 1) {
      const s1 = Math.sin(i * 12.9898 + 1.23) * 43758.5453;
      const s2 = Math.sin(i * 78.233 + 4.56) * 24634.6345;
      const s3 = Math.sin(i * 39.425 + 7.89) * 15731.7431;
      const rx = s1 - Math.floor(s1), ry = s2 - Math.floor(s2), rz = s3 - Math.floor(s3);
      stars.push({
        rx, ry, depth: 0.35 + rz * 0.65, r: 0.65 + rz * 1.35,
        speed: 1.1 + (i % 7) * 0.34, phase: rz * Math.PI * 2, cIdx: i % 4, sparkle: i % 8 === 0,
      });
    }
  }

  function resize(nw, nh) { w = nw; h = nh; if (!stars.length) seedStars(seededVivid); }

  function onEnter({ bw, bh, isVivid, perfScale = 1 } = {}) {
    const vw = bw || w || 1280, vh = bh || h || 720;
    const scale = Math.max(0.45, Math.min(1, Number(perfScale) || 1));
    const count = Math.max(24, Math.round((isVivid ? 56 : 42) * scale));
    const streaks = [];
    for (let i = 0; i < count; i += 1) {
      streaks.push({
        ang: (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.14,
        startR: 16 + Math.random() * 44,
        speed: (Math.max(vw, vh) * 0.52) * (0.7 + Math.random() * 0.65),
        len: 26 + Math.random() * 58,
        cIdx: i % 4,
      });
    }
    warp = { age: 0, ttl: 0.58, streaks };
  }

  function onClick({ x, y, isVivid, palette, perfScale = 1 } = {}) {
    starship.onInteract('click');
    const scale = Math.max(0.45, Math.min(1, Number(perfScale) || 1));
    const count = Math.max(10, Math.round((isVivid ? 28 : 18) * scale));
    const fg = palette?.fg || 'currentColor', acc = palette?.accent || fg;
    const cyan = palette?.cyan || acc, warn = palette?.warn || acc, up = palette?.up || acc;
    const cols = [fg, warn, acc, cyan, up], sparks = [];
    for (let i = 0; i < count; i += 1) {
      const ang = (Math.PI * 2 * i) / count + (Math.random() - 0.5) * 0.28;
      const spd = 72 + Math.random() * (isVivid ? 148 : 106);
      sparks.push({ x, y, vx: Math.cos(ang) * spd, vy: Math.sin(ang) * spd, r: 1.3 + Math.random() * 1.4, col: cols[i % cols.length], streak: i % 3 === 0 });
    }
    novas.push({ x, y, age: 0, ttl: 0.54, maxR: isVivid ? 92 : 68, coreCol: fg, innerCol: warn, outerCol: acc, sparks });
    if (novas.length > 4) novas.shift();
  }

  function drawComet(ctx, dt, t, isVivid, pointer, cols, scale) {
    const [fg, acc, cyan, warn] = cols;
    const ptrOk = !!(pointer && pointer.vInside && !pointer.suppress && pointer.vx > -500);
    const maxTrail = isVivid ? 24 : 18;
    const maxDust = Math.max(8, Math.round((isVivid ? 24 : 14) * scale));
    if (ptrOk) {
      const last = trail[trail.length - 1];
      const dist = last ? Math.hypot(pointer.vx - last.x, pointer.vy - last.y) : 99;
      if (dist >= 2.2) {
        trail.push({ x: pointer.vx, y: pointer.vy, age: 0 });
        if (trail.length > maxTrail) trail.shift();
        if (tailDust.length < maxDust && dist >= 4.5) {
          tailDust.push({
            x: pointer.vx + (Math.random() - 0.5) * 4, y: pointer.vy + (Math.random() - 0.5) * 4,
            vx: (Math.random() - 0.5) * 28, vy: (Math.random() - 0.5) * 28,
            r: 0.8 + Math.random() * 1.1, age: 0, ttl: 0.34, col: cols[tailDust.length % cols.length],
          });
        }
      }
    }
    for (let i = trail.length - 1; i >= 0; i -= 1) {
      trail[i].age += dt;
      if (trail[i].age >= 0.26) trail.splice(i, 1);
    }
    if (trail.length >= 2) {
      ctx.lineCap = 'round';
      const tn = trail.length - 1;
      for (let i = 0; i < tn; i += 1) {
        const a = trail[i], b = trail[i + 1], u = (i + 1) / tn, life = Math.max(0, 1 - a.age / 0.26);
        ctx.globalAlpha = life * u * (isVivid ? 0.26 : 0.20);
        ctx.strokeStyle = i % 2 === 0 ? acc : cyan;
        ctx.lineWidth = 0.6 + u * (isVivid ? 5.8 : 4.6);
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
        ctx.globalAlpha = life * u * 0.72;
        ctx.strokeStyle = fg;
        ctx.lineWidth = 0.35 + u * 1.85;
        ctx.beginPath(); ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y); ctx.stroke();
      }
    }
    for (let i = tailDust.length - 1; i >= 0; i -= 1) {
      const d = tailDust[i];
      d.age += dt;
      if (d.age >= d.ttl) { tailDust.splice(i, 1); continue; }
      d.x += d.vx * dt; d.y += d.vy * dt;
      const lf = 1 - d.age / d.ttl;
      ctx.globalAlpha = lf * 0.68; ctx.fillStyle = d.col;
      ctx.beginPath(); ctx.arc(d.x, d.y, Math.max(0.5, d.r * lf), 0, Math.PI * 2); ctx.fill();
    }
    if (!ptrOk) return;
    const cx = pointer.vx, cy = pointer.vy;
    if (pointer.onChart) {
      ctx.globalAlpha = 0.36; ctx.strokeStyle = acc; ctx.lineWidth = 1.05;
      ctx.beginPath(); ctx.arc(cx, cy, 10.5, 0, Math.PI * 2); ctx.stroke();
      ctx.globalAlpha = 0.84; ctx.strokeStyle = fg; ctx.lineWidth = 1.0;
      ctx.beginPath();
      ctx.moveTo(cx - 12.5, cy); ctx.lineTo(cx - 4.5, cy);
      ctx.moveTo(cx + 4.5, cy); ctx.lineTo(cx + 12.5, cy);
      ctx.moveTo(cx, cy - 12.5); ctx.lineTo(cx, cy - 4.5);
      ctx.moveTo(cx, cy + 4.5); ctx.lineTo(cx, cy + 12.5);
      ctx.stroke();
      ctx.globalAlpha = 0.96; ctx.fillStyle = cyan;
      ctx.beginPath(); ctx.arc(cx, cy, 1.7, 0, Math.PI * 2); ctx.fill();
      return;
    }
    if (pointer.interactive) {
      ctx.globalAlpha = 0.48; ctx.strokeStyle = cyan; ctx.lineWidth = 1.15;
      ctx.beginPath(); ctx.arc(cx, cy, 8.8 + Math.sin(t * 6) * 1.1, 0, Math.PI * 2); ctx.stroke();
      ctx.save(); ctx.translate(cx, cy); ctx.rotate(t * 2.4);
      ctx.globalAlpha = 0.90; ctx.fillStyle = fg;
      for (let r = 0; r < 2; r += 1) {
        ctx.rotate(Math.PI * 0.5);
        ctx.beginPath(); ctx.moveTo(0, -9.5); ctx.lineTo(1.7, 0); ctx.lineTo(0, 9.5); ctx.lineTo(-1.7, 0); ctx.closePath(); ctx.fill();
      }
      ctx.restore();
      ctx.globalAlpha = 0.98; ctx.fillStyle = warn;
      ctx.beginPath(); ctx.arc(cx, cy, 2.2, 0, Math.PI * 2); ctx.fill();
      return;
    }
    ctx.globalAlpha = 0.24; ctx.fillStyle = acc;
    ctx.beginPath(); ctx.arc(cx, cy, 5.2, 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = 0.52; ctx.fillStyle = fg;
    ctx.fillRect(cx - 5.2, cy - 0.5, 10.4, 1);
    ctx.fillRect(cx - 0.5, cy - 5.2, 1, 10.4);
    ctx.save(); ctx.translate(cx, cy);
    ctx.beginPath(); ctx.moveTo(0, 0); ctx.lineTo(13, 6.2); ctx.lineTo(6.4, 7.2); ctx.lineTo(4.4, 14.2); ctx.closePath();
    ctx.globalAlpha = 0.46; ctx.fillStyle = acc; ctx.fill();
    ctx.globalAlpha = 0.94; ctx.strokeStyle = fg; ctx.lineWidth = 1.15; ctx.stroke();
    ctx.restore();
    ctx.globalAlpha = 0.98; ctx.fillStyle = fg;
    ctx.beginPath(); ctx.arc(cx, cy, 2.0, 0, Math.PI * 2); ctx.fill();
  }

  function drawBgMeteor(ctx, m, isVivid, fg, tint) {
    const prog = m.age / m.ttl;
    const ease = 1 - Math.pow(1 - prog, 1.45);
    const dist = m.travel * ease;
    const mx = m.x + m.ux * dist, my = m.y + m.uy * dist;
    const fade = prog < 0.16 ? (prog / 0.16) : Math.pow(Math.max(0, 1 - (prog - 0.16) / 0.84), 1.35);
    const tailLen = Math.min(dist, m.travel * 0.36 * Math.pow(Math.sin(prog * Math.PI), 0.65));
    if (tailLen <= 1.5 || fade <= 0.02) return;
    const tx = mx - m.ux * tailLen, ty = my - m.uy * tailLen;
    const nx = -m.uy, ny = m.ux, baseA = fade * (isVivid ? 0.78 : 0.56);
    const fillWedge = (hw, alpha, c0, c1) => {
      let style = c0;
      if (typeof ctx.createLinearGradient === 'function') {
        const g = ctx.createLinearGradient(mx, my, tx, ty);
        g.addColorStop(0, c0); g.addColorStop(0.38, c1); g.addColorStop(1, 'transparent');
        style = g;
      }
      ctx.globalAlpha = alpha; ctx.fillStyle = style;
      ctx.beginPath(); ctx.moveTo(tx, ty);
      ctx.lineTo(mx + nx * hw, my + ny * hw);
      ctx.lineTo(mx + m.ux * (hw * 1.35), my + m.uy * (hw * 1.35));
      ctx.lineTo(mx - nx * hw, my - ny * hw); ctx.closePath(); ctx.fill();
    };
    const ws = 0.45 + 0.55 * fade;
    fillWedge(2.0 * ws, baseA * 0.34, tint, tint);
    fillWedge(0.85 * ws, baseA * 0.94, fg, tint);
    ctx.globalAlpha = baseA * 0.24; ctx.fillStyle = tint;
    ctx.beginPath(); ctx.arc(mx, my, Math.max(1.2, 2.4 * fade), 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = baseA * 0.98; ctx.fillStyle = fg;
    ctx.beginPath(); ctx.arc(mx, my, Math.max(0.8, 1.15 * ws), 0, Math.PI * 2); ctx.fill();
  }

  function render({ bgCtx, burstCtx, width: cw, height: ch, bw, bh, dpr, dt, t, isVivid, pointer, palette, perfScale = 1, foreground = true, idleSec = 30 }) {
    if (cw !== w || ch !== h) { w = cw; h = ch; }
    if (!stars.length || seededVivid !== !!isVivid) seedStars(isVivid);
    const fg = palette?.fg || 'currentColor', acc = palette?.accent || fg;
    const cyan = palette?.cyan || acc, warn = palette?.warn || acc;
    const starCols = [fg, acc, cyan, warn];
    const shipCols = { fg, accent: acc, cyan, warn, up: palette?.up || acc, down: palette?.down || cyan, card: palette?.card || palette?.bg || fg, bg: palette?.bg || fg };
    const scale = Math.max(0.45, Math.min(1, Number(perfScale) || 1));

    if (bgCtx && w > 0 && h > 0) {
      bgCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      bgCtx.clearRect(0, 0, w, h);
      const px = pointer && pointer.inside && pointer.sx > -500 ? ((pointer.sx / w) - 0.5) * 8 : 0;
      const py = pointer && pointer.inside && pointer.sy > -500 ? ((pointer.sy / h) - 0.5) * 8 : 0;
      const activeStars = Math.max(20, Math.round(stars.length * scale));
      for (let i = 0; i < activeStars; i += 1) {
        const s = stars[i], sx = s.rx * w - px * s.depth, sy = s.ry * h - py * s.depth;
        const tw = 0.35 + 0.65 * (0.5 + 0.5 * Math.sin(t * s.speed + s.phase));
        const alpha = (isVivid ? 0.68 : 0.48) * tw * (0.55 + s.depth * 0.45);
        bgCtx.fillStyle = starCols[s.cIdx];
        if (s.sparkle && tw > 0.62) {
          const arm = s.r * 3.1;
          bgCtx.globalAlpha = alpha * 0.42;
          bgCtx.fillRect(sx - arm, sy - 0.5, arm * 2, 1);
          bgCtx.fillRect(sx - 0.5, sy - arm, 1, arm * 2);
        }
        bgCtx.globalAlpha = alpha;
        bgCtx.beginPath(); bgCtx.arc(sx, sy, s.r, 0, Math.PI * 2); bgCtx.fill();
      }
      if (!meteor && t >= nextMeteorAt) {
        const dir = Math.random() > 0.35 ? 1 : -1;
        const pitch = (28 + Math.random() * 16) * (Math.PI / 180);
        meteor = {
          x: w * (dir > 0 ? (0.14 + Math.random() * 0.52) : (0.34 + Math.random() * 0.52)),
          y: h * (0.05 + Math.random() * 0.26),
          ux: dir * Math.cos(pitch), uy: Math.sin(pitch),
          travel: Math.max(150, Math.min(w, h) * (0.30 + Math.random() * 0.16)),
          age: 0, ttl: 0.72 + Math.random() * 0.16, warm: Math.random() > 0.62,
        };
        nextMeteorAt = t + 5.5 + Math.random() * 4.5;
      }
      if (meteor) {
        meteor.age += dt;
        if (meteor.age >= meteor.ttl) meteor = null;
        else drawBgMeteor(bgCtx, meteor, isVivid, fg, meteor.warm ? warn : cyan);
      }
      bgCtx.globalAlpha = 1;
    }

    if (burstCtx) {
      const vw = bw || w, vh = bh || h;
      burstCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
      burstCtx.clearRect(0, 0, vw, vh);
      if (warp) {
        warp.age += dt;
        if (warp.age >= warp.ttl) warp = null;
        else {
          const p = warp.age / warp.ttl, ease = 1 - Math.pow(1 - p, 3);
          const fade = p < 0.2 ? (p / 0.2) : (1 - (p - 0.2) / 0.8), cx = vw * 0.5, cy = vh * 0.5;
          burstCtx.lineCap = 'round';
          for (let i = 0; i < warp.streaks.length; i += 1) {
            const st = warp.streaks[i], r1 = st.startR + st.speed * ease;
            const r0 = Math.max(st.startR, r1 - st.len * (0.4 + 0.8 * fade));
            const ca = Math.cos(st.ang), sa = Math.sin(st.ang);
            burstCtx.globalAlpha = fade * (isVivid ? 0.62 : 0.45);
            burstCtx.strokeStyle = starCols[st.cIdx]; burstCtx.lineWidth = 1.2 + fade * 0.9;
            burstCtx.beginPath(); burstCtx.moveTo(cx + ca * r0, cy + sa * r0); burstCtx.lineTo(cx + ca * r1, cy + sa * r1); burstCtx.stroke();
          }
          burstCtx.globalAlpha = fade * 0.26; burstCtx.strokeStyle = acc; burstCtx.lineWidth = 1.5;
          burstCtx.beginPath(); burstCtx.arc(cx, cy, 24 + Math.min(vw, vh) * 0.42 * ease, 0, Math.PI * 2); burstCtx.stroke();
        }
      }
      const drag = Math.pow(0.89, dt * 60);
      for (let i = novas.length - 1; i >= 0; i -= 1) {
        const nv = novas[i]; nv.age += dt;
        if (nv.age >= nv.ttl) { novas.splice(i, 1); continue; }
        const p = nv.age / nv.ttl, life = 1 - p, ease = 1 - Math.pow(1 - p, 3);
        if (p < 0.34) {
          const cf = 1 - p / 0.34, ray = (12 + 22 * (1 - cf)) * (isVivid ? 1.15 : 0.95);
          burstCtx.fillStyle = nv.coreCol; burstCtx.globalAlpha = cf * 0.85;
          burstCtx.fillRect(nv.x - ray, nv.y - 0.9, ray * 2, 1.8);
          burstCtx.fillRect(nv.x - 0.9, nv.y - ray, 1.8, ray * 2);
          burstCtx.beginPath(); burstCtx.arc(nv.x, nv.y, 4 + 7 * cf, 0, Math.PI * 2); burstCtx.fill();
        }
        burstCtx.globalAlpha = life * 0.62; burstCtx.strokeStyle = nv.innerCol; burstCtx.lineWidth = 1.9 * life + 0.5;
        burstCtx.beginPath(); burstCtx.arc(nv.x, nv.y, 6 + nv.maxR * 0.72 * ease, 0, Math.PI * 2); burstCtx.stroke();
        burstCtx.globalAlpha = life * 0.44; burstCtx.strokeStyle = nv.outerCol; burstCtx.lineWidth = 1.4 * life + 0.4;
        burstCtx.beginPath(); burstCtx.arc(nv.x, nv.y, 10 + nv.maxR * ease, 0, Math.PI * 2); burstCtx.stroke();
        for (let k = 0; k < nv.sparks.length; k += 1) {
          const sp = nv.sparks[k], px0 = sp.x, py0 = sp.y;
          sp.x += sp.vx * dt; sp.y += sp.vy * dt; sp.vx *= drag; sp.vy *= drag;
          burstCtx.globalAlpha = life * 0.86;
          if (sp.streak) {
            burstCtx.strokeStyle = sp.col; burstCtx.lineWidth = Math.max(0.8, sp.r * life);
            burstCtx.beginPath(); burstCtx.moveTo(px0, py0); burstCtx.lineTo(sp.x, sp.y); burstCtx.stroke();
          } else {
            burstCtx.fillStyle = sp.col;
            burstCtx.beginPath(); burstCtx.arc(sp.x, sp.y, Math.max(0.7, sp.r * life), 0, Math.PI * 2); burstCtx.fill();
          }
        }
      }
      const shipOwnsCursor = starship.updateAndRender({ ctx: burstCtx, vw, vh, dt, t, isVivid, pointer, cols: shipCols, scale, foreground, idleSec });
      if (!shipOwnsCursor) drawComet(burstCtx, dt, t, isVivid, pointer, starCols, scale);
      burstCtx.globalAlpha = 1;
    }
  }

  function launchCruise({ x, y, bw, bh, isVivid, palette, perfScale = 1 } = {}) {
    onEnter({ bw, bh, isVivid, perfScale });
    starship.launchNow({ x, y, vw: bw || w || 1280, vh: bh || h || 720, cols: { warn: palette?.warn || palette?.accent || 'currentColor' } });
  }

  return {
    resize, onEnter, onClick, render, launchCruise,
    onInteract(reason) { starship.onInteract(reason); },
    isCruising() { return starship.isCruising(); },
    destroy() { starship.destroy(); stars = []; meteor = null; warp = null; novas = []; trail = []; tailDust = []; },
  };
}
