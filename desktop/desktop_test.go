// 职责：desktop Go 桌面管家核心单元测试（DPAPI 往返、Ed25519 签名防篡改、90/128 口径硬锁、脱敏排障卡、Tooltip 63 字截断、网关防 CSRF/DNS 重绑定）。
// 上游：开发与 CI 阶段运行 go test ./... -v。
// 下游：全部使用 t.TempDir() 隔离落盘，零工作区残留。
package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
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

	// 2. 携带合法 Token 应返回极轻口头唤醒门牌提示词（指向 state/launcher.json，不拷贝 references/ 重文件，无反斜杠）
	reqOK := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8817/api/launcher/skill-prompt", strings.NewReader(`{"copy":false}`))
	reqOK.Host = "127.0.0.1:8817"
	reqOK.Header.Set("X-Launcher-Token", "tok-skill")
	rec2 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec2, reqOK)
	if rec2.Code != http.StatusOK {
		t.Fatalf("skill-prompt failed: status=%d body=%s", rec2.Code, rec2.Body.String())
	}
	var ptrResp struct {
		OK                 bool   `json:"ok"`
		Kind               string `json:"kind"`
		Prompt             string `json:"prompt"`
		SkillPath          string `json:"skill_path"`
		ArenaSkillPath     string `json:"arena_skill_path"`
		LauncherConfigPath string `json:"launcher_config_path"`
		PortableRoot       string `json:"portable_root"`
		WorkspaceDir       string `json:"workspace_dir"`
		DataDir            string `json:"data_dir"`
		PythonExe          string `json:"python_exe"`
	}
	if err := json.Unmarshal(rec2.Body.Bytes(), &ptrResp); err != nil {
		t.Fatalf("unmarshal pointer resp failed: %v body=%s", err, rec2.Body.String())
	}
	if !ptrResp.OK || ptrResp.Kind != "pointer" {
		t.Fatalf("expected ok pointer resp, got %+v", ptrResp)
	}
	for _, want := range []string{"state/launcher.json", "battle-panel/SKILL.md", "agent-arena/SKILL.md", "references/"} {
		if !strings.Contains(ptrResp.Prompt, want) {
			t.Fatalf("pointer prompt missing %q: %s", want, ptrResp.Prompt)
		}
	}
	if strings.Contains(ptrResp.Prompt, "完整安装到你的本地技能库") || strings.Contains(ptrResp.Prompt, `\`) {
		t.Fatalf("pointer prompt must not require full install or contain backslash: %s", ptrResp.Prompt)
	}

	// 2b. kind=migrate_data 应返回含 migrate-old-data.md、launcher.json、state/demo_ws 且零反斜杠的老数据找回提示词
	reqMig := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8817/api/launcher/skill-prompt", strings.NewReader(`{"kind":"migrate_data","copy":false}`))
	reqMig.Host = "127.0.0.1:8817"
	reqMig.Header.Set("X-Launcher-Token", "tok-skill")
	recMig := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recMig, reqMig)
	if recMig.Code != http.StatusOK {
		t.Fatalf("migrate_data prompt failed: status=%d body=%s", recMig.Code, recMig.Body.String())
	}
	var migResp struct {
		OK        bool   `json:"ok"`
		Kind      string `json:"kind"`
		Prompt    string `json:"prompt"`
		PythonExe string `json:"python_exe"`
	}
	if err := json.Unmarshal(recMig.Body.Bytes(), &migResp); err != nil {
		t.Fatalf("unmarshal migrate resp failed: %v body=%s", err, recMig.Body.String())
	}
	for _, want := range []string{"examples/agent_skills/battle-panel/references/migrate-old-data.md", "launcher.json", "state/demo_ws", "--ws", "--data-dir", "--offline"} {
		if !strings.Contains(migResp.Prompt, want) {
			t.Fatalf("migrate_data prompt missing %q: %s", want, migResp.Prompt)
		}
	}
	if strings.Contains(migResp.Prompt, `\`) {
		t.Fatalf("migrate_data prompt must use forward slashes only: %s", migResp.Prompt)
	}
	if migResp.PythonExe != "" {
		t.Fatalf("expected empty python_exe when runtime/python.exe absent, got %q", migResp.PythonExe)
	}

	// 3. 脱敏排障卡依然不能泄漏本机路径
	reqDiag := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8817/api/launcher/status?diag=1", nil)
	reqDiag.Host = "127.0.0.1:8817"
	rec3 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec3, reqDiag)
	if strings.Contains(rec3.Body.String(), tmp) {
		t.Fatalf("diag card must not leak local temp path: %s", rec3.Body.String())
	}

	// 4. /setup 页面不含未定义类名 .panel / var(--dim) / 旧 LLM API Key 文案，且包含 19 步与极轻门牌引导
	reqSetup := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8817/setup", nil)
	reqSetup.Host = "127.0.0.1:8817"
	rec4 := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec4, reqSetup)
	html := rec4.Body.String()
	if rec4.Code != http.StatusOK {
		t.Fatalf("/setup status=%d", rec4.Code)
	}
	for _, bad := range []string{`class="panel"`, `var(--dim)`, `0 / 11`, `11 步`, `闲时自动休眠省内存（推荐默认开启）`, `AI 模型接口`, `填入 API Key 一键直出`, `一键复制 AI 自动安装提示词`, `完整安装到你的本地技能库`} {
		if strings.Contains(html, bad) {
			t.Fatalf("/setup HTML still contains legacy/broken token %q", bad)
		}
	}
	for _, want := range []string{"0 / 19", "/api/launcher/skill-prompt", "copyMigrateDataPrompt", "prefIdleSleep", "prefAutoDaily", "闲时自动休眠省内存（默认关闭）", "btnOnlineUpdate", "applyOnlineHotfix", "/api/launcher/update/apply", "在线检查并一键热更", "免配大模型 API Key", "HANA / Claude Code / Codex / Workbuddy / 豆包", "复制极轻口头唤醒门牌提示词", "state/launcher.json", "fuyao.aicubes.cn"} {
		if !strings.Contains(html, want) {
			t.Fatalf("/setup HTML missing expected token %q", want)
		}
	}
}

func TestSkillPromptSlashPathsWithChineseSpacesAndPortablePython(t *testing.T) {
	portableRoot := filepath.Join(t.TempDir(), "测试 用户", "Battle Panel 便携版")
	pyPath := filepath.Join(portableRoot, "runtime", "python.exe")
	skillPath := filepath.Join(portableRoot, "app", "examples", "agent_skills", "battle-panel", "SKILL.md")
	if err := os.MkdirAll(filepath.Dir(pyPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(pyPath, []byte("MZ"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Dir(skillPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(skillPath, []byte("# battle-panel\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	cfg := DefaultLauncherConfig()
	rt := NewAppRuntime(portableRoot, 8818, "tok-cn", cfg, nil)
	gw := NewGatewayServer(rt)
	expectedRootSlash := strings.ReplaceAll(filepath.ToSlash(filepath.Clean(portableRoot)), "\\", "/")
	expectedPySlash := expectedRootSlash + "/runtime/python.exe"

	for _, tc := range []struct {
		name string
		body string
	}{
		{name: "pointer", body: `{"kind":"pointer","copy":false}`},
		{name: "migrate_data", body: `{"kind":"migrate_data","copy":false}`},
	} {
		req := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8818/api/launcher/skill-prompt", strings.NewReader(tc.body))
		req.Host = "127.0.0.1:8818"
		req.Header.Set("X-Launcher-Token", "tok-cn")
		rec := httptest.NewRecorder()
		gw.srv.Handler.ServeHTTP(rec, req)
		if rec.Code != http.StatusOK {
			t.Fatalf("%s failed: status=%d body=%s", tc.name, rec.Code, rec.Body.String())
		}
		var resp struct {
			OK                 bool   `json:"ok"`
			Prompt             string `json:"prompt"`
			SkillPath          string `json:"skill_path"`
			ArenaSkillPath     string `json:"arena_skill_path"`
			LauncherConfigPath string `json:"launcher_config_path"`
			PortableRoot       string `json:"portable_root"`
			WorkspaceDir       string `json:"workspace_dir"`
			DataDir            string `json:"data_dir"`
			PythonExe          string `json:"python_exe"`
		}
		if err := json.Unmarshal(rec.Body.Bytes(), &resp); err != nil {
			t.Fatalf("%s unmarshal failed: %v", tc.name, err)
		}
		fields := map[string]string{
			"prompt":               resp.Prompt,
			"skill_path":           resp.SkillPath,
			"arena_skill_path":     resp.ArenaSkillPath,
			"launcher_config_path": resp.LauncherConfigPath,
			"portable_root":        resp.PortableRoot,
			"workspace_dir":        resp.WorkspaceDir,
			"data_dir":             resp.DataDir,
			"python_exe":           resp.PythonExe,
		}
		for k, v := range fields {
			if strings.Contains(v, `\`) {
				t.Fatalf("%s field %s must not contain backslash: %q", tc.name, k, v)
			}
			if !strings.Contains(v, "测试 用户/Battle Panel 便携版") {
				t.Fatalf("%s field %s missing normalized Chinese/space path: %q", tc.name, k, v)
			}
		}
		if resp.PythonExe != expectedPySlash {
			t.Fatalf("%s python_exe mismatch: got %q want %q", tc.name, resp.PythonExe, expectedPySlash)
		}
		if tc.name == "migrate_data" {
			if !strings.Contains(resp.Prompt, `"`+expectedPySlash+`"`) {
				t.Fatalf("migrate_data prompt must explicitly include quoted portable python path %q, got:\n%s", expectedPySlash, resp.Prompt)
			}
			wantArgs := `--ws "` + expectedRootSlash + `" --data-dir "` + expectedRootSlash + `/data" --offline`
			if !strings.Contains(resp.Prompt, wantArgs) {
				t.Fatalf("migrate_data prompt must explicitly include %q, got:\n%s", wantArgs, resp.Prompt)
			}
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

// ===== 系统代理感知 / 镜像回退 / 统一热更状态机测试 =====

func mustParseTestURL(t *testing.T, raw string) *url.URL {
	t.Helper()
	u, err := url.Parse(raw)
	if err != nil {
		t.Fatalf("bad url %q: %v", raw, err)
	}
	return u
}

func TestWindowsProxyServerParsing(t *testing.T) {
	ghHTTPS := mustParseTestURL(t, "https://github.com/svswlove/battle-panel-v2/releases/download/hotfix-latest/patch-latest.zip")
	ghHTTP := mustParseTestURL(t, "http://github.com/svswlove/battle-panel-v2/releases/download/hotfix-latest/patch-latest.zip")

	// 1. 裸 host:port + ProxyEnable=1 → 自动补 http://
	u := parseSystemProxy("127.0.0.1:10808", true, ghHTTPS)
	if u == nil || u.Scheme != "http" || u.Host != "127.0.0.1:10808" {
		t.Fatalf("bare host:port should become http://127.0.0.1:10808, got %v", u)
	}

	// 2. http=...;https=... 按请求 scheme 匹配
	mixed := "http=10.0.0.1:8080;https=10.0.0.2:8443"
	if u := parseSystemProxy(mixed, true, ghHTTPS); u == nil || u.String() != "http://10.0.0.2:8443" {
		t.Fatalf("https request should pick https entry, got %v", u)
	}
	if u := parseSystemProxy(mixed, true, ghHTTP); u == nil || u.String() != "http://10.0.0.1:8080" {
		t.Fatalf("http request should pick http entry, got %v", u)
	}
	// 2b. 只有 http= 时 https 请求次选 http
	if u := parseSystemProxy("http=10.0.0.1:8080", true, ghHTTPS); u == nil || u.String() != "http://10.0.0.1:8080" {
		t.Fatalf("https request should fall back to http entry, got %v", u)
	}
	// 2c. socks= 自动补 socks5://
	if u := parseSystemProxy("socks=127.0.0.1:1080", true, ghHTTPS); u == nil || u.String() != "socks5://127.0.0.1:1080" {
		t.Fatalf("socks entry should become socks5://127.0.0.1:1080, got %v", u)
	}
	// 2d. 已带 scheme 的代理地址原样保留
	if u := parseSystemProxy("http=http://127.0.0.1:7890", true, ghHTTPS); u == nil || u.String() != "http://127.0.0.1:7890" {
		t.Fatalf("already-schemed proxy should be kept, got %v", u)
	}

	// 3. ProxyEnable=0 → 直连
	if u := parseSystemProxy("127.0.0.1:10808", false, ghHTTPS); u != nil {
		t.Fatalf("ProxyEnable=0 must bypass proxy, got %v", u)
	}

	// 4. 回环 / localhost / 内网地址一律直连
	for _, target := range []string{
		"http://127.0.0.1:8815/api/health",
		"http://localhost:8815/setup",
		"http://[::1]:8815/setup",
		"http://192.168.1.20:8810/x",
		"http://10.1.2.3:8810/x",
	} {
		if u := parseSystemProxy("127.0.0.1:10808", true, mustParseTestURL(t, target)); u != nil {
			t.Fatalf("loopback/LAN target %s must bypass proxy, got %v", target, u)
		}
	}

	// 5. 环境变量优先：命中后不再读注册表
	req := httptest.NewRequest(http.MethodGet, "https://github.com/svswlove/battle-panel-v2", nil)
	sysCalled := false
	sys := func() (string, bool) { sysCalled = true; return "127.0.0.1:10808", true }
	envHit := func(*http.Request) (*url.URL, error) { return url.Parse("http://env-proxy:7890") }
	got, err := resolveProxyForRequest(req, envHit, sys)
	if err != nil || got == nil || got.Host != "env-proxy:7890" || sysCalled {
		t.Fatalf("env proxy should win without touching registry, got=%v err=%v sysCalled=%v", got, err, sysCalled)
	}
	// 6. 环境变量未命中 → 回退 Windows 注册表系统代理
	got, err = resolveProxyForRequest(req, func(*http.Request) (*url.URL, error) { return nil, nil }, sys)
	if err != nil || got == nil || got.Host != "127.0.0.1:10808" || got.Scheme != "http" {
		t.Fatalf("registry system proxy should be used as fallback, got=%v err=%v", got, err)
	}
	// 7. 回环目标不受注册表代理影响
	reqLocal := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8815/api/health", nil)
	if got, _ := resolveProxyForRequest(reqLocal, func(*http.Request) (*url.URL, error) { return nil, nil }, sys); got != nil {
		t.Fatalf("loopback request must stay direct, got %v", got)
	}
}

func TestHotfixTransportFastFailTimeouts(t *testing.T) {
	if patchDialTimeout != 8*time.Second || patchTLSHandshakeTimeout != 8*time.Second ||
		patchRespHeaderTimeout != 10*time.Second || patchDownloadTotalTimeout != 90*time.Second {
		t.Fatalf("hotfix download timeouts drifted: dial=%v tls=%v header=%v total=%v", patchDialTimeout, patchTLSHandshakeTimeout, patchRespHeaderTimeout, patchDownloadTotalTimeout)
	}
	tr := newHotfixTransport(patchDialTimeout, patchTLSHandshakeTimeout, patchRespHeaderTimeout)
	if tr.Proxy == nil || tr.DialContext == nil || tr.TLSHandshakeTimeout != 8*time.Second || tr.ResponseHeaderTimeout != 10*time.Second {
		t.Fatalf("hotfix transport must carry system proxy + fast-fail timeouts, got proxy=%v dial=%v tls=%v header=%v",
			tr.Proxy != nil, tr.DialContext != nil, tr.TLSHandshakeTimeout, tr.ResponseHeaderTimeout)
	}
	if tr.ForceAttemptHTTP2 {
		t.Fatal("hotfix transport must set ForceAttemptHTTP2=false to avoid http2 header timeout stalls")
	}
	if tr.TLSNextProto == nil || len(tr.TLSNextProto) != 0 {
		t.Fatalf("hotfix transport must disable HTTP/2 via non-nil empty TLSNextProto, got %#v", tr.TLSNextProto)
	}
}

func TestFetchLatestManifestAggregatesErrors(t *testing.T) {
	srv404 := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "not found", http.StatusNotFound)
	}))
	defer srv404.Close()

	srv502 := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "bad gateway", http.StatusBadGateway)
	}))
	defer srv502.Close()

	u1 := srv404.URL + "/version.json"
	u2 := srv502.URL + "/version.json"
	_, _, err := FetchLatestManifest(context.Background(), []string{u1, u2})
	if err == nil {
		t.Fatal("expected aggregated error when all manifest sources fail")
	}
	msg := err.Error()
	if !strings.Contains(msg, u1+" → HTTP 404") || !strings.Contains(msg, u2+" → HTTP 502") {
		t.Fatalf("expected both per-source errors in message, got %q", msg)
	}
	if !strings.Contains(msg, "；") {
		t.Fatalf("expected errors joined with fullwidth semicolon, got %q", msg)
	}
}

func TestBuildPatchCandidateURLsPriorityAndDedup(t *testing.T) {
	orig := "https://github.com/svswlove/battle-panel-v2/releases/download/hotfix-latest/patch-latest.zip"
	m := &VersionManifest{URL: orig}
	staticSrc := "https://svswlove.github.io/battle-panel-v2/hotfix/version.json"
	mirrorSrc := "https://ghfast.top/https://github.com/svswlove/battle-panel-v2/releases/download/hotfix-latest/version.json"
	directSrc := "https://github.com/svswlove/battle-panel-v2/releases/download/hotfix-latest/version.json"
	sources := []string{staticSrc, mirrorSrc, directSrc}
	mirrorPatch := "https://ghfast.top/" + orig

	assertNoDup := func(name string, got []string) {
		t.Helper()
		seen := map[string]bool{}
		for _, u := range got {
			if seen[u] {
				t.Fatalf("%s: duplicate candidate %s in %v", name, u, got)
			}
			seen[u] = true
		}
	}

	// 1. 清单从 ghfast 加速镜像胜出 → 镜像补丁排第一，直连 GitHub 最后
	got := BuildPatchCandidateURLs(m, mirrorSrc, sources)
	assertNoDup("ghfast", got)
	if len(got) < 2 || got[0] != mirrorPatch || got[len(got)-1] != orig {
		t.Fatalf("ghfast manifest source should yield mirror patch first and direct github last, got %v", got)
	}

	// 2. 清单从静态镜像（.../version.json）胜出 → 同目录 patch-latest.zip 排第一
	got = BuildPatchCandidateURLs(m, staticSrc, sources)
	assertNoDup("static", got)
	wantStaticPatch := "https://svswlove.github.io/battle-panel-v2/hotfix/patch-latest.zip"
	if len(got) < 2 || got[0] != wantStaticPatch {
		t.Fatalf("static mirror source should map to same-dir patch-latest.zip first, got %v", got)
	}
	if got[len(got)-1] != orig {
		t.Fatalf("direct github url must remain last fallback, got %v", got)
	}
	// 配置里的 ghfast 镜像仍要排在直连 GitHub 之前
	mirrorIdx, directIdx := -1, -1
	for i, u := range got {
		if u == mirrorPatch {
			mirrorIdx = i
		}
		if u == orig {
			directIdx = i
		}
	}
	if mirrorIdx < 0 || directIdx < 0 || mirrorIdx > directIdx {
		t.Fatalf("configured ghfast mirror must precede direct github download, got %v", got)
	}

	// 3. 清单直连 github 胜出，但 cfg 里配了镜像前缀 → 镜像仍排直连之前
	got = BuildPatchCandidateURLs(m, directSrc, sources)
	assertNoDup("direct", got)
	if len(got) != 2 || got[0] != mirrorPatch || got[1] != orig {
		t.Fatalf("expected [mirror, direct], got %v", got)
	}

	// 4. 没配任何镜像 → 只剩原始 manifest.URL 兜底
	got = BuildPatchCandidateURLs(m, directSrc, []string{directSrc})
	if len(got) != 1 || got[0] != orig {
		t.Fatalf("without mirrors expected only manifest.URL, got %v", got)
	}
}

func buildTestPatchZip(t *testing.T, files map[string]string) []byte {
	t.Helper()
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for name, content := range files {
		w, err := zw.Create(name)
		if err != nil {
			t.Fatalf("zip create %s: %v", name, err)
		}
		if _, err := w.Write([]byte(content)); err != nil {
			t.Fatalf("zip write %s: %v", name, err)
		}
	}
	if err := zw.Close(); err != nil {
		t.Fatalf("zip close: %v", err)
	}
	return buf.Bytes()
}

func TestPatchDownloadFallbackAndEd25519Apply(t *testing.T) {
	zipBytes := buildTestPatchZip(t, map[string]string{
		"app/core/main.py":       "# new hotfix kernel\n",
		"app/core/__init__.py":   "\n",
		"app/version_marker.txt": "hotfix-test-1\n",
	})

	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatalf("GenerateKey: %v", err)
	}
	pubB64 := base64.StdEncoding.EncodeToString(pub)
	sum := sha256.Sum256(zipBytes)
	shaHex := hex.EncodeToString(sum[:])
	size := int64(len(zipBytes))
	ver, commit := "hotfix-test-1", "abc1234"
	sigB64 := base64.StdEncoding.EncodeToString(ed25519.Sign(priv, CanonicalPatchPayload(ver, commit, size, shaHex)))

	// 源 1：连接被拒（服务已关闭）
	dead := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	deadURL := dead.URL + "/patch-latest.zip"
	dead.Close()

	// 源 2：响应头正确但中途断流（Content-Length 注满、只写一半就 abort）
	broken := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", strconv.Itoa(len(zipBytes)))
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(zipBytes[:len(zipBytes)/2])
		if f, ok := w.(http.Flusher); ok {
			f.Flush()
		}
		panic(http.ErrAbortHandler)
	}))
	defer broken.Close()

	// 源 3：HTTP 503
	bad := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "upstream down", http.StatusServiceUnavailable)
	}))
	defer bad.Close()

	// 源 4：第二镜像源，正常返回完整补丁
	good := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", strconv.Itoa(len(zipBytes)))
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(zipBytes)
	}))
	defer good.Close()

	root := t.TempDir()
	// 旧版 app/（用于验证原子替换后的 app.prev 备份）；便携布局：<root>/app/app/core/main.py
	if err := os.MkdirAll(filepath.Join(root, "app", "app", "core"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "app", "app", "core", "main.py"), []byte("# OLD kernel\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	urls := []string{
		deadURL,
		broken.URL + "/patch-latest.zip",
		bad.URL + "/patch-latest.zip",
		good.URL + "/patch-latest.zip",
	}
	var progressCalls int
	var lastRead, lastTotal int64
	gotPath, usedURL, err := DownloadPatchWithFallback(context.Background(), urls, root, func(read, total int64) {
		progressCalls++
		lastRead, lastTotal = read, total
	})
	if err != nil {
		t.Fatalf("fallback download should succeed on 4th mirror source: %v", err)
	}
	if usedURL != urls[3] {
		t.Fatalf("expected fallback to land on 4th source %q, got %q", urls[3], usedURL)
	}
	if progressCalls == 0 || lastRead != size || lastTotal != size {
		t.Fatalf("progress callback not reported correctly: calls=%d read=%d total=%d want=%d", progressCalls, lastRead, lastTotal, size)
	}
	// 失败源不得残留临时文件
	entries, err := os.ReadDir(filepath.Join(root, "state", "downloads"))
	if err != nil {
		t.Fatalf("read downloads dir: %v", err)
	}
	if len(entries) != 1 {
		t.Fatalf("failed attempts must clean their temp files, want 1 leftover, got %d", len(entries))
	}

	m := &VersionManifest{
		Version: ver, Commit: commit, Summary: "fallback test",
		URL: urls[3], Size: size, SHA256: shaHex, Signature: sigB64, PublicKey: pubB64,
	}
	if err := ApplyPatchAtomic(root, gotPath, m, pubB64, false, nil, nil); err != nil {
		t.Fatalf("ApplyPatchAtomic with Ed25519 signature should succeed: %v", err)
	}
	newMain, err := os.ReadFile(filepath.Join(root, "app", "app", "core", "main.py"))
	if err != nil || !strings.Contains(string(newMain), "new hotfix kernel") {
		t.Fatalf("app/ was not replaced by patch: %q err=%v", string(newMain), err)
	}
	prevMain, err := os.ReadFile(filepath.Join(root, "state", "app.prev", "app", "core", "main.py"))
	if err != nil || !strings.Contains(string(prevMain), "OLD kernel") {
		t.Fatalf("old app/ should be kept as state/app.prev backup: %q err=%v", string(prevMain), err)
	}

	// 篡改签名必须被拒，且不破坏当前 app/
	tampered := *m
	tampered.Signature = base64.StdEncoding.EncodeToString(make([]byte, ed25519.SignatureSize))
	if err := ApplyPatchAtomic(root, gotPath, &tampered, pubB64, false, nil, nil); err == nil {
		t.Fatal("tampered Ed25519 signature must be rejected")
	}
	stillNew, _ := os.ReadFile(filepath.Join(root, "app", "app", "core", "main.py"))
	if !strings.Contains(string(stillNew), "new hotfix kernel") {
		t.Fatalf("rejected patch must not touch current app/: %q", string(stillNew))
	}
}

func TestUpdateApplyEndpointCSRFAndReentry(t *testing.T) {
	manifestSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"version":"v-current","commit":"abc1234","summary":"same","sha256":"` + strings.Repeat("a", 64) + `","url":"https://example.invalid/patch-latest.zip","signature":"x"}`))
	}))
	defer manifestSrv.Close()

	tmp := t.TempDir()
	cfg := DefaultLauncherConfig()
	cfg.CurrentAppVersion = "v-current"
	cfg.UpdateSources = []string{manifestSrv.URL + "/hotfix/version.json"}
	rt := NewAppRuntime(tmp, 8823, "tok-apply", cfg, nil)
	gw := NewGatewayServer(rt)

	postApply := func(token string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8823/api/launcher/update/apply", nil)
		req.Host = "127.0.0.1:8823"
		if token != "" {
			req.Header.Set("X-Launcher-Token", token)
		}
		rec := httptest.NewRecorder()
		gw.srv.Handler.ServeHTTP(rec, req)
		return rec
	}

	// 1. 缺 X-Launcher-Token → 403
	if rec := postApply(""); rec.Code != http.StatusForbidden {
		t.Fatalf("missing launcher token should be 403, got %d body=%s", rec.Code, rec.Body.String())
	}
	// 2. 错误 token → 403
	if rec := postApply("wrong-token"); rec.Code != http.StatusForbidden {
		t.Fatalf("wrong launcher token should be 403, got %d", rec.Code)
	}
	// 3. 并发防重入：槽被占住时返回 409 Conflict
	if !rt.updateBusy.CompareAndSwap(false, true) {
		t.Fatal("failed to seed updateBusy for reentry test")
	}
	rec := postApply("tok-apply")
	rt.updateBusy.Store(false)
	if rec.Code != http.StatusConflict {
		t.Fatalf("busy hotfix slot should return 409, got %d body=%s", rec.Code, rec.Body.String())
	}

	// 4. 正常触发 → 200 {"ok":true}，后台跑完后进度为「已是最新版本」且不留 StateUpdating
	rec = postApply("tok-apply")
	if rec.Code != http.StatusOK || !strings.Contains(rec.Body.String(), `"ok":true`) {
		t.Fatalf("apply should return 200 ok, got %d body=%s", rec.Code, rec.Body.String())
	}
	deadline := time.Now().Add(15 * time.Second)
	var prog TaskProgress
	for time.Now().Before(deadline) {
		prog = rt.GetTaskProgress()
		if prog.Kind == "hotfix" && prog.Done && !prog.Running {
			break
		}
		time.Sleep(30 * time.Millisecond)
	}
	if prog.Kind != "hotfix" || !prog.Done || prog.Running || prog.TotalSteps != 4 {
		t.Fatalf("web hotfix progress not finalized correctly: %+v", prog)
	}
	if prog.Error != "" || !strings.Contains(prog.Message, "已是最新版本") {
		t.Fatalf("up-to-date hotfix should report message without error, got %+v", prog)
	}
	if rt.State() == StateUpdating {
		t.Fatal("runtime state must not stick on StateUpdating after hotfix exits")
	}
	if rt.updateBusy.Load() {
		t.Fatal("updateBusy must be released after hotfix exits")
	}
}

