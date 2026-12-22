// 职责：受管 Python 进程监管（uvicorn 启停、健康检查、seed_demo、daily_update 19 步进度、内存级 HITHINK_KEY 注入、闲时自动休眠与 16:15 盘后日更调度）。
// 上游：main.go 初始化，gateway.go / tray_windows.go 触发唤醒、重启、DEMO 构建、--init 与日更。
// 下游：全部子进程绑定 Windows Job Object + CREATE_NO_WINDOW，严格注入 UTF-8 与 PANEL_V2_* 隔离环境变量。
// 并发锁约定：
//   - cfgMu 仅护 Config/Paths/thsLastEnum/回调（毫秒内释放，绝不做磁盘/进程/网络 IO）
//   - stateMu 仅护 state/lastError/BackendPort（纳秒级读取，绝不嵌套调用 cfgMu/procMu）
//   - procMu 仅护 Python 子进程句柄启停（waitBackendHealthy 在释放 procMu 后执行）
//   - lastActivityNano / activeConns 全程无锁 atomic
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// BackendState 标识受管 Python 内核状态。
type BackendState string

const (
	StateStopped  BackendState = "stopped"
	StateStarting BackendState = "starting"
	StateRunning  BackendState = "running"
	StateSleeping BackendState = "sleeping"
	StateUpdating BackendState = "updating"
	StateError    BackendState = "error"
)

// TaskProgress 跟踪 --init 或盘后日更的 19 步实时进度。
type TaskProgress struct {
	Running     bool     `json:"running"`
	Kind        string   `json:"kind"` // "init" | "daily" | "demo" | "hotfix" | ""
	CurrentStep int      `json:"current_step"`
	TotalSteps  int      `json:"total_steps"`
	StepName    string   `json:"step_name"`
	Message     string   `json:"message"`
	Error       string   `json:"error,omitempty"`
	Done        bool     `json:"done"`
	Logs        []string `json:"logs"`
}

var dailyStepKeywords = []struct {
	Key   string
	Title string
}{
	{"stock_names", "1/19 个股与 ETF 名称表"},
	{"boards", "2/19 板块骨架"},
	{"kline", "3/19 全 A 日线"},
	{"amv", "4/19 AMV 活跃市值"},
	{"mainline", "5/19 主线雷达"},
	{"sentiment", "6/19 涨停与情绪"},
	{"panic", "7/19 恐慌广度"},
	{"hcl", "8/19 HCL 高切低"},
	{"index880008", "9/19 全 A 880008"},
	{"score", "10/19 个股六维打分"},
	{"selection", "11/19 盘后选股快照"},
	{"etf_snapshot", "12/19 ETF 日度快照"},
	{"six", "13/19 六格复盘生成器"},
	{"live", "14/19 盘中指数与广度快照"},
	{"valuation", "15/19 PEG 估值雷达"},
	{"daxiao", "16/19 大霄观测快照"},
	{"news", "17/19 快讯事件库"},
	{"starter_docs", "18/19 复盘与概念首跑引导"},
	{"ops_snap", "19/19 后台状态快照"},
}

var stepLineRe = regexp.MustCompile(`(?i)\b(stock_names|boards|kline|amv|mainline|sentiment|panic|hcl|index880008|score|selection|etf_snapshot|six|live|valuation|daxiao|news|starter_docs|ops_snap)\b`)

// AppRuntime 是桌面管家的核心运行态协调器（分段锁 + 原子变量，零重入死锁）。
type AppRuntime struct {
	Root         string
	GatewayPort  int
	SessionToken string
	Job          *ProcessJob

	cfgMu          sync.RWMutex
	Config         LauncherConfig
	Paths          PortablePaths
	thsLastEnum    string
	cfgModUnixNano int64
	onStateChange  func(BackendState)
	onNotify       func(title, msg string)

	stateMu     sync.RWMutex
	state       BackendState
	lastError   string
	BackendPort int

	procMu   sync.Mutex
	pyCmd    *exec.Cmd
	pyCancel context.CancelFunc
	pyJob    *ProcessJob
	pyDone   chan struct{}

	arenaMu     sync.Mutex
	arenaCmd    *exec.Cmd
	arenaCancel context.CancelFunc
	arenaJob    *ProcessJob
	arenaDone   chan struct{}

	lastActivityNano      atomic.Int64
	activeConns           atomic.Int64
	liveRefreshBusy       atomic.Bool
	lastLiveNano          atomic.Int64
	lastDailyAttemptNano  atomic.Int64
	lastDragonAttemptNano atomic.Int64
	dragonUpdateBusy      atomic.Bool
	lastWeeklyAttemptNano atomic.Int64
	weeklyBoardBusy       atomic.Bool
	bootstrapBusy         atomic.Bool
	updateBusy            atomic.Bool // 热更/离线导入/版本回退统一单飞锁：防重入
	swapFrozen            atomic.Bool // app/ 目录原子替换冻结锁：期间禁止网关/定时器自动唤醒 Python

	auxMu      sync.Mutex
	auxSeq     uint64
	auxCancels map[uint64]context.CancelFunc
	auxWg      sync.WaitGroup

	webviewMu   sync.Mutex
	webviewCmd  *exec.Cmd
	webviewPath string

	taskMu   sync.RWMutex
	taskProg TaskProgress

	stopOnce sync.Once
	stopCh   chan struct{}
}

func NewAppRuntime(root string, gatewayPort int, token string, cfg LauncherConfig, job *ProcessJob) *AppRuntime {
	paths := ResolvePortablePaths(root, &cfg)
	thsEnum := "NOT_SET"
	if HasTHSKey(root) {
		thsEnum = "CONFIGURED"
	}
	var initMod int64
	if st, err := os.Stat(ConfigFilePath(root)); err == nil {
		initMod = st.ModTime().UnixNano()
	}
	rt := &AppRuntime{
		Root:           root,
		GatewayPort:    gatewayPort,
		SessionToken:   token,
		Config:         cfg,
		Paths:          paths,
		Job:            job,
		state:          StateStopped,
		thsLastEnum:    thsEnum,
		cfgModUnixNano: initMod,
		auxCancels:     make(map[uint64]context.CancelFunc),
		stopCh:         make(chan struct{}),
	}
	rt.lastActivityNano.Store(time.Now().UnixNano())
	return rt
}

func (r *AppRuntime) SetCallbacks(onState func(BackendState), onNotify func(title, msg string)) {
	r.cfgMu.Lock()
	r.onStateChange = onState
	r.onNotify = onNotify
	r.cfgMu.Unlock()
}

func (r *AppRuntime) setState(st BackendState, errMsg string) {
	r.stateMu.Lock()
	r.state = st
	r.lastError = errMsg
	r.stateMu.Unlock()

	r.cfgMu.RLock()
	cb := r.onStateChange
	r.cfgMu.RUnlock()
	if cb != nil {
		cb(st)
	}
}

func (r *AppRuntime) notify(title, msg string) {
	r.cfgMu.RLock()
	cb := r.onNotify
	r.cfgMu.RUnlock()
	if cb != nil {
		cb(title, msg)
	}
}

func (r *AppRuntime) State() BackendState {
	r.stateMu.RLock()
	st := r.state
	r.stateMu.RUnlock()
	return st
}

func (r *AppRuntime) GetBackendPort() int {
	r.stateMu.RLock()
	p := r.BackendPort
	r.stateMu.RUnlock()
	return p
}

func (r *AppRuntime) SetTHSLastEnum(v string) {
	r.cfgMu.Lock()
	r.thsLastEnum = v
	r.cfgMu.Unlock()
}

func (r *AppRuntime) GetTHSLastEnum() string {
	r.cfgMu.RLock()
	v := r.thsLastEnum
	r.cfgMu.RUnlock()
	return v
}

func (r *AppRuntime) TouchActivity() {
	r.lastActivityNano.Store(time.Now().UnixNano())
}

func (r *AppRuntime) UpdateConfig(fn func(*LauncherConfig)) error {
	r.cfgMu.Lock()
	fn(&r.Config)
	cfg := r.Config
	r.Paths = ResolvePortablePaths(r.Root, &cfg)
	r.cfgMu.Unlock()
	err := SaveLauncherConfig(r.Root, cfg)
	if err == nil {
		if st, statErr := os.Stat(ConfigFilePath(r.Root)); statErr == nil {
			r.cfgMu.Lock()
			r.cfgModUnixNano = st.ModTime().UnixNano()
			r.cfgMu.Unlock()
		}
	}
	return err
}

