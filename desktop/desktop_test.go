// 职责：desktop Go 桌面管家核心单元测试（DPAPI 往返、Ed25519 签名防篡改、90/128 口径硬锁、脱敏排障卡、Tooltip 63 字截断、网关防 CSRF/DNS 重绑定）。
// 上游：开发与 CI 阶段运行 go test ./... -v。
// 下游：全部使用 t.TempDir() 隔离落盘，零工作区残留。
package main

import (
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"encoding/base64"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
	"unsafe"
)

func TestDPAPIRoundtripAndNoPlaintextOnDisk(t *testing.T) {
	tmp := t.TempDir()
	secret := "ths_live_secret_token_987654321"

	if err := SaveTHSKey(tmp, secret); err != nil {
		t.Fatalf("SaveTHSKey failed: %v", err)
	}
	if !HasTHSKey(tmp) {
		t.Fatal("HasTHSKey should be true after SaveTHSKey")
	}

	rawCipher, err := os.ReadFile(SecretsFilePath(tmp))
	if err != nil {
		t.Fatalf("read secrets.dpapi: %v", err)
	}
	if strings.Contains(string(rawCipher), secret) {
		t.Fatal("secrets.dpapi must not contain plaintext key")
	}

	loaded, err := LoadTHSKeyBytes(tmp)
	if err != nil {
		t.Fatalf("LoadTHSKeyBytes failed: %v", err)
	}
	if string(loaded) != secret {
		t.Fatalf("roundtrip mismatch: got %q, want %q", string(loaded), secret)
	}
	ZeroBytes(loaded)
	for i, b := range loaded {
		if b != 0 {
			t.Fatalf("ZeroBytes did not clear byte %d", i)
		}
	}

	if err := ClearTHSKey(tmp); err != nil {
		t.Fatalf("ClearTHSKey failed: %v", err)
	}
	if HasTHSKey(tmp) {
		t.Fatal("HasTHSKey should be false after ClearTHSKey")
	}
}

func TestEd25519VerifyAndTamperDetection(t *testing.T) {
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatalf("GenerateKey: %v", err)
	}
	pubB64 := base64.StdEncoding.EncodeToString(pub)

	ver := "2026.12.13+abc1234"
	commit := "abc1234"
	size := int64(1572864)
	shaHex := strings.Repeat("a", 64)

	payload := CanonicalPatchPayload(ver, commit, size, shaHex)
	sigB64 := base64.StdEncoding.EncodeToString(ed25519.Sign(priv, payload))

	if err := VerifyPatchSignature(ver, commit, size, shaHex, sigB64, pubB64, pubB64); err != nil {
		t.Fatalf("valid signature rejected: %v", err)
	}
	// 篡改 sha256 必须失败
	if err := VerifyPatchSignature(ver, commit, size, strings.Repeat("b", 64), sigB64, pubB64, pubB64); err == nil {
		t.Fatal("tampered sha256 should be rejected")
	}
	// 篡改 size 必须失败
	if err := VerifyPatchSignature(ver, commit, size+1, shaHex, sigB64, pubB64, pubB64); err == nil {
		t.Fatal("tampered size should be rejected")
	}
	// 篡改公钥必须失败
	otherPub, _, _ := ed25519.GenerateKey(rand.Reader)
	otherPubB64 := base64.StdEncoding.EncodeToString(otherPub)
	if err := VerifyPatchSignature(ver, commit, size, shaHex, sigB64, otherPubB64, pubB64); err == nil {
		t.Fatal("mismatched public key should be rejected")
	}
}

