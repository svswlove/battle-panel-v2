// 职责：便携包目录解析、launcher.json 配置持久化、第 0 步前置体检（只读目录探针 / 路径哈希单实例互斥 / 端口顺延 / 数据健康度探测）。
// 上游：main.go 启动时调用；gateway.go 与 tray_windows.go 读写配置。
// 下游：为 python_mgr.go、updater.go、diag.go 提供统一路径与配置上下文。
package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

// LauncherConfig 保存在 <PortableRoot>/state/launcher.json。
type LauncherConfig struct {
	PythonExe          string   `json:"python_exe,omitempty"`
	AppDir             string   `json:"app_dir,omitempty"`
	Mode               string   `json:"mode"` // "", "REAL", "DEMO"
	DataDir            string   `json:"data_dir,omitempty"`
	WorkspaceDir       string   `json:"workspace_dir,omitempty"`
	BoardSourceLock    string   `json:"board_source_lock,omitempty"` // "", "ths_90", "eltdx_128"
	IdleSleepEnabled   bool     `json:"idle_sleep_enabled"`
	AutoCheckUpdate    bool     `json:"auto_check_update"`
	AutoUpdateOnStart  bool     `json:"auto_update_on_start"`
	AutoDailyUpdate    bool     `json:"auto_daily_update"`
	AutoOpenWindow     bool     `json:"auto_open_window"`
	Autostart          bool     `json:"autostart"`
	DailyUpdateTime     string   `json:"daily_update_time"` // "16:15"
	DragonUpdateTime    string   `json:"dragon_update_time,omitempty"` // "22:15"
	WeeklyBoardTime     string   `json:"weekly_board_time,omitempty"` // "20:00"
	FirstTrayTipShown   bool     `json:"first_tray_tip_shown"`
	LastDailyDate       string   `json:"last_daily_date,omitempty"`
	LastDragonDate      string   `json:"last_dragon_date,omitempty"`
	LastWeeklyBoardDate string   `json:"last_weekly_board_date,omitempty"`
	CurrentAppVersion  string   `json:"current_app_version,omitempty"`
	UpdateSources      []string `json:"update_sources,omitempty"`
	TrustedPublicKey   string   `json:"trusted_public_key,omitempty"`
	AllowUnsignedLocal bool     `json:"allow_unsigned_local,omitempty"`
}

func DefaultLauncherConfig() LauncherConfig {
	return LauncherConfig{
		Mode:             "",
		IdleSleepEnabled: false,
		AutoCheckUpdate:  true,
		AutoUpdateOnStart: false,
		AutoDailyUpdate:  true,
		AutoOpenWindow:   true,
		Autostart:        false,
		DailyUpdateTime:  "16:15",
		DragonUpdateTime: "22:15",
		WeeklyBoardTime:  "20:00",
		UpdateSources: []string{
			"https://github.com/svswlove/battle-panel-v2/releases/download/hotfix-latest/version.json",
			"https://svswlove.github.io/battle-panel-v2/hotfix/version.json",
		},
		TrustedPublicKey: "F300Q0KtiQ/a1RUNExuqKfOxeqJMyP+SUekbZxuLTZw=",
	}
}

// PortablePaths 描述绿色便携包的标准化目录布局。
type PortablePaths struct {
	Root         string // BattlePanel.exe 所在目录
	AppDir       string // <Root>/app（可高频热更新）
	RuntimeDir   string // <Root>/runtime（便携 Python）
	DataDir      string // <Root>/data（或用户选定的外部数据目录）
	WorkspaceDir string // 对应的 WS 根目录（DataDir 的父目录）
	StateDir     string // <Root>/state（配置、回滚快照、DPAPI 密文、WebView2 缓存）
	LogsDir      string // <Root>/logs
	DemoWSDir    string // <Root>/state/demo_ws
}