// SyncExternalConfigIfChanged 检测外部（例如用户的 AI Agent）是否更新了 state/launcher.json，
// 若检测到新绑定数据目录或模式切换，无锁读盘后原子刷新内存配置，必要时异步重启后端。
func (r *AppRuntime) SyncExternalConfigIfChanged() bool {
	if r.isTaskRunning() || r.IsBackendFrozen() {
		return false
	}
	cfgPath := ConfigFilePath(r.Root)
	st, err := os.Stat(cfgPath)
	if err != nil {
		return false
	}
	modNano := st.ModTime().UnixNano()
	r.cfgMu.RLock()
	same := modNano == r.cfgModUnixNano
	r.cfgMu.RUnlock()
	if same {
		return false
	}

	diskCfg, err := LoadLauncherConfig(r.Root)
	if err != nil {
		return false
	}

	r.cfgMu.Lock()
	changedBinding := r.Config.Mode != diskCfg.Mode ||
		r.Config.AppDir != diskCfg.AppDir ||
		r.Config.PythonExe != diskCfg.PythonExe ||
		r.Config.DataDir != diskCfg.DataDir ||
		r.Config.WorkspaceDir != diskCfg.WorkspaceDir ||
		r.Config.BoardSourceLock != diskCfg.BoardSourceLock
	r.Config.Mode = diskCfg.Mode
	r.Config.AppDir = diskCfg.AppDir
	r.Config.PythonExe = diskCfg.PythonExe
	r.Config.DataDir = diskCfg.DataDir
	r.Config.WorkspaceDir = diskCfg.WorkspaceDir
	r.Config.BoardSourceLock = diskCfg.BoardSourceLock
	r.Paths = ResolvePortablePaths(r.Root, &r.Config)
	r.cfgModUnixNano = modNano
	r.cfgMu.Unlock()

	if changedBinding && r.State() == StateRunning && !r.IsBackendFrozen() {
		go func() {
			if !r.IsBackendFrozen() {
				_ = r.RestartBackend(15 * time.Second)
			}
		}()
	}
	return changedBinding
}

func (r *AppRuntime) GetConfig() (LauncherConfig, PortablePaths) {
	r.cfgMu.RLock()
	cfg := r.Config
	paths := r.Paths
	r.cfgMu.RUnlock()
	return cfg, paths
}

// buildPythonEnv 显式接收 cfg/paths 构造受管 Python 子进程环境变量（纯函数，绝不触锁）。
func buildPythonEnv(cfg LauncherConfig, paths PortablePaths, extra map[string]string) []string {
	liveQuotes := "1"
	if strings.EqualFold(cfg.Mode, "DEMO") {
		liveQuotes = "0"
	}
	base := os.Environ()
	overrides := map[string]string{
		"PYTHONUTF8":              "1",
		"PYTHONIOENCODING":        "utf-8",
		"PYTHONPYCACHEPREFIX":     filepath.Join(paths.StateDir, "pycache"),
		"PYTHONPATH":              paths.AppDir,
		"PANEL_V2_WS":             paths.WorkspaceDir,
		"PANEL_V2_DATA_DIR":       paths.DataDir,
		"PANEL_V2_OUT_DIR":        filepath.Join(paths.DataDir, "panel_v2"),
		"PANEL_V2_PAPER_DIR":      filepath.Join(paths.DataDir, "panel_v2", "paper"),
		"PANEL_V2_LIVE_QUOTES":    liveQuotes,
		"PANEL_V2_NOTIFY_DISABLE": "1",
	}
	for k, v := range extra {
		overrides[k] = v
	}

	out := make([]string, 0, len(base)+len(overrides))
	for _, kv := range base {
		idx := strings.IndexByte(kv, '=')
		if idx <= 0 {
			continue
		}
		key := kv[:idx]
		// 不透传外部宿主可能残留的 HITHINK_KEY，除非显式通过 extra 注入
		if strings.EqualFold(key, "HITHINK_KEY") {
			continue
		}
		if _, replaced := overrides[key]; replaced {
			continue
		}
		out = append(out, kv)
	}
	for k, v := range overrides {
		out = append(out, k+"="+v)
	}
	return out
}

var errBackendFrozen = errors.New("正在执行版本热更新，暂停唤醒内核")

// pythonWorkDir 返回受管 Python 子进程的安全工作目录（state/）。
// 严禁将 cmd.Dir 设为 paths.AppDir（Windows 下进程 CWD 会持有 app/ 目录句柄，导致热更 os.Rename 报占用），
// 也避免设为 Root（Root 下存在同名 app/ 子目录，可能干扰 Python namespace package 解析）。
func pythonWorkDir(paths PortablePaths) string {
	dir := strings.TrimSpace(paths.StateDir)
	if dir == "" {
		dir = os.TempDir()
	}
	_ = os.MkdirAll(dir, 0o755)
	return dir
}

// IsBackendFrozen 判断当前是否处于 app/ 目录原子替换/回滚冻结窗口。
func (r *AppRuntime) IsBackendFrozen() bool {
	return r.swapFrozen.Load()
}

// BeginAppSwap 开启 app/ 目录替换冻结窗口，返回幂等的解冻回调。
func (r *AppRuntime) BeginAppSwap() func() {
	r.swapFrozen.Store(true)
	var once sync.Once
	return func() {
		once.Do(func() {
			r.swapFrozen.Store(false)
		})
	}
}

// StopBackendForSwap 冻结网关自唤醒、终止所有旁路 Python 短任务与受管伴侣网关，并停止受管 uvicorn 释放句柄。
func (r *AppRuntime) StopBackendForSwap() {
	r.swapFrozen.Store(true)
	r.StopArenaGateway()
	r.stopAllAuxPython(3 * time.Second)
	r.stopBackend(false, true)
}

// EnsureBackendRunningForSwap 仅供热更/离线补丁/版本回退的第 4/4 步健康检查与自动回滚调用。
func (r *AppRuntime) EnsureBackendRunningForSwap(timeout time.Duration) error {
	return r.ensureBackendRunning(timeout, true)
}

// hasBlockingDataTask 判断是否有非热更的数据重任务（init / daily / demo）正在运行。
func (r *AppRuntime) hasBlockingDataTask() bool {
	r.taskMu.RLock()
	busy := r.taskProg.Running && r.taskProg.Kind != "hotfix"
	r.taskMu.RUnlock()
	return busy
}

// runAuxPython 运行受监管的旁路短生命周期 Python 脚本（bootstrap / live_collector / dragon 等），
// 统一使用 state/ 作为工作目录并纳入 auxCancels + Job Object，确保热更前可被立即终止并等待退出。
func (r *AppRuntime) runAuxPython(timeout time.Duration, pyExe string, args []string, cfg LauncherConfig, paths PortablePaths) error {
	return r.runAuxPythonWithEnv(timeout, pyExe, args, cfg, paths, nil)
}

func (r *AppRuntime) runAuxPythonWithEnv(timeout time.Duration, pyExe string, args []string, cfg LauncherConfig, paths PortablePaths, extraEnv map[string]string) error {
	if r.IsBackendFrozen() {
		return errBackendFrozen
	}
	var (
		ctx    context.Context
		cancel context.CancelFunc
	)
	if timeout > 0 {
		ctx, cancel = context.WithTimeout(context.Background(), timeout)
	} else {
		ctx, cancel = context.WithCancel(context.Background())
	}

	r.auxMu.Lock()
	if r.IsBackendFrozen() {
		r.auxMu.Unlock()
		cancel()
		return errBackendFrozen
	}
	r.auxSeq++
	id := r.auxSeq
	if r.auxCancels == nil {
		r.auxCancels = make(map[uint64]context.CancelFunc)
	}
	r.auxCancels[id] = cancel
	r.auxWg.Add(1)
	r.auxMu.Unlock()

	defer func() {
		cancel()
		r.auxMu.Lock()
		delete(r.auxCancels, id)
		r.auxMu.Unlock()
		r.auxWg.Done()
	}()

	cmd := exec.CommandContext(ctx, pyExe, args...)
	cmd.Dir = pythonWorkDir(paths)
	cmd.Env = buildPythonEnv(cfg, paths, extraEnv)
	ApplyNoWindow(cmd)
	if err := cmd.Start(); err != nil {
		return err
	}
	auxJob, _ := NewProcessJob()
	if r.Job != nil {
		_ = r.Job.AssignPID(cmd.Process.Pid)
	}
	if auxJob != nil {
		if err := auxJob.AssignPID(cmd.Process.Pid); err != nil {
			auxJob.Close()
			auxJob = nil
		}
	}
	doneWait := make(chan struct{})
	go func() {
		select {
		case <-ctx.Done():
			if auxJob != nil {
				auxJob.Close()
			}
			if cmd.Process != nil {
				_ = cmd.Process.Kill()
			}
		case <-doneWait:
		}
	}()
	err := cmd.Wait()
	close(doneWait)
	if auxJob != nil {
		auxJob.Close()
	}
	return err
}