func TestUpdateApplyWebModeFailureWritesProgress(t *testing.T) {
	failing := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, "boom", http.StatusInternalServerError)
	}))
	defer failing.Close()

	tmp := t.TempDir()
	cfg := DefaultLauncherConfig()
	cfg.CurrentAppVersion = "v-current"
	cfg.UpdateSources = []string{failing.URL + "/version.json"}
	rt := NewAppRuntime(tmp, 8824, "tok-apply-fail", cfg, nil)
	rt.stateMu.Lock()
	rt.state = StateRunning
	rt.BackendPort = 0
	rt.stateMu.Unlock()

	if !rt.StartOnlineHotfix(HotfixModeWeb) {
		t.Fatal("first StartOnlineHotfix must claim the slot")
	}
	if rt.StartOnlineHotfix(HotfixModeWeb) {
		t.Fatal("second StartOnlineHotfix must be rejected while busy")
	}
	deadline := time.Now().Add(15 * time.Second)
	var prog TaskProgress
	for time.Now().Before(deadline) {
		prog = rt.GetTaskProgress()
		if prog.Kind == "hotfix" && prog.Done && !prog.Running {
			break
		}
		time.Sleep(30 * time.Millisecond)
	}
	if !prog.Done || prog.Running {
		t.Fatalf("failed web hotfix must still finalize progress: %+v", prog)
	}
	if prog.Error == "" {
		t.Fatalf("failed web hotfix must write Error into TaskProgress: %+v", prog)
	}
	if rt.State() == StateUpdating {
		t.Fatal("state must be restored after failed hotfix")
	}
	if rt.updateBusy.Load() {
		t.Fatal("updateBusy must be released after failed hotfix")
	}
}