func ResolvePortablePaths(root string, cfg *LauncherConfig) PortablePaths {
	absRoot, err := filepath.Abs(root)
	if err != nil {
		absRoot = root
	}
	p := PortablePaths{
		Root:         absRoot,
		AppDir:       filepath.Join(absRoot, "app"),
		RuntimeDir:   filepath.Join(absRoot, "runtime"),
		DataDir:      filepath.Join(absRoot, "data"),
		WorkspaceDir: absRoot,
		StateDir:     filepath.Join(absRoot, "state"),
		LogsDir:      filepath.Join(absRoot, "logs"),
		DemoWSDir:    filepath.Join(absRoot, "state", "demo_ws"),
	}
	if cfg != nil {
		if !strings.EqualFold(cfg.Mode, "DEMO") && strings.TrimSpace(cfg.AppDir) != "" {
			ad := filepath.Clean(cfg.AppDir)
			if st, err := os.Stat(ad); err == nil && st.IsDir() {
				p.AppDir = ad
			}
		}
		if strings.EqualFold(cfg.Mode, "DEMO") {
			p.WorkspaceDir = p.DemoWSDir
			p.DataDir = filepath.Join(p.DemoWSDir, "data")
		} else if strings.TrimSpace(cfg.DataDir) != "" {
			d := filepath.Clean(cfg.DataDir)
			p.DataDir = d
			if strings.TrimSpace(cfg.WorkspaceDir) != "" {
				p.WorkspaceDir = filepath.Clean(cfg.WorkspaceDir)
			} else {
				p.WorkspaceDir = filepath.Dir(d)
			}
		}
	}
	return p
}

// IsProductionWorkspace 判断 wsDir 是否为主生产工作区（含 projects/panel-v2 或 engine），
// 与 tools/bootstrap_standalone.py::is_production_workspace 保持同口径：
// 命中时桌面端只做纯只读桌面宿主，不运行便携版 daily_update / live_collector / bootstrap，避免与主仓链路冲突。
func IsProductionWorkspace(wsDir string) bool {
	ws := strings.TrimSpace(wsDir)
	if ws == "" {
		return false
	}
	abs, err := filepath.Abs(ws)
	if err == nil {
		ws = abs
	}
	return dirExists(filepath.Join(ws, "projects", "panel-v2")) || dirExists(filepath.Join(ws, "engine"))
}

// DetectExecutableRoot 返回当前 BattlePanel.exe 所在目录。
func DetectExecutableRoot() string {
	exe, err := os.Executable()
	if err != nil {
		wd, _ := os.Getwd()
		return wd
	}
	if realExe, err := filepath.EvalSymlinks(exe); err == nil {
		exe = realExe
	}
	return filepath.Dir(exe)
}

func ConfigFilePath(root string) string {
	return filepath.Join(root, "state", "launcher.json")
}

func LoadLauncherConfig(root string) (LauncherConfig, error) {
	cfg := DefaultLauncherConfig()
	path := ConfigFilePath(root)
	b, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			return cfg, nil
		}
		return cfg, err
	}
	if err := json.Unmarshal(b, &cfg); err != nil {
		return DefaultLauncherConfig(), err
	}
	if strings.TrimSpace(cfg.DailyUpdateTime) == "" {
		cfg.DailyUpdateTime = "16:15"
	}
	if strings.TrimSpace(cfg.DragonUpdateTime) == "" {
		cfg.DragonUpdateTime = "22:15"
	}
	if strings.TrimSpace(cfg.WeeklyBoardTime) == "" {
		cfg.WeeklyBoardTime = "20:00"
	}
	if strings.TrimSpace(cfg.TrustedPublicKey) == "" {
		cfg.TrustedPublicKey = DefaultLauncherConfig().TrustedPublicKey
	}
	if strings.TrimSpace(cfg.CurrentAppVersion) == "" {
		if vb, verr := os.ReadFile(filepath.Join(root, "app", "app_version.txt")); verr == nil {
			cfg.CurrentAppVersion = strings.TrimSpace(string(vb))
		}
	}
	return cfg, nil
}

func SaveLauncherConfig(root string, cfg LauncherConfig) error {
	path := ConfigFilePath(root)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	b, err := json.MarshalIndent(cfg, "", "  ")
	if err != nil {
		return err
	}
	b = append(b, '\n')
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, b, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}

// ResolvePythonExe 优先读取 state/launcher.json 的 python_exe，否则回退 <Root>/runtime/python.exe。
func ResolvePythonExe(root string, cfg LauncherConfig) (string, error) {
	if p := strings.TrimSpace(cfg.PythonExe); p != "" {
		if !filepath.IsAbs(p) {
			p = filepath.Join(root, p)
		}
		if st, err := os.Stat(p); err == nil && !st.IsDir() {
			return p, nil
		}
		return "", fmt.Errorf("配置的 python_exe 不存在: %s", p)
	}
	embedded := filepath.Join(root, "runtime", "python.exe")
	if st, err := os.Stat(embedded); err == nil && !st.IsDir() {
		return embedded, nil
	}
	return "", fmt.Errorf("未找到便携 Python 运行时 (%s)，请确认解压完整或在 state/launcher.json 配置 python_exe", embedded)
}