// stopAllAuxPython 取消并等待全部旁路 Python 短任务退出释放文件句柄。
func (r *AppRuntime) stopAllAuxPython(timeout time.Duration) {
	r.auxMu.Lock()
	cancels := make([]context.CancelFunc, 0, len(r.auxCancels))
	for _, fn := range r.auxCancels {
		if fn != nil {
			cancels = append(cancels, fn)
		}
	}
	r.auxMu.Unlock()

	for _, fn := range cancels {
		fn()
	}
	done := make(chan struct{})
	go func() {
		r.auxWg.Wait()
		close(done)
	}()
	select {
	case <-done:
	case <-time.After(timeout):
	}
}

// StartBackendAsync 异步唤醒受管 Python uvicorn 进程（45s 宽限兼容冷启 .pyc 编译；热更冻结期间自动跳过）。
func (r *AppRuntime) StartBackendAsync() {
	if r.IsBackendFrozen() {
		return
	}
	go func() {
		if r.IsBackendFrozen() {
			return
		}
		_ = r.EnsureBackendRunning(45 * time.Second)
	}()
}

// killBackendTree 终止受管 Python 及其整棵子进程树（兼容 uv venv 启动器 -> 孙进程 python.exe）。
func killBackendTree(cmd *exec.Cmd, cancel context.CancelFunc, pyJob *ProcessJob, doneCh chan struct{}) {
	if cancel != nil {
		cancel()
	}
	if pyJob != nil {
		pyJob.Close()
	}
	if cmd != nil && cmd.Process != nil {
		_ = cmd.Process.Kill()
	}
	if doneCh != nil {
		select {
		case <-doneCh:
		case <-time.After(3 * time.Second):
		}
	}
}

// EnsureBackendRunning 确保受管 Python uvicorn 正在运行且健康（全程无嵌套锁，不阻塞托盘/HTTP）。
func (r *AppRuntime) EnsureBackendRunning(timeout time.Duration) error {
	return r.ensureBackendRunning(timeout, false)
}

func (r *AppRuntime) ensureBackendRunning(timeout time.Duration, allowDuringSwap bool) error {
	r.TouchActivity()
	if !allowDuringSwap && r.IsBackendFrozen() {
		return errBackendFrozen
	}

	// 快速路径：已在运行且健康
	if r.State() == StateRunning {
		if port := r.GetBackendPort(); port > 0 && checkBackendHealth(port, 1500*time.Millisecond) == nil {
			return nil
		}
	}

	cfg, paths := r.GetConfig()

	for {
		r.procMu.Lock()
		if !allowDuringSwap && r.IsBackendFrozen() {
			r.procMu.Unlock()
			return errBackendFrozen
		}
		// 持 procMu 后再次检查状态，防止并发重入或 StateError 漏杀旧进程
		curState := r.State()
		curPort := r.GetBackendPort()
		if curState == StateStarting && r.pyCmd != nil && r.pyCmd.Process != nil && curPort > 0 {
			r.procMu.Unlock()
			return waitBackendHealthy(curPort, timeout)
		}
		if r.pyCmd != nil && r.pyCmd.Process != nil && curPort > 0 {
			r.procMu.Unlock()
			if checkBackendHealth(curPort, 1200*time.Millisecond) == nil {
				r.setState(StateRunning, "")
				return nil
			}
			// 已有后端未健康则先整树清理，再重新抢锁检查，杜绝孤儿进程堆积
			r.stopBackend(false, allowDuringSwap)
			continue
		}
		break
	}

	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		r.procMu.Unlock()
		r.setState(StateError, err.Error())
		return err
	}
	port, err := PickEphemeralPort()
	if err != nil {
		r.procMu.Unlock()
		r.setState(StateError, err.Error())
		return err
	}

	r.stateMu.Lock()
	r.BackendPort = port
	r.state = StateStarting
	r.lastError = ""
	r.stateMu.Unlock()

	_ = os.MkdirAll(paths.LogsDir, 0o755)
	_ = os.MkdirAll(filepath.Join(paths.StateDir, "pycache"), 0o755)
	logFile, _ := os.OpenFile(filepath.Join(paths.LogsDir, "backend.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)

	ctx, cancel := context.WithCancel(context.Background())
	cmd := exec.CommandContext(ctx, pyExe,
		"-X", "utf8",
		"-m", "uvicorn",
		"app.core.main:app",
		"--host", "127.0.0.1",
		"--port", fmt.Sprintf("%d", port),
		"--log-level", "warning",
	)
	cmd.Dir = pythonWorkDir(paths)
	cmd.Env = buildPythonEnv(cfg, paths, nil)
	ApplyNoWindow(cmd)
	if logFile != nil {
		cmd.Stdout = logFile
		cmd.Stderr = logFile
	}

	if err := cmd.Start(); err != nil {
		cancel()
		if logFile != nil {
			_ = logFile.Close()
		}
		r.procMu.Unlock()
		r.setState(StateError, err.Error())
		return err
	}
	pyJob, _ := NewProcessJob()
	if r.Job != nil {
		_ = r.Job.AssignPID(cmd.Process.Pid)
	}
	if pyJob != nil {
		if err := pyJob.AssignPID(cmd.Process.Pid); err != nil {
			pyJob.Close()
			pyJob = nil
		}
	}
	doneCh := make(chan struct{})
	r.pyCmd = cmd
	r.pyCancel = cancel
	r.pyJob = pyJob
	r.pyDone = doneCh
	r.procMu.Unlock()

	r.setState(StateStarting, "")

	// 与 uvicorn 启动真正并行执行纯本地底座自愈（热更替换健康检查阶段跳过，避免干扰原子回滚）
	if !allowDuringSwap {
		go r.runBootstrapOffline(cfg, paths, pyExe)
	}

	// 监控子进程退出
	go func(c *exec.Cmd, lf *os.File, pj *ProcessJob, dc chan struct{}, boundPort int) {
		_ = c.Wait()
		if lf != nil {
			_ = lf.Close()
		}
		close(dc)
		r.procMu.Lock()
		isCurrent := r.pyCmd == c
		if isCurrent {
			r.pyCmd = nil
			r.pyCancel = nil
			r.pyJob = nil
			r.pyDone = nil
		}
		r.procMu.Unlock()
		if isCurrent && pj != nil {
			pj.Close()
		}

		if isCurrent {
			r.stateMu.Lock()
			if r.BackendPort == boundPort {
				r.BackendPort = 0
			}
			st := r.state
			r.stateMu.Unlock()
			if st == StateRunning || st == StateStarting {
				r.setState(StateStopped, "")
			}
		}
	}(cmd, logFile, pyJob, doneCh, port)

	if err := waitBackendHealthy(port, timeout); err != nil {
		// 超时未就绪必须整树清理，绝不遗留孤儿 uvicorn
		var staleCmd *exec.Cmd
		var staleCancel context.CancelFunc
		var staleJob *ProcessJob
		var staleDone chan struct{}
		r.procMu.Lock()
		if r.pyCmd == cmd {
			staleCmd = r.pyCmd
			staleCancel = r.pyCancel
			staleJob = r.pyJob
			staleDone = r.pyDone
			r.pyCmd = nil
			r.pyCancel = nil
			r.pyJob = nil
			r.pyDone = nil
		}
		r.procMu.Unlock()
		r.stateMu.Lock()
		if r.BackendPort == port {
			r.BackendPort = 0
		}
		r.stateMu.Unlock()
		if staleCmd != nil {
			killBackendTree(staleCmd, staleCancel, staleJob, staleDone)
		}
		r.setState(StateError, err.Error())
		return err
	}
	r.setState(StateRunning, "")
	if !allowDuringSwap {
		go r.ensureStandaloneSnapshotsAsync()
		go r.SyncArenaGatewayOnDemand()
	}
	return nil
}

// StopBackend 优雅停止受管 Python 整棵进程树并等待退出释放目录句柄；sleeping=true 时切至休眠态图标。
func (r *AppRuntime) StopBackend(sleeping bool) {
	r.stopBackend(sleeping, false)
}

func (r *AppRuntime) stopBackend(sleeping bool, preserveUpdating bool) {
	r.procMu.Lock()
	cmd := r.pyCmd
	cancel := r.pyCancel
	pyJob := r.pyJob
	doneCh := r.pyDone
	r.pyCmd = nil
	r.pyCancel = nil
	r.pyJob = nil
	r.pyDone = nil
	r.procMu.Unlock()

	r.stateMu.Lock()
	r.BackendPort = 0
	curState := r.state
	r.stateMu.Unlock()

	killBackendTree(cmd, cancel, pyJob, doneCh)
	if preserveUpdating && curState == StateUpdating {
		return
	}
	if sleeping {
		r.setState(StateSleeping, "")
	} else {
		r.setState(StateStopped, "")
	}
}

func (r *AppRuntime) RestartBackend(timeout time.Duration) error {
	r.StopBackend(false)
	time.Sleep(250 * time.Millisecond)
	return r.EnsureBackendRunning(timeout)
}

func checkBackendHealth(port int, timeout time.Duration) error {
	if port <= 0 {
		return errors.New("backend port not assigned")
	}
	client := &http.Client{Timeout: timeout}
	for _, ep := range []string{"/api/health", "/_plugins/health"} {
		resp, err := client.Get(fmt.Sprintf("http://127.0.0.1:%d%s", port, ep))
		if err != nil {
			return err
		}
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			return fmt.Errorf("%s 返回 HTTP %d", ep, resp.StatusCode)
		}
	}
	return nil
}

