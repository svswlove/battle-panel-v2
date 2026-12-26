// 职责：本地反代网关 + /setup 引导页托管 + /api/launcher/* 控制面 API（严格 Host + X-Launcher-Token 防 CSRF）+ POST /api/shell/restart 拦截 + 休眠唤醒过渡页。
// 上游：main.go 启动监听 127.0.0.1:<8810..8819>；WebView2 窗口与外部浏览器访问本网关。
// 下游：将 /v2/*、/api/*、/_plugins/* 反向代理到受管 Python uvicorn 端口，绝不触发旧 restart_8810.ps1。
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const wakingPageHTML = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="3">
<title>正在唤醒作战面板内核…</title>
<style>
  html,body{margin:0;height:100%;background:#0f1218;color:#e6edf7;font-family:"Microsoft YaHei UI","Segoe UI",sans-serif;display:flex;align-items:center;justify-content:center}
  .card{width:420px;padding:32px;border-radius:18px;background:rgba(24,29,40,0.88);border:1px solid rgba(138,180,248,0.22);box-shadow:0 24px 60px rgba(0,0,0,0.55);text-align:center}
  .spinner{width:40px;height:40px;margin:0 auto 18px;border:3px solid rgba(138,180,248,0.2);border-top-color:#8ab4f8;border-radius:50%;animation:spin .9s linear infinite}
  @keyframes spin{to{transform:rotate(360deg)}}
  h1{font-size:18px;margin:0 0 10px;font-weight:600}
  p{font-size:13px;color:#9aa8bf;margin:0;line-height:1.6}
</style>
</head>
<body>
  <div class="card">
    <div class="spinner"></div>
    <h1>正在唤醒作战面板内核…</h1>
    <p>闲时休眠已为您节省内存，正在秒级拉起本地分析引擎，通常需要 2–4 秒，页面将自动进入。</p>
  </div>
<script>
(function(){
  var target = location.pathname + location.search + location.hash;
  function probe(){
    fetch('/api/health', { cache: 'no-store' }).then(function(r){
      if (!r.ok) return null;
      return r.json();
    }).then(function(d){
      if (d && d.ok === true) location.replace(target);
    }).catch(function(){});
  }
  setInterval(probe, 250);
  probe();
})();
</script>
</body>
</html>`

// isShellDocumentRequest 判定是否为顶层壳文档导航（仅 GET/HEAD 的 /、/v2、/v2/）。
func isShellDocumentRequest(r *http.Request) bool {
	if r == nil || r.URL == nil {
		return false
	}
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		return false
	}
	switch r.URL.Path {
	case "/", "/v2", "/v2/":
		return true
	}
	return false
}

// isStaticAssetRequest 判定是否为壳层静态资源（.css/.js/主题/插件静态/favicon）。
func isStaticAssetRequest(path string) bool {
	for _, prefix := range []string{"/static/", "/web/", "/plugins/", "/themes/"} {
		if strings.HasPrefix(path, prefix) {
			return true
		}
	}
	return path == "/favicon.ico"
}

// gatewayWakingWaitTimeout 冷启/休眠时静态子资源请求的最长挂起等待（测试可改短）。
var gatewayWakingWaitTimeout = 12 * time.Second

// writeWakingPage 返回唤醒过渡页（仅供顶层壳文档导航）。
func writeWakingPage(w http.ResponseWriter) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store, no-cache, must-revalidate")
	w.Header().Set("Pragma", "no-cache")
	w.WriteHeader(http.StatusOK)
	_, _ = io.WriteString(w, wakingPageHTML)
}

// writeWakingUnavailable 后端未就绪时给非文档请求的 503（绝不返回 200 HTML）。
func writeWakingUnavailable(w http.ResponseWriter) {
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Retry-After", "1")
	w.WriteHeader(http.StatusServiceUnavailable)
	_, _ = io.WriteString(w, "waking: 正在唤醒作战面板内核，请稍候…")
}

// writeWakingJSON 后端未就绪时给 /api /_plugins 的 503 JSON。
func writeWakingJSON(w http.ResponseWriter) {
	writeJSONResp(w, http.StatusServiceUnavailable, map[string]any{
		"ok":     false,
		"waking": true,
		"detail": "正在唤醒作战面板内核，请稍候…",
	})
}

func backendReady(state BackendState, port int) bool {
	return (state == StateRunning || state == StateUpdating) && port > 0
}

// waitForBackendReady 冷启/休眠时短挂起等待后端就绪（80ms 轮询，同时监听请求取消）。
func (g *GatewayServer) waitForBackendReady(ctx context.Context, timeout time.Duration) (BackendState, int) {
	deadline := time.NewTimer(timeout)
	defer deadline.Stop()
	ticker := time.NewTicker(80 * time.Millisecond)
	defer ticker.Stop()
	for {
		st := g.rt.State()
		if port := g.rt.GetBackendPort(); backendReady(st, port) {
			return st, port
		}
		select {
		case <-ctx.Done():
			return g.rt.State(), 0
		case <-deadline.C:
			return g.rt.State(), 0
		case <-ticker.C:
		}
	}
}

func GenerateSessionToken() string {
	b := make([]byte, 24)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

type GatewayServer struct {
	rt  *AppRuntime
	srv *http.Server
}

func NewGatewayServer(rt *AppRuntime) *GatewayServer {
	g := &GatewayServer{rt: rt}
	mux := http.NewServeMux()

	mux.HandleFunc("/setup", g.handleSetupPage)
	mux.HandleFunc("/api/launcher/status", g.handleStatus)
	mux.HandleFunc("/api/launcher/diag", g.handleDiagCard)
	mux.HandleFunc("/api/launcher/demo", g.handleDemo)
	mux.HandleFunc("/api/launcher/select-dir", g.handleSelectDir)
	mux.HandleFunc("/api/launcher/pick-dir", g.handlePickDirDialog)
	mux.HandleFunc("/api/launcher/init", g.handleInit)
	mux.HandleFunc("/api/launcher/daily", g.handleDaily)
	mux.HandleFunc("/api/launcher/progress", g.handleProgress)
	mux.HandleFunc("/api/launcher/ths-key/verify", g.handleTHSKeyVerify)
	mux.HandleFunc("/api/launcher/ths-key/clear", g.handleTHSKeyClear)
	mux.HandleFunc("/api/launcher/prefs", g.handlePrefs)
	mux.HandleFunc("/api/launcher/update/check", g.handleUpdateCheck)
	mux.HandleFunc("/api/launcher/update/apply", g.handleUpdateApply)
	mux.HandleFunc("/api/launcher/update/upload", g.handleUpdateUpload)
	mux.HandleFunc("/api/launcher/update/rollback", g.handleUpdateRollback)
	mux.HandleFunc("/api/launcher/open-panel", g.handleOpenPanel)
	mux.HandleFunc("/api/launcher/open-external", g.handleOpenExternal)
	mux.HandleFunc("/api/launcher/skill-prompt", g.handleSkillPrompt)
	mux.HandleFunc("/api/launcher/arena-gateway", g.handleArenaGateway)
	mux.HandleFunc("/api/launcher/skin-packs/catalog", g.handleSkinPacksCatalog)
	mux.HandleFunc("/api/launcher/skin-packs/install", g.handleSkinPacksInstall)
	mux.HandleFunc("/api/launcher/skin-packs/upload", g.handleSkinPacksUpload)
	mux.HandleFunc("/api/launcher/skin-packs/uninstall", g.handleSkinPacksUninstall)
	mux.HandleFunc("/api/shell/restart", g.handleShellRestartIntercept)
	mux.HandleFunc("/", g.handleProxy)

	g.srv = &http.Server{
		Addr:              fmt.Sprintf("127.0.0.1:%d", rt.GatewayPort),
		Handler:           g.hostGuard(mux),
		ReadHeaderTimeout: 10 * time.Second,
	}
	return g
}

func (g *GatewayServer) Start() error {
	ln, err := net.Listen("tcp", g.srv.Addr)
	if err != nil {
		return err
	}
	go func() {
		_ = g.srv.Serve(ln)
	}()
	return nil
}

func (g *GatewayServer) Shutdown(ctx context.Context) error {
	return g.srv.Shutdown(ctx)
}

// hostGuard 强制校验 Host 头为本机回环地址，防止 DNS Rebinding 攻击。
func (g *GatewayServer) hostGuard(next http.Handler) http.Handler {
	allowed1 := fmt.Sprintf("127.0.0.1:%d", g.rt.GatewayPort)
	allowed2 := fmt.Sprintf("localhost:%d", g.rt.GatewayPort)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		host := strings.ToLower(strings.TrimSpace(r.Host))
		if host != allowed1 && host != allowed2 && host != "127.0.0.1" && host != "localhost" {
			http.Error(w, "Forbidden Host", http.StatusForbidden)
			return
		}
		g.rt.TouchActivity()
		next.ServeHTTP(w, r)
	})
}

func drainSmallBody(r *http.Request) {
	if r != nil && r.Body != nil {
		_, _ = io.Copy(io.Discard, io.LimitReader(r.Body, 64*1024))
	}
}

func (g *GatewayServer) requireLauncherToken(w http.ResponseWriter, r *http.Request) bool {
	if r.Method != http.MethodPost {
		drainSmallBody(r)
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return false
	}
	tok := strings.TrimSpace(r.Header.Get("X-Launcher-Token"))
	if tok == "" || tok != g.rt.SessionToken {
		drainSmallBody(r)
		writeJSONResp(w, http.StatusForbidden, map[string]any{"ok": false, "error": "invalid launcher token"})
		return false
	}
	return true
}

func writeJSONResp(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func (g *GatewayServer) handleSetupPage(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	html := strings.ReplaceAll(setupPageHTML, "__LAUNCHER_TOKEN__", g.rt.SessionToken)
	_, _ = io.WriteString(w, html)
}

func (g *GatewayServer) handleStatus(w http.ResponseWriter, r *http.Request) {
	g.rt.SyncExternalConfigIfChanged()
	diag := g.rt.BuildDiagSnapshot()
	if r.URL.Query().Get("diag") == "1" {
		writeJSONResp(w, http.StatusOK, map[string]any{
			"ok":   true,
			"diag": diag,
			"card": BuildSanitizedDiagCard(diag),
		})
		return
	}
	cfg, _ := g.rt.GetConfig()
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":       true,
		"diag":     diag,
		"progress": g.rt.GetTaskProgress(),
		"prefs": map[string]any{
			"idle_sleep_enabled":   cfg.IdleSleepEnabled,
			"auto_check_update":    cfg.AutoCheckUpdate,
			"auto_update_on_start": cfg.AutoUpdateOnStart,
			"auto_daily_update":    cfg.AutoDailyUpdate,
			"auto_open_window":     cfg.AutoOpenWindow,
			"autostart":            cfg.Autostart,
		},
	})
}

func (g *GatewayServer) handleDiagCard(w http.ResponseWriter, r *http.Request) {
	diag := g.rt.BuildDiagSnapshot()
	card := BuildSanitizedDiagCard(diag)
	if r.Method == http.MethodPost {
		if !g.requireLauncherToken(w, r) {
			return
		}
		drainSmallBody(r)
		_ = CopyTextToClipboard(card)
	}
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":   true,
		"card": card,
		"diag": diag,
	})
}

func (g *GatewayServer) handleDemo(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	drainSmallBody(r)
	if err := g.rt.RunSeedDemo(); err != nil {
		writeJSONResp(w, http.StatusConflict, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "message": "已启动 3 秒 DEMO 构建"})
}

func (g *GatewayServer) handlePickDirDialog(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	drainSmallBody(r)
	picked, err := PickFolderDialog("请选择作战面板数据包目录（包含 data/ 或 *.db）")
	if err != nil || strings.TrimSpace(picked) == "" {
		writeJSONResp(w, http.StatusOK, map[string]any{"ok": false, "cancelled": true})
		return
	}
	wsDir, dataDir, ok := ResolveSelectedDataDir(picked)
	if !ok {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{
			"ok":    false,
			"error": "所选文件夹中未找到核心行情数据库（amv_board.db）。若您是首次使用尚无旧数据包，请直接点击左侧「立即 3 秒体验 DEMO」或右侧「开始 19 步联网初始化」自动生成数据！",
		})
		return
	}
	_ = os.MkdirAll(filepath.Join(dataDir, "panel"), 0o755)
	_ = g.rt.UpdateConfig(func(c *LauncherConfig) {
		c.Mode = "REAL"
		c.WorkspaceDir = wsDir
		c.DataDir = dataDir
	})
	g.rt.StartBackendAsync()
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":      true,
		"message": "已绑定数据包目录并正在启动面板内核",
	})
}

func (g *GatewayServer) handleSelectDir(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req struct {
		Path string `json:"path"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 16*1024)).Decode(&req); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "请求格式错误"})
		return
	}
	wsDir, dataDir, ok := ResolveSelectedDataDir(req.Path)
	if !ok {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{
			"ok":    false,
			"error": "所选文件夹中未找到核心行情数据库（amv_board.db）。若您是首次使用尚无旧数据包，请直接点击左侧「立即 3 秒体验 DEMO」或右侧「开始 19 步联网初始化」自动生成数据！",
		})
		return
	}
	_ = os.MkdirAll(filepath.Join(dataDir, "panel"), 0o755)
	_ = g.rt.UpdateConfig(func(c *LauncherConfig) {
		c.Mode = "REAL"
		c.WorkspaceDir = wsDir
		c.DataDir = dataDir
	})
	g.rt.StartBackendAsync()
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "message": "数据包目录已绑定，正在启动面板"})
}

