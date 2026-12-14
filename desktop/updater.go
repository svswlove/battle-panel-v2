// 职责：10+ 版/日高频热更新引擎（多线路并发竞速 + Ed25519 验签 + SHA256 校验 + app.prev 原子替换与 10 秒健康检查自动回滚 + 离线 .zip 导入 + exe 自替换清理）。
// 上游：tray_windows.go / gateway.go 触发在线检查、离线导入或手动回退。
// 下游：严禁访问 api.github.com；验签未通过绝不覆盖 app/；重启 Python 后 10 秒内 /api/health + /_plugins/health 异常则自动秒回滚。
package main

import (
	"archive/zip"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

// VersionManifest 与 cmd/signpatch 产出的 version.json 完全对齐。
type VersionManifest struct {
	Version    string `json:"version"`
	Commit     string `json:"commit"`
	BuiltAt    string `json:"built_at"`
	Summary    string `json:"summary"`
	URL        string `json:"url"`
	Size       int64  `json:"size"`
	SHA256     string `json:"sha256"`
	Signature  string `json:"signature"`
	PublicKey  string `json:"public_key"`
	MinRuntime string `json:"min_runtime"`
	Unsigned   bool   `json:"unsigned"`
}

// PatchSignature 对应离线包内可选携带的 patch_sig.json。
type PatchSignature struct {
	Version   string `json:"version"`
	Commit    string `json:"commit"`
	BuiltAt   string `json:"built_at"`
	Size      int64  `json:"size"`
	SHA256    string `json:"sha256"`
	Signature string `json:"signature"`
	PublicKey string `json:"public_key"`
	Unsigned  bool   `json:"unsigned"`
}

// CanonicalPatchPayload 构造确定性签名原文（不绑定 URL，兼容国内镜像加速）。
func CanonicalPatchPayload(version, commit string, size int64, shaHex string) []byte {
	return []byte(fmt.Sprintf("battlepanel-patch-v1\n%s\n%s\n%d\n%s\n", version, commit, size, strings.ToLower(shaHex)))
}

// VerifyPatchSignature 校验 Ed25519 签名与公钥一致性。
func VerifyPatchSignature(version, commit string, size int64, shaHex, sigB64, pubB64, trustedPubB64 string) error {
	pubToUse := strings.TrimSpace(trustedPubB64)
	if pubToUse == "" {
		pubToUse = strings.TrimSpace(pubB64)
	}
	if pubToUse == "" {
		return errors.New("缺少 Ed25519 公钥")
	}
	if trustedPubB64 != "" && pubB64 != "" && strings.TrimSpace(trustedPubB64) != strings.TrimSpace(pubB64) {
		return errors.New("补丁公钥与内置受信任公钥不匹配")
	}
	pubBytes, err := base64.StdEncoding.DecodeString(pubToUse)
	if err != nil || len(pubBytes) != ed25519.PublicKeySize {
		return errors.New("Ed25519 公钥格式无效")
	}
	sigBytes, err := base64.StdEncoding.DecodeString(strings.TrimSpace(sigB64))
	if err != nil || len(sigBytes) != ed25519.SignatureSize {
		return errors.New("Ed25519 签名格式无效")
	}
	payload := CanonicalPatchPayload(version, commit, size, shaHex)
	if !ed25519.Verify(ed25519.PublicKey(pubBytes), payload, sigBytes) {
		return errors.New("Ed25519 签名校验失败：补丁可能已被篡改")
	}
	return nil
}

// ComputeFileSHA256 计算文件字节大小与 SHA256 小写十六进制摘要。
func ComputeFileSHA256(path string) (int64, string, error) {
	f, err := os.Open(path)
	if err != nil {
		return 0, "", err
	}
	defer f.Close()
	h := sha256.New()
	n, err := io.Copy(h, f)
	if err != nil {
		return 0, "", err
	}
	return n, hex.EncodeToString(h.Sum(nil)), nil
}

// FetchLatestManifest 多源并发竞速获取 version.json（零 api.github.com，复用系统代理）。
func FetchLatestManifest(ctx context.Context, sources []string) (*VersionManifest, string, error) {
	var cleanSources []string
	for _, s := range sources {
		s = strings.TrimSpace(s)
		if s != "" && !strings.Contains(s, "api.github.com") {
			cleanSources = append(cleanSources, s)
		}
	}
	if len(cleanSources) == 0 {
		return nil, "", errors.New("未配置有效的热更新源")
	}

	cctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()

	type res struct {
		m   *VersionManifest
		src string
		err error
	}
	ch := make(chan res, len(cleanSources))
	client := &http.Client{
		Timeout: 8 * time.Second,
		Transport: &http.Transport{
			Proxy: http.ProxyFromEnvironment,
		},
	}

	var wg sync.WaitGroup
	for _, u := range cleanSources {
		wg.Add(1)
		go func(urlStr string) {
			defer wg.Done()
			req, err := http.NewRequestWithContext(cctx, http.MethodGet, urlStr, nil)
			if err != nil {
				ch <- res{err: err, src: urlStr}
				return
			}
			req.Header.Set("User-Agent", "BattlePanel-Desktop/2.0")
			req.Header.Set("Cache-Control", "no-cache")
			resp, err := client.Do(req)
			if err != nil {
				ch <- res{err: err, src: urlStr}
				return
			}
			defer resp.Body.Close()
			if resp.StatusCode != http.StatusOK {
				ch <- res{err: fmt.Errorf("HTTP %d", resp.StatusCode), src: urlStr}
				return
			}
			body, err := io.ReadAll(io.LimitReader(resp.Body, 512*1024))
			if err != nil {
				ch <- res{err: err, src: urlStr}
				return
			}
			var vm VersionManifest
			if err := json.Unmarshal(body, &vm); err != nil {
				ch <- res{err: err, src: urlStr}
				return
			}
			if vm.Version == "" || vm.SHA256 == "" {
				ch <- res{err: errors.New("manifest 缺少必要字段"), src: urlStr}
				return
			}
			ch <- res{m: &vm, src: urlStr}
		}(u)
	}

	go func() {
		wg.Wait()
		close(ch)
	}()

	var lastErr error
	for r := range ch {
		if r.err == nil && r.m != nil {
			cancel()
			return r.m, r.src, nil
		}
		lastErr = r.err
	}
	if lastErr == nil {
		lastErr = errors.New("所有更新源均超时")
	}
	return nil, "", lastErr
}

// ExtractPatchZipSafe 安全解压补丁 zip 到目标目录（防御 ZipSlip 路径穿越）。
func ExtractPatchZipSafe(zipPath, destDir string) error {
	r, err := zip.OpenReader(zipPath)
	if err != nil {
		return err
	}
	defer r.Close()

	if err := os.MkdirAll(destDir, 0o755); err != nil {
		return err
	}
	cleanDest := filepath.Clean(destDir) + string(os.PathSeparator)

	for _, f := range r.File {
		name := strings.ReplaceAll(f.Name, "\\", "/")
		// 跳过可能位于顶层的单层冗余前缀或危险路径
		target := filepath.Join(destDir, filepath.FromSlash(name))
		cleanTarget := filepath.Clean(target)
		if !strings.HasPrefix(cleanTarget+string(os.PathSeparator), cleanDest) && cleanTarget != filepath.Clean(destDir) {
			return fmt.Errorf("检测到非法压缩包路径穿越: %s", f.Name)
		}
		if f.FileInfo().IsDir() {
			if err := os.MkdirAll(cleanTarget, 0o755); err != nil {
				return err
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(cleanTarget), 0o755); err != nil {
			return err
		}
		rc, err := f.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(cleanTarget, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o644)
		if err != nil {
			rc.Close()
			return err
		}
		_, copyErr := io.Copy(out, rc)
		rc.Close()
		closeErr := out.Close()
		if copyErr != nil {
			return copyErr
		}
		if closeErr != nil {
			return closeErr
		}
	}
	return nil
}

func renameWithRetry(src, dst string) error {
	var lastErr error
	for i := 0; i < 12; i++ {
		if err := os.Rename(src, dst); err == nil {
			return nil
		} else {
			lastErr = err
		}
		time.Sleep(150 * time.Millisecond)
	}
	return lastErr
}

// ApplyPatchAtomic 执行原子替换 app/ -> state/app.prev/，再调用 healthCheckFn 验证（10s 内不通过则自动秒回滚）。
func ApplyPatchAtomic(
	root string,
	zipPath string,
	manifest *VersionManifest,
	trustedPubKey string,
	allowUnsigned bool,
	stopBackend func(),
	startAndCheck func(timeout time.Duration) error,
) error {
	if cfg, err := LoadLauncherConfig(root); err == nil && strings.TrimSpace(cfg.AppDir) != "" {
		return errors.New("当前已直连本地源码目录 (app_dir)，跳过热更新覆盖以保护本地代码")
	}
	// 1. 校验 SHA256 与签名（如果提供了 manifest）
	size, shaHex, err := ComputeFileSHA256(zipPath)
	if err != nil {
		return fmt.Errorf("读取补丁失败: %w", err)
	}
	if manifest != nil {
		if !strings.EqualFold(shaHex, manifest.SHA256) {
			return fmt.Errorf("补丁 SHA256 校验失败（期望 %s，实际 %s）", manifest.SHA256, shaHex)
		}
		if manifest.Size > 0 && size != manifest.Size {
			return fmt.Errorf("补丁大小不一致（期望 %d，实际 %d）", manifest.Size, size)
		}
		if !manifest.Unsigned {
			if err := VerifyPatchSignature(manifest.Version, manifest.Commit, size, shaHex, manifest.Signature, manifest.PublicKey, trustedPubKey); err != nil {
				return err
			}
		} else if !allowUnsigned {
			return errors.New("拒绝安装未签名的热更新包（如需本地测试请在配置中开启 allow_unsigned_local）")
		}
	}

	// 2. 先解压到临时暂存目录 state/app.staging
	stageDir := filepath.Join(root, "state", "app.staging")
	_ = os.RemoveAll(stageDir)
	if err := ExtractPatchZipSafe(zipPath, stageDir); err != nil {
		_ = os.RemoveAll(stageDir)
		return fmt.Errorf("解压补丁失败: %w", err)
	}
	// 校验补丁结构完整性（必须包含 app/core/main.py）
	if !fileExistsNonEmpty(filepath.Join(stageDir, "app", "core", "main.py")) {
		_ = os.RemoveAll(stageDir)
		return errors.New("补丁包结构不完整（缺少 app/core/main.py），已中止更新")
	}

	// 3. 停止受管 Python，避免文件句柄占用
	if stopBackend != nil {
		stopBackend()
	}

	appDir := filepath.Join(root, "app")
	prevDir := filepath.Join(root, "state", "app.prev")
	prevBackupTmp := filepath.Join(root, "state", "app.prev.old")
	_ = os.RemoveAll(prevBackupTmp)

	if dirExists(prevDir) {
		_ = renameWithRetry(prevDir, prevBackupTmp)
	}
	hadOldApp := dirExists(appDir)
	if hadOldApp {
		if err := renameWithRetry(appDir, prevDir); err != nil {
			_ = os.RemoveAll(stageDir)
			return fmt.Errorf("备份当前 app/ 到 state/app.prev/ 失败: %w", err)
		}
	}

	if err := renameWithRetry(stageDir, appDir); err != nil {
		// 立即恢复
		if hadOldApp {
			_ = renameWithRetry(prevDir, appDir)
		}
		return fmt.Errorf("切换新版本 app/ 失败: %w", err)
	}

	// 4. 启动后端并做 10 秒健康检查，不通过则自动秒回滚！
	if startAndCheck != nil {
		if err := startAndCheck(10 * time.Second); err != nil {
			if stopBackend != nil {
				stopBackend()
			}
			brokenDir := filepath.Join(root, "state", "app.broken")
			_ = os.RemoveAll(brokenDir)
			_ = renameWithRetry(appDir, brokenDir)
			if hadOldApp {
				_ = renameWithRetry(prevDir, appDir)
				_ = startAndCheck(10 * time.Second)
			}
			_ = os.RemoveAll(brokenDir)
			return fmt.Errorf("新版本启动健康检查失败，已自动回滚至上一版本: %w", err)
		}
	}

	_ = os.RemoveAll(prevBackupTmp)
	return nil
}

// RollbackToPrevApp 手动回退到 state/app.prev/。
func RollbackToPrevApp(root string, stopBackend func(), startAndCheck func(time.Duration) error) error {
	prevDir := filepath.Join(root, "state", "app.prev")
	appDir := filepath.Join(root, "app")
	if !dirExists(prevDir) {
		return errors.New("未找到可回退的上一版本快照（state/app.prev 不存在）")
	}
	if stopBackend != nil {
		stopBackend()
	}
	tmpCur := filepath.Join(root, "state", "app.rollback_tmp")
	_ = os.RemoveAll(tmpCur)
	if dirExists(appDir) {
		if err := renameWithRetry(appDir, tmpCur); err != nil {
			return err
		}
	}
	if err := renameWithRetry(prevDir, appDir); err != nil {
		if dirExists(tmpCur) {
			_ = renameWithRetry(tmpCur, appDir)
		}
		return err
	}
	if dirExists(tmpCur) {
		_ = renameWithRetry(tmpCur, prevDir)
	}
	if startAndCheck != nil {
		return startAndCheck(10 * time.Second)
	}
	return nil
}

// DownloadToTempFile 下载更新包到 state/downloads/ 临时文件。
func DownloadToTempFile(ctx context.Context, urlStr, root string) (string, error) {
	dlDir := filepath.Join(root, "state", "downloads")
	if err := os.MkdirAll(dlDir, 0o755); err != nil {
		return "", err
	}
	outPath := filepath.Join(dlDir, fmt.Sprintf("patch_%d.zip", time.Now().UnixNano()))
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, urlStr, nil)
	if err != nil {
		return "", err
	}
	req.Header.Set("User-Agent", "BattlePanel-Desktop/2.0")
	client := &http.Client{
		Timeout: 120 * time.Second,
		Transport: &http.Transport{
			Proxy: http.ProxyFromEnvironment,
		},
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("下载补丁失败: HTTP %d", resp.StatusCode)
	}
	f, err := os.Create(outPath)
	if err != nil {
		return "", err
	}
	if _, err := io.Copy(f, resp.Body); err != nil {
		f.Close()
		_ = os.Remove(outPath)
		return "", err
	}
	if err := f.Close(); err != nil {
		_ = os.Remove(outPath)
		return "", err
	}
	return outPath, nil
}

// CleanupOldSelfBinary 启动时清理上次自替换遗留的 BattlePanel.old.exe。
func CleanupOldSelfBinary(root string) {
	_ = os.Remove(filepath.Join(root, "BattlePanel.old.exe"))
}
