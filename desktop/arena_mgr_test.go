package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestHasActiveArenaSeatsOnDemandDetection(t *testing.T) {
	tmp := t.TempDir()
	appDir := filepath.Join(tmp, "app")
	dataDir := filepath.Join(tmp, "data")
	paths := PortablePaths{AppDir: appDir, DataDir: dataDir, WorkspaceDir: tmp}

	// 1. 缺少 tools/agent_arena/cli.py 时不启动
	if HasActiveArenaSeats(paths) {
		t.Fatal("expected false when cli.py missing")
	}
	cliPath := filepath.Join(appDir, "tools", "agent_arena", "cli.py")
	if err := os.MkdirAll(filepath.Dir(cliPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(cliPath, []byte("# cli\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	// 2. 无 registry.json / 0 席位时不启动
	if HasActiveArenaSeats(paths) {
		t.Fatal("expected false when no seats exist")
	}

	regPath := filepath.Join(dataDir, "panel_v2", "agent_arena", "registry.json")
	if err := os.MkdirAll(filepath.Dir(regPath), 0o755); err != nil {
		t.Fatal(err)
	}
	// 3. 有席位但 arena_enabled=false 时不启动
	if err := os.WriteFile(regPath, []byte(`{"arena_enabled":false,"agents":{"pet_a":{"agent_id":"pet_a"}}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if HasActiveArenaSeats(paths) {
		t.Fatal("expected false when arena_enabled is false")
	}

	// 4. arena_enabled=true 且存在席位时返回 true
	if err := os.WriteFile(regPath, []byte(`{"arena_enabled":true,"agents":{"pet_a":{"agent_id":"pet_a"}}}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if !HasActiveArenaSeats(paths) {
		t.Fatal("expected true when arena_enabled=true and seat exists")
	}
}

func TestArenaGatewayControlEndpointSecurity(t *testing.T) {
	tmp := t.TempDir()
	cfg := DefaultLauncherConfig()
	rt := NewAppRuntime(tmp, 8818, "tok-arena", cfg, nil)
	gw := NewGatewayServer(rt)

	// GET status 允许本机回环访问
	reqGet := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8818/api/launcher/arena-gateway", nil)
	reqGet.Host = "127.0.0.1:8818"
	recGet := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recGet, reqGet)
	if recGet.Code != http.StatusOK || !strings.Contains(recGet.Body.String(), `"port":8819`) {
		t.Fatalf("unexpected GET arena-gateway response: %d %s", recGet.Code, recGet.Body.String())
	}

	// POST 无 token 必须 403
	reqBad := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8818/api/launcher/arena-gateway", strings.NewReader(`{"action":"stop"}`))
	reqBad.Host = "127.0.0.1:8818"
	recBad := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recBad, reqBad)
	if recBad.Code != http.StatusForbidden {
		t.Fatalf("expected 403 without launcher token, got %d", recBad.Code)
	}

	// POST 带正确 token 执行 stop 幂等成功
	reqOk := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8818/api/launcher/arena-gateway", strings.NewReader(`{"action":"stop"}`))
	reqOk.Host = "127.0.0.1:8818"
	reqOk.Header.Set("X-Launcher-Token", "tok-arena")
	recOk := httptest.NewRecorder()
	gw.srv.Handler.ServeHTTP(recOk, reqOk)
	if recOk.Code != http.StatusOK {
		t.Fatalf("expected 200 with valid token, got %d %s", recOk.Code, recOk.Body.String())
	}
}