// ===== 冷启动/休眠唤醒打开 /v2/ 防裸奔（壳文档 vs 子资源分道）测试 =====

// newColdStartGateway 造一个数据健康（可通过 /v2/ 守门）但后端尚未就绪的网关。
func newColdStartGateway(t *testing.T, port int) (*AppRuntime, *GatewayServer) {
	t.Helper()
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "data", "panel"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "amv_board.db"), []byte("SQLite format 3\x00ok"), 0o644); err != nil {
		t.Fatal(err)
	}
	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	cfg.PythonExe = filepath.Join(root, "nonexistent_python.exe") // 让后台唤醒快速失败，不拖慢测试
	rt := NewAppRuntime(root, port, "tok-wake", cfg, nil)
	return rt, NewGatewayServer(rt)
}

func portOfTestServer(t *testing.T, rawURL string) int {
	t.Helper()
	u := mustParseTestURL(t, rawURL)
	p, err := strconv.Atoi(u.Port())
	if err != nil {
		t.Fatalf("bad port in %q: %v", rawURL, err)
	}
	return p
}

func TestColdStartV2DocumentReturnsWakingPageNoStore(t *testing.T) {
	rt, gw := newColdStartGateway(t, 8825)
	if rt.State() == StateRunning {
		t.Fatal("precondition: backend must not be running")
	}

	req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8825/v2/", nil)
	req.Host = "127.0.0.1:8825"
	rec := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("/v2/ during cold start should be 200 waking page, got %d", rec.Code)
	}
	body := rec.Body.String()
	if !strings.Contains(body, "正在唤醒作战面板内核") || !strings.Contains(body, "location.replace") {
		t.Fatalf("/v2/ should return upgrading wakingPageHTML with fast redirect script")
	}
	if ct := rec.Header().Get("Content-Type"); !strings.Contains(ct, "text/html") {
		t.Fatalf("waking page content-type wrong: %q", ct)
	}
	if cc := rec.Header().Get("Cache-Control"); !strings.Contains(cc, "no-store") {
		t.Fatalf("waking page must be no-store, got Cache-Control=%q", cc)
	}
	if rec.Header().Get("Pragma") != "no-cache" {
		t.Fatalf("waking page must set Pragma: no-cache, got %q", rec.Header().Get("Pragma"))
	}
}

