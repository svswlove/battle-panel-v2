package main

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func buildTestSkinZip(t *testing.T, packID string, extraFiles map[string][]byte) []byte {
	t.Helper()
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	manifest := map[string]any{
		"schema_version": 1,
		"id":             packID,
		"name":           "测试自研萌宠包",
		"version":        "1.0.0",
		"author":         "test",
		"license":        "MIT",
		"skins": []map[string]any{
			{"id": "fox", "label": "灵狐", "model": "Custom", "badge": "自研"},
		},
	}
	mfRaw, _ := json.Marshal(manifest)
	w, _ := zw.Create("skin_pack.json")
	_, _ = w.Write(mfRaw)
	w2, _ := zw.Create("fox/idle.svg")
	_, _ = w2.Write([]byte(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"></svg>`))
	for name, content := range extraFiles {
		ew, _ := zw.Create(name)
		_, _ = ew.Write(content)
	}
	_ = zw.Close()
	return buf.Bytes()
}

func TestValidateSkinPackZipSecurityAndStructure(t *testing.T) {
	good := buildTestSkinZip(t, "my-fox-pack", nil)
	meta, err := ValidateSkinPackZipBytes(good)
	if err != nil {
		t.Fatalf("expected valid zip, got error: %v", err)
	}
	if meta.ID != "my-fox-pack" || meta.SkinCount != 1 {
		t.Fatalf("unexpected meta: %+v", meta)
	}

	// 拒绝含可执行脚本
	badExt := buildTestSkinZip(t, "evil-pack", map[string][]byte{"run.exe": []byte("MZ")})
	if _, err := ValidateSkinPackZipBytes(badExt); err == nil {
		t.Fatalf("expected .exe inside skin pack to be rejected")
	}

	// 拒绝路径穿越
	badSlip := buildTestSkinZip(t, "slip-pack", map[string][]byte{"../escape.txt": []byte("x")})
	if _, err := ValidateSkinPackZipBytes(badSlip); err == nil {
		t.Fatalf("expected zip-slip path to be rejected")
	}
}

func TestSkinPacksGatewayInstallUploadUninstall(t *testing.T) {
	tmp := t.TempDir()
	zipBytes := buildTestSkinZip(t, "studio-fox", nil)
	sum := sha256.Sum256(zipBytes)
	shaHex := hex.EncodeToString(sum[:])

	var srv *httptest.Server
	srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/catalog.json":
			_ = json.NewEncoder(w).Encode(map[string]any{
				"updated_at": "2026-12-20",
				"packs": []map[string]any{
					{
						"id":           "studio-fox",
						"name":         "测试自研萌宠包",
						"version":      "1.0.0",
						"sha256":       shaHex,
						"download_url": srv.URL + "/studio-fox.zip",
					},
				},
			})
		case "/studio-fox.zip":
			w.Header().Set("Content-Type", "application/zip")
			_, _ = w.Write(zipBytes)
		default:
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()
	t.Setenv("BATTLEPANEL_SKIN_CATALOG_URL", srv.URL+"/catalog.json")

	cfg := LauncherConfig{DataDir: filepath.Join(tmp, "data"), WorkspaceDir: tmp}
	rt := NewAppRuntime(tmp, 8810, "test-token", cfg, nil)
	gw := NewGatewayServer(rt)

	// 1. 拉取在线目录
	reqCat := httptest.NewRequest(http.MethodGet, "http://127.0.0.1:8810/api/launcher/skin-packs/catalog", nil)
	recCat := httptest.NewRecorder()
	gw.handleSkinPacksCatalog(recCat, reqCat)
	if recCat.Code != http.StatusOK {
		t.Fatalf("catalog expected 200, got %d: %s", recCat.Code, recCat.Body.String())
	}

	// 2. 缺少 CSRF 头必须 403
	reqBad := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8810/api/launcher/skin-packs/install", bytes.NewReader([]byte(`{}`)))
	recBad := httptest.NewRecorder()
	gw.handleSkinPacksInstall(recBad, reqBad)
	if recBad.Code != http.StatusForbidden {
		t.Fatalf("expected 403 without guard header, got %d", recBad.Code)
	}

	// 3. 在线一键安装（含 SHA256 校验）
	body, _ := json.Marshal(map[string]any{
		"pack_id":      "studio-fox",
		"download_url": srv.URL + "/studio-fox.zip",
		"sha256":       shaHex,
	})
	reqIns := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8810/api/launcher/skin-packs/install", bytes.NewReader(body))
	reqIns.Header.Set("X-Requested-With", "BattlePanel-V2")
	recIns := httptest.NewRecorder()
	gw.handleSkinPacksInstall(recIns, reqIns)
	if recIns.Code != http.StatusOK {
		t.Fatalf("install expected 200, got %d: %s", recIns.Code, recIns.Body.String())
	}
	installedZip := filepath.Join(tmp, "data", "panel_v2", "agent_arena", "skin_packs", "studio-fox.zip")
	if _, err := os.Stat(installedZip); err != nil {
		t.Fatalf("expected installed zip at %s: %v", installedZip, err)
	}

	// 4. 卸载
	reqUn := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8810/api/launcher/skin-packs/uninstall", bytes.NewReader([]byte(`{"pack_id":"studio-fox"}`)))
	reqUn.Header.Set("X-Requested-With", "BattlePanel-V2")
	recUn := httptest.NewRecorder()
	gw.handleSkinPacksUninstall(recUn, reqUn)
	if recUn.Code != http.StatusOK {
		t.Fatalf("uninstall expected 200, got %d", recUn.Code)
	}
	if _, err := os.Stat(installedZip); !os.IsNotExist(err) {
		t.Fatalf("expected installed zip removed")
	}

	// 5. 本地上传导入
	reqUp := httptest.NewRequest(http.MethodPost, "http://127.0.0.1:8810/api/launcher/skin-packs/upload", bytes.NewReader(zipBytes))
	reqUp.Header.Set("Content-Type", "application/zip")
	reqUp.Header.Set("X-Requested-With", "BattlePanel-V2")
	recUp := httptest.NewRecorder()
	gw.handleSkinPacksUpload(recUp, reqUp)
	if recUp.Code != http.StatusOK {
		t.Fatalf("upload expected 200, got %d: %s", recUp.Code, recUp.Body.String())
	}
	if _, err := os.Stat(installedZip); err != nil {
		t.Fatalf("expected uploaded zip at %s: %v", installedZip, err)
	}

	// 6. upload query sha256 mismatch must fail with 400
	reqBadSha := httptest.NewRequest(
		http.MethodPost,
		"http://127.0.0.1:8810/api/launcher/skin-packs/upload?pack_id=studio-fox&sha256="+strings.Repeat("0", 64),
		bytes.NewReader(zipBytes),
	)
	reqBadSha.Header.Set("Content-Type", "application/zip")
	reqBadSha.Header.Set("X-Requested-With", "BattlePanel-V2")
	recBadSha := httptest.NewRecorder()
	gw.handleSkinPacksUpload(recBadSha, reqBadSha)
	if recBadSha.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on sha256 mismatch, got %d", recBadSha.Code)
	}
}

func TestSkinPackCandidatesDropRetiredGhfastAndInjectLiveMirrors(t *testing.T) {
	dl := "https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/crosspet-chibi.zip"
	dead := "https://ghfast.top/" + dl
	if isAllowedSkinDownloadURL(dead) {
		t.Fatalf("retired ghfast.top mirror must be rejected")
	}
	cands := buildDownloadCandidates(dl, []string{dead})
	for _, u := range cands {
		if strings.Contains(u, "ghfast.top") {
			t.Fatalf("unexpected ghfast.top candidate: %s", u)
		}
	}
	if len(cands) < 3 || cands[0] != "https://gh-proxy.com/"+dl || cands[len(cands)-1] != dl {
		t.Fatalf("expected live mirrors first and direct github last, got %v", cands)
	}
	cleaned := sanitizeSkinCatalogPacks([]any{
		map[string]any{"id": "crosspet-chibi", "download_url": dl, "mirrors": []any{dead}},
	})
	if len(cleaned) != 1 {
		t.Fatalf("expected 1 sanitized pack, got %d", len(cleaned))
	}
	mirrors, _ := cleaned[0].(map[string]any)["mirrors"].([]string)
	for _, m := range mirrors {
		if strings.Contains(m, "ghfast.top") {
			t.Fatalf("sanitized catalog mirrors still contained ghfast.top: %v", mirrors)
		}
	}
}
