// 职责：BattlePanel.exe 单二进制入口，支持双模式运行：
//   1. 默认托盘管家模式（支持 --autostart / --no-window / --selfcheck）：第 0 步前置体检 + 本地反代网关 + Job Object 监管受管 Python + 闲时休眠与 16:15 日更 + 8 项托盘菜单；
//   2. 独立桌面窗口子模式（--webview --url=<url> --title=<title>）：纯 Go WebView2 无地址栏暗色窗口，关闭即 100% 释放窗口内存。
// 上游：用户双击 BattlePanel.exe、开机自启项或 CI/smoke 测试脚本。
// 下游：调度 gateway.go、python_mgr.go、webview_windows.go、tray_windows.go、updater.go。
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"
)

const LauncherVersion = "2.0.0-desktop"

func main() {
	webviewMode := flag.Bool("webview", false, "run as independent WebView2 desktop window")
	webviewURL := flag.String("url", "", "target URL for --webview mode")
	webviewTitle := flag.String("title", "作战面板 v2 · Battle Panel", "window title for --webview mode")
	autostart := flag.Bool("autostart", false, "launched from Windows startup (stay in tray without popping window)")
	noWindow := flag.Bool("no-window", false, "run gateway and tray/daemon without opening desktop window")
	selfcheck := flag.Bool("selfcheck", false, "run preflight self-check and print sanitized diagnostics")
	rootOverride := flag.String("root", "", "override portable root directory (for testing)")
	flag.Parse()

	root := *rootOverride
	if root == "" {
		root = DetectExecutableRoot()
	}

	// 子模式 1：独立 WebView2 桌面软件窗口
	if *webviewMode {
		if *webviewURL == "" {
			os.Exit(2)
		}
		code := RunWebViewWindow(root, *webviewURL, *webviewTitle)
		os.Exit(code)
	}

	// 子模式 2：--selfcheck 无副作用自检
	if *selfcheck {
		attachParentConsoleIfDetached()
		os.Exit(runSelfCheck(root))
	}

	enablePerMonitorV2DPI()
	CleanupOldSelfBinary(root)

	// 第 0 步：只读目录探针（拦截 C:\Program Files\）
	if err := WriteProbe(root); err != nil {
		ShowMessageBox("目录不可写 · 无法启动", err.Error(), 0x10)
		os.Exit(1)
	}

	// 第 0 步：路径哈希单实例互斥量
	mutexHandle, alreadyRunning, err := AcquireSingleInstanceMutex(root)
	if err != nil {
		ShowMessageBox("初始化失败", "创建单实例互斥量失败: "+err.Error(), 0x10)
		os.Exit(1)
	}
	if alreadyRunning {
		// 唤醒已运行实例窗口后优雅退出
		BroadcastActivateWindow()
		os.Exit(0)
	}
	defer ReleaseHandle(mutexHandle)

	cfg, err := LoadLauncherConfig(root)
	if err != nil {
		cfg = DefaultLauncherConfig()
	}
	// 同步注册表开机自启真实状态
	cfg.Autostart = GetAutostart()

	// 端口自动顺延 8810..8818（8819 保留给按需受管 AI 伴侣网关）
	gwPort, err := PickFreePort(8810, 8818)
	if err != nil {
		ShowMessageBox("端口被占用", "本地端口 8810..8818 均已被占用，请关闭多余程序后重试。", 0x10)
		os.Exit(1)
	}
	_ = WriteRuntimePort(root, gwPort)

	job, _ := NewProcessJob()
	token := GenerateSessionToken()
	rt := NewAppRuntime(root, gwPort, token, cfg, job)
	defer rt.Shutdown()

	gw := NewGatewayServer(rt)
	if err := gw.Start(); err != nil {
		ShowMessageBox("网关启动失败", err.Error(), 0x10)
		os.Exit(1)
	}
	defer func() {
		ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
		defer cancel()
		_ = gw.Shutdown(ctx)
	}()

	rt.StartBackgroundLoops()

	// 若 --no-window 模式下（用于冒烟测试或纯后台），也监听 Ctrl+C / SIGTERM 方便优雅退出
	if *noWindow {
		sigCh := make(chan os.Signal, 1)
		signal.Notify(sigCh, os.Interrupt, syscall.SIGTERM)
		go func() {
			<-sigCh
			if globalTray != nil && globalTray.hwnd != 0 {
				_, _, _ = procDestroyWindow.Call(globalTray.hwnd)
			}
		}()
	}

	openInitial := !*noWindow && !*autostart && cfg.AutoOpenWindow
	if err := RunTrayLoop(rt, openInitial); err != nil {
		os.Exit(1)
	}
}

func attachParentConsoleIfDetached() {
	if _, err := os.Stdout.Stat(); err == nil {
		return
	}
	procAttachConsole := kernel32DLL.NewProc("AttachConsole")
	r, _, _ := procAttachConsole.Call(^uintptr(0)) // ATTACH_PARENT_PROCESS = -1
	if r != 0 {
		if conOut, err := os.OpenFile("CONOUT$", os.O_WRONLY, 0); err == nil {
			os.Stdout = conOut
			os.Stderr = conOut
		}
	}
}

func runSelfCheck(root string) int {
	cfg, _ := LoadLauncherConfig(root)
	paths := ResolvePortablePaths(root, &cfg)
	writeErr := WriteProbe(root)
	pyExe, pyErr := ResolvePythonExe(root, cfg)
	health := DetectDataHealth(paths, cfg)
	appMainOK := fileExistsNonEmpty(filepath.Join(paths.AppDir, "app", "core", "main.py"))
	gwPort, portErr := PickFreePort(8810, 8818)

	thsEnum := "NOT_SET"
	if HasTHSKey(root) {
		thsEnum = "CONFIGURED"
	}

	snap := DiagSnapshot{
		LauncherVersion: LauncherVersion,
		AppVersion:      cfg.CurrentAppVersion,
		OS:              "windows",
		Arch:            "amd64",
		GatewayPort:     gwPort,
		Mode:            health.Mode,
		BackendState:    string(StateStopped),
		DataState:       health.State,
		MissingItems:    health.MissingItems,
		LatestTradeDay:  health.LatestTradeDay,
		BoardLock:       DetectExistingBoardSource(paths.DataDir, cfg.BoardSourceLock),
		THSKeyEnum:      thsEnum,
		IdleSleep:       cfg.IdleSleepEnabled,
		AutoDaily:       cfg.AutoDailyUpdate,
		WriteProbeOK:    writeErr == nil,
		PythonOK:        pyErr == nil && pyExe != "",
		TimestampUTC:    time.Now().UTC().Format(time.RFC3339),
	}

	out := map[string]any{
		"ok":           writeErr == nil && pyErr == nil && appMainOK && portErr == nil,
		"app_core_ok":  appMainOK,
		"port_probe":   gwPort,
		"port_ok":      portErr == nil,
		"diag":         snap,
		"card":         BuildSanitizedDiagCard(snap),
	}
	b, _ := json.MarshalIndent(out, "", "  ")
	fmt.Println(string(b))
	if writeErr != nil || pyErr != nil || !appMainOK || portErr != nil {
		return 1
	}
	return 0
}
