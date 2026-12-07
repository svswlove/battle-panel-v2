// 壳层提示横幅、口径提示条、Toast 与错误卡片

const CALIBER_DISMISS_KEY = 'shell_caliber_dismissed';

export function createCaliberController(el) {
  let toastTimer = null;

  function showBanner(text) {
    if (!el.banner) return;
    if (!text) {
      el.banner.hidden = true;
      el.banner.textContent = '';
      return;
    }
    el.banner.hidden = false;
    el.banner.textContent = text;
  }

  function caliberBanner() {
    if (el.caliberBanner) return el.caliberBanner;
    const box = document.createElement('div');
    box.className = 'banner caliber-banner';
    box.id = 'banner-caliber';
    box.hidden = true;
    const text = document.createElement('span');
    text.className = 'caliber-banner-text';
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'caliber-banner-close';
    close.title = '关闭这条提示（本次会话内不再出现）';
    close.setAttribute('aria-label', '关闭口径提示');
    close.textContent = '✕';
    close.addEventListener('click', function () {
      box.hidden = true;
      try { sessionStorage.setItem(CALIBER_DISMISS_KEY, text.textContent); } catch (err) { /* 忽略 */ }
    });
    box.append(text, close);
    if (el.banner && el.banner.parentNode) el.banner.parentNode.insertBefore(box, el.banner.nextSibling);
    else if (el.stage && el.stage.parentNode) el.stage.parentNode.insertBefore(box, el.stage);
    el.caliberBanner = box;
    el.caliberText = text;
    return box;
  }

  function showCaliberNotice(message) {
    const box = caliberBanner();
    if (!message) { box.hidden = true; return; }
    let dismissed = null;
    try { dismissed = sessionStorage.getItem(CALIBER_DISMISS_KEY); } catch (err) { dismissed = null; }
    el.caliberText.textContent = message;
    box.hidden = (dismissed === message);
  }

  async function loadCaliber() {
    let data = null;
    try {
      const res = await fetch('/api/p/amv/caliber.json', { headers: { Accept: 'application/json' } });
      if (res.status === 404) {
        console.warn('[shell] amv 插件未提供 /api/p/amv/caliber.json，跳过口径提示');
        return null;
      }
      const raw = await res.text();
      data = raw ? JSON.parse(raw) : null;
      if (!data) throw new Error('/api/p/amv/caliber.json 返回空');
    } catch (err) {
      showCaliberNotice('口径状态不可读（' + err.message + '），六格阈值是否可比无法确认。');
      return null;
    }
    if (data.is_amv === true) { showCaliberNotice(''); return data; }
    showCaliberNotice(data.message || ('当前板块份额口径：' + (data.caliber || '未知')
      + '，不是 AMV 活跃市值。六格与板块资金维度的阈值是按 AMV 校准的，这里只作参考。'
      + '要用完整口径，需自行实现 AMV 计算（见 docs/DATA_SOURCES.md §3）。'));
    return data;
  }

  function toast(text) {
    if (!el.toast) return;
    el.toast.textContent = text;
    el.toast.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.toast.hidden = true; }, 3200);
  }

  function setMsg(node, text, ok) {
    if (!node) return;
    node.textContent = text || '';
    node.className = 'msg ' + (ok ? 'ok' : 'err');
  }

  function makeErrorCard(title, detail) {
    const box = document.createElement('div');
    box.className = 'card is-error';
    const h = document.createElement('div');
    h.className = 'card-error-title';
    h.textContent = title;
    const d = document.createElement('div');
    d.className = 'card-error-detail';
    d.textContent = String(detail && detail.stack ? detail.stack : detail);
    box.append(h, d);
    return box;
  }

  return { showBanner, loadCaliber, toast, setMsg, makeErrorCard };
}
