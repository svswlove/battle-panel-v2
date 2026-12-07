// 共享前端请求层与跨挂载 TTL 缓存

export async function requestJson(url, opts = {}) {
  const { timeoutMs = 0, signal, ...fetchOpts } = opts;
  let ctrl = null;
  let timer = 0;
  if (timeoutMs > 0 && !signal && typeof AbortController !== 'undefined') {
    ctrl = new AbortController();
    timer = setTimeout(() => ctrl.abort(), timeoutMs);
  }
  try {
    const res = await fetch(url, {
      ...fetchOpts,
      signal: signal || (ctrl ? ctrl.signal : undefined),
    });
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch (err) { data = text; }
    if (!res.ok) {
      const method = (fetchOpts.method || 'GET').toUpperCase();
      const detail = data && data.detail ? data.detail : text || res.statusText;
      const err = new Error(`${method} ${url} -> ${res.status}: ${detail}`);
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

export function createApiClient(base, hooks = {}) {
  const resolveUrl = (path) => (path.startsWith('http') || path.startsWith('/api/') ? path : base + path);
  const run = async (kind, path, fetchOpts) => {
    const tracked = hooks.onEnter ? hooks.onEnter(kind) : false;
    let ok = false;
    try {
      const data = await requestJson(resolveUrl(path), fetchOpts);
      ok = true;
      return data;
    } finally {
      if (tracked && hooks.onLeave) hooks.onLeave(ok);
    }
  };
  return {
    base,
    get(path, init) {
      return run('get', path, Object.assign({ headers: { Accept: 'application/json' } }, init || {}));
    },
    post(path, body, init) {
      return run('post', path, Object.assign({
        method: 'POST',
        headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
        body: JSON.stringify(body == null ? {} : body),
      }, init || {}));
    },
  };
}

export function createTtlStore(ttlMs = 30000) {
  const entries = new Map();
  const inflight = new Map();
  return {
    get(key) {
      const hit = entries.get(key);
      if (!hit) return null;
      if (Date.now() - hit.at > ttlMs) {
        entries.delete(key);
        return null;
      }
      return hit.val;
    },
    set(key, val) {
      entries.set(key, { at: Date.now(), val });
      return val;
    },
    clear(key) {
      if (key === undefined) entries.clear();
      else entries.delete(key);
    },
    async fetchOnce(key, loader) {
      const cached = this.get(key);
      if (cached !== null) return cached;
      if (inflight.has(key)) return inflight.get(key);
      const p = Promise.resolve().then(loader).then((val) => {
        this.set(key, val);
        return val;
      }).finally(() => {
        inflight.delete(key);
      });
      inflight.set(key, p);
      return p;
    },
  };
}
