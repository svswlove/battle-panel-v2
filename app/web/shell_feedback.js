// 壳层双层延迟反馈：Tier 1 舞台遮蔽（stageShield） + Tier 2 顶栏请求胶囊（reqTracker）
const SHIELD_DELAY_MS = 150, SHIELD_MIN_SHOW_MS = 160, SHIELD_SLOW_MS = 1800, SHIELD_FADE_MS = 120, REQ_PILL_DELAY_MS = 200;

export function createStageShield({ el, fxOff }) {
  const hideNow = () => {
    el.stageShield.classList.remove('is-leaving');
    el.stageShield.hidden = true;
    el.stageShield.setAttribute('aria-hidden', 'true');
  };
  return {
    seq: 0, shownAt: 0, visible: false, delayTimer: null, slowTimer: null, hideTimer: null,
    syncBounds() { if (el.stageShield) el.stageShield.style.top = (el.stage?.offsetTop > 0 ? el.stage.offsetTop : 0) + 'px'; },
    _clearTimers() {
      for (const k of ['delayTimer', 'slowTimer', 'hideTimer']) { if (this[k]) { clearTimeout(this[k]); this[k] = null; } }
    },
    _paintNow(title, sub) {
      if (!el.stageShield) return;
      this.syncBounds();
      if (el.shTitle) el.shTitle.textContent = title || '正在加载页面…';
      if (el.shSub) el.shSub.textContent = sub || '正在等待服务器返回数据';
      el.stageShield.classList.remove('is-leaving');
      el.stageShield.hidden = false;
      el.stageShield.setAttribute('aria-hidden', 'false');
      this.visible = true; this.shownAt = Date.now();
    },
    begin(title, sub, immediate) {
      this._clearTimers();
      const mySeq = ++this.seq;
      const show = () => {
        if (this.seq !== mySeq) return;
        this._paintNow(title, sub);
        this.slowTimer = setTimeout(() => {
          if (this.seq === mySeq && this.visible && el.shSub) el.shSub.textContent = '服务器正在读取或计算数据，请稍候…';
        }, SHIELD_SLOW_MS);
      };
      if (immediate) show(); else this.delayTimer = setTimeout(show, SHIELD_DELAY_MS);
      return mySeq;
    },
    end(mySeq) {
      if (mySeq != null && mySeq !== this.seq) return;
      this._clearTimers();
      if (!this.visible || !el.stageShield) { this.visible = false; return; }
      const wait = Math.max(0, SHIELD_MIN_SHOW_MS - (Date.now() - this.shownAt)), seqAtEnd = this.seq;
      const doFade = () => {
        if (this.seq !== seqAtEnd || !el.stageShield) return;
        this.visible = false;
        if (fxOff()) { hideNow(); return; }
        el.stageShield.classList.add('is-leaving');
        this.hideTimer = setTimeout(() => { if (this.seq === seqAtEnd && el.stageShield) hideNow(); }, SHIELD_FADE_MS);
      };
      if (wait > 0) this.hideTimer = setTimeout(doFade, wait); else doFade();
    },
  };
}

export function createReqTracker({ el, fxOff, getShieldVisible }) {
  const clearPill = (self) => {
    if (!el.reqPill) return;
    el.reqPill.hidden = true;
    el.reqPill.classList.remove('is-done', 'is-err');
    self.shown = false;
  };
  return {
    inflight: 0, shown: false, startedAt: 0, showTimer: null, hideTimer: null, lastKind: 'get', hasError: false,
    enter(kind) {
      this.lastKind = kind || 'get';
      if (this.inflight === 0) { this.startedAt = Date.now(); this.hasError = false; }
      this.inflight += 1;
      if (this.hideTimer) { clearTimeout(this.hideTimer); this.hideTimer = null; }
      if (!this.shown && !this.showTimer) {
        this.showTimer = setTimeout(() => {
          this.showTimer = null;
          if (this.inflight <= 0 || getShieldVisible() || !el.reqPill) return;
          el.reqPill.classList.remove('is-done', 'is-err');
          if (el.reqPillText) el.reqPillText.textContent = this.lastKind === 'post' ? '提交处理中…' : '读取数据中…';
          el.reqPill.hidden = false; this.shown = true;
        }, REQ_PILL_DELAY_MS);
      }
      return true;
    },
    leave(ok) {
      if (this.inflight > 0) this.inflight -= 1;
      if (!ok) this.hasError = true;
      if (this.inflight > 0) return;
      if (this.showTimer) { clearTimeout(this.showTimer); this.showTimer = null; }
      if (!this.shown || !el.reqPill) return;
      if (this.hasError) {
        el.reqPill.classList.remove('is-done'); el.reqPill.classList.add('is-err');
        if (el.reqPillText) el.reqPillText.textContent = '请求未完成';
        this.hideTimer = setTimeout(() => clearPill(this), 900);
      } else if (Date.now() - this.startedAt >= 500 && !fxOff()) {
        el.reqPill.classList.remove('is-err'); el.reqPill.classList.add('is-done');
        if (el.reqPillText) el.reqPillText.textContent = '✓ 已同步';
        this.hideTimer = setTimeout(() => clearPill(this), 450);
      } else clearPill(this);
    },
  };
}