func waitBackendHealthy(port int, timeout time.Duration) error {
	deadline := time.Now().Add(timeout)
	var lastErr error
	for time.Now().Before(deadline) {
		if err := checkBackendHealth(port, 1200*time.Millisecond); err == nil {
			return nil
		} else {
			lastErr = err
		}
		time.Sleep(300 * time.Millisecond)
	}
	if lastErr == nil {
		lastErr = errors.New("健康检查超时")
	}
	return lastErr
}

// GetTaskProgress 返回当前后台任务进度快照。
func (r *AppRuntime) GetTaskProgress() TaskProgress {
	r.taskMu.RLock()
	cp := r.taskProg
	cp.Logs = append([]string(nil), r.taskProg.Logs...)
	r.taskMu.RUnlock()
	return cp
}

// tryStartTask 原子检查并占领后台任务槽，防止并发狂点重入。
func (r *AppRuntime) tryStartTask(initProg TaskProgress) bool {
	r.taskMu.Lock()
	defer r.taskMu.Unlock()
	if r.taskProg.Running {
		return false
	}
	r.taskProg = initProg
	return true
}

func (r *AppRuntime) isTaskRunning() bool {
	r.taskMu.RLock()
	running := r.taskProg.Running
	r.taskMu.RUnlock()
	return running
}

func (r *AppRuntime) setTask(fn func(*TaskProgress)) {
	r.taskMu.Lock()
	fn(&r.taskProg)
	r.taskMu.Unlock()
}

// RunSeedDemo 执行 seed_demo.py --out state/demo_ws，并切换至 DEMO 模式重启后端。
func (r *AppRuntime) RunSeedDemo() error {
	if !r.tryStartTask(TaskProgress{
		Running:     true,
		Kind:        "demo",
		CurrentStep: 1,
		TotalSteps:  3,
		StepName:    "生成 19 插件演示数据",
		Message:     "正在执行 seed_demo.py 构建隔离演示工作区…",
		Logs:        []string{"[DEMO] 启动 seed_demo.py --out state/demo_ws"},
	}) {
		return errors.New("已有后台任务正在运行，请稍候")
	}

	cfg, paths := r.GetConfig()
	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		r.setTask(func(p *TaskProgress) { p.Running = false; p.Error = err.Error() })
		return err
	}
	seedPy := filepath.Join(paths.AppDir, "tools", "seed_demo.py")
	if !fileExistsNonEmpty(seedPy) {
		e := fmt.Errorf("未找到 seed_demo.py (%s)", seedPy)
		r.setTask(func(p *TaskProgress) { p.Running = false; p.Error = e.Error() })
		return e
	}
	r.setState(StateUpdating, "")

	go func() {
		cmd := exec.Command(pyExe, "-X", "utf8", seedPy, "--out", paths.DemoWSDir)
		cmd.Dir = pythonWorkDir(paths)
		cmd.Env = buildPythonEnv(cfg, paths, nil)
		ApplyNoWindow(cmd)
		var outBuf strings.Builder
		cmd.Stdout = &outBuf
		cmd.Stderr = &outBuf
		if err := cmd.Start(); err != nil {
			r.setTask(func(p *TaskProgress) {
				p.Running = false
				p.Done = true
				p.Error = fmt.Sprintf("启动 seed_demo.py 失败: %v", err)
			})
			r.setState(StateError, err.Error())
			return
		}
		if r.Job != nil {
			_ = r.Job.AssignPID(cmd.Process.Pid)
		}
		if err := cmd.Wait(); err != nil {
			r.setTask(func(p *TaskProgress) {
				p.Running = false
				p.Done = true
				p.Error = fmt.Sprintf("生成 DEMO 失败: %v", err)
				p.Logs = append(p.Logs, truncateLogLine(outBuf.String()))
			})
			r.setState(StateError, err.Error())
			return
		}
		_ = r.UpdateConfig(func(c *LauncherConfig) {
			c.Mode = "DEMO"
		})
		r.setTask(func(p *TaskProgress) {
			p.CurrentStep = 2
			p.StepName = "启动演示面板内核"
			p.Message = "DEMO 数据生成完成，正在唤醒作战面板…"
			p.Logs = append(p.Logs, "[DEMO] seed_demo.py 完成，正在启动 uvicorn")
		})
		if err := r.RestartBackend(20 * time.Second); err != nil {
			r.setTask(func(p *TaskProgress) {
				p.Running = false
				p.Done = true
				p.Error = fmt.Sprintf("后端启动失败: %v", err)
			})
			return
		}
		r.setTask(func(p *TaskProgress) {
			p.Running = false
			p.Done = true
			p.CurrentStep = 3
			p.StepName = "完成"
			p.Message = "DEMO 模式已就绪，即将进入作战面板！"
			p.Logs = append(p.Logs, "[DEMO] 全部就绪，/api/health 健康检查通过")
		})
	}()
	return nil
}

// RunDailyUpdate 执行 daily_update.py（带 90/128 口径硬锁 + 内存级 HITHINK_KEY 注入清零 + 19 步进度）。
func (r *AppRuntime) RunDailyUpdate(isInit, unattended, allowSkipBoards, allowELTDX128 bool) (BoardLockDecision, error) {
	kind := "daily"
	if isInit {
		kind = "init"
	}
	if !r.tryStartTask(TaskProgress{
		Running:     true,
		Kind:        kind,
		CurrentStep: 0,
		TotalSteps:  len(dailyStepKeywords),
		StepName:    "前置校验中",
		Message:     "正在校验口径锁与运行环境…",
	}) {
		return BoardLockDecision{}, errors.New("已有后台任务正在运行，请稍候")
	}

	releaseTask := func() {
		r.setTask(func(p *TaskProgress) { p.Running = false })
	}

	cfg, paths := r.GetConfig()
	if strings.EqualFold(cfg.Mode, "DEMO") {
		if !isInit {
			releaseTask()
			return BoardLockDecision{}, errors.New("当前为 DEMO 演示模式，请先切换到 REAL 真实数据目录后再执行盘后日更")
		}
		// DEMO 态点击从零 --init 时，按 REAL 口径解析目标目录，绝不污染 state/demo_ws/data
		realCfg := cfg
		realCfg.Mode = "REAL"
		paths = ResolvePortablePaths(r.Root, &realCfg)
	}
	if IsProductionWorkspace(paths.WorkspaceDir) {
		releaseTask()
		return BoardLockDecision{}, errors.New("当前绑定的是本地主工作区（由 engine/postclose_chain.py 维护），桌面端已跳过便携版日更以免口径冲突")
	}

	hasKey := HasTHSKey(r.Root)
	dec := ResolveBoardSourceLock(paths.DataDir, cfg.BoardSourceLock, isInit, unattended, hasKey, allowSkipBoards, allowELTDX128)
	if !dec.Allowed {
		releaseTask()
		return dec, nil
	}

	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		releaseTask()
		return dec, err
	}
	dailyPy := filepath.Join(paths.AppDir, "tools", "daily_update.py")
	if !fileExistsNonEmpty(dailyPy) {
		releaseTask()
		return dec, fmt.Errorf("未找到 daily_update.py (%s)", dailyPy)
	}

	r.setTask(func(p *TaskProgress) {
		p.StepName = "准备执行"
		p.Message = dec.Reason
		p.Logs = []string{"[锁校验] " + dec.Reason}
	})

	// 确保数据目录存在
	_ = os.MkdirAll(paths.DataDir, 0o755)
	_ = os.MkdirAll(filepath.Join(paths.DataDir, "panel"), 0o755)
	r.setState(StateUpdating, "")

	go func() {
		args := []string{
			"-X", "utf8", dailyPy,
			"--data-dir", paths.DataDir,
			"--panel-dir", filepath.Join(paths.DataDir, "panel"),
			"--pool-dir", filepath.Join(paths.WorkspaceDir, "夏天-activity", "工具", "xiaoshi_cache"),
		}
		args = append(args, dec.ExtraArgs...)

		// 仅在拉起 daily_update.py 时内存解密注入 HITHINK_KEY 并立即清零缓冲
		extraEnv := map[string]string{}
		if dec.BoardSourceArg == "ths" {
			if keyBytes, err := LoadTHSKeyBytes(r.Root); err == nil && len(keyBytes) > 0 {
				extraEnv["HITHINK_KEY"] = string(keyBytes)
				ZeroBytes(keyBytes)
			}
		}

		cmd := exec.Command(pyExe, args...)
		cmd.Dir = pythonWorkDir(paths)
		cmd.Env = buildPythonEnv(cfg, paths, extraEnv)
		delete(extraEnv, "HITHINK_KEY")
		ApplyNoWindow(cmd)

		stdout, _ := cmd.StdoutPipe()
		cmd.Stderr = cmd.Stdout
		if err := cmd.Start(); err != nil {
			r.setTask(func(p *TaskProgress) {
				p.Running = false
				p.Done = true
				p.Error = fmt.Sprintf("启动 daily_update.py 失败: %v", err)
			})
			if port := r.GetBackendPort(); port > 0 && checkBackendHealth(port, 1200*time.Millisecond) == nil {
				r.setState(StateRunning, "")
			} else {
				r.setState(StateError, err.Error())
			}
			return
		}
		if r.Job != nil {
			_ = r.Job.AssignPID(cmd.Process.Pid)
		}

		scanner := bufio.NewScanner(io.LimitReader(stdout, 8*1024*1024))
		for scanner.Scan() {
			line := strings.TrimSpace(scanner.Text())
			if line == "" {
				continue
			}
			r.updateDailyProgressFromLine(line)
		}
		runErr := cmd.Wait()
		if runErr != nil {
			r.setTask(func(p *TaskProgress) {
				p.Running = false
				p.Done = true
				p.Error = fmt.Sprintf("盘后更新未完全成功: %v", runErr)
			})
			if port := r.GetBackendPort(); port > 0 && checkBackendHealth(port, 1200*time.Millisecond) == nil {
				r.setState(StateRunning, "")
			} else {
				r.setState(StateError, runErr.Error())
			}
			r.notify("盘后日更提示", "执行过程中有步骤报错，可在日志目录查看详情")
			return
		}

		today := NowCST().Format("2006-01-02")
		_ = r.UpdateConfig(func(c *LauncherConfig) {
			c.Mode = "REAL"
			c.LastDailyDate = today
			if dec.BoardSourceArg == "ths" {
				c.BoardSourceLock = "ths_90"
			} else if dec.BoardSourceArg == "eltdx" {
				c.BoardSourceLock = "eltdx_128"
			}
		})
		_ = r.RestartBackend(20 * time.Second)

		r.setTask(func(p *TaskProgress) {
			p.Running = false
			p.Done = true
			p.CurrentStep = len(dailyStepKeywords)
			p.StepName = "全部完成"
			p.Message = "全量数据链更新完成，面板已刷新至最新数据！"
		})
		if dec.SkipBoards {
			r.notify("盘后日更完成（已保护 90 板块口径）", "因未配置同花顺 Key 已跳过板块步，其余数据已更新完成")
		} else {
			r.notify("盘后日更完成", "今日盘后 19 步全量数据链已更新完毕")
		}
	}()

	return dec, nil
}

