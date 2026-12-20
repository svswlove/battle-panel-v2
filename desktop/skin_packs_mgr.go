// 职责：桌面端宠皮扩展包管理（在线多线路竞速拉取 catalog.json、SHA256 校验一键安装、本地 .zip 导入与卸载）。
// 边界：仅读写 <DataDir>/panel_v2/agent_arena/skin_packs/；严格校验 zip 结构（仅允许图片/清单/说明文档，禁路径穿越）；
// POST 端点受 hostGuard + X-Requested-With / X-Launcher-Token + 回环 Origin 防 CSRF 保护。
package main

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"time"
)

const (
	maxSkinPackBytes   = 32 * 1024 * 1024 // 32MB 上限
	maxSkinCatalogSize = 512 * 1024       // 512KB
)

var (
	skinSlugRe = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,47}$`)
	skinExtsOK = map[string]bool{
		".json": true, ".webp": true, ".png": true, ".svg": true, ".md": true, ".txt": true,
	}
	skinImgExts = map[string]bool{".webp": true, ".png": true, ".svg": true}
	skinPosesOK = map[string]bool{
		"idle": true, "blink": true, "sit": true, "run": true, "grab": true, "dizzy": true,
		"think": true, "read": true, "search": true, "happy": true, "proud": true, "pat": true,
		"sleep": true, "edge_l": true, "peek_l": true, "edge_r": true, "peek_r": true, "avatar": true,
	}
	defaultSkinCatalogURLs = []string{
		"https://svswlove.github.io/battle-panel-v2/skin-packs/catalog.json",
		"https://ghfast.top/https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/catalog.json",
		"https://github.com/svswlove/battle-panel-v2/releases/download/skin-packs/catalog.json",
	}
)

type skinPackManifest struct {
	ID      string           `json:"id"`
	Name    string           `json:"name"`
	Version string           `json:"version"`
	Author  string           `json:"author"`
	License string           `json:"license"`
	Skins   []map[string]any `json:"skins"`
}

type validatedSkinPack struct {
	ID        string `json:"id"`
	Name      string `json:"name"`
	Version   string `json:"version"`
	Author    string `json:"author"`
	License   string `json:"license"`
	SkinCount int    `json:"skin_count"`
	SizeBytes int64  `json:"size_bytes"`
	SHA256    string `json:"sha256"`
}

func resolveSkinPacksDir(paths PortablePaths) string {
	if strings.TrimSpace(paths.DataDir) != "" {
		return filepath.Join(paths.DataDir, "panel_v2", "agent_arena", "skin_packs")
	}
	return filepath.Join(paths.WorkspaceDir, "data", "panel_v2", "agent_arena", "skin_packs")
}

func isAllowedSkinDownloadURL(raw string) bool {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Host == "" {
		return false
	}
	host := strings.ToLower(u.Hostname())
	if u.Scheme == "https" {
		return host != "" && !strings.HasPrefix(host, "169.254.")
	}
	if u.Scheme == "http" && (host == "127.0.0.1" || host == "localhost") {
		return true
	}
	return false
}

func skinCatalogURLs() []string {
	if env := strings.TrimSpace(os.Getenv("BATTLEPANEL_SKIN_CATALOG_URL")); env != "" {
		out := []string{}
		for _, part := range strings.Split(env, ",") {
			if p := strings.TrimSpace(part); p != "" && isAllowedSkinDownloadURL(p) {
				out = append(out, p)
			}
		}
		if len(out) > 0 {
			return out
		}
	}
	return append([]string(nil), defaultSkinCatalogURLs...)
}

func buildDownloadCandidates(primary string, mirrors []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(mirrors)+2)
	add := func(u string) {
		u = strings.TrimSpace(u)
		if u == "" || seen[u] || !isAllowedSkinDownloadURL(u) {
			return
		}
		seen[u] = true
		out = append(out, u)
	}
	for _, m := range mirrors {
		add(m)
	}
	if strings.HasPrefix(strings.ToLower(strings.TrimSpace(primary)), "https://github.com/") {
		add("https://ghfast.top/" + strings.TrimSpace(primary))
	}
	add(primary)
	return out
}

// ValidateSkinPackZipBytes 校验皮肤包 zip 的安全性与结构合法性，返回规范化元数据。
func ValidateSkinPackZipBytes(data []byte) (*validatedSkinPack, error) {
	if len(data) == 0 {
		return nil, errors.New("压缩包为空")
	}
	if len(data) > maxSkinPackBytes {
		return nil, fmt.Errorf("皮肤包超过体积上限 (%d MB)", maxSkinPackBytes/(1024*1024))
	}
	zr, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return nil, fmt.Errorf("无效的 zip 文件: %w", err)
	}
	var mfFile *zip.File
	mfPrefix := ""
	spritePoses := map[string]map[string]bool{}
	var totalUncompressed uint64

	for _, f := range zr.File {
		norm := strings.TrimPrefix(strings.ReplaceAll(f.Name, "\\", "/"), "./")
		if norm == "" || strings.HasPrefix(norm, "/") {
			return nil, fmt.Errorf("检测到非法绝对路径: %s", f.Name)
		}
		parts := strings.Split(norm, "/")
		for _, seg := range parts {
			if seg == ".." {
				return nil, fmt.Errorf("检测到压缩包路径穿越: %s", f.Name)
			}
		}
		if f.FileInfo().IsDir() {
			continue
		}
		totalUncompressed += f.UncompressedSize64
		if totalUncompressed > 128*1024*1024 {
			return nil, errors.New("皮肤包解压体积超过 128MB 安全上限")
		}
		ext := strings.ToLower(filepath.Ext(norm))
		if !skinExtsOK[ext] {
			return nil, fmt.Errorf("皮肤包包含不支持的文件类型: %s", norm)
		}
		if strings.EqualFold(filepath.Base(norm), "skin_pack.json") && len(parts) <= 2 {
			mfFile = f
			if len(parts) == 2 {
				mfPrefix = parts[0] + "/"
			}
		}
	}
	if mfFile == nil {
		return nil, errors.New("皮肤包缺少 skin_pack.json 清单文件")
	}
	rc, err := mfFile.Open()
	if err != nil {
		return nil, fmt.Errorf("读取 skin_pack.json 失败: %w", err)
	}
	mfBytes, err := io.ReadAll(io.LimitReader(rc, 512*1024))
	_ = rc.Close()
	if err != nil {
		return nil, fmt.Errorf("读取 skin_pack.json 失败: %w", err)
	}
	var mf skinPackManifest
	if err := json.Unmarshal(mfBytes, &mf); err != nil {
		return nil, fmt.Errorf("skin_pack.json 解析失败: %w", err)
	}
	packID := strings.ToLower(strings.TrimSpace(mf.ID))
	if !skinSlugRe.MatchString(packID) {
		return nil, fmt.Errorf("skin_pack.json 中的 id 非法: %q", mf.ID)
	}
	for _, f := range zr.File {
		if f.FileInfo().IsDir() {
			continue
		}
		norm := strings.TrimPrefix(strings.ReplaceAll(f.Name, "\\", "/"), "./")
		if mfPrefix != "" {
			if !strings.HasPrefix(norm, mfPrefix) {
				continue
			}
			norm = strings.TrimPrefix(norm, mfPrefix)
		}
		parts := strings.Split(norm, "/")
		if len(parts) != 2 {
			continue
		}
		sid := strings.ToLower(parts[0])
		ext := strings.ToLower(filepath.Ext(parts[1]))
		pose := strings.ToLower(strings.TrimSuffix(parts[1], filepath.Ext(parts[1])))
		if skinSlugRe.MatchString(sid) && skinImgExts[ext] && skinPosesOK[pose] {
			if spritePoses[sid] == nil {
				spritePoses[sid] = map[string]bool{}
			}
			spritePoses[sid][pose] = true
		}
	}
	validSkins := 0
	for _, raw := range mf.Skins {
		sid := strings.ToLower(strings.TrimSpace(fmt.Sprint(raw["id"])))
		if skinSlugRe.MatchString(sid) && len(spritePoses[sid]) > 0 {
			validSkins++
		}
	}
	if validSkins == 0 {
		return nil, errors.New("皮肤包内未找到有效的皮肤目录与姿势素材（至少需要 1 个角色及 idle 等素材）")
	}
	sum := sha256.Sum256(data)
	ver := strings.TrimSpace(mf.Version)
	if ver == "" {
		ver = "1.0.0"
	}
	name := strings.TrimSpace(mf.Name)
	if name == "" {
		name = packID
	}
	return &validatedSkinPack{
		ID:        packID,
		Name:      name,
		Version:   ver,
		Author:    strings.TrimSpace(mf.Author),
		License:   strings.TrimSpace(mf.License),
		SkinCount: validSkins,
		SizeBytes: int64(len(data)),
		SHA256:    hex.EncodeToString(sum[:]),
	}, nil
}

func saveValidatedSkinPackZip(packsDir string, data []byte, expectedID string, expectedSHA string) (*validatedSkinPack, error) {
	meta, err := ValidateSkinPackZipBytes(data)
	if err != nil {
		return nil, err
	}
	if expectedID != "" && !strings.EqualFold(meta.ID, expectedID) {
		return nil, fmt.Errorf("皮肤包 ID 不匹配（期望 %s，包内为 %s）", expectedID, meta.ID)
	}
	if expectedSHA != "" && !strings.EqualFold(meta.SHA256, strings.TrimSpace(expectedSHA)) {
		return nil, fmt.Errorf("皮肤包 SHA256 校验失败（期望 %s，实际 %s）", expectedSHA, meta.SHA256)
	}
	if err := os.MkdirAll(packsDir, 0o755); err != nil {
		return nil, fmt.Errorf("创建皮肤目录失败: %w", err)
	}
	dst := filepath.Join(packsDir, meta.ID+".zip")
	tmp := dst + ".tmp"
	if err := os.WriteFile(tmp, data, 0o644); err != nil {
		_ = os.Remove(tmp)
		return nil, fmt.Errorf("写入皮肤包失败: %w", err)
	}
	if err := renameWithRetry(tmp, dst); err != nil {
		_ = os.Remove(tmp)
		return nil, fmt.Errorf("落盘皮肤包失败: %w", err)
	}
	return meta, nil
}

func fetchFirstBytes(parent context.Context, urls []string, maxBytes int64, timeout time.Duration) ([]byte, string, error) {
	if len(urls) == 0 {
		return nil, "", errors.New("未配置可用下载地址")
	}
	ctx, cancel := context.WithTimeout(parent, timeout)
	defer cancel()
	client := &http.Client{Timeout: timeout}
	type res struct {
		body []byte
		src  string
		err  error
	}
	ch := make(chan res, len(urls))
	var wg sync.WaitGroup
	for _, u := range urls {
		wg.Add(1)
		go func(target string) {
			defer wg.Done()
			req, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
			if err != nil {
				ch <- res{err: err, src: target}
				return
			}
			req.Header.Set("User-Agent", "BattlePanel-Desktop/2.0")
			req.Header.Set("Cache-Control", "no-cache")
			resp, err := client.Do(req)
			if err != nil {
				ch <- res{err: err, src: target}
				return
			}
			defer resp.Body.Close()
			if resp.StatusCode != http.StatusOK {
				ch <- res{err: fmt.Errorf("HTTP %d", resp.StatusCode), src: target}
				return
			}
			raw, err := io.ReadAll(io.LimitReader(resp.Body, maxBytes+1))
			if err != nil {
				ch <- res{err: err, src: target}
				return
			}
			if int64(len(raw)) > maxBytes {
				ch <- res{err: errors.New("文件超过大小上限"), src: target}
				return
			}
			ch <- res{body: raw, src: target}
		}(u)
	}
	go func() {
		wg.Wait()
		close(ch)
	}()
	var lastErr error
	for r := range ch {
		if r.err == nil && len(r.body) > 0 {
			cancel()
			return r.body, r.src, nil
		}
		lastErr = r.err
	}
	if lastErr == nil {
		lastErr = errors.New("所有线路均超时")
	}
	return nil, "", lastErr
}

func isLoopbackOrigin(origin string) bool {
	if strings.TrimSpace(origin) == "" {
		return true
	}
	u, err := url.Parse(strings.TrimSpace(origin))
	if err != nil {
		return false
	}
	h := strings.ToLower(u.Hostname())
	return (u.Scheme == "http" || u.Scheme == "https") && (h == "127.0.0.1" || h == "localhost")
}

func (g *GatewayServer) requirePanelMutationGuard(w http.ResponseWriter, r *http.Request) bool {
	if r.Method != http.MethodPost {
		drainSmallBody(r)
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return false
	}
	if !isLoopbackOrigin(r.Header.Get("Origin")) {
		drainSmallBody(r)
		writeJSONResp(w, http.StatusForbidden, map[string]any{"ok": false, "error": "forbidden origin"})
		return false
	}
	tok := strings.TrimSpace(r.Header.Get("X-Launcher-Token"))
	xhr := strings.TrimSpace(r.Header.Get("X-Requested-With"))
	if (tok == "" || tok != g.rt.SessionToken) && xhr != "BattlePanel-V2" {
		drainSmallBody(r)
		writeJSONResp(w, http.StatusForbidden, map[string]any{"ok": false, "error": "missing panel request guard header"})
		return false
	}
	return true
}

func (g *GatewayServer) handleSkinPacksCatalog(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "Method Not Allowed", http.StatusMethodNotAllowed)
		return
	}
	body, src, err := fetchFirstBytes(r.Context(), skinCatalogURLs(), maxSkinCatalogSize, 12*time.Second)
	if err != nil {
		writeJSONResp(w, http.StatusOK, map[string]any{
			"ok":           true,
			"mode":         "desktop",
			"packs":        []any{},
			"remote_error": fmt.Sprintf("在线扩展包目录暂不可达（%v），可直接使用下方本地 .zip 导入", err),
		})
		return
	}
	var doc map[string]any
	if err := json.Unmarshal(body, &doc); err != nil {
		writeJSONResp(w, http.StatusOK, map[string]any{
			"ok":           true,
			"mode":         "desktop",
			"packs":        []any{},
			"remote_error": "在线扩展包目录格式异常，请稍后重试或使用本地 .zip 导入",
		})
		return
	}
	packs, _ := doc["packs"].([]any)
	if packs == nil {
		packs = []any{}
	}
	writeJSONResp(w, http.StatusOK, map[string]any{
		"ok":         true,
		"mode":       "desktop",
		"source_url": src,
		"updated_at": doc["updated_at"],
		"packs":      packs,
	})
}

func (g *GatewayServer) handleSkinPacksInstall(w http.ResponseWriter, r *http.Request) {
	if !g.requirePanelMutationGuard(w, r) {
		return
	}
	var req struct {
		PackID      string   `json:"pack_id"`
		DownloadURL string   `json:"download_url"`
		Mirrors     []string `json:"mirrors"`
		SHA256      string   `json:"sha256"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 64*1024)).Decode(&req); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "无效的请求参数"})
		return
	}
	packID := strings.ToLower(strings.TrimSpace(req.PackID))
	if packID != "" && !skinSlugRe.MatchString(packID) {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "非法 pack_id"})
		return
	}
	cands := buildDownloadCandidates(req.DownloadURL, req.Mirrors)
	if len(cands) == 0 {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "缺少合法的 HTTPS 下载地址"})
		return
	}
	raw, src, err := fetchFirstBytes(r.Context(), cands, maxSkinPackBytes, 90*time.Second)
	if err != nil {
		writeJSONResp(w, http.StatusBadGateway, map[string]any{"ok": false, "error": fmt.Sprintf("下载皮肤包失败: %v", err)})
		return
	}
	_, paths := g.rt.GetConfig()
	meta, err := saveValidatedSkinPackZip(resolveSkinPacksDir(paths), raw, packID, req.SHA256)
	if err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "mode": "desktop", "source_url": src, "pack": meta})
}