func TestColdStartStaticAssetNeverGetsHTML(t *testing.T) {
	old := gatewayWakingWaitTimeout
	gatewayWakingWaitTimeout = 180 * time.Millisecond
	defer func() { gatewayWakingWaitTimeout = old }()

	rt, gw := newColdStartGateway(t, 8826)
	if rt.State() == StateRunning {
		t.Fatal("precondition: backend must not be running")
	}

	// 1. 冷启超时：/static/shell.css 必须 503 纯文本，不得是 200/text-html
	req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8826/static/shell.css", nil)
	req.Host = "127.0.0.1:8826"
	rec := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec, req)
	if rec.Code != http.StatusServiceUnavailable {
		t.Fatalf("timed-out static asset must be 503, got %d", rec.Code)
	}
	if ct := rec.Header().Get("Content-Type"); strings.Contains(ct, "text/html") {
		t.Fatalf("static asset must never get text/html, got %q", ct)
	}
	if cc := rec.Header().Get("Cache-Control"); !strings.Contains(cc, "no-store") {
		t.Fatalf("503 static asset must be no-store, got %q", cc)
	}
	if ra := rec.Header().Get("Retry-After"); ra != "1" {
		t.Fatalf("503 static asset must carry Retry-After: 1, got %q", ra)
	}
	if strings.Contains(rec.Body.String(), "<html") {
		t.Fatalf("static asset 503 body must not be HTML: %q", rec.Body.String())
	}

	// 2. 反代 ErrorHandler 路径：/static/shell.js 同样 503 + no-store，绝不塞 HTML
	rt2, gw2 := newColdStartGateway(t, 8827)
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	deadPort := ln.Addr().(*net.TCPAddr).Port
	_ = ln.Close() // 端口已关 → 反代拨号必失败 → ErrorHandler
	rt2.stateMu.Lock()
	rt2.state = StateRunning
	rt2.BackendPort = deadPort
	rt2.stateMu.Unlock()

	req2 := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8827/static/shell.js", nil)
	req2.Host = "127.0.0.1:8827"
	rec2 := httptest.NewRecorder()
	gw2.srv.Handler.ServeHTTP(rec2, req2)
	if rec2.Code != http.StatusServiceUnavailable {
		t.Fatalf("ErrorHandler static asset must be 503, got %d", rec2.Code)
	}
	if ct := rec2.Header().Get("Content-Type"); strings.Contains(ct, "text/html") {
		t.Fatalf("ErrorHandler static asset must never get text/html, got %q", ct)
	}
	if cc := rec2.Header().Get("Cache-Control"); !strings.Contains(cc, "no-store") {
		t.Fatalf("ErrorHandler static asset must be no-store, got %q", cc)
	}

	// 3. 同路径下 /api/* 仍然是 503 JSON（waking: true）
	req3 := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8827/api/health", nil)
	req3.Host = "127.0.0.1:8827"
	rec3 := httptest.NewRecorder()
	gw2.srv.Handler.ServeHTTP(rec3, req3)
	if rec3.Code != http.StatusServiceUnavailable || !strings.Contains(rec3.Body.String(), `"waking":true`) {
		t.Fatalf("/api/* during wake must stay 503 JSON, got %d body=%s", rec3.Code, rec3.Body.String())
	}
	if ct := rec3.Header().Get("Content-Type"); strings.Contains(ct, "text/html") {
		t.Fatalf("/api/* must not be text/html on 503, got %q", ct)
	}
}