func (r *AppRuntime) updateDailyProgressFromLine(line string) {
	m := stepLineRe.FindString(line)
	r.setTask(func(p *TaskProgress) {
		if len(p.Logs) > 40 {
			p.Logs = p.Logs[len(p.Logs)-30:]
		}
		p.Logs = append(p.Logs, truncateLogLine(line))
		if m != "" {
			low := strings.ToLower(m)
			for idx, kw := range dailyStepKeywords {
				if kw.Key == low && idx+1 >= p.CurrentStep {
					p.CurrentStep = idx + 1
					p.StepName = kw.Title
					p.Message = "正在执行 " + kw.Title
					break
				}
			}
		}
	})
}

func truncateLogLine(s string) string {
	s = strings.TrimSpace(s)
	r := []rune(s)
	if len(r) > 140 {
		return string(r[:140]) + "…"
	}
	return s
}

// NowCST 返回中国标准时间 (UTC+8)。
func NowCST() time.Time {
	return time.Now().UTC().Add(8 * time.Hour)
}

// IsCNTradingWindow 判断是否为周一至周五 09:25–15:05 CST。
func IsCNTradingWindow(t time.Time) bool {
	wd := t.Weekday()
	if wd == time.Saturday || wd == time.Sunday {
		return false
	}
	hm := t.Hour()*60 + t.Minute()
	return hm >= 9*60+25 && hm <= 15*60+5
}

// HasActiveWebView 判断当前是否有独立 WebView2 窗口子进程在运行。
func (r *AppRuntime) HasActiveWebView() bool {
	r.webviewMu.Lock()
	active := r.webviewCmd != nil && r.webviewCmd.Process != nil
	r.webviewMu.Unlock()
	return active
}

// StartBackgroundLoops 启动闲时休眠守护 + 交易日 16:15 自动盘后日更调度器。
func (r *AppRuntime) StartBackgroundLoops() {
	go func() {
		ticker := time.NewTicker(30 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-r.stopCh:
				return
			case <-ticker.C:
				r.tickIdleSleep()
				r.tickLiveRefresh()
				r.tickDailySchedule()
				r.tickDragonSchedule()
				r.tickWeeklyBoardSchedule()
				r.SyncArenaGatewayOnDemand()
			}
		}
	}()
}

// runBootstrapOffline 在后端启动窗口内并行执行本地毫秒/秒级自愈（老库迁移/快讯垫片/离线估值/引导文档/ops 快照）。
func (r *AppRuntime) runBootstrapOffline(cfg LauncherConfig, paths PortablePaths, pyExe string) {
	if r.IsBackendFrozen() || strings.EqualFold(cfg.Mode, "DEMO") || !dirExists(paths.DataDir) || IsProductionWorkspace(paths.WorkspaceDir) {
		return
	}
	script := filepath.Join(paths.AppDir, "tools", "bootstrap_standalone.py")
	if !fileExistsNonEmpty(script) {
		return
	}
	panelDir := filepath.Join(paths.DataDir, "panel")
	_ = r.runAuxPython(12*time.Second, pyExe, []string{
		"-X", "utf8", script,
		"--ws", paths.WorkspaceDir,
		"--data-dir", paths.DataDir,
		"--panel-dir", panelDir,
		"--offline",
	}, cfg, paths)
}

// ensureStandaloneSnapshotsAsync 后端首次唤醒后异步补齐缺失的联网快照（单飞防重入）。
func (r *AppRuntime) ensureStandaloneSnapshotsAsync() {
	cfg, paths := r.GetConfig()
	if r.IsBackendFrozen() || strings.EqualFold(cfg.Mode, "DEMO") || !dirExists(paths.DataDir) || IsProductionWorkspace(paths.WorkspaceDir) {
		return
	}
	if !r.bootstrapBusy.CompareAndSwap(false, true) {
		return
	}
	defer r.bootstrapBusy.Store(false)

	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		return
	}
	panelDir := filepath.Join(paths.DataDir, "panel")
	bootstrapPy := filepath.Join(paths.AppDir, "tools", "bootstrap_standalone.py")
	if fileExistsNonEmpty(bootstrapPy) {
		_ = r.runAuxPython(60*time.Second, pyExe, []string{
			"-X", "utf8", bootstrapPy,
			"--ws", paths.WorkspaceDir,
			"--data-dir", paths.DataDir,
			"--panel-dir", panelDir,
			"--enrich",
		}, cfg, paths)
		return
	}
	// 兜底：旧版补丁目录若不含 bootstrap_standalone.py，沿用原三项补齐
	runOne := func(scriptRel string, extraArgs ...string) {
		if r.IsBackendFrozen() {
			return
		}
		script := filepath.Join(paths.AppDir, scriptRel)
		if !fileExistsNonEmpty(script) {
			return
		}
		args := append([]string{"-X", "utf8", script}, extraArgs...)
		_ = r.runAuxPython(45*time.Second, pyExe, args, cfg, paths)
	}
	if !fileExistsNonEmpty(filepath.Join(panelDir, "ops_status.json")) {
		runOne(filepath.Join("tools", "build_ops_snapshot.py"), "--ws", paths.WorkspaceDir, "--data-dir", paths.DataDir, "--panel-dir", panelDir)
	}
	if fileExistsNonEmpty(filepath.Join(paths.DataDir, "amv_board.db")) &&
		(!fileExistsNonEmpty(filepath.Join(panelDir, "amv_live.json")) ||
			!fileExistsNonEmpty(filepath.Join(panelDir, "intraday.json")) ||
			!fileExistsNonEmpty(filepath.Join(panelDir, "panic_intraday.json"))) {
		runOne(filepath.Join("tools", "live_collector.py"), "--data-dir", paths.DataDir, "--panel-dir", panelDir, "--once")
	}
	if !fileExistsNonEmpty(filepath.Join(paths.WorkspaceDir, "夏天-activity", "概念追踪", "概念与催化总表.md")) {
		runOne(filepath.Join("tools", "seed_starter_docs.py"), "--ws", paths.WorkspaceDir, "--data-dir", paths.DataDir, "--panel-dir", panelDir)
	}
}

