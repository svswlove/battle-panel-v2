// 职责：托盘悬停 Tooltip 63 字符安全截断、一键脱敏排障卡生成、Windows 剪贴板写入与 HKCU 开机自启注册表管理。
// 上游：tray_windows.go、gateway.go（/api/launcher/status?diag=1）、main.go（--selfcheck）。
// 下游：严格保证排障卡零本机路径、零用户名、零实盘持仓、零同花顺 API Key 明文。
package main

import (
	"fmt"
	"os"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unicode/utf16"
	"unsafe"

	"golang.org/x/sys/windows/registry"
)

const (
	// Windows NOTIFYICONDATAW.szTip 最多 128 wchar，保守控制 ≤63 字符（预留 NUL 终止符，兼容旧壳）。
	MaxTooltipChars = 63
	autostartRegKey = `Software\Microsoft\Windows\CurrentVersion\Run`
	autostartVal    = "BattlePanelV2"
)

// FormatTrayTooltip 按运行状态/端口/模式/最新交易日生成悬停提示，并严格截断至 ≤63 字符。
func FormatTrayTooltip(stateLabel string, port int, mode string, latestDay string) string {
	if strings.TrimSpace(mode) == "" {
		mode = "INIT"
	}
	if strings.TrimSpace(stateLabel) == "" {
		stateLabel = "就绪"
	}
	var sb strings.Builder
	sb.WriteString("作战面板 · ")
	sb.WriteString(stateLabel)
	if port > 0 {
		sb.WriteString(fmt.Sprintf(" :%d", port))
	}
	sb.WriteString(" [")
	sb.WriteString(strings.ToUpper(mode))
	sb.WriteString("]")
	if latestDay != "" {
		sb.WriteString(" ")
		sb.WriteString(latestDay)
	}
	return TruncateTooltip(sb.String(), MaxTooltipChars)
}

// TruncateTooltip 按 Unicode rune 长度安全截断至 maxRunes（超长时末尾加 "…"）。
func TruncateTooltip(s string, maxRunes int) string {
	if maxRunes <= 0 {
		return ""
	}
	r := []rune(strings.ReplaceAll(strings.ReplaceAll(s, "\r", " "), "\n", " "))
	if len(r) <= maxRunes {
		return string(r)
	}
	if maxRunes == 1 {
		return "…"
	}
	return string(r[:maxRunes-1]) + "…"
}

// DiagSnapshot 汇总运行态脱敏指标（禁止包含任何绝对路径、用户名、持仓、Key 明文）。
type DiagSnapshot struct {
	LauncherVersion string   `json:"launcher_version"`
	AppVersion      string   `json:"app_version"`
	OS              string   `json:"os"`
	Arch            string   `json:"arch"`
	GatewayPort     int      `json:"gateway_port"`
	Mode            string   `json:"mode"`
	BackendState    string   `json:"backend_state"` // running | sleeping | starting | stopped | error
	DataState       string   `json:"data_state"`    // healthy | incomplete | missing
	MissingItems    []string `json:"missing_items"`
	LatestTradeDay  string   `json:"latest_trade_day"`
	BoardLock       string   `json:"board_lock"` // ths_90 | eltdx_128 | none
	THSKeyEnum      string   `json:"ths_key"`    // CONFIGURED(200) | INVALID(401) | NOT_SET | CONFIGURED
	IdleSleep       bool     `json:"idle_sleep"`
	AutoDaily       bool     `json:"auto_daily"`
	WebViewOpen     bool     `json:"webview_open"`
	WriteProbeOK    bool     `json:"write_probe_ok"`
	PythonOK        bool     `json:"python_ok"`
	TimestampUTC    string   `json:"timestamp_utc"`
}