func TestBoardSourceLock90vs128(t *testing.T) {
	tmp := t.TempDir()
	dataDir := filepath.Join(tmp, "data")
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		t.Fatal(err)
	}

	// 1. 全新空库 + 缺 Key + 未勾选 allow_eltdx_128 -> 必须拦截
	d1 := ResolveBoardSourceLock(dataDir, "", true, false, false, false, false)
	if d1.Allowed || d1.NeedUserConfirm != "confirm_eltdx_128" {
		t.Fatalf("fresh init without key & without confirm should block, got %+v", d1)
	}

	// 2. 全新空库 + 缺 Key + 显式勾选 allow_eltdx_128 -> 放行 --board-source eltdx
	d2 := ResolveBoardSourceLock(dataDir, "", true, false, false, false, true)
	if !d2.Allowed || d2.BoardSourceArg != "eltdx" {
		t.Fatalf("fresh init with allow_eltdx_128 should allow eltdx, got %+v", d2)
	}

	// 3. 写入 ths_board.db 模拟已有同花顺 90 板块库
	if err := os.WriteFile(filepath.Join(dataDir, "ths_board.db"), []byte("SQLite format 3\x00dummy"), 0o644); err != nil {
		t.Fatal(err)
	}

	// 3a. 已有 90 板块库 + 缺 Key + 交互态 -> 必须硬拦截（严禁走 eltdx 或 auto）
	d3 := ResolveBoardSourceLock(dataDir, "", false, false, false, false, true)
	if d3.Allowed || d3.NeedUserConfirm != "need_key_or_skip_boards" {
		t.Fatalf("existing ths_90 without key must block interactive run even if allow128=true, got %+v", d3)
	}

	// 3b. 已有 90 板块库 + 缺 Key + 16:15 无人值守 -> 安全降级 --skip boards
	d4 := ResolveBoardSourceLock(dataDir, "", false, true, false, false, false)
	if !d4.Allowed || !d4.SkipBoards || strings.Join(d4.ExtraArgs, " ") != "--skip boards" {
		t.Fatalf("existing ths_90 unattended without key must degrade to --skip boards, got %+v", d4)
	}

	// 3c. 已有 90 板块库 + 有 Key -> 放行 --board-source ths
	d5 := ResolveBoardSourceLock(dataDir, "", false, false, true, false, false)
	if !d5.Allowed || d5.BoardSourceArg != "ths" || strings.Join(d5.ExtraArgs, " ") != "--board-source ths" {
		t.Fatalf("existing ths_90 with key must use --board-source ths, got %+v", d5)
	}
}

func TestSanitizedDiagCardNoSecretsOrPaths(t *testing.T) {
	card := BuildSanitizedDiagCard(DiagSnapshot{
		LauncherVersion: LauncherVersion,
		AppVersion:      "2026.12.13+abc1234",
		OS:              "windows",
		Arch:            "amd64",
		GatewayPort:     8811,
		Mode:            "REAL",
		BackendState:    "running",
		DataState:       "healthy",
		LatestTradeDay:  "2026-12-13",
		BoardLock:       "ths_90",
		THSKeyEnum:      "CONFIGURED(200)",
		IdleSleep:       true,
		AutoDaily:       true,
		WriteProbeOK:    true,
		PythonOK:        true,
	})

	for _, forbidden := range []string{"C:\\", "D:\\", "Users", "HITHINK_KEY=", "Bearer ", "positions"} {
		if strings.Contains(card, forbidden) {
			t.Fatalf("diag card contains forbidden sensitive token %q:\n%s", forbidden, card)
		}
	}
	if !strings.Contains(card, "THS_KEY=CONFIGURED(200)") {
		t.Fatalf("diag card missing expected THS_KEY enum:\n%s", card)
	}
	if !strings.Contains(card, "BOARD_LOCK=ths_90") {
		t.Fatalf("diag card missing BOARD_LOCK:\n%s", card)
	}
}

func TestTooltip63CharTruncation(t *testing.T) {
	longTip := FormatTrayTooltip("运行中超级无敌长状态描述用来测试截断逻辑", 8819, "REAL_LONG_MODE_NAME", "2026-12-13_EXTRA_LONG_SUFFIX_1234567890")
	runes := []rune(longTip)
	if len(runes) > MaxTooltipChars {
		t.Fatalf("tooltip exceeds %d runes: got %d (%q)", MaxTooltipChars, len(runes), longTip)
	}
	if runes[len(runes)-1] != '…' {
		t.Fatalf("truncated tooltip should end with ellipsis, got %q", longTip)
	}

	shortTip := FormatTrayTooltip("运行中", 8810, "DEMO", "2026-12-13")
	if len([]rune(shortTip)) > MaxTooltipChars {
		t.Fatalf("short tooltip unexpectedly too long: %q", shortTip)
	}
	if !strings.Contains(shortTip, ":8810") || !strings.Contains(shortTip, "[DEMO]") {
		t.Fatalf("short tooltip missing port/mode: %q", shortTip)
	}
}