// tickLiveRefresh 交易时段每 60 秒单飞静默刷新一次盘中指数与 AMV 实时快照。
func (r *AppRuntime) tickLiveRefresh() {
	cfg, paths := r.GetConfig()
	if r.IsBackendFrozen() || strings.EqualFold(cfg.Mode, "DEMO") || r.State() != StateRunning || r.isTaskRunning() || IsProductionWorkspace(paths.WorkspaceDir) {
		return
	}
	if !IsCNTradingWindow(NowCST()) {
		return
	}
	if last := r.lastLiveNano.Load(); last > 0 && time.Since(time.Unix(0, last)) < 60*time.Second {
		return
	}
	if !fileExistsNonEmpty(filepath.Join(paths.DataDir, "amv_board.db")) {
		return
	}
	if !r.liveRefreshBusy.CompareAndSwap(false, true) {
		return
	}
	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		r.liveRefreshBusy.Store(false)
		return
	}
	go func() {
		defer r.liveRefreshBusy.Store(false)
		script := filepath.Join(paths.AppDir, "tools", "live_collector.py")
		if !fileExistsNonEmpty(script) {
			return
		}
		panelDir := filepath.Join(paths.DataDir, "panel")
		if err := r.runAuxPython(30*time.Second, pyExe, []string{"-X", "utf8", script, "--data-dir", paths.DataDir, "--panel-dir", panelDir, "--once"}, cfg, paths); err == nil {
			r.lastLiveNano.Store(time.Now().UnixNano())
		}
	}()
}

func (r *AppRuntime) tickIdleSleep() {
	cfg, _ := r.GetConfig()
	if !cfg.IdleSleepEnabled {
		return
	}
	if r.State() != StateRunning {
		return
	}
	if r.isTaskRunning() || r.HasActiveWebView() || r.activeConns.Load() > 0 {
		return
	}
	now := NowCST()
	if IsCNTradingWindow(now) {
		return
	}
	last := time.Unix(0, r.lastActivityNano.Load())
	if time.Since(last) >= 15*time.Minute {
		r.StopBackend(true)
	}
}

func (r *AppRuntime) tickDailySchedule() {
	cfg, paths := r.GetConfig()
	if !cfg.AutoDailyUpdate || strings.EqualFold(cfg.Mode, "DEMO") || IsProductionWorkspace(paths.WorkspaceDir) {
		return
	}
	if !dirExists(paths.DataDir) || r.isTaskRunning() || r.IsBackendFrozen() {
		return
	}
	// 失败或已尝试后冷却 30 分钟，避免 30s ticker 无限重试轰炸并中断正常浏览
	if last := r.lastDailyAttemptNano.Load(); last > 0 && time.Since(time.Unix(0, last)) < 30*time.Minute {
		return
	}
	now := NowCST()
	if now.Weekday() == time.Saturday || now.Weekday() == time.Sunday {
		return
	}
	today := now.Format("2006-01-02")
	if cfg.LastDailyDate == today {
		return
	}
	hh, mm := 16, 15
	_, _ = fmt.Sscanf(cfg.DailyUpdateTime, "%d:%d", &hh, &mm)
	if now.Hour()*60+now.Minute() >= hh*60+mm {
		r.lastDailyAttemptNano.Store(time.Now().UnixNano())
		_, _ = r.RunDailyUpdate(false, true, false, false)
	}
}

func readDragonAsOf(dataDir string) string {
	p := filepath.Join(dataDir, "panel_v2", "intraday", "dragon_penetration_latest.json")
	b, err := os.ReadFile(p)
	if err != nil {
		return ""
	}
	var doc struct {
		Meta struct {
			AsOf string `json:"as_of"`
		} `json:"meta"`
	}
	if err := json.Unmarshal(b, &doc); err != nil {
		return ""
	}
	return strings.TrimSpace(doc.Meta.AsOf)
}

// tickDragonSchedule 在非 DEMO、非生产主工作区模式下，交易日 >= 22:15 静默执行龙队穿透官档日更（30 分钟冷却）。
func (r *AppRuntime) tickDragonSchedule() {
	cfg, paths := r.GetConfig()
	if !cfg.AutoDailyUpdate || strings.EqualFold(cfg.Mode, "DEMO") || IsProductionWorkspace(paths.WorkspaceDir) {
		return
	}
	if !dirExists(paths.DataDir) || r.isTaskRunning() || r.IsBackendFrozen() {
		return
	}
	if last := r.lastDragonAttemptNano.Load(); last > 0 && time.Since(time.Unix(0, last)) < 30*time.Minute {
		return
	}
	now := NowCST()
	if now.Weekday() == time.Saturday || now.Weekday() == time.Sunday {
		return
	}
	today := now.Format("2006-01-02")
	if cfg.LastDragonDate == today {
		return
	}
	hh, mm := 22, 15
	if strings.TrimSpace(cfg.DragonUpdateTime) != "" {
		_, _ = fmt.Sscanf(cfg.DragonUpdateTime, "%d:%d", &hh, &mm)
	}
	if now.Hour()*60+now.Minute() < hh*60+mm {
		return
	}
	script := filepath.Join(paths.AppDir, "tools", "dragon_penetration_build.py")
	if !fileExistsNonEmpty(script) {
		return
	}
	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		return
	}
	if !r.dragonUpdateBusy.CompareAndSwap(false, true) {
		return
	}
	r.lastDragonAttemptNano.Store(time.Now().UnixNano())
	go func() {
		defer r.dragonUpdateBusy.Store(false)
		if err := r.runAuxPython(120*time.Second, pyExe, []string{"-X", "utf8", script, "--update-today", "--data-dir", paths.DataDir}, cfg, paths); err != nil {
			return
		}
		asOf := readDragonAsOf(paths.DataDir)
		if asOf >= today || NowCST().Hour() >= 23 {
			_ = r.UpdateConfig(func(c *LauncherConfig) {
				c.LastDragonDate = today
			})
		}
	}()
}

// shouldTriggerWeeklyBoard 判断是否到达每周日 >= weeklyTime（CST）且当日未执行。
func shouldTriggerWeeklyBoard(now time.Time, weeklyTime, lastDoneDate string) bool {
	if now.Weekday() != time.Sunday {
		return false
	}
	today := now.Format("2006-01-02")
	if lastDoneDate == today {
		return false
	}
	hh, mm := 20, 0
	if strings.TrimSpace(weeklyTime) != "" {
		var ph, pm int
		if n, err := fmt.Sscanf(strings.TrimSpace(weeklyTime), "%d:%d", &ph, &pm); err == nil && n == 2 && ph >= 0 && ph <= 23 && pm >= 0 && pm <= 59 {
			hh, mm = ph, pm
		}
	}
	return now.Hour()*60+now.Minute() >= hh*60+mm
}

// resolveWeeklyBoardPlan 复用 ResolveBoardSourceLock 裁决便携版周日成分股刷新口径。
func resolveWeeklyBoardPlan(cfg LauncherConfig, paths PortablePaths, hasTHSKey bool) (BoardLockDecision, bool) {
	if !cfg.AutoDailyUpdate || strings.EqualFold(cfg.Mode, "DEMO") || IsProductionWorkspace(paths.WorkspaceDir) {
		return BoardLockDecision{}, false
	}
	dec := ResolveBoardSourceLock(paths.DataDir, cfg.BoardSourceLock, false, true, hasTHSKey, false, false)
	if !dec.Allowed || dec.SkipBoards {
		return dec, false
	}
	if dec.BoardSourceArg != "ths" && dec.BoardSourceArg != "eltdx" {
		return dec, false
	}
	return dec, true
}