// WriteProbe 检查 <Root>/state 是否可写（防止用户解压到 C:\Program Files\ 只读目录）。
func WriteProbe(root string) error {
	stateDir := filepath.Join(root, "state")
	if err := os.MkdirAll(stateDir, 0o755); err != nil {
		return fmt.Errorf("程序所在目录不可写（%v）。请勿解压到 C:\\Program Files 等系统只读目录，建议移动到桌面或 D:\\BattlePanel", err)
	}
	probe := filepath.Join(stateDir, ".write_probe")
	content := []byte(fmt.Sprintf("ok %d\n", time.Now().UnixNano()))
	if err := os.WriteFile(probe, content, 0o644); err != nil {
		return fmt.Errorf("目录写入测试失败（%v）。请将整个文件夹移动到桌面或 D 盘等非系统保护目录后再双击运行", err)
	}
	_ = os.Remove(probe)
	return nil
}

// PathHash8 计算路径稳定 8 位小写十六进制哈希，用于单实例互斥量命名。
func PathHash8(root string) string {
	norm := strings.ToLower(filepath.Clean(root))
	sum := sha256.Sum256([]byte(norm))
	return hex.EncodeToString(sum[:4])
}

var (
	kernel32DLL      = syscall.NewLazyDLL("kernel32.dll")
	procCreateMutexW = kernel32DLL.NewProc("CreateMutexW")
	procCloseHandle  = kernel32DLL.NewProc("CloseHandle")
)

const errAlreadyExists = syscall.Errno(183)

// AcquireSingleInstanceMutex 获取基于安装路径哈希的单实例互斥量。
// 若已有同路径实例在运行，返回 alreadyRunning=true。
func AcquireSingleInstanceMutex(root string) (handle syscall.Handle, alreadyRunning bool, err error) {
	name := "Local\\BattlePanelV2Launcher_" + PathHash8(root)
	ptr, err := syscall.UTF16PtrFromString(name)
	if err != nil {
		return 0, false, err
	}
	r1, _, lastErr := procCreateMutexW.Call(0, 0, uintptr(unsafe.Pointer(ptr)))
	if r1 == 0 {
		return 0, false, lastErr
	}
	if lastErr == errAlreadyExists {
		_, _, _ = procCloseHandle.Call(r1)
		return 0, true, nil
	}
	return syscall.Handle(r1), false, nil
}

func ReleaseHandle(h syscall.Handle) {
	if h != 0 {
		_, _, _ = procCloseHandle.Call(uintptr(h))
	}
}

// PickFreePort 在 [startPort, endPort] 顺延挑选可用本地 TCP 端口。
func PickFreePort(startPort, endPort int) (int, error) {
	for p := startPort; p <= endPort; p++ {
		ln, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", p))
		if err == nil {
			_ = ln.Close()
			return p, nil
		}
	}
	return 0, fmt.Errorf("端口 %d..%d 均被占用", startPort, endPort)
}

// PickEphemeralPort 挑选一个仅供内部反代使用的本地临时空闲端口。
func PickEphemeralPort() (int, error) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return 0, err
	}
	defer ln.Close()
	addr := ln.Addr().(*net.TCPAddr)
	return addr.Port, nil
}

func WriteRuntimePort(root string, port int) error {
	p := filepath.Join(root, "state", "runtime_port.txt")
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return err
	}
	return os.WriteFile(p, []byte(strconv.Itoa(port)+"\n"), 0o644)
}

func ReadRuntimePort(root string) int {
	b, err := os.ReadFile(filepath.Join(root, "state", "runtime_port.txt"))
	if err != nil {
		return 0
	}
	n, _ := strconv.Atoi(strings.TrimSpace(string(b)))
	return n
}

// DataHealth 描述当前数据包健康状态（用于首次启动 3 态判定）。
type DataHealth struct {
	State          string   `json:"state"` // "missing" | "incomplete" | "healthy"
	Mode           string   `json:"mode"`  // "DEMO" | "REAL" | "UNCONFIGURED"
	HasDataDir     bool     `json:"has_data_dir"`
	HasAMVBoard    bool     `json:"has_amv_board"`
	HasTrackPool   bool     `json:"has_track_pool"`
	HasTHSBoard    bool     `json:"has_ths_board"`
	HasPanelDir    bool     `json:"has_panel_dir"`
	MissingItems   []string `json:"missing_items"`
	LatestTradeDay string   `json:"latest_trade_day"`
}

func fileExistsNonEmpty(path string) bool {
	st, err := os.Stat(path)
	return err == nil && !st.IsDir() && st.Size() > 0
}