func (g *GatewayServer) handleInit(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req struct {
		AllowELTDX128   bool `json:"allow_eltdx_128"`
		AllowSkipBoards bool `json:"allow_skip_boards"`
	}
	_ = json.NewDecoder(io.LimitReader(r.Body, 8*1024)).Decode(&req)
	dec, err := g.rt.RunDailyUpdate(true, false, req.AllowSkipBoards, req.AllowELTDX128)
	if err != nil {
		writeJSONResp(w, http.StatusConflict, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	if !dec.Allowed {
		writeJSONResp(w, http.StatusPreconditionRequired, map[string]any{
			"ok":       false,
			"decision": dec,
			"error":    dec.Reason,
		})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "decision": dec})
}

func (g *GatewayServer) handleDaily(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req struct {
		AllowELTDX128   bool `json:"allow_eltdx_128"`
		AllowSkipBoards bool `json:"allow_skip_boards"`
	}
	_ = json.NewDecoder(io.LimitReader(r.Body, 8*1024)).Decode(&req)
	dec, err := g.rt.RunDailyUpdate(false, false, req.AllowSkipBoards, req.AllowELTDX128)
	if err != nil {
		writeJSONResp(w, http.StatusConflict, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	if !dec.Allowed {
		writeJSONResp(w, http.StatusPreconditionRequired, map[string]any{
			"ok":       false,
			"decision": dec,
			"error":    dec.Reason,
		})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "decision": dec})
}

func (g *GatewayServer) handleProgress(w http.ResponseWriter, r *http.Request) {
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":       true,
		"progress": g.rt.GetTaskProgress(),
		"state":    g.rt.State(),
	})
}