// tickWeeklyBoardSchedule 在非 DEMO、非生产主工作区模式下，每周日 >= WeeklyBoardTime 执行成分股周更。
func (r *AppRuntime) tickWeeklyBoardSchedule() {
	cfg, paths := r.GetConfig()
	if !cfg.AutoDailyUpdate || strings.EqualFold(cfg.Mode, "DEMO") || IsProductionWorkspace(paths.WorkspaceDir) {
		return
	}
	if !dirExists(paths.DataDir) || r.isTaskRunning() || r.IsBackendFrozen() {
		return
	}
	if last := r.lastWeeklyAttemptNano.Load(); last > 0 && time.Since(time.Unix(0, last)) < 30*time.Minute {
		return
	}
	now := NowCST()
	if !shouldTriggerWeeklyBoard(now, cfg.WeeklyBoardTime, cfg.LastWeeklyBoardDate) {
		return
	}
	today := now.Format("2006-01-02")
	dec, ok := resolveWeeklyBoardPlan(cfg, paths, HasTHSKey(r.Root))
	if !ok {
		return
	}
	script := filepath.Join(paths.AppDir, "tools", "board_weekly.py")
	if !fileExistsNonEmpty(script) {
		return
	}
	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		return
	}
	if !r.weeklyBoardBusy.CompareAndSwap(false, true) {
		return
	}
	r.lastWeeklyAttemptNano.Store(time.Now().UnixNano())
	go func() {
		defer r.weeklyBoardBusy.Store(false)
		extraEnv := map[string]string{}
		if dec.BoardSourceArg == "ths" {
			if keyBytes, err := LoadTHSKeyBytes(r.Root); err == nil && len(keyBytes) > 0 {
				extraEnv["HITHINK_KEY"] = string(keyBytes)
				ZeroBytes(keyBytes)
			} else {
				return
			}
		}
		args := []string{"-X", "utf8", script, "--ws", paths.WorkspaceDir, "--data-dir", paths.DataDir, "--board-source", dec.BoardSourceArg}
		err := r.runAuxPythonWithEnv(15*time.Minute, pyExe, args, cfg, paths, extraEnv)
		delete(extraEnv, "HITHINK_KEY")
		if err == nil {
			_ = r.UpdateConfig(func(c *LauncherConfig) {
				c.LastWeeklyBoardDate = today
			})
		}
	}()
}

// ===== 在线热更统一状态机（与 updater.go 配合）=====

// 热更调用来源：决定反馈通道（托盘=置顶弹窗 / 网页=TaskProgress 轮询 / 静默=仅气泡）。
const (
	HotfixModeSilent = "silent"
	HotfixModeTray   = "tray"
	HotfixModeWeb    = "web"
)

// hotfixOutcome 汇总一次在线热更的结果，用于退出后按调用来源选择反馈通道。
type hotfixOutcome struct {
	status  string // "uptodate" | "available" | "applied" | "failed"
	version string
	summary string
	err     error
}

// StartOnlineHotfix 占用热更单飞槽并在后台执行在线热更（mode: silent | tray | web）。
// 返回 false 表示已有热更正在检查或执行，本次不重复启动（由调用方自己决定提示或 409）。
func (r *AppRuntime) StartOnlineHotfix(mode string) bool {
	if !r.updateBusy.CompareAndSwap(false, true) {
		return false
	}
	go r.runOnlineHotfix(mode)
	return true
}

// setHotfixProgress 写入热更 4 步进度（Running=true 阶段）；切换到热更时重置任务槽。
func (r *AppRuntime) setHotfixProgress(step int, stepName, message string) {
	r.setTask(func(p *TaskProgress) {
		if p.Kind != "hotfix" {
			*p = TaskProgress{Kind: "hotfix", TotalSteps: 4}
		}
		p.Running = true
		p.Done = false
		p.Error = ""
		p.CurrentStep = step
		p.TotalSteps = 4
		p.StepName = stepName
		p.Message = message
	})
}

// appendHotfixLog 给热更进度追加一行日志（最多保留最近 20 行）。
func (r *AppRuntime) appendHotfixLog(line string) {
	r.setTask(func(p *TaskProgress) {
		if p.Kind != "hotfix" {
			p.Kind = "hotfix"
			p.TotalSteps = 4
		}
		if len(p.Logs) > 20 {
			p.Logs = p.Logs[len(p.Logs)-15:]
		}
		p.Logs = append(p.Logs, truncateLogLine(line))
	})
}

// finishHotfixProgress 写入热更终态进度（供 /setup 页面轮询渲染）。
func (r *AppRuntime) finishHotfixProgress(step int, stepName, message, errMsg string) {
	r.setTask(func(p *TaskProgress) {
		if p.Kind != "hotfix" {
			p.Kind = "hotfix"
		}
		p.Running = false
		p.Done = true
		if p.TotalSteps <= 0 {
			p.TotalSteps = 4
		}
		if step > 0 {
			p.CurrentStep = step
		}
		p.StepName = stepName
		p.Message = message
		p.Error = errMsg
	})
}

// formatHotfixDownloadProgress 组装第 2 步下载进度文案（KB + 百分比）。
func formatHotfixDownloadProgress(version string, readBytes, totalBytes int64) string {
	kb := float64(readBytes) / 1024
	if totalBytes > 0 {
		pct := int(float64(readBytes) * 100 / float64(totalBytes))
		if pct > 100 {
			pct = 100
		}
		return fmt.Sprintf("发现新版本 %s，正在下载补丁 %.0f / %.0f KB（%d%%）…", version, kb, float64(totalBytes)/1024, pct)
	}
	return fmt.Sprintf("发现新版本 %s，正在下载补丁 已下载 %.0f KB…", version, kb)
}

// restoreHotfixState 热更退出后恢复内核状态：绝不把托盘停留在黄灯 StateUpdating；
// 未发生替换（已是最新/检查或下载报错）时，后端端口存活则恢复 StateRunning，否则恢复进入前状态。
func (r *AppRuntime) restoreHotfixState(prevState BackendState) {
	if r.State() != StateUpdating {
		return
	}
	if port := r.GetBackendPort(); port > 0 && checkBackendHealth(port, 1200*time.Millisecond) == nil {
		r.setState(StateRunning, "")
		return
	}
	if prevState == "" || prevState == StateUpdating {
		prevState = StateStopped
	}
	r.setState(prevState, "")
}

// deliverHotfixOutcome 按调用来源选择反馈通道（严格区分，不混用）：
//   - silent：静默，只在发现新版本或自动更新完成时发托盘气泡（r.notify → wmTrayBalloon 消息线程）；
//   - tray：一律置顶 ShowMessageBox（已是最新 / 完成 / 失败都给明确弹窗）；
//   - web：绝不调阻塞式 Win32 ShowMessageBox，结果全部写在 TaskProgress 里给 /setup 轮询。
func (r *AppRuntime) deliverHotfixOutcome(mode string, out hotfixOutcome) {
	switch mode {
	case HotfixModeSilent:
		switch out.status {
		case "available":
			r.notify("发现新版本 "+out.version, out.summary+"（右键托盘 → 检查热更新 即可一键热更新）")
		case "applied":
			r.notify("热更新完成 · "+out.version, out.summary)
		}
	case HotfixModeTray:
		switch out.status {
		case "uptodate":
			ShowMessageBox("已是最新版本", "当前版本："+out.version, 0x40)
		case "applied":
			ShowMessageBox("热更新完成 · "+out.version, "已更新至 "+out.version+"\n\n"+out.summary+"\n\n新版本已通过 10 秒健康检查。", 0x40)
		default:
			detail := "未知错误"
			if out.err != nil {
				detail = out.err.Error()
			}
			ShowMessageBox("热更新失败（当前版本未受影响）", detail+"\n\n您也可以使用「导入本地离线补丁 (.zip)」升级。", 0x30)
		}
	}
}