func TestGatewayHostAndCSRFGuard(t *testing.T) {
	tmp := t.TempDir()
	cfg := DefaultLauncherConfig()
	rt := NewAppRuntime(tmp, 8815, "test-secret-token", cfg, nil)
	gw := NewGatewayServer(rt)

	// 1. 非法 Host 必须返回 403
	reqBadHost := httptest.NewRequest(http.MethodGet, "http://evil.example.com/setup", nil)
	reqBadHost.Host = "evil.example.com"
	rec := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec, reqBadHost)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for evil host, got %d", rec.Code)
	}

	// 2. 合法 Host 访问 /setup 应返回 200 并注入 Token
	reqSetup := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8815/setup", nil)
	reqSetup.Host = "127.0.0.1:8815"
	rec2 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec2, reqSetup)
	if rec2.Code != http.StatusOK || !strings.Contains(rec2.Body.String(), "test-secret-token") {
		t.Fatalf("/setup failed: status=%d", rec2.Code)
	}

	// 3. POST 控制面接口缺少 X-Launcher-Token 必须返回 403
	reqNoTok := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8815/api/launcher/ths-key/clear", nil)
	reqNoTok.Host = "127.0.0.1:8815"
	rec3 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec3, reqNoTok)
	if rec3.Code != http.StatusForbidden {
		t.Fatalf("expected 403 for missing launcher token, got %d", rec3.Code)
	}

	// 4. GET /api/launcher/status?diag=1 应返回 200 且含脱敏卡片
	reqDiag := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8815/api/launcher/status?diag=1", nil)
	reqDiag.Host = "127.0.0.1:8815"
	rec4 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec4, reqDiag)
	if rec4.Code != http.StatusOK || !strings.Contains(rec4.Body.String(), "THS_KEY=") {
		t.Fatalf("/api/launcher/status?diag=1 failed: status=%d body=%s", rec4.Code, rec4.Body.String())
	}
}

func TestNotifyIconDataSize976(t *testing.T) {
	if got := unsafe.Sizeof(notifyIconDataW{}); got != 976 {
		t.Fatalf("notifyIconDataW x64 size mismatch: got %d, want 976", got)
	}
}

func TestExternalURLAllowlist(t *testing.T) {
	allow := []string{
		"https://fuyao.aicubes.cn",
		"https://fuyao.aicubes.cn/console",
		"https://github.com/svswlove/battle-panel-v2",
		"https://github.com/svswlove/battle-panel-v2/releases",
	}
	for _, u := range allow {
		if _, ok := isAllowedExternalURL(u); !ok {
			t.Fatalf("expected allowed URL: %s", u)
		}
	}
	deny := []string{
		"file:///C:/Windows/win.ini",
		"javascript:alert(1)",
		"http://fuyao.aicubes.cn",
		"https://evil.com",
		"https://github.com/other/repo",
	}
	for _, u := range deny {
		if _, ok := isAllowedExternalURL(u); ok {
			t.Fatalf("expected denied URL: %s", u)
		}
	}
}

func TestConcurrentRuntimeNoDeadlock(t *testing.T) {
	tmp := t.TempDir()
	cfg := DefaultLauncherConfig()
	// 故意指向不存在的 python_exe 让 EnsureBackendRunning 快速进入锁与状态切换分支
	cfg.PythonExe = filepath.Join(tmp, "nonexistent_python.exe")
	rt := NewAppRuntime(tmp, 8816, "tok-50", cfg, nil)
	gw := NewGatewayServer(rt)

	done := make(chan struct{})
	go func() {
		var wg sync.WaitGroup
		for i := 0; i < 50; i++ {
			wg.Add(1)
			go func(id int) {
				defer wg.Done()
				for j := 0; j < 10; j++ {
					rt.TouchActivity()
					_, _ = rt.GetConfig()
					_ = rt.BuildDiagSnapshot()
					if (id+j)%5 == 0 {
						_ = rt.EnsureBackendRunning(200 * time.Millisecond)
					}
					if (id+j)%7 == 0 {
						_ = rt.UpdateConfig(func(c *LauncherConfig) {
							c.IdleSleepEnabled = !c.IdleSleepEnabled
						})
					}
					req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8816/api/launcher/status", nil)
					req.Host = "127.0.0.1:8816"
					rec := httptest.NewRecorder()
					gw.srv.Handler.ServeHTTP(rec, req)
					if rec.Code != http.StatusOK {
						t.Errorf("status expected 200, got %d", rec.Code)
					}
				}
			}(i)
		}
		wg.Wait()
		close(done)
	}()

	select {
	case <-done:
	case <-time.After(10 * time.Second):
		t.Fatal("deadlock detected under 50-goroutine concurrency stress")
	}
}