func (g *GatewayServer) handleTHSKeyVerify(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req struct {
		APIKey   string `json:"api_key"`
		SaveOnly bool   `json:"save_only"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 16*1024)).Decode(&req); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "请求格式错误"})
		return
	}
	key := strings.TrimSpace(req.APIKey)
	if key == "" {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "请输入同花顺扶摇 API Key"})
		return
	}
	res := VerifyTHSKey(r.Context(), key)
	g.rt.SetTHSLastEnum(res.StateEnum)

	if res.OK {
		if err := SaveTHSKey(g.rt.Root, key); err != nil {
			writeJSONResp(w, http.StatusInternalServerError, map[string]any{"ok": false, "error": "DPAPI 加密保存失败: " + err.Error()})
			return
		}
	}
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":     res.OK,
		"saved":  res.OK,
		"result": res,
	})
}

func (g *GatewayServer) handleTHSKeyClear(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	drainSmallBody(r)
	if err := ClearTHSKey(g.rt.Root); err != nil {
		writeJSONResp(w, http.StatusInternalServerError, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	g.rt.SetTHSLastEnum("NOT_SET")
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "message": "已安全清除加密保存的同花顺 API Key"})
}

func (g *GatewayServer) handlePrefs(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req map[string]bool
	if err := json.NewDecoder(io.LimitReader(r.Body, 8*1024)).Decode(&req); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "参数错误"})
		return
	}
	err := g.rt.UpdateConfig(func(c *LauncherConfig) {
		if v, ok := req["idle_sleep_enabled"]; ok {
			c.IdleSleepEnabled = v
		}
		if v, ok := req["auto_check_update"]; ok {
			c.AutoCheckUpdate = v
		}
		if v, ok := req["auto_update_on_start"]; ok {
			c.AutoUpdateOnStart = v
		}
		if v, ok := req["auto_daily_update"]; ok {
			c.AutoDailyUpdate = v
		}
		if v, ok := req["auto_open_window"]; ok {
			c.AutoOpenWindow = v
		}
		if v, ok := req["autostart"]; ok {
			if SetAutostart(v) == nil {
				c.Autostart = v
			}
		}
	})
	if err != nil {
		writeJSONResp(w, http.StatusInternalServerError, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true})
}

func (g *GatewayServer) handleUpdateCheck(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	drainSmallBody(r)
	cfg, _ := g.rt.GetConfig()
	m, src, err := FetchLatestManifest(r.Context(), cfg.UpdateSources)
	if err != nil {
		writeJSONResp(w, http.StatusBadGateway, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	hasNew := m.Version != "" && m.Version != cfg.CurrentAppVersion
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":       true,
		"has_new":  hasNew,
		"source":   src,
		"manifest": m,
	})
}

// handleUpdateApply /setup 引导页「在线检查并一键热更」：异步启动 web 模式的统一在线热更，
// 立即返回 {"ok": true}，进度由 /api/launcher/progress 轮询渲染；绝不在此调阻塞式 Win32 弹窗。
func (g *GatewayServer) handleUpdateApply(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	drainSmallBody(r)
	if g.rt.hasBlockingDataTask() {
		writeJSONResp(w, http.StatusConflict, map[string]any{"ok": false, "error": "当前正在执行盘后日更或初始化任务，请等待完成后再执行热更新"})
		return
	}
	if !g.rt.StartOnlineHotfix(HotfixModeWeb) {
		writeJSONResp(w, http.StatusConflict, map[string]any{"ok": false, "error": "正在检查或执行热更新，请稍候…"})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true})
}

func (g *GatewayServer) handleUpdateUpload(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	if err := r.ParseMultipartForm(32 << 20); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "上传补丁包解析失败"})
		return
	}
	file, _, err := r.FormFile("patch")
	if err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "缺少 patch 文件字段"})
		return
	}
	defer file.Close()

	dlDir := filepath.Join(g.rt.Root, "state", "downloads")
	_ = os.MkdirAll(dlDir, 0o755)
	tmpZip := filepath.Join(dlDir, fmt.Sprintf("offline_%d.zip", time.Now().UnixNano()))
	out, err := os.Create(tmpZip)
	if err != nil {
		writeJSONResp(w, http.StatusInternalServerError, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	_, copyErr := io.Copy(out, io.LimitReader(file, 30<<20))
	_ = out.Close()
	defer os.Remove(tmpZip)
	if copyErr != nil {
		writeJSONResp(w, http.StatusInternalServerError, map[string]any{"ok": false, "error": copyErr.Error()})
		return
	}

	if err := g.rt.ApplyOfflinePatch(tmpZip); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "message": "离线补丁已原子替换并通过 10 秒健康检查"})
}

func (g *GatewayServer) handleUpdateRollback(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	drainSmallBody(r)
	if err := g.rt.RollbackPrevPatch(); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "message": "已成功回退到上一版本"})
}

func (g *GatewayServer) handleOpenPanel(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	drainSmallBody(r)
	cfg, paths := g.rt.GetConfig()
	h := DetectDataHealth(paths, cfg)
	if !h.ReadyForPanel() {
		writeJSONResp(w, http.StatusConflict, map[string]any{
			"ok":    false,
			"error": "当前数据目录缺少核心数据库 amv_board.db，请先在下方选择「立即 3 秒体验 DEMO」或「开始 19 步联网初始化」生成数据后再进入面板。",
		})
		return
	}
	if strings.TrimSpace(cfg.Mode) == "" {
		_ = g.rt.UpdateConfig(func(c *LauncherConfig) {
			c.Mode = "REAL"
		})
	}
	g.rt.StartBackendAsync()
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "url": fmt.Sprintf("http://127.0.0.1:%d/v2/", g.rt.GatewayPort)})
}

// toSlashPath 将本地路径统一转为正斜杠（/），兼容 Windows 中文用户名与空格路径。
func toSlashPath(p string) string {
	s := strings.TrimSpace(p)
	if s == "" {
		return ""
	}
	return strings.ReplaceAll(filepath.ToSlash(filepath.Clean(s)), "\\", "/")
}

// detectPortablePython 优先返回 <Root>/runtime/python.exe，其次回退配置中存在的 python_exe，不存在则返回空串。
func detectPortablePython(root string, cfg LauncherConfig) string {
	embedded := filepath.Join(root, "runtime", "python.exe")
	if st, err := os.Stat(embedded); err == nil && !st.IsDir() {
		return toSlashPath(embedded)
	}
	if p, err := ResolvePythonExe(root, cfg); err == nil && strings.TrimSpace(p) != "" {
		return toSlashPath(p)
	}
	return ""
}

// handleSkillPrompt 生成带正斜杠本地路径的提示词（支持 kind="pointer"|"install"（默认极轻门牌） | "migrate_data"，仅限带 X-Launcher-Token 的本地 /setup 页面调用）。
func (g *GatewayServer) handleSkillPrompt(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req struct {
		Kind string `json:"kind"`
		Copy bool   `json:"copy"`
	}
	_ = json.NewDecoder(io.LimitReader(r.Body, 4*1024)).Decode(&req)
	kind := strings.TrimSpace(req.Kind)
	if kind == "" || kind == "install" {
		kind = "pointer"
	}

	cfg, paths := g.rt.GetConfig()
	appBaseDir := paths.AppDir
	skillDir := filepath.Join(appBaseDir, "examples", "agent_skills", "battle-panel")
	skillPath := filepath.Join(skillDir, "SKILL.md")
	if !fileExistsNonEmpty(skillPath) {
		altBase := g.rt.Root
		altDir := filepath.Join(altBase, "examples", "agent_skills", "battle-panel")
		altSkill := filepath.Join(altDir, "SKILL.md")
		if fileExistsNonEmpty(altSkill) {
			appBaseDir = altBase
			skillDir = altDir
			skillPath = altSkill
		}
	}
	arenaSkillPath := filepath.Join(appBaseDir, "examples", "agent_skills", "agent-arena", "SKILL.md")
	migrateRefPath := filepath.Join(skillDir, "references", "migrate-old-data.md")
	bootstrapPath := filepath.Join(appBaseDir, "tools", "bootstrap_standalone.py")

	wsDir := paths.WorkspaceDir
	dataDir := paths.DataDir
	if strings.EqualFold(cfg.Mode, "DEMO") {
		realCfg := cfg
		realCfg.Mode = "REAL"
		realPaths := ResolvePortablePaths(g.rt.Root, &realCfg)
		wsDir = realPaths.WorkspaceDir
		dataDir = realPaths.DataDir
	}

	rootSlash := toSlashPath(g.rt.Root)
	wsDirSlash := toSlashPath(wsDir)
	dataDirSlash := toSlashPath(dataDir)
	skillPathSlash := toSlashPath(skillPath)
	arenaSkillPathSlash := toSlashPath(arenaSkillPath)
	migrateRefSlash := toSlashPath(migrateRefPath)
	bootstrapSlash := toSlashPath(bootstrapPath)
	launcherCfgSlash := toSlashPath(ConfigFilePath(g.rt.Root))
	targetDataSlash := toSlashPath(filepath.Join(g.rt.Root, "data"))
	pythonSlash := detectPortablePython(g.rt.Root, cfg)

	var prompt string
	if kind == "migrate_data" {
		lines := []string{
			"我电脑里之前用 AI Agent 部署过旧版作战面板（panel-v2），但我找不到当时的数据包落在哪个文件夹了。",
			"请先直接读取我当前新版 BattlePanel 桌面版内置的只读权威技能入口与老数据迁移规范（无需拷贝到全局 skills 目录）：",
			"1) \"" + skillPathSlash + "\"",
			"2) \"" + migrateRefSlash + "\"",
			"",
			"请按规范帮我在电脑常见目录中自动搜索旧版真实行情数据库（amv_board.db / track_pool.db，严格排除当前目录的 state/demo_ws 演示小库），找到后按非破坏性方式安全迁移或绑定到我当前的新版便携目录，并运行一次 bootstrap_standalone.py（必须显式传 --ws 与 --data-dir 及 --offline，避免落入 app/data）完成底座自愈：",
			"- 当前新版便携根目录：\"" + rootSlash + "\"",
			"- 推荐目标数据目录：\"" + targetDataSlash + "\"",
			"- 桌面管家配置文件：\"" + launcherCfgSlash + "\"",
		}
		if pythonSlash != "" {
			lines = append(lines,
				"- 本机便携 Python 路径：\""+pythonSlash+"\"",
				"- 底座自愈命令参考（迁移至便携目录时）：\""+pythonSlash+"\" -X utf8 \""+bootstrapSlash+"\" --ws \""+rootSlash+"\" --data-dir \""+targetDataSlash+"\" --offline（若采用零拷贝外部绑定，请将 --ws 与 --data-dir 替换为实际绑定的工作区和数据目录）",
			)
		} else {
			lines = append(lines,
				"- 底座自愈说明：请按规范优先查找便携 runtime/python.exe 或回退系统 python 运行 \""+bootstrapSlash+"\" --ws \""+rootSlash+"\" --data-dir \""+targetDataSlash+"\" --offline（若采用零拷贝外部绑定，请将 --ws 与 --data-dir 替换为实际绑定的工作区和数据目录）",
			)
		}
		lines = append(lines,
			"",
			"说明：无需拷贝重技能文件到全局 skills 目录；如需日后在聊天框口头唤醒查面板，仅记录一份指向 \""+launcherCfgSlash+"\" 的极轻路由门牌即可。完成后告诉我找到的旧数据路径、总大小和最新交易日。",
		)
		prompt = strings.Join(lines, "\n")
	} else {
		lines := []string{
			"请为我的 BattlePanel 作战面板记录一份「极轻口头唤醒门牌」（≤30 行纯路由指针）：",
			"- 唯一指针文件：\"" + launcherCfgSlash + "\"",
			"- 当前便携根目录：\"" + rootSlash + "\"",
			"- 当前工作区 / 数据目录：\"" + wsDirSlash + "\" / \"" + dataDirSlash + "\"",
		}
		if pythonSlash != "" {
			lines = append(lines, "- 本机便携 Python：\""+pythonSlash+"\"")
		}
		lines = append(lines,
			"- 内置只读权威技能源（随 1.5MB 热更自动升级）：",
			"  1) 复盘/概念/数据：\"" + skillPathSlash + "\"",
			"  2) 伴侣竞技场：\"" + arenaSkillPathSlash + "\"",
			"",
			"执行纪律：",
			"1) 仅在你的本地技能库或记忆中保存 ≤30 行纯路由门牌，只记录指针 \"" + launcherCfgSlash + "\"。",
			"2) 严禁把 references/ 等重文件拷贝到全局 skills 目录，避免面板高频热更新后本地副本漂移。",
			"3) 日常我口头喊你查面板、写复盘或看概念时，先读 \"" + launcherCfgSlash + "\" 解析当前 app_dir / workspace_dir / data_dir，再按需直读内置权威源（遵守 app/ 只读热更层与 data/ 私有数据层隔离）。",
			"",
			"记好门牌后简要回复确认即可，无需现在拷贝任何重文件。",
		)
		prompt = strings.Join(lines, "\n")
	}

	copied := false
	if req.Copy {
		if err := CopyTextToClipboard(prompt); err == nil {
			copied = true
		}
	}
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":                   true,
		"kind":                 kind,
		"prompt":               prompt,
		"skill_path":           skillPathSlash,
		"arena_skill_path":     arenaSkillPathSlash,
		"launcher_config_path": launcherCfgSlash,
		"portable_root":        rootSlash,
		"workspace_dir":        wsDirSlash,
		"data_dir":             dataDirSlash,
		"python_exe":           pythonSlash,
		"copied":               copied,
	})
}

// isAllowedExternalURL 严格白名单校验外部链接（仅放行同花顺扶摇平台与本仓库地址）。
func isAllowedExternalURL(raw string) (string, bool) {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Scheme != "https" || u.User != nil {
		return "", false
	}
	host := strings.ToLower(u.Hostname())
	if host == "fuyao.aicubes.cn" {
		return u.String(), true
	}
	if host == "github.com" && (u.Path == "/svswlove/battle-panel-v2" || strings.HasPrefix(u.Path, "/svswlove/battle-panel-v2/")) {
		return u.String(), true
	}
	return "", false
}

func (g *GatewayServer) handleOpenExternal(w http.ResponseWriter, r *http.Request) {
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req struct {
		URL string `json:"url"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 4*1024)).Decode(&req); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "请求格式错误"})
		return
	}
	safeURL, ok := isAllowedExternalURL(req.URL)
	if !ok {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "安全策略拦截：仅允许打开官方白名单链接"})
		return
	}
	_ = exec.Command("rundll32", "url.dll,FileProtocolHandler", safeURL).Start()
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "url": safeURL})
}