func TestColdStartStaticAssetWaitsForBackendAndSucceeds(t *testing.T) {
	jsBody := `console.log("panel shell js ok");`
	mockBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/static/shell.js" {
			w.Header().Set("Content-Type", "application/javascript; charset=utf-8")
			_, _ = w.Write([]byte(jsBody))
			return
		}
		w.WriteHeader(http.StatusNotFound)
	}))
	defer mockBackend.Close()

	rt, gw := newColdStartGateway(t, 8828)
	rt.stateMu.Lock()
	rt.state = StateStarting
	rt.BackendPort = 0
	rt.stateMu.Unlock()

	// 约 200ms 后后端才就绪，并发的 /static/shell.js 应挂起等而不是当场回 503
	go func() {
		time.Sleep(200 * time.Millisecond)
		rt.stateMu.Lock()
		rt.state = StateRunning
		rt.BackendPort = portOfTestServer(t, mockBackend.URL)
		rt.stateMu.Unlock()
	}()

	req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8828/static/shell.js", nil)
	req.Host = "127.0.0.1:8828"
	rec := httptest.NewRecorder()
	started := time.Now()
	gw.srv.Handler.ServeHTTP(rec, req)
	elapsed := time.Since(started)

	if rec.Code != http.StatusOK {
		t.Fatalf("static asset should wait and pass through once backend is up, got %d body=%s", rec.Code, rec.Body.String())
	}
	if got := rec.Body.String(); got != jsBody {
		t.Fatalf("static asset body mismatch: got %q want %q", got, jsBody)
	}
	if ct := rec.Header().Get("Content-Type"); !strings.Contains(ct, "javascript") {
		t.Fatalf("static asset content-type wrong: %q", ct)
	}
	if elapsed < 150*time.Millisecond {
		t.Fatalf("static asset should have waited for backend readiness, elapsed=%v", elapsed)
	}
}