// runOnlineHotfix 统一在线热更编排（调用前必须已由 StartOnlineHotfix 占用 updateBusy）：
// 1/4 拉取版本清单 → 2/4 下载补丁（镜像优先自动回退）→ 3/4 Ed25519 验签 + 原子替换 app/ → 4/4 重启内核 + 10 秒健康检查。
// 全程托盘切黄灯（StateUpdating）；退出时恢复状态、释放单飞锁，再按 mode 走对应反馈通道。
func (r *AppRuntime) runOnlineHotfix(mode string) {
	if r.hasBlockingDataTask() {
		r.updateBusy.Store(false)
		r.deliverHotfixOutcome(mode, hotfixOutcome{
			status: "failed",
			err:    errors.New("当前正在执行盘后日更或初始化任务，请等待完成后再执行热更新"),
		})
		return
	}

	prevState := r.State()
	out := hotfixOutcome{status: "failed"}
	r.setState(StateUpdating, "")
	r.setHotfixProgress(1, "1/4 正在连接更新源", "正在连接更新源获取版本清单…")

	defer func() {
		r.restoreHotfixState(prevState)
		r.updateBusy.Store(false)
		r.deliverHotfixOutcome(mode, out)
	}()

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()

	cfg, _ := r.GetConfig()
	m, src, err := FetchLatestManifest(ctx, cfg.UpdateSources)
	if err != nil {
		out.err = fmt.Errorf("暂无法连接更新源：%v", err)
		r.finishHotfixProgress(1, "检查热更新失败", "暂无法连接更新源，可改用离线补丁 (.zip) 导入", out.err.Error())
		return
	}
	r.appendHotfixLog("命中清单源：" + src)
	if m.Version == cfg.CurrentAppVersion {
		out.status = "uptodate"
		out.version = m.Version
		r.finishHotfixProgress(1, "已是最新版本", "当前已是最新版本（"+m.Version+"）", "")
		return
	}
	out.version, out.summary = m.Version, m.Summary

	// 启动静默查更且未开启「启动自动热更」：只提示不下载
	if mode == HotfixModeSilent && !cfg.AutoUpdateOnStart {
		out.status = "available"
		r.finishHotfixProgress(2, "发现新版本 "+m.Version, m.Summary, "")
		return
	}

	// 2/4 下载补丁：镜像优先，多源自动回退
	r.setHotfixProgress(2, "2/4 正在下载补丁", fmt.Sprintf("发现新版本 %s，正在下载补丁…", m.Version))
	candidates := BuildPatchCandidateURLs(m, src, cfg.UpdateSources)
	dlPath, usedURL, err := DownloadPatchWithFallback(ctx, candidates, r.Root, func(readBytes, totalBytes int64) {
		msg := formatHotfixDownloadProgress(m.Version, readBytes, totalBytes)
		r.setTask(func(p *TaskProgress) {
			if p.Kind != "hotfix" || !p.Running {
				return
			}
			p.CurrentStep = 2
			p.StepName = "2/4 正在下载补丁"
			p.Message = msg
		})
	})
	if err != nil {
		out.err = fmt.Errorf("下载热更新失败：%v", err)
		r.finishHotfixProgress(2, "下载热更新失败", "补丁下载失败，已中止（当前版本未受影响）", out.err.Error())
		return
	}
	defer os.Remove(dlPath)
	r.appendHotfixLog("补丁下载完成：" + usedURL)

	// 3/4 校验签名 + 原子替换；4/4 重启内核 + 10 秒健康检查（失败自动回滚）
	r.setHotfixProgress(3, "3/4 正在校验签名与原子替换", "正在校验 Ed25519 数字签名与原子替换 app/…")
	checkCalls := 0
	swappedStop := false
	endSwap := r.BeginAppSwap()
	defer endSwap()
	err = ApplyPatchAtomic(
		r.Root, dlPath, m, cfg.TrustedPublicKey, cfg.AllowUnsignedLocal,
		func() {
			swappedStop = true
			r.StopBackendForSwap()
		},
		func(t time.Duration) error {
			checkCalls++
			if checkCalls == 1 {
				r.setHotfixProgress(4, "4/4 正在重启内核并健康检查", "正在重启内核并执行 10 秒健康检查…")
			} else {
				r.setHotfixProgress(4, "4/4 健康检查未通过，正在回滚", "新版本健康检查未通过，正在自动回滚至上一版本…")
			}
			return r.EnsureBackendRunningForSwap(t)
		},
	)
	endSwap()
	if err != nil {
		if swappedStop && prevState == StateRunning && r.GetBackendPort() == 0 {
			r.setState(StateStopped, "")
			r.StartBackendAsync()
		}
		doneStep := 3
		if checkCalls > 0 {
			doneStep = 4
		}
		out.err = err
		r.finishHotfixProgress(doneStep, "热更新未应用", "热更新未应用（已保护当前版本）", err.Error())
		return
	}

	_ = r.UpdateConfig(func(c *LauncherConfig) { c.CurrentAppVersion = m.Version })
	out.status = "applied"
	r.appendHotfixLog("已更新至 " + m.Version)
	r.finishHotfixProgress(4, "热更新完成 · "+m.Version, fmt.Sprintf("已更新至 %s：%s", m.Version, m.Summary), "")
	go r.ensureStandaloneSnapshotsAsync()
}

// ApplyOfflinePatch 统一走热更单飞锁与目录替换冻结锁导入本地离线 .zip 补丁。
func (r *AppRuntime) ApplyOfflinePatch(zipPath string) error {
	if r.hasBlockingDataTask() {
		return errors.New("当前正在执行盘后日更或初始化任务，请等待完成后再导入离线补丁")
	}
	if !r.updateBusy.CompareAndSwap(false, true) {
		return errors.New("正在检查或执行热更新，请稍候…")
	}
	defer r.updateBusy.Store(false)

	prevState := r.State()
	r.setState(StateUpdating, "")
	defer r.restoreHotfixState(prevState)

	cfg, _ := r.GetConfig()
	swappedStop := false
	endSwap := r.BeginAppSwap()
	defer endSwap()
	err := ApplyPatchAtomic(
		r.Root, zipPath, nil, cfg.TrustedPublicKey, true,
		func() {
			swappedStop = true
			r.StopBackendForSwap()
		},
		func(t time.Duration) error {
			return r.EnsureBackendRunningForSwap(t)
		},
	)
	endSwap()
	if err != nil {
		if swappedStop && prevState == StateRunning && r.GetBackendPort() == 0 {
			r.setState(StateStopped, "")
			r.StartBackendAsync()
		}
		return err
	}
	if vb, verr := os.ReadFile(filepath.Join(r.Root, "app", "app_version.txt")); verr == nil {
		if ver := strings.TrimSpace(string(vb)); ver != "" {
			_ = r.UpdateConfig(func(c *LauncherConfig) { c.CurrentAppVersion = ver })
		}
	}
	go r.ensureStandaloneSnapshotsAsync()
	return nil
}

// RollbackPrevPatch 统一走热更单飞锁与目录替换冻结锁回退至 state/app.prev。
func (r *AppRuntime) RollbackPrevPatch() error {
	if r.hasBlockingDataTask() {
		return errors.New("当前正在执行盘后日更或初始化任务，请等待完成后再回退版本")
	}
	if !r.updateBusy.CompareAndSwap(false, true) {
		return errors.New("正在检查或执行热更新，请稍候…")
	}
	defer r.updateBusy.Store(false)

	prevState := r.State()
	r.setState(StateUpdating, "")
	defer r.restoreHotfixState(prevState)

	swappedStop := false
	endSwap := r.BeginAppSwap()
	defer endSwap()
	err := RollbackToPrevApp(
		r.Root,
		func() {
			swappedStop = true
			r.StopBackendForSwap()
		},
		func(t time.Duration) error {
			return r.EnsureBackendRunningForSwap(t)
		},
	)
	endSwap()
	if err != nil {
		if swappedStop && prevState == StateRunning && r.GetBackendPort() == 0 {
			r.setState(StateStopped, "")
			r.StartBackendAsync()
		}
		return err
	}
	if vb, verr := os.ReadFile(filepath.Join(r.Root, "app", "app_version.txt")); verr == nil {
		if ver := strings.TrimSpace(string(vb)); ver != "" {
			_ = r.UpdateConfig(func(c *LauncherConfig) { c.CurrentAppVersion = ver })
		}
	}
	go r.ensureStandaloneSnapshotsAsync()
	return nil
}

// BuildDiagSnapshot 构造脱敏诊断快照。
func (r *AppRuntime) BuildDiagSnapshot() DiagSnapshot {
	cfg, paths := r.GetConfig()
	health := DetectDataHealth(paths, cfg)
	_, pyErr := ResolvePythonExe(r.Root, cfg)
	writeOK := WriteProbe(r.Root) == nil
	thsEnum := r.GetTHSLastEnum()
	if thsEnum == "" {
		if HasTHSKey(r.Root) {
			thsEnum = "CONFIGURED"
		} else {
			thsEnum = "NOT_SET"
		}
	}
	return DiagSnapshot{
		LauncherVersion: LauncherVersion,
		AppVersion:      cfg.CurrentAppVersion,
		OS:              "windows",
		Arch:            "amd64",
		GatewayPort:     r.GatewayPort,
		Mode:            health.Mode,
		BackendState:    string(r.State()),
		DataState:       health.State,
		MissingItems:    health.MissingItems,
		LatestTradeDay:  health.LatestTradeDay,
		BoardLock:       DetectExistingBoardSource(paths.DataDir, cfg.BoardSourceLock),
		THSKeyEnum:      thsEnum,
		IdleSleep:       cfg.IdleSleepEnabled,
		AutoDaily:       cfg.AutoDailyUpdate,
		WebViewOpen:     r.HasActiveWebView(),
		WriteProbeOK:    writeOK,
		PythonOK:        pyErr == nil,
		TimestampUTC:    time.Now().UTC().Format(time.RFC3339),
	}
}

func (r *AppRuntime) Shutdown() {
	r.swapFrozen.Store(true)
	r.stopOnce.Do(func() {
		close(r.stopCh)
	})
	r.CloseWebView()
	r.StopArenaGateway()
	r.stopAllAuxPython(2 * time.Second)
	r.StopBackend(false)
	if r.Job != nil {
		r.Job.Close()
	}
}