// handleShellRestartIntercept 显式拦截 POST /api/shell/restart，改为优雅重启受管 Python，不触发旧 restart_8810.ps1。
func (g *GatewayServer) handleShellRestartIntercept(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		drainSmallBody(r)
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return
	}
	drainSmallBody(r)
	if g.rt.IsBackendFrozen() {
		writeJSONResp(w, http.StatusConflict, map[string]any{
			"ok":      false,
			"managed": "battlepanel-desktop",
			"error":   "正在执行热更新目录替换，完成后将自动重启内核",
		})
		return
	}
	go func() {
		if !g.rt.IsBackendFrozen() {
			_ = g.rt.RestartBackend(15 * time.Second)
		}
	}()
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":      true,
		"managed": "battlepanel-desktop",
		"message": "已由桌面管家接管并优雅重启本地面板内核",
	})
}

func (g *GatewayServer) handleProxy(w http.ResponseWriter, r *http.Request) {
	// 根路径与 /v2* 智能守门：未完成引导或核心库 amv_board.db 缺失（且无法由 ths_board+track_pool 离线合成）则强制回 /setup
	if r.URL.Path == "/" || strings.HasPrefix(r.URL.Path, "/v2") {
		cfg, paths := g.rt.GetConfig()
		h := DetectDataHealth(paths, cfg)
		if strings.TrimSpace(cfg.Mode) == "" || !h.ReadyForPanel() {
			target := "/setup"
			if strings.HasPrefix(r.URL.Path, "/v2") {
				target = "/setup?reason=missing_amv"
			}
			http.Redirect(w, r, target, http.StatusFound)
			return
		}
		if r.URL.Path == "/" {
			http.Redirect(w, r, "/v2/", http.StatusFound)
			return
		}
	}

	g.rt.activeConns.Add(1)
	defer g.rt.activeConns.Add(-1)

	state := g.rt.State()
	backendPort := g.rt.GetBackendPort()

	if !backendReady(state, backendPort) {
		if !g.rt.IsBackendFrozen() {
			g.rt.StartBackendAsync()
		}
		switch {
		case isStaticAssetRequest(r.URL.Path):
			// 冷启/休眠时旧壳文档可能已被 WebView2 缓存，它立刻发出的 .css/.js 请求在此短挂起等后端就绪，
			// 避免把 wakingPageHTML 塞给样式/脚本请求（那会让页面裸奔成白底无样式 HTML）。
			st, port := g.waitForBackendReady(r.Context(), gatewayWakingWaitTimeout)
			if !backendReady(st, port) {
				writeWakingUnavailable(w)
				return
			}
			state, backendPort = st, port
		case strings.HasPrefix(r.URL.Path, "/api/") || strings.HasPrefix(r.URL.Path, "/_plugins/"):
			writeWakingJSON(w)
			return
		case isShellDocumentRequest(r):
			writeWakingPage(w)
			return
		default:
			writeWakingUnavailable(w)
			return
		}
	}

	target, _ := url.Parse(fmt.Sprintf("http://127.0.0.1:%d", backendPort))
	proxy := httputil.NewSingleHostReverseProxy(target)
	proxy.ModifyResponse = func(resp *http.Response) error {
		// 壳文档（/、/v2、/v2/）禁止 WebView2 启发式缓存，避免复读旧 HTML 撞上已失效的资源引用
		if resp != nil && resp.StatusCode == http.StatusOK && isShellDocumentRequest(resp.Request) {
			resp.Header.Set("Cache-Control", "no-cache, no-store, must-revalidate")
			resp.Header.Set("Pragma", "no-cache")
		}
		return nil
	}
	proxy.ErrorHandler = func(rw http.ResponseWriter, req *http.Request, err error) {
		if !g.rt.IsBackendFrozen() {
			g.rt.StartBackendAsync()
		}
		switch {
		case strings.HasPrefix(req.URL.Path, "/api/") || strings.HasPrefix(req.URL.Path, "/_plugins/"):
			writeWakingJSON(rw)
		case isShellDocumentRequest(req):
			writeWakingPage(rw)
		default:
			writeWakingUnavailable(rw)
		}
	}
	proxy.ServeHTTP(w, r)
}