func dirExists(path string) bool {
	st, err := os.Stat(path)
	return err == nil && st.IsDir()
}

// DetectDataHealth 探测当前配置的数据目录是否就绪。
func DetectDataHealth(paths PortablePaths, cfg LauncherConfig) DataHealth {
	h := DataHealth{
		Mode: cfg.Mode,
	}
	if h.Mode == "" {
		if dirExists(paths.DataDir) {
			h.Mode = "REAL"
		} else {
			h.Mode = "UNCONFIGURED"
		}
	}
	h.HasDataDir = dirExists(paths.DataDir)
	if !h.HasDataDir {
		h.State = "missing"
		h.MissingItems = []string{"data/"}
		return h
	}

	h.HasAMVBoard = fileExistsNonEmpty(filepath.Join(paths.DataDir, "amv_board.db"))
	h.HasTrackPool = fileExistsNonEmpty(filepath.Join(paths.DataDir, "track_pool.db"))
	h.HasTHSBoard = fileExistsNonEmpty(filepath.Join(paths.DataDir, "ths_board.db"))
	h.HasPanelDir = dirExists(filepath.Join(paths.DataDir, "panel"))

	if !h.HasAMVBoard {
		h.MissingItems = append(h.MissingItems, "amv_board.db")
	}
	if !h.HasTrackPool {
		h.MissingItems = append(h.MissingItems, "track_pool.db")
	}
	if !h.HasPanelDir {
		h.MissingItems = append(h.MissingItems, "panel/")
	}

	// 读取最新交易日（优先 review_six_cells_latest.json 或 amv_regime_latest.json）
	h.LatestTradeDay = detectLatestTradeDay(filepath.Join(paths.DataDir, "panel"))

	if len(h.MissingItems) == 0 {
		h.State = "healthy"
	} else {
		h.State = "incomplete"
	}
	return h
}

func detectLatestTradeDay(panelDir string) string {
	candidates := []string{
		filepath.Join(panelDir, "amv_regime_latest.json"),
		filepath.Join(panelDir, "dashboard.json"),
		filepath.Join(panelDir, "review_six_cells_latest.json"),
	}
	for _, p := range candidates {
		b, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		var obj map[string]any
		if err := json.Unmarshal(b, &obj); err != nil {
			continue
		}
		for _, k := range []string{"trade_date", "date", "asof_date"} {
			if s, ok := obj[k].(string); ok && len(s) >= 8 {
				return s[:minInt(len(s), 10)]
			}
		}
		if meta, ok := obj["meta"].(map[string]any); ok {
			if s, ok := meta["trade_date"].(string); ok && len(s) >= 8 {
				return s[:minInt(len(s), 10)]
			}
		}
	}
	return ""
}

// HasCoreMarketDB 判断指定 data/ 目录是否至少包含 amv_board.db，或同时包含可离线合成它的 ths_board.db + track_pool.db。
func HasCoreMarketDB(dataDir string) bool {
	if fileExistsNonEmpty(filepath.Join(dataDir, "amv_board.db")) {
		return true
	}
	return fileExistsNonEmpty(filepath.Join(dataDir, "ths_board.db")) &&
		fileExistsNonEmpty(filepath.Join(dataDir, "track_pool.db"))
}

// ReadyForPanel 判断当前数据包是否具备进入 /v2/ 主面板的最低核心库条件。
func (h DataHealth) ReadyForPanel() bool {
	return h.HasDataDir && (h.HasAMVBoard || (h.HasTHSBoard && h.HasTrackPool))
}

// ResolveSelectedDataDir 智能识别用户选中的目录：既支持直接选 data/ 目录，也支持选含 data/ 子目录的 WS 根目录。
// 严格要求目标 data/ 内存在核心行情库（amv_board.db，或 ths_board.db + track_pool.db），拒绝绑定空目录。
func ResolveSelectedDataDir(picked string) (wsDir string, dataDir string, ok bool) {
	p := filepath.Clean(strings.TrimSpace(picked))
	if p == "" || !dirExists(p) {
		return "", "", false
	}
	// 如果选中的是包含 data/ 子目录的 WS 根目录，且 data/ 内有核心库
	subData := filepath.Join(p, "data")
	if dirExists(subData) && HasCoreMarketDB(subData) {
		return p, subData, true
	}
	// 如果选中的本身就是包含核心库的 data/ 目录
	if HasCoreMarketDB(p) {
		return filepath.Dir(p), p, true
	}
	return "", "", false
}

func minInt(a, b int) int {
	if a < b {
		return a
	}
	return b
}