func (g *GatewayServer) handleSkinPacksUpload(w http.ResponseWriter, r *http.Request) {
	if !g.requirePanelMutationGuard(w, r) {
		return
	}
	var raw []byte
	var err error
	ct := strings.ToLower(r.Header.Get("Content-Type"))
	if strings.HasPrefix(ct, "multipart/form-data") {
		if err = r.ParseMultipartForm(maxSkinPackBytes); err != nil {
			writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": fmt.Sprintf("解析上传文件失败: %v", err)})
			return
		}
		f, _, fErr := r.FormFile("file")
		if fErr != nil {
			writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "缺少上传字段 file"})
			return
		}
		defer f.Close()
		raw, err = io.ReadAll(io.LimitReader(f, maxSkinPackBytes+1))
	} else {
		raw, err = io.ReadAll(io.LimitReader(r.Body, maxSkinPackBytes+1))
	}
	if err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": fmt.Sprintf("读取上传内容失败: %v", err)})
		return
	}
	_, paths := g.rt.GetConfig()
	meta, err := saveValidatedSkinPackZip(resolveSkinPacksDir(paths), raw, "", "")
	if err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": err.Error()})
		return
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "mode": "desktop", "pack": meta})
}

func (g *GatewayServer) handleSkinPacksUninstall(w http.ResponseWriter, r *http.Request) {
	if !g.requirePanelMutationGuard(w, r) {
		return
	}
	var req struct {
		PackID string `json:"pack_id"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 16*1024)).Decode(&req); err != nil {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "无效的请求参数"})
		return
	}
	packID := strings.ToLower(strings.TrimSpace(req.PackID))
	if !skinSlugRe.MatchString(packID) {
		writeJSONResp(w, http.StatusBadRequest, map[string]any{"ok": false, "error": "非法 pack_id"})
		return
	}
	_, paths := g.rt.GetConfig()
	dir := resolveSkinPacksDir(paths)
	removed := false
	zipPath := filepath.Join(dir, packID+".zip")
	if err := os.Remove(zipPath); err == nil {
		removed = true
	}
	folderPath := filepath.Join(dir, packID)
	if fileExistsNonEmpty(filepath.Join(folderPath, "skin_pack.json")) {
		if err := os.RemoveAll(folderPath); err == nil {
			removed = true
		}
	}
	writeJSONResp(w, http.StatusOK, map[string]any{"ok": true, "pack_id": packID, "removed": removed})
}