func TestVerifyTHSKeyRejectsCode2003AndSingleHeader(t *testing.T) {
	var sawAuth string
	var sawKey string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		sawAuth = r.Header.Get("Authorization")
		sawKey = r.Header.Get("X-api-key")
		w.Header().Set("Content-Type", "application/json")
		if sawKey == "valid_key_ok" {
			_, _ = w.Write([]byte(`{"code":0,"message":"ok","data":[]}`))
			return
		}
		_, _ = w.Write([]byte(`{"code":2003,"message":"Invalid or revoked API key","data":null}`))
	}))
	defer srv.Close()

	resBad := verifyTHSKeyWithEndpoint(context.Background(), "fake_key_999", srv.URL)
	if sawAuth != "" {
		t.Fatalf("must not send Authorization header to Fuyao API, got %q", sawAuth)
	}
	if sawKey != "fake_key_999" {
		t.Fatalf("expected X-api-key=fake_key_999, got %q", sawKey)
	}
	if resBad.OK || resBad.StateEnum != "INVALID(401)" {
		t.Fatalf("expected code=2003 to fail with INVALID(401), got %+v", resBad)
	}

	resOK := verifyTHSKeyWithEndpoint(context.Background(), "valid_key_ok", srv.URL)
	if !resOK.OK || resOK.StateEnum != "CONFIGURED(200)" {
		t.Fatalf("expected code=0 to pass with CONFIGURED(200), got %+v", resOK)
	}
}

func TestSkillPromptEndpointAndSetupHTML(t *testing.T) {
	tmp := t.TempDir()
	cfg := DefaultLauncherConfig()
	rt := NewAppRuntime(tmp, 8817, "tok-skill", cfg, nil)
	gw := NewGatewayServer(rt)

	// 1. 无 Token 调用 /api/launcher/skill-prompt 必须 403
	reqNoTok := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8817/api/launcher/skill-prompt", strings.NewReader(`{"copy":false}`))
	reqNoTok.Host = "127.0.0.1:8817"
	rec := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec, reqNoTok)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("expected 403 without token, got %d", rec.Code)
	}

	// 2. 携带合法 Token 应返回含 battle-panel/SKILL.md 与真实路径的提示词
	reqOK := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8817/api/launcher/skill-prompt", strings.NewReader(`{"copy":false}`))
	reqOK.Host = "127.0.0.1:8817"
	reqOK.Header.Set("X-Launcher-Token", "tok-skill")
	rec2 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec2, reqOK)
	body := rec2.Body.String()
	if rec2.Code != http.StatusOK || !strings.Contains(body, "battle-panel") || !strings.Contains(body, "SKILL.md") {
		t.Fatalf("skill-prompt failed: status=%d body=%s", rec2.Code, body)
	}

	// 2b. kind=migrate_data 应返回含 migrate-old-data.md 与 launcher.json 的老数据找回提示词
	reqMig := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8817/api/launcher/skill-prompt", strings.NewReader(`{"kind":"migrate_data","copy":false}`))
	reqMig.Host = "127.0.0.1:8817"
	reqMig.Header.Set("X-Launcher-Token", "tok-skill")
	recMig := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recMig, reqMig)
	migBody := recMig.Body.String()
	if recMig.Code != http.StatusOK || !strings.Contains(migBody, "migrate-old-data.md") || !strings.Contains(migBody, "launcher.json") {
		t.Fatalf("migrate_data prompt failed: status=%d body=%s", recMig.Code, migBody)
	}

	// 3. 脱敏排障卡依然不能泄漏本机路径
	reqDiag := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8817/api/launcher/status?diag=1", nil)
	reqDiag.Host = "127.0.0.1:8817"
	rec3 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec3, reqDiag)
	if strings.Contains(rec3.Body.String(), tmp) {
		t.Fatalf("diag card must not leak local temp path: %s", rec3.Body.String())
	}

	// 4. /setup 页面不含未定义类名 .panel / var(--dim)，且包含 19 步与 skill-prompt / copyMigrateDataPrompt
	reqSetup := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8817/setup", nil)
	reqSetup.Host = "127.0.0.1:8817"
	rec4 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec4, reqSetup)
	html := rec4.Body.String()
	if rec4.Code != http.StatusOK {
		t.Fatalf("/setup status=%d", rec4.Code)
	}
	for _, bad := range []string{`class="panel"`, `var(--dim)`, `0 / 11`, `11 步`, `闲时自动休眠省内存（推荐默认开启）`} {
		if strings.Contains(html, bad) {
			t.Fatalf("/setup HTML still contains legacy/broken token %q", bad)
		}
	}
	for _, want := range []string{"0 / 19", "/api/launcher/skill-prompt", "copyMigrateDataPrompt", "prefIdleSleep", "prefAutoDaily", "闲时自动休眠省内存（默认关闭）"} {
		if !strings.Contains(html, want) {
			t.Fatalf("/setup HTML missing expected token %q", want)
		}
	}
}

