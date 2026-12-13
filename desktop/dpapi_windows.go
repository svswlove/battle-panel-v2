// 职责：同花顺扶摇 API Key 的 Windows DPAPI 加密落盘（state/secrets.dpapi）、内存清零与连通性直连校验。
// 上游：gateway.go（/api/launcher/ths-key/*）接收前端密文输入；python_mgr.go 在拉起 daily_update.py 时内存注入 HITHINK_KEY。
// 下游：严格使用 CryptProtectData（不设 LOCAL_MACHINE，仅绑定当前 Windows 用户），整包转发他人无法解密，零明文落盘/日志。
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

var (
	crypt32DLL           = syscall.NewLazyDLL("crypt32.dll")
	procCryptProtectData = crypt32DLL.NewProc("CryptProtectData")
	procCryptUnprotect   = crypt32DLL.NewProc("CryptUnprotectData")
	procLocalFree        = kernel32DLL.NewProc("LocalFree")
)

const (
	// CRYPTPROTECT_UI_FORBIDDEN = 0x1；严禁设置 CRYPTPROTECT_LOCAL_MACHINE (0x4)
	cryptProtectUIForbidden = 0x1
	thsVerifyEndpoint       = "https://fuyao.aicubes.cn/api/a-share-index/catalog/ths-index-list?tag=industry"
)

type dataBlob struct {
	cbData uint32
	pbData *byte
}

func newDataBlob(d []byte) *dataBlob {
	if len(d) == 0 {
		return &dataBlob{}
	}
	return &dataBlob{
		cbData: uint32(len(d)),
		pbData: &d[0],
	}
}

func (b *dataBlob) toBytes() []byte {
	if b == nil || b.cbData == 0 || b.pbData == nil {
		return nil
	}
	out := make([]byte, b.cbData)
	copy(out, unsafe.Slice(b.pbData, b.cbData))
	return out
}

// DPAPIProtect 使用当前 Windows 登录用户上下文加密明文（不设 LOCAL_MACHINE）。
func DPAPIProtect(plain []byte) ([]byte, error) {
	if len(plain) == 0 {
		return nil, errors.New("empty plaintext")
	}
	inBlob := newDataBlob(plain)
	var outBlob dataBlob
	desc, _ := syscall.UTF16PtrFromString("BattlePanelV2.THSKey")
	r1, _, err := procCryptProtectData.Call(
		uintptr(unsafe.Pointer(inBlob)),
		uintptr(unsafe.Pointer(desc)),
		0,
		0,
		0,
		uintptr(cryptProtectUIForbidden),
		uintptr(unsafe.Pointer(&outBlob)),
	)
	if r1 == 0 {
		return nil, fmt.Errorf("CryptProtectData failed: %w", err)
	}
	defer procLocalFree.Call(uintptr(unsafe.Pointer(outBlob.pbData)))
	return outBlob.toBytes(), nil
}

// DPAPIUnprotect 解密当前 Windows 用户加密的密文。
func DPAPIUnprotect(cipher []byte) ([]byte, error) {
	if len(cipher) == 0 {
		return nil, errors.New("empty ciphertext")
	}
	inBlob := newDataBlob(cipher)
	var outBlob dataBlob
	r1, _, err := procCryptUnprotect.Call(
		uintptr(unsafe.Pointer(inBlob)),
		0,
		0,
		0,
		0,
		uintptr(cryptProtectUIForbidden),
		uintptr(unsafe.Pointer(&outBlob)),
	)
	if r1 == 0 {
		return nil, fmt.Errorf("CryptUnprotectData failed: %w", err)
	}
	defer procLocalFree.Call(uintptr(unsafe.Pointer(outBlob.pbData)))
	return outBlob.toBytes(), nil
}

// ZeroBytes 立即覆写清零敏感内存缓冲。
func ZeroBytes(b []byte) {
	for i := range b {
		b[i] = 0
	}
}

type secretPayload struct {
	THSKey string `json:"ths_key"`
}

func SecretsFilePath(root string) string {
	return filepath.Join(root, "state", "secrets.dpapi")
}

// SaveTHSKey 将同花顺 API Key 经 DPAPI 加密保存到 state/secrets.dpapi。
func SaveTHSKey(root string, key string) error {
	clean := strings.TrimSpace(key)
	if clean == "" {
		return errors.New("API Key 不能为空")
	}
	raw, err := json.Marshal(secretPayload{THSKey: clean})
	if err != nil {
		return err
	}
	defer ZeroBytes(raw)
	cipher, err := DPAPIProtect(raw)
	if err != nil {
		return err
	}
	path := SecretsFilePath(root)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, cipher, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

// LoadTHSKeyBytes 解密并返回 Key 字节切片；调用方使用完毕后必须立即调用 ZeroBytes。
func LoadTHSKeyBytes(root string) ([]byte, error) {
	path := SecretsFilePath(root)
	cipher, err := os.ReadFile(path)
	if err != nil {
		return nil, err
	}
	plain, err := DPAPIUnprotect(cipher)
	if err != nil {
		return nil, err
	}
	defer ZeroBytes(plain)
	var p secretPayload
	if err := json.Unmarshal(plain, &p); err != nil {
		return nil, err
	}
	k := strings.TrimSpace(p.THSKey)
	if k == "" {
		return nil, os.ErrNotExist
	}
	return []byte(k), nil
}

func HasTHSKey(root string) bool {
	b, err := LoadTHSKeyBytes(root)
	if err != nil {
		return false
	}
	defer ZeroBytes(b)
	return len(b) > 0
}

func ClearTHSKey(root string) error {
	path := SecretsFilePath(root)
	if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
		return err
	}
	return nil
}