// BuildSanitizedDiagCard 生成发给群里排障的纯文本脱敏摘要卡片。
func BuildSanitizedDiagCard(d DiagSnapshot) string {
	appVer := d.AppVersion
	if appVer == "" {
		appVer = "local"
	}
	tradeDay := d.LatestTradeDay
	if tradeDay == "" {
		tradeDay = "N/A"
	}
	boardLock := d.BoardLock
	if boardLock == "" {
		boardLock = "none"
	}
	thsEnum := d.THSKeyEnum
	if thsEnum == "" {
		thsEnum = "NOT_SET"
	}
	missing := "NONE"
	if len(d.MissingItems) > 0 {
		missing = strings.Join(d.MissingItems, ",")
	}
	ts := d.TimestampUTC
	if ts == "" {
		ts = time.Now().UTC().Format(time.RFC3339)
	}
	lines := []string{
		"=== BattlePanel v2 脱敏排障卡 ===",
		fmt.Sprintf("VER=%s | APP=%s | OS=%s/%s", d.LauncherVersion, appVer, d.OS, d.Arch),
		fmt.Sprintf("PORT=%d | MODE=%s | BACKEND=%s | WEBVIEW=%v", d.GatewayPort, d.Mode, d.BackendState, d.WebViewOpen),
		fmt.Sprintf("DATA=%s | MISSING=%s | TRADE_DAY=%s", d.DataState, missing, tradeDay),
		fmt.Sprintf("BOARD_LOCK=%s | THS_KEY=%s", boardLock, thsEnum),
		fmt.Sprintf("WRITE_OK=%v | PY_OK=%v | IDLE_SLEEP=%v | AUTO_DAILY=%v", d.WriteProbeOK, d.PythonOK, d.IdleSleep, d.AutoDaily),
		fmt.Sprintf("TS=%s", ts),
		"（本卡片已自动脱敏：不含本机路径、用户名、实盘持仓及任何 API Key 明文）",
	}
	return strings.Join(lines, "\n")
}

// SetAutostart 写入或删除当前用户 HKCU\...\Run 下的开机自启项（带双引号路径 + --autostart）。
func SetAutostart(enabled bool) error {
	k, _, err := registry.CreateKey(registry.CURRENT_USER, autostartRegKey, registry.SET_VALUE)
	if err != nil {
		return err
	}
	defer k.Close()

	if !enabled {
		err := k.DeleteValue(autostartVal)
		if err == registry.ErrNotExist {
			return nil
		}
		return err
	}
	exe, err := os.Executable()
	if err != nil {
		return err
	}
	cmd := fmt.Sprintf("\"%s\" --autostart", exe)
	return k.SetStringValue(autostartVal, cmd)
}

// GetAutostart 查询当前是否已开启 HKCU 开机自启。
func GetAutostart() bool {
	k, err := registry.OpenKey(registry.CURRENT_USER, autostartRegKey, registry.QUERY_VALUE)
	if err != nil {
		return false
	}
	defer k.Close()
	val, _, err := k.GetStringValue(autostartVal)
	return err == nil && strings.TrimSpace(val) != ""
}

// CopyTextToClipboard 使用 Win32 API 将 UTF-16 文本写入系统剪贴板。
var (
	user32DLL             = syscall.NewLazyDLL("user32.dll")
	procOpenClipboard     = user32DLL.NewProc("OpenClipboard")
	procCloseClipboard    = user32DLL.NewProc("CloseClipboard")
	procEmptyClipboard    = user32DLL.NewProc("EmptyClipboard")
	procSetClipboardData  = user32DLL.NewProc("SetClipboardData")
	procGlobalAlloc       = kernel32DLL.NewProc("GlobalAlloc")
	procGlobalLock        = kernel32DLL.NewProc("GlobalLock")
	procGlobalUnlock      = kernel32DLL.NewProc("GlobalUnlock")
	procGlobalFree        = kernel32DLL.NewProc("GlobalFree")
)

const (
	cfUnicodeText = 13
	gmemMoveable  = 0x0002
)

func CopyTextToClipboard(text string) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	r, _, err := procOpenClipboard.Call(0)
	if r == 0 {
		return fmt.Errorf("OpenClipboard failed: %w", err)
	}
	defer procCloseClipboard.Call()

	_, _, _ = procEmptyClipboard.Call()

	u16 := utf16.Encode([]rune(text))
	u16 = append(u16, 0)
	byteLen := uintptr(len(u16) * 2)

	hMem, _, err := procGlobalAlloc.Call(gmemMoveable, byteLen)
	if hMem == 0 {
		return fmt.Errorf("GlobalAlloc failed: %w", err)
	}
	ptr, _, err := procGlobalLock.Call(hMem)
	if ptr == 0 {
		_, _, _ = procGlobalFree.Call(hMem)
		return fmt.Errorf("GlobalLock failed: %w", err)
	}
	dst := unsafe.Slice((*uint16)(unsafe.Pointer(ptr)), len(u16))
	copy(dst, u16)
	_, _, _ = procGlobalUnlock.Call(hMem)

	res, _, err := procSetClipboardData.Call(cfUnicodeText, hMem)
	if res == 0 {
		_, _, _ = procGlobalFree.Call(hMem)
		return fmt.Errorf("SetClipboardData failed: %w", err)
	}
	return nil
}