func TestSyncExternalConfigReloadsDataBinding(t *testing.T) {
	tmp := t.TempDir()
	extWs := filepath.Join(tmp, "old_agent_ws")
	extData := filepath.Join(extWs, "data")
	if err := os.MkdirAll(extData, 0o755); err != nil {
		t.Fatal(err)
	}

	cfg := DefaultLauncherConfig()
	rt := NewAppRuntime(tmp, 8818, "tok-sync", cfg, nil)

	// 模拟外部 AI Agent 写入 state/launcher.json 绑定旧数据目录
	extCfg := DefaultLauncherConfig()
	extCfg.Mode = "REAL"
	extCfg.WorkspaceDir = extWs
	extCfg.DataDir = extData
	extCfg.BoardSourceLock = "ths_90"
	if err := SaveLauncherConfig(tmp, extCfg); err != nil {
		t.Fatalf("SaveLauncherConfig: %v", err)
	}

	changed := rt.SyncExternalConfigIfChanged()
	if !changed {
		t.Fatal("expected SyncExternalConfigIfChanged to report binding change")
	}
	gotCfg, gotPaths := rt.GetConfig()
	if gotCfg.Mode != "REAL" || gotCfg.BoardSourceLock != "ths_90" || gotPaths.DataDir != filepath.Clean(extData) {
		t.Fatalf("reloaded config mismatch: cfg=%+v paths=%+v", gotCfg, gotPaths)
	}
	// 第二次调用 mtime 未变应直接返回 false
	if rt.SyncExternalConfigIfChanged() {
		t.Fatal("expected second SyncExternalConfigIfChanged without disk change to return false")
	}
}

func TestResolveSelectedDataDirRejectsEmptyAndAcceptsCoreDBs(t *testing.T) {
	tmp := t.TempDir()
	emptyWs := filepath.Join(tmp, "portable_empty")
	emptyData := filepath.Join(emptyWs, "data")
	if err := os.MkdirAll(filepath.Join(emptyData, "panel"), 0o755); err != nil {
		t.Fatal(err)
	}

	// 空 data/ 与含空 data/ 的父目录必须被拒绝，防止新用户误绑空目录跳进 503 页
	if _, _, ok := ResolveSelectedDataDir(emptyData); ok {
		t.Fatal("empty data dir should be rejected by ResolveSelectedDataDir")
	}
	if _, _, ok := ResolveSelectedDataDir(emptyWs); ok {
		t.Fatal("workspace with empty data dir should be rejected by ResolveSelectedDataDir")
	}

	// 写入 amv_board.db 后应同时支持直接选 data/ 与选父工作区目录
	if err := os.WriteFile(filepath.Join(emptyData, "amv_board.db"), []byte("SQLite format 3\x00ok"), 0o644); err != nil {
		t.Fatal(err)
	}
	ws1, d1, ok1 := ResolveSelectedDataDir(emptyWs)
	if !ok1 || ws1 != emptyWs || d1 != emptyData {
		t.Fatalf("expected valid ws dir with amv_board.db, got ok=%v ws=%q data=%q", ok1, ws1, d1)
	}
	ws2, d2, ok2 := ResolveSelectedDataDir(emptyData)
	if !ok2 || ws2 != emptyWs || d2 != emptyData {
		t.Fatalf("expected valid data dir with amv_board.db, got ok=%v ws=%q data=%q", ok2, ws2, d2)
	}

	// 仅有 ths_board.db + track_pool.db（可离线合成 amv_board.db）也应放行
	synthWs := filepath.Join(tmp, "synth_ws")
	synthData := filepath.Join(synthWs, "data")
	if err := os.MkdirAll(synthData, 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(synthData, "ths_board.db"), []byte("SQLite format 3\x00ths"), 0o644)
	_ = os.WriteFile(filepath.Join(synthData, "track_pool.db"), []byte("SQLite format 3\x00trk"), 0o644)
	if _, _, ok := ResolveSelectedDataDir(synthData); !ok {
		t.Fatal("data dir with ths_board.db + track_pool.db should be accepted")
	}
}