func TestProxiedV2DocumentForcesNoCacheHeaders(t *testing.T) {
	const page = "<!doctype html><html><body>v2 shell ok</body></html>"
	mockBackend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Cache-Control", "public, max-age=3600")
		_, _ = w.Write([]byte(page))
	}))
	defer mockBackend.Close()

	rt, gw := newColdStartGateway(t, 8829)
	rt.stateMu.Lock()
	rt.state = StateRunning
	rt.BackendPort = portOfTestServer(t, mockBackend.URL)
	rt.stateMu.Unlock()

	req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8829/v2/", nil)
	req.Host = "127.0.0.1:8829"
	rec := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(rec, req)

	if rec.Code != http.StatusOK || rec.Body.String() != page {
		t.Fatalf("proxied /v2/ failed: %d body=%q", rec.Code, rec.Body.String())
	}
	cc := rec.Header().Get("Cache-Control")
	if !strings.Contains(cc, "no-cache") || !strings.Contains(cc, "no-store") || !strings.Contains(cc, "must-revalidate") {
		t.Fatalf("proxied /v2/ must force no-cache/no-store/must-revalidate, got %q", cc)
	}
	if rec.Header().Get("Pragma") != "no-cache" {
		t.Fatalf("proxied /v2/ must set Pragma: no-cache, got %q", rec.Header().Get("Pragma"))
	}

	// 同一次反代下，普通 API 响应头不应被强改
	reqAPI := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8829/api/p/some", nil)
	reqAPI.Host = "127.0.0.1:8829"
	recAPI := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recAPI, reqAPI)
	if ccAPI := recAPI.Header().Get("Cache-Control"); strings.Contains(ccAPI, "must-revalidate") {
		t.Fatalf("non-document API must not inherit shell no-cache policy, got %q", ccAPI)
	}
}

