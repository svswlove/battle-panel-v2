// 壳层双层延迟反馈：Tier 1 舞台遮蔽（stageShield） + Tier 2 顶栏请求胶囊（reqTracker）

const SHIELD_DELAY_MS = 150;
const SHIELD_MIN_SHOW_MS = 160;
const SHIELD_SLOW_MS = 1800;
const SHIELD_FADE_MS = 120;
const REQ_PILL_DELAY_MS = 200;

export function createStageShield({ el, fxOff }) {
  return {
    seq: 0,
    shownAt: 0,
    visible: false,
    delayTimer: null,
    slowTimer: null,
    hideTimer: null,

    syncBounds() {
      if (!el.stageShield) return;
      el.stageShield.style.top = (el.stage && el.stage.offsetTop > 0 ? el.stage.offsetTop : 0) + 'px';
    },

    _clearTimers() {
      if (this.delayTimer) { clearTimeout(this.delayTimer); this.delayTimer = null; }
      if (this.slowTimer) { clearTimeout(this.slowTimer); this.slowTimer = null; }
      if (this.hideTimer) { clearTimeout(this.hideTimer); this.hideTimer = null; }
    },

    _paintNow(title, sub) {
      if (!el.stageShield) return;
      this.syncBounds();
      if (el.shTitle) el.shTitle.textContent = title || '正在加载页面…';
      if (el.shSub) el.shSub.textContent = sub || '正在等待服务器返回数据';
      el.stageShield.classList.remove('is-leaving');
      el.stageShield.hidden = false;
      el.stageShield.setAttribute('aria-hidden', 'false');
      this.visible = true;
      this.shownAt = Date.now();
    },

    begin(title, sub, immediate) {
      this._clearTimers();
      const mySeq = ++this.seq;
      const delay = immediate ? 0 : SHIELD_DELAY_MS;
      const startSlow = () => {
        this.slowTimer = setTimeout(() => {
          if (this.seq !== mySeq || !this.visible) return;
          if (el.shSub) el.shSub.textContent = '服务器正在读取或计算数据，请稍候…';
        }, SHIELD_SLOW_MS);
      };
      if (delay <= 0) {
        this._paintNow(title, sub);
        startSlow();
      } else {
        this.delayTimer = setTimeout(() => {
          if (this.seq !== mySeq) return;
          this._paintNow(title, sub);
          startSlow();
        }, delay);
      }
      return mySeq;
    },

    end(mySeq) {
      if (mySeq != null && mySeq !== this.seq) return;
      this._clearTimers();
      if (!this.visible || !el.stageShield) {
        this.visible = false;
        return;
      }
      const elapsed = Date.now() - this.shownAt;
      const wait = elapsed < SHIELD_MIN_SHOW_MS ? (SHIELD_MIN_SHOW_MS - elapsed) : 0;
      const seqAtEnd = this.seq;
      const doFade = () => {
        if (this.seq !== seqAtEnd || !el.stageShield) return;
        this.visible = false;
        if (fxOff()) {
          el.stageShield.classList.remove('is-leaving');
          el.stageShield.hidden = true;
          el.stageShield.setAttribute('aria-hidden', 'true');
          return;
        }
        el.stageShield.classList.add('is-leaving');
        this.hideTimer = setTimeout(() => {
          if (this.seq !== seqAtEnd || !el.stageShield) return;
          el.stageShield.classList.remove('is-leaving');
          el.stageShield.hidden = true;
          el.stageShield.setAttribute('aria-hidden', 'true');
        }, SHIELD_FADE_MS);
      };
      if (wait > 0) this.hideTimer = setTimeout(doFade, wait);
      else doFade();
    },
  };
}

export function createReqTracker({ el, fxOff, getShieldVisible }) {
  return {
    inflight: 0,
    shown: false,
    startedAt: 0,
    showTimer: null,
    hideTimer: null,
    lastKind: 'get',
    hasError: false,

    enter(kind) {
      this.lastKind = kind || 'get';
      if (this.inflight === 0) {
        this.startedAt = Date.now();
        this.hasError = false;
      }
      this.inflight += 1;
      if (this.hideTimer) { clearTimeout(this.hideTimer); this.hideTimer = null; }
      if (!this.shown && !this.showTimer) {
        this.showTimer = setTimeout(() => {
          this.showTimer = null;
          if (this.inflight <= 0 || getShieldVisible() || !el.reqPill) return;
          el.reqPill.classList.remove('is-done', 'is-err');
          if (el.reqPillText) {
            el.reqPillText.textContent = this.lastKind === 'post' ? '提交处理中…' : '读取数据中…';
          }
          el.reqPill.hidden = false;
          this.shown = true;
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
      const elapsed = Date.now() - this.startedAt;
      if (this.hasError) {
        el.reqPill.classList.remove('is-done');
        el.reqPill.classList.add('is-err');
        if (el.reqPillText) el.reqPillText.textContent = '请求未完成';
        this.hideTimer = setTimeout(() => {
          if (!el.reqPill) return;
          el.reqPill.hidden = true;
          el.reqPill.classList.remove('is-done', 'is-err');
          this.shown = false;
        }, 900);
        return;
      }
      if (elapsed >= 500 && !fxOff()) {
        el.reqPill.classList.remove('is-err');
        el.reqPill.classList.add('is-done');
        if (el.reqPillText) el.reqPillText.textContent = '✓ 已同步';
        this.hideTimer = setTimeout(() => {
          if (!el.reqPill) return;
          el.reqPill.hidden = true;
          el.reqPill.classList.remove('is-done', 'is-err');
          this.shown = false;
        }, 450);
      } else {
        el.reqPill.hidden = true;
        el.reqPill.classList.remove('is-done', 'is-err');
        this.shown = false;
      }
    },
  };
}