func TestDetectExistingBoardSourceDistinguishesELTDXFromTHS(t *testing.T) {
	tmp := t.TempDir()
	eltdxDir := filepath.Join(tmp, "eltdx_data")
	if err := os.MkdirAll(eltdxDir, 0o755); err != nil {
		t.Fatal(err)
	}
	// build_boards.py（eltdx 128）写的 ths_board.db 含 tdxhy-x2 标记
	if err := os.WriteFile(filepath.Join(eltdxDir, "ths_board.db"), []byte("SQLite format 3\x00board tdxhy-x2"), 0o644); err != nil {
		t.Fatal(err)
	}
	if got := DetectExistingBoardSource(eltdxDir, ""); got != "eltdx_128" {
		t.Fatalf("expected eltdx_128 for tdxhy-x2 ths_board.db, got %q", got)
	}
	// 中断后重跑 eltdx 128 初始化应放行，绝不误报 ths_90 拦截
	dec := ResolveBoardSourceLock(eltdxDir, "", true, false, false, false, true)
	if !dec.Allowed || dec.BoardSourceArg != "eltdx" {
		t.Fatalf("retry eltdx init after partial ths_board.db should be allowed, got %+v", dec)
	}
}

func TestGatewayBlocksV2AndOpenPanelWhenAMVMissing(t *testing.T) {
	tmp := t.TempDir()
	// 制造一个已存在但为空的 data/ 目录，且 Mode 已为 REAL（复现用户陷入 incomplete 的场景）
	if err := os.MkdirAll(filepath.Join(tmp, "data", "panel"), 0o755); err != nil {
		t.Fatal(err)
	}
	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	rt := NewAppRuntime(tmp, 8819, "tok-guard", cfg, nil)
	gw := NewGatewayServer(rt)

	// 1. GET / 应 302 跳回 /setup
	reqRoot := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8819/", nil)
	reqRoot.Host = "127.0.0.1:8819"
	recRoot := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recRoot, reqRoot)
	if recRoot.Code != http.StatusFound || recRoot.Header().Get("Location") != "/setup" {
		t.Fatalf("GET / expected 302 -> /setup, got %d loc=%q", recRoot.Code, recRoot.Header().Get("Location"))
	}

	// 2. GET /v2/ 应 302 跳回 /setup?reason=missing_amv
	reqV2 := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8819/v2/", nil)
	reqV2.Host = "127.0.0.1:8819"
	recV2 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recV2, reqV2)
	if recV2.Code != http.StatusFound || recV2.Header().Get("Location") != "/setup?reason=missing_amv" {
		t.Fatalf("GET /v2/ expected 302 -> /setup?reason=missing_amv, got %d loc=%q", recV2.Code, recV2.Header().Get("Location"))
	}

	// 3. POST /api/launcher/open-panel 应 409 拒绝
	reqOpen := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8819/api/launcher/open-panel", strings.NewReader("{}"))
	reqOpen.Host = "127.0.0.1:8819"
	reqOpen.Header.Set("X-Launcher-Token", "tok-guard")
	recOpen := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recOpen, reqOpen)
	if recOpen.Code != http.StatusConflict {
		t.Fatalf("POST /api/launcher/open-panel expected 409 when amv_board.db missing, got %d body=%s", recOpen.Code, recOpen.Body.String())
	}
}