func findStandardPythonForTest(t *testing.T) string {
	t.Helper()
	qmtPy := filepath.Join("..", "..", "..", "envs", "qmt312", "Scripts", "python.exe")
	if fileExistsNonEmpty(qmtPy) {
		abs, err := filepath.Abs(qmtPy)
		if err == nil {
			return abs
		}
	}
	if p, err := exec.LookPath("python"); err == nil && p != "" {
		return p
	}
	t.Skip("standard python interpreter not available for live hotfix process-lock test")
	return ""
}

// TestOnlineHotfixWithLiveGatewayPollingDoesNotLockAppDir 复现并验证 Windows 开窗热更竞态修复：
// 真实受管 python.exe + 旁路长耗时脚本 + 4 个并发前端轮询协程狂打网关（触发 ErrorHandler 与 handleProxy）时，
// 在线热更与版本回退均不得发生 app -> state/app.prev 目录占用报错。
func TestOnlineHotfixWithLiveGatewayPollingDoesNotLockAppDir(t *testing.T) {
	pyExe := findStandardPythonForTest(t)

	const fakeUvicornPy = `import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from app.core import main as app_main

port = int(sys.argv[sys.argv.index("--port") + 1])

class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass
    def do_GET(self):
        body = json.dumps({"ok": True, "ver": app_main.VERSION}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

HTTPServer(("127.0.0.1", port), H).serve_forever()
`

	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "data", "panel"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "amv_board.db"), []byte("SQLite format 3\x00ok"), 0o644); err != nil {
		t.Fatal(err)
	}
	for _, dir := range []string{
		filepath.Join(root, "app", "app", "core"),
		filepath.Join(root, "app", "tools"),
	} {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	initialFiles := map[string]string{
		filepath.Join(root, "app", "uvicorn.py"):                       fakeUvicornPy,
		filepath.Join(root, "app", "app", "__init__.py"):               "\n",
		filepath.Join(root, "app", "app", "core", "__init__.py"):       "\n",
		filepath.Join(root, "app", "app", "core", "main.py"):           "VERSION = 'v1-old'\napp = object()\n",
		filepath.Join(root, "app", "app_version.txt"):                  "v1-old\n",
		filepath.Join(root, "app", "tools", "bootstrap_standalone.py"): "import time\ntime.sleep(2.5)\n",
	}
	for p, content := range initialFiles {
		if err := os.WriteFile(p, []byte(content), 0o644); err != nil {
			t.Fatal(err)
		}
	}

	// 构造带 Ed25519 签名的热更补丁包与清单服务
	zipBytes := buildTestPatchZip(t, map[string]string{
		"uvicorn.py":           fakeUvicornPy,
		"app/__init__.py":      "\n",
		"app/core/__init__.py": "\n",
		"app/core/main.py":     "VERSION = 'v2-hotfixed'\napp = object()\n",
		"app_version.txt":      "v2-hotfixed\n",
	})
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	pubB64 := base64.StdEncoding.EncodeToString(pub)
	sum := sha256.Sum256(zipBytes)
	shaHex := hex.EncodeToString(sum[:])
	size := int64(len(zipBytes))
	ver, commit := "v2-hotfixed", "fixlock1"
	sigB64 := base64.StdEncoding.EncodeToString(ed25519.Sign(priv, CanonicalPatchPayload(ver, commit, size, shaHex)))

	var hotfixSrv *httptest.Server
	hotfixSrv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/hotfix/version.json":
			m := VersionManifest{
				Version:   ver,
				Commit:    commit,
				Summary:   "fix windows app rename lock",
				URL:       hotfixSrv.URL + "/hotfix/patch-latest.zip",
				Size:      size,
				SHA256:    shaHex,
				Signature: sigB64,
				PublicKey: pubB64,
			}
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(m)
		case "/hotfix/patch-latest.zip":
			w.Header().Set("Content-Length", strconv.Itoa(len(zipBytes)))
			w.WriteHeader(http.StatusOK)
			_, _ = w.Write(zipBytes)
		default:
			http.NotFound(w, r)
		}
	}))
	defer hotfixSrv.Close()

	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	cfg.PythonExe = pyExe
	cfg.CurrentAppVersion = "v1-old"
	cfg.TrustedPublicKey = pubB64
	cfg.UpdateSources = []string{hotfixSrv.URL + "/hotfix/version.json"}

	job, _ := NewProcessJob()
	rt := NewAppRuntime(root, 8830, "tok-live-hotfix", cfg, job)
	defer rt.Shutdown()
	gw := NewGatewayServer(rt)

	if err := rt.EnsureBackendRunning(10 * time.Second); err != nil {
		t.Fatalf("initial backend failed to start: %v", err)
	}

	queryPoll := func() (int, string) {
		req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8830/api/p/poll", nil)
		req.Host = "127.0.0.1:8830"
		rec := httptest.NewRecorder()
		gw.srv.Handler.ServeHTTP(rec, req)
		return rec.Code, rec.Body.String()
	}
	if code, body := queryPoll(); code != http.StatusOK || !strings.Contains(body, "v1-old") {
		t.Fatalf("expected v1-old before hotfix, got code=%d body=%s", code, body)
	}

	// 同时启动一个长耗时旁路 Python 子进程，验证 StopBackendForSwap 会一并终止回收它
	auxExited := make(chan struct{})
	go func() {
		defer close(auxExited)
		curCfg, curPaths := rt.GetConfig()
		_ = rt.runAuxPython(15*time.Second, pyExe, []string{"-c", "import time; time.sleep(15)"}, curCfg, curPaths)
	}()
	time.Sleep(120 * time.Millisecond)

	// 启动 4 个高频轮询协程模拟面板主窗口持续请求网关
	stopPoll := make(chan struct{})
	var pollWg sync.WaitGroup
	for i := 0; i < 4; i++ {
		pollWg.Add(1)
		go func(worker int) {
			defer pollWg.Done()
			for {
				select {
				case <-stopPoll:
					return
				default:
				}
				path := "/api/p/poll"
				if worker == 0 {
					path = "/v2/"
				}
				req := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8830"+path, nil)
				req.Host = "127.0.0.1:8830"
				rec := httptest.NewRecorder()
				gw.srv.Handler.ServeHTTP(rec, req)
				time.Sleep(4 * time.Millisecond)
			}
		}(i)
	}
	defer func() {
		close(stopPoll)
		pollWg.Wait()
	}()

	if !rt.StartOnlineHotfix(HotfixModeWeb) {
		t.Fatal("StartOnlineHotfix should claim updateBusy slot")
	}

	deadline := time.Now().Add(25 * time.Second)
	var prog TaskProgress
	for time.Now().Before(deadline) {
		prog = rt.GetTaskProgress()
		if prog.Kind == "hotfix" && prog.Done && !prog.Running {
			break
		}
		time.Sleep(40 * time.Millisecond)
	}
	if !prog.Done || prog.Running || prog.Error != "" {
		t.Fatalf("live-window online hotfix must succeed without file-lock race, got %+v", prog)
	}

	select {
	case <-auxExited:
	case <-time.After(2 * time.Second):
		t.Fatal("expected auxiliary python process to be terminated during StopBackendForSwap")
	}

	if code, body := queryPoll(); code != http.StatusOK || !strings.Contains(body, "v2-hotfixed") {
		t.Fatalf("expected v2-hotfixed after hotfix, got code=%d body=%s", code, body)
	}

	// 继续在高频轮询下执行手动回退 state/app.prev，同样不能锁目录
	if err := rt.RollbackPrevPatch(); err != nil {
		t.Fatalf("RollbackPrevPatch under live gateway polling failed: %v", err)
	}
	if code, body := queryPoll(); code != http.StatusOK || !strings.Contains(body, "v1-old") {
		t.Fatalf("expected v1-old after rollback, got code=%d body=%s", code, body)
	}
}