// THSVerifyResult 表示同花顺扶摇 API 连通性校验结果（绝不含 Key 明文）。
type THSVerifyResult struct {
	OK         bool   `json:"ok"`
	StatusCode int    `json:"status_code"`
	StateEnum  string `json:"state_enum"` // CONFIGURED(200) | INVALID(401) | TIMEOUT | ERROR | NOT_SET
	Message    string `json:"message"`
	LatencyMs  int64  `json:"latency_ms"`
}

// VerifyTHSKey 直连同花顺扶摇行业指数列表接口校验 Key 有效性（5s 超时，复用系统代理）。
func VerifyTHSKey(ctx context.Context, apiKey string) THSVerifyResult {
	return verifyTHSKeyWithEndpoint(ctx, apiKey, thsVerifyEndpoint)
}

func verifyTHSKeyWithEndpoint(ctx context.Context, apiKey string, endpoint string) THSVerifyResult {
	clean := strings.TrimSpace(apiKey)
	if clean == "" {
		return THSVerifyResult{
			OK:        false,
			StateEnum: "NOT_SET",
			Message:   "未填写同花顺扶摇 API Key",
		}
	}
	cctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()

	req, err := http.NewRequestWithContext(cctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return THSVerifyResult{OK: false, StateEnum: "ERROR", Message: "构造验证请求失败"}
	}
	// 同花顺扶摇接口只认单一头 X-api-key（同时带 Authorization 会返回 code=2003 Ambiguous authentication）
	req.Header.Set("X-api-key", clean)
	req.Header.Set("User-Agent", "BattlePanel-Desktop/2.0")
	req.Header.Set("Accept", "application/json")

	client := &http.Client{
		Timeout: 5 * time.Second,
		Transport: &http.Transport{
			Proxy: http.ProxyFromEnvironment,
		},
	}
	start := time.Now()
	resp, err := client.Do(req)
	latency := time.Since(start).Milliseconds()
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || strings.Contains(strings.ToLower(err.Error()), "timeout") {
			return THSVerifyResult{
				OK:        false,
				StateEnum: "TIMEOUT",
				Message:   "连接同花顺扶摇平台超时（5 秒），请检查网络或代理设置后重试",
				LatencyMs: latency,
			}
		}
		return THSVerifyResult{
			OK:        false,
			StateEnum: "ERROR",
			Message:   "网络请求失败，请检查网络连接",
			LatencyMs: latency,
		}
	}
	defer resp.Body.Close()

	switch {
	case resp.StatusCode == http.StatusOK:
		body, readErr := io.ReadAll(io.LimitReader(resp.Body, 64*1024))
		if readErr != nil {
			return THSVerifyResult{
				OK:         false,
				StatusCode: resp.StatusCode,
				StateEnum:  "ERROR",
				Message:    "读取同花顺扶摇响应失败",
				LatencyMs:  latency,
			}
		}
		var envelope struct {
			Code    *int   `json:"code"`
			Message string `json:"message"`
		}
		if err := json.Unmarshal(body, &envelope); err != nil || envelope.Code == nil {
			return THSVerifyResult{
				OK:         false,
				StatusCode: resp.StatusCode,
				StateEnum:  "ERROR",
				Message:    "同花顺扶摇接口返回非预期格式，请稍后重试",
				LatencyMs:  latency,
			}
		}
		if *envelope.Code == 0 {
			return THSVerifyResult{
				OK:         true,
				StatusCode: resp.StatusCode,
				StateEnum:  "CONFIGURED(200)",
				Message:    fmt.Sprintf("同花顺扶摇 API 连通性验证通过（%dms）", latency),
				LatencyMs:  latency,
			}
		}
		return THSVerifyResult{
			OK:         false,
			StatusCode: http.StatusUnauthorized,
			StateEnum:  "INVALID(401)",
			Message:    fmt.Sprintf("API Key 无效或无权限（code=%d），请前往 fuyao.aicubes.cn 核对后重试", *envelope.Code),
			LatencyMs:  latency,
		}
	case resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden:
		return THSVerifyResult{
			OK:         false,
			StatusCode: resp.StatusCode,
			StateEnum:  "INVALID(401)",
			Message:    fmt.Sprintf("API Key 无效或已过期（HTTP %d），请前往 fuyao.aicubes.cn 重新复制", resp.StatusCode),
			LatencyMs:  latency,
		}
	default:
		return THSVerifyResult{
			OK:         false,
			StatusCode: resp.StatusCode,
			StateEnum:  fmt.Sprintf("ERROR(%d)", resp.StatusCode),
			Message:    fmt.Sprintf("同花顺接口返回异常状态码 HTTP %d，请稍后重试", resp.StatusCode),
			LatencyMs:  latency,
		}
	}
}