func TestResolvePortablePathsAppDirAndHotfixGuard(t *testing.T) {
	root := t.TempDir()
	devRepo := t.TempDir()
	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	cfg.AppDir = devRepo
	if err := SaveLauncherConfig(root, cfg); err != nil {
		t.Fatalf("SaveLauncherConfig failed: %v", err)
	}
	paths := ResolvePortablePaths(root, &cfg)
	if paths.AppDir != filepath.Clean(devRepo) {
		t.Fatalf("expected AppDir=%q, got %q", devRepo, paths.AppDir)
	}
	// DEMO mode must ignore AppDir
	demoCfg := cfg
	demoCfg.Mode = "DEMO"
	demoPaths := ResolvePortablePaths(root, &demoCfg)
	if demoPaths.AppDir != filepath.Join(root, "app") {
		t.Fatalf("expected DEMO AppDir=%q, got %q", filepath.Join(root, "app"), demoPaths.AppDir)
	}
	// ApplyPatchAtomic must refuse overwriting a linked app_dir dev repo
	if err := ApplyPatchAtomic(root, filepath.Join(root, "missing.zip"), nil, "", true, nil, nil); err == nil || !strings.Contains(err.Error(), "app_dir") {
		t.Fatalf("expected app_dir hotfix guard error, got %v", err)
	}
}