func TestShouldTriggerWeeklyBoardSundayGate(t *testing.T) {
	// 2026-12-20 is Sunday; 2026-12-19 is Saturday; 2026-12-21 is Monday.
	sat := time.Date(2026, 12, 19, 21, 0, 0, 0, time.FixedZone("CST", 8*3600))
	sunBefore := time.Date(2026, 12, 20, 19, 59, 0, 0, time.FixedZone("CST", 8*3600))
	sunAt := time.Date(2026, 12, 20, 20, 0, 0, 0, time.FixedZone("CST", 8*3600))
	sunAfter := time.Date(2026, 12, 20, 22, 15, 0, 0, time.FixedZone("CST", 8*3600))
	mon := time.Date(2026, 12, 21, 20, 30, 0, 0, time.FixedZone("CST", 8*3600))

	if shouldTriggerWeeklyBoard(sat, "20:00", "") {
		t.Fatal("Saturday must not trigger weekly board refresh")
	}
	if shouldTriggerWeeklyBoard(sunBefore, "20:00", "") {
		t.Fatal("Sunday before 20:00 must not trigger weekly board refresh")
	}
	if !shouldTriggerWeeklyBoard(sunAt, "20:00", "") {
		t.Fatal("Sunday at 20:00 must trigger weekly board refresh")
	}
	if shouldTriggerWeeklyBoard(sunAfter, "20:00", "2026-12-20") {
		t.Fatal("Already executed Sunday must not re-trigger")
	}
	if !shouldTriggerWeeklyBoard(sunAfter, "20:00", "2026-12-13") {
		t.Fatal("Prior week Sunday must allow triggering current Sunday")
	}
	if shouldTriggerWeeklyBoard(mon, "20:00", "") {
		t.Fatal("Monday must not trigger weekly board refresh")
	}
}

func TestResolveWeeklyBoardPlanGuards(t *testing.T) {
	// 1. Production workspace must always be skipped.
	prodWS := t.TempDir()
	if err := os.MkdirAll(filepath.Join(prodWS, "projects", "panel-v2"), 0o755); err != nil {
		t.Fatal(err)
	}
	prodData := filepath.Join(prodWS, "data")
	if err := os.MkdirAll(prodData, 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(prodData, "ths_board.db"), []byte("SQLite format 3\x00tdxhy-x2"), 0o644)

	cfg := DefaultLauncherConfig()
	cfg.Mode = "REAL"
	cfg.AutoDailyUpdate = true
	prodPaths := PortablePaths{WorkspaceDir: prodWS, DataDir: prodData}
	if _, ok := resolveWeeklyBoardPlan(cfg, prodPaths, true); ok {
		t.Fatal("production workspace must skip weekly board refresh")
	}

	// 2. Portable THS-90 without key must be blocked (never downgrade to eltdx).
	portWS := t.TempDir()
	portData := filepath.Join(portWS, "data")
	if err := os.MkdirAll(portData, 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(portData, "ths_board.db"), []byte("SQLite format 3\x00ths-90"), 0o644)
	portPaths := PortablePaths{WorkspaceDir: portWS, DataDir: portData}
	if dec, ok := resolveWeeklyBoardPlan(cfg, portPaths, false); ok || !dec.SkipBoards {
		t.Fatalf("THS-90 without key must be blocked from weekly refresh, got ok=%v dec=%+v", ok, dec)
	}

	// 3. Portable THS-90 with key resolves to locked ths.
	if dec, ok := resolveWeeklyBoardPlan(cfg, portPaths, true); !ok || dec.BoardSourceArg != "ths" {
		t.Fatalf("THS-90 with key must resolve to ths, got ok=%v dec=%+v", ok, dec)
	}

	// 4. Portable eltdx-128 resolves to locked eltdx without requiring THS key.
	eltdxWS := t.TempDir()
	eltdxData := filepath.Join(eltdxWS, "data")
	if err := os.MkdirAll(eltdxData, 0o755); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(eltdxData, "ths_board.db"), []byte("SQLite format 3\x00tdxhy-x2"), 0o644)
	eltdxPaths := PortablePaths{WorkspaceDir: eltdxWS, DataDir: eltdxData}
	if dec, ok := resolveWeeklyBoardPlan(cfg, eltdxPaths, false); !ok || dec.BoardSourceArg != "eltdx" {
		t.Fatalf("eltdx-128 must resolve to eltdx, got ok=%v dec=%+v", ok, dec)
	}

	// 5. AutoDailyUpdate disabled or DEMO mode must skip.
	cfgOff := cfg
	cfgOff.AutoDailyUpdate = false
	if _, ok := resolveWeeklyBoardPlan(cfgOff, eltdxPaths, false); ok {
		t.Fatal("AutoDailyUpdate=false must skip weekly board refresh")
	}
	cfgDemo := cfg
	cfgDemo.Mode = "DEMO"
	if _, ok := resolveWeeklyBoardPlan(cfgDemo, eltdxPaths, false); ok {
		t.Fatal("DEMO mode must skip weekly board refresh")
	}
}