func TestEnsureBackendTimeoutKillsChildNoLeak(t *testing.T) {
	pyExe, err := exec.LookPath("python")
	if err != nil {
		cand := filepath.Join("..", "BattlePanel_本地测试", "runtime", "python.exe")
		if fileExistsNonEmpty(cand) {
			pyExe, _ = filepath.Abs(cand)
		} else {
			t.Skip("python not available for timeout cleanup test")
		}
	}
	root := t.TempDir()
	appDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(appDir, "uvicorn.py"), []byte("import time\ntime.sleep(30)\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	cfg.AppDir = appDir
	cfg.PythonExe = pyExe

	rt := NewAppRuntime(root, 8818, "tok-timeout", cfg, nil)
	defer rt.Shutdown()

	if err := rt.EnsureBackendRunning(700 * time.Millisecond); err == nil {
		t.Fatal("expected EnsureBackendRunning to time out on dummy uvicorn sleeper")
	}
	if rt.State() != StateError {
		t.Fatalf("expected StateError after timeout, got %s", rt.State())
	}
	rt.procMu.Lock()
	leakedCmd := rt.pyCmd
	leakedJob := rt.pyJob
	rt.procMu.Unlock()
	if leakedCmd != nil || leakedJob != nil {
		t.Fatalf("expected timed-out backend process & job to be reaped, got cmd=%v job=%v", leakedCmd, leakedJob)
	}
}

func TestProductionWorkspaceGuardsDailyUpdateAndProxyWhileUpdating(t *testing.T) {
	// 1. IsProductionWorkspace detects engine/ or projects/panel-v2/
	ws := t.TempDir()
	if IsProductionWorkspace(ws) {
		t.Fatal("empty dir should not be production workspace")
	}
	if err := os.MkdirAll(filepath.Join(ws, "engine"), 0o755); err != nil {
		t.Fatal(err)
	}
	if !IsProductionWorkspace(ws) {
		t.Fatal("dir with engine/ should be detected as production workspace")
	}
	if err := os.MkdirAll(filepath.Join(ws, "data"), 0o755); err != nil {
		t.Fatal(err)
	}

	root := t.TempDir()
	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	cfg.WorkspaceDir = ws
	cfg.DataDir = filepath.Join(ws, "data")
	rt := NewAppRuntime(root, 8819, "tok-prod", cfg, nil)
	if _, err := rt.RunDailyUpdate(false, true, false, false); err == nil || !strings.Contains(err.Error(), "主工作区") {
		t.Fatalf("expected RunDailyUpdate to refuse production workspace, got %v", err)
	}

	// 2. handleProxy continues forwarding while StateUpdating if backendPort > 0
	mockBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write([]byte(`{"ok":true}`))
	}))
	defer mockBackend.Close()
	var port int
	_, _ = strings.CutPrefix(mockBackend.URL, "http://127.0.0.1:")
	if idx := strings.LastIndex(mockBackend.URL, ":"); idx >= 0 {
		for _, ch := range mockBackend.URL[idx+1:] {
			port = port*10 + int(ch-'0')
		}
	}
	rt.stateMu.Lock()
	rt.state = StateUpdating
	rt.BackendPort = port
	rt.stateMu.Unlock()

	gw := NewGatewayServer(rt)
	req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8819/api/health", nil)
	req.Host = "127.0.0.1:8819"
	rec := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"ok":true`) {
		t.Fatalf("expected proxy to forward during StateUpdating, got %d body=%s", rec.Code, rec.Body.String())
	}
}

func TestDragonScheduleConfigDefaultsAndGuards(t *testing.T) {
	tmp := t.TempDir()
	// 1. 兼容旧 launcher.json 缺 dragon_update_time 字段自动补默认 "22:15"
	stateDir := filepath.Join(tmp, "state")
	if err := os.MkdirAll(stateDir, 0o755); err != nil {
		t.Fatal(err)
	}
	legacyJSON := `{"mode":"REAL","auto_daily_update":true,"daily_update_time":"16:15"}`
	if err := os.WriteFile(filepath.Join(stateDir, "launcher.json"), []byte(legacyJSON), 0o644); err != nil {
		t.Fatal(err)
	}
	loaded, err := LoadLauncherConfig(tmp)
	if err != nil {
		t.Fatalf("LoadLauncherConfig failed: %v", err)
	}
	if loaded.DragonUpdateTime != "22:15" {
		t.Fatalf("expected legacy config DragonUpdateTime=22:15, got %q", loaded.DragonUpdateTime)
	}

	// 2. 生产主工作区必须被 tickDragonSchedule 守门跳过（不与本机 T48 撞车）
	prodWs := t.TempDir()
	_ = os.MkdirAll(filepath.Join(prodWs, "engine"), 0o755)
	_ = os.MkdirAll(filepath.Join(prodWs, "data"), 0o755)
	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	cfg.WorkspaceDir = prodWs
	cfg.DataDir = filepath.Join(prodWs, "data")
	cfg.DragonUpdateTime = "00:00"
	rt := NewAppRuntime(tmp, 8820, "tok-dragon", cfg, nil)
	rt.tickDragonSchedule()
	if rt.lastDragonAttemptNano.Load() != 0 {
		t.Fatal("tickDragonSchedule must skip production workspace")
	}

	// 3. DEMO 模式必须被跳过
	demoCfg := DefaultLauncherConfig()
	demoCfg.Mode = "DEMO"
	demoCfg.DragonUpdateTime = "00:00"
	rtDemo := NewAppRuntime(tmp, 8821, "tok-dragon-demo", demoCfg, nil)
	rtDemo.tickDragonSchedule()
	if rtDemo.lastDragonAttemptNano.Load() != 0 {
		t.Fatal("tickDragonSchedule must skip DEMO mode")
	}
}

func TestDefaultIdleSleepDisabled(t *testing.T) {
	// 1. 默认配置必须关闭闲时休眠
	defCfg := DefaultLauncherConfig()
	if defCfg.IdleSleepEnabled {
		t.Fatal("DefaultLauncherConfig().IdleSleepEnabled must be false")
	}

	// 2. 旧 launcher.json 缺省 idle_sleep_enabled 时，加载结果也必须为 false
	tmp := t.TempDir()
	stateDir := filepath.Join(tmp, "state")
	if err := os.MkdirAll(stateDir, 0o755); err != nil {
		t.Fatal(err)
	}
	legacyJSON := `{"mode":"REAL","auto_daily_update":true,"daily_update_time":"16:15"}`
	if err := os.WriteFile(filepath.Join(stateDir, "launcher.json"), []byte(legacyJSON), 0o644); err != nil {
		t.Fatal(err)
	}
	loaded, err := LoadLauncherConfig(tmp)
	if err != nil {
		t.Fatalf("LoadLauncherConfig failed: %v", err)
	}
	if loaded.IdleSleepEnabled {
		t.Fatal("legacy launcher.json omitting idle_sleep_enabled must default to false")
	}

	// 3. IdleSleepEnabled == false 时，即使处于 StateRunning 且闲置超 1 小时，tickIdleSleep 也不得休眠
	rt := NewAppRuntime(tmp, 8822, "tok-idle", defCfg, nil)
	rt.stateMu.Lock()
	rt.state = StateRunning
	rt.stateMu.Unlock()
	rt.lastActivityNano.Store(time.Now().Add(-1 * time.Hour).UnixNano())
	rt.tickIdleSleep()
	if got := rt.State(); got != StateRunning {
		t.Fatalf("tickIdleSleep should keep StateRunning when IdleSleepEnabled=false, got %s", got)
	}
}
