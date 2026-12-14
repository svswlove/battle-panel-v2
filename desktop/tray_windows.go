// 职责：纯 Win32 系统托盘常驻管家（Shell_NotifyIconW + 4 态嵌入图标 + 63 字 Tooltip + 主人拍板 8 项右键菜单与 6 个实时 MF_CHECKED 开关 + 文件夹/离线补丁选择框）。
// 上游：main.go 启动后进入 RunTrayLoop，接收用户左键/右键交互与 AppRuntime 状态回调。
// 下游：零 CGO，所有菜单项与偏好开关实时同步 state/launcher.json 与注册表。
package main

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"syscall"
	"time"
	"unicode/utf16"
	"unsafe"
)

const (
	wmDestroy        = 0x0002
	wmContextMenu    = 0x007B
	wmCommand        = 0x0111
	wmApp            = 0x8000
	wmTrayCallback   = wmApp + 1
	wmTrayUpdateIcon = wmApp + 2
	wmTrayBalloon    = wmApp + 3
	wmLButtonUp      = 0x0202
	wmLButtonDblClk  = 0x0203
	wmRButtonUp      = 0x0205

	nimAdd        = 0x00000000
	nimModify     = 0x00000001
	nimDelete     = 0x00000002
	nifMessage    = 0x00000001
	nifIcon       = 0x00000002
	nifTip        = 0x00000004
	nifInfo       = 0x00000010
	niifInfo      = 0x00000001

	mfString      = 0x00000000
	mfChecked     = 0x00000008
	mfPopup       = 0x00000010
	mfSeparator   = 0x00000800
	tpmRightAlign = 0x0008
	tpmBottomAlign = 0x0020
	tpmReturnCmd  = 0x0100
)

const (
	cmdOpenWindow       = 1001
	cmdDataOpenSetup    = 1101
	cmdDataPickDir      = 1102
	cmdDataSwitchDemo   = 1103
	cmdDataSwitchReal   = 1104
	cmdUpdateCheckNow   = 1201
	cmdUpdateOfflineZip = 1202
	cmdUpdateRollback   = 1203
	cmdDailyNow         = 1301
	cmdPrefIdleSleep    = 1401
	cmdPrefAutoCheck    = 1402
	cmdPrefAutoUpdStart = 1403
	cmdPrefAutoDaily    = 1404
	cmdPrefAutoOpenWin  = 1405
	cmdPrefAutostart    = 1406
	cmdOpenExternalWeb  = 1407
	cmdDiagCopy         = 1501
	cmdDirData          = 1601
	cmdDirLogs          = 1602
	cmdDirRoot          = 1603
	cmdSafeExit         = 1701
)

var (
	shell32DLL              = syscall.NewLazyDLL("shell32.dll")
	procShellNotifyIconW    = shell32DLL.NewProc("Shell_NotifyIconW")
	comdlg32DLL             = syscall.NewLazyDLL("comdlg32.dll")
	procGetOpenFileNameW    = comdlg32DLL.NewProc("GetOpenFileNameW")
	procRegisterClassExW    = user32DLL.NewProc("RegisterClassExW")
	procCreateWindowExW     = user32DLL.NewProc("CreateWindowExW")
	procDefWindowProcW      = user32DLL.NewProc("DefWindowProcW")
	procDestroyWindow       = user32DLL.NewProc("DestroyWindow")
	procPostQuitMessage     = user32DLL.NewProc("PostQuitMessage")
	procGetMessageW         = user32DLL.NewProc("GetMessageW")
	procTranslateMessage    = user32DLL.NewProc("TranslateMessage")
	procDispatchMessageW    = user32DLL.NewProc("DispatchMessageW")
	procCreatePopupMenu     = user32DLL.NewProc("CreatePopupMenu")
	procAppendMenuW         = user32DLL.NewProc("AppendMenuW")
	procTrackPopupMenu      = user32DLL.NewProc("TrackPopupMenu")
	procDestroyMenu         = user32DLL.NewProc("DestroyMenu")
	procGetCursorPos        = user32DLL.NewProc("GetCursorPos")
	procGetModuleHandleW    = kernel32DLL.NewProc("GetModuleHandleW")
)

type wndClassExW struct {
	cbSize        uint32
	style         uint32
	lpfnWndProc   uintptr
	cbClsExtra    int32
	cbWndExtra    int32
	hInstance     uintptr
	hIcon         uintptr
	hCursor       uintptr
	hbrBackground uintptr
	lpszMenuName  *uint16
	lpszClassName *uint16
	hIconSm       uintptr
}

type winPoint struct {
	X, Y int32
}

type winMsg struct {
	Hwnd    uintptr
	Message uint32
	WParam  uintptr
	LParam  uintptr
	Time    uint32
	Pt      winPoint
}

type notifyIconDataW struct {
	cbSize           uint32
	hWnd             uintptr
	uID              uint32
	uFlags           uint32
	uCallbackMessage uint32
	hIcon            uintptr
	szTip            [128]uint16
	dwState          uint32
	dwStateMask      uint32
	szInfo           [256]uint16
	uVersion         uint32
	szInfoTitle      [64]uint16
	dwInfoFlags      uint32
	guidItem         [16]byte
	hBalloonIcon     uintptr
}

type trayManager struct {
	rt           *AppRuntime
	hwnd         uintptr
	activateMsg  uint32
	icons        map[BackendState]uintptr
	balloonMu    sync.Mutex
	balloonTitle string
	balloonBody  string
}

var globalTray *trayManager

func copyUTF16Fixed(dst []uint16, s string) {
	u := utf16.Encode([]rune(s))
	max := len(dst) - 1
	if len(u) > max {
		u = u[:max]
	}
	for i := range dst {
		dst[i] = 0
	}
	copy(dst, u)
}

func (tm *trayManager) iconForState(st BackendState) uintptr {
	if h, ok := tm.icons[st]; ok && h != 0 {
		return h
	}
	return tm.icons[StateRunning]
}

func (tm *trayManager) stateLabel(st BackendState) string {
	switch st {
	case StateRunning:
		return "运行中"
	case StateStarting:
		return "启动中"
	case StateSleeping:
		return "休眠省电"
	case StateUpdating:
		return "更新中"
	case StateError:
		return "异常"
	default:
		return "待机"
	}
}

func (tm *trayManager) updateIconAndTip(add bool) {
	st := tm.rt.State()
	cfg, paths := tm.rt.GetConfig()
	health := DetectDataHealth(paths, cfg)
	tip := FormatTrayTooltip(tm.stateLabel(st), tm.rt.GatewayPort, health.Mode, health.LatestTradeDay)

	var nid notifyIconDataW
	nid.cbSize = uint32(unsafe.Sizeof(nid))
	nid.hWnd = tm.hwnd
	nid.uID = 1
	nid.uFlags = nifMessage | nifIcon | nifTip
	nid.uCallbackMessage = wmTrayCallback
	nid.hIcon = tm.iconForState(st)
	copyUTF16Fixed(nid.szTip[:], tip)

	op := uintptr(nimModify)
	if add {
		op = nimAdd
	}
	_, _, _ = procShellNotifyIconW.Call(op, uintptr(unsafe.Pointer(&nid)))
}

func (tm *trayManager) showBalloon(title, body string) {
	if tm == nil || tm.hwnd == 0 {
		return
	}
	var nid notifyIconDataW
	nid.cbSize = uint32(unsafe.Sizeof(nid))
	nid.hWnd = tm.hwnd
	nid.uID = 1
	nid.uFlags = nifInfo
	nid.dwInfoFlags = niifInfo
	copyUTF16Fixed(nid.szInfoTitle[:], TruncateTooltip(title, 60))
	copyUTF16Fixed(nid.szInfo[:], TruncateTooltip(body, 240))
	_, _, _ = procShellNotifyIconW.Call(nimModify, uintptr(unsafe.Pointer(&nid)))
}

func appendMenuItem(menu uintptr, flags uintptr, id uintptr, label string) {
	ptr, _ := syscall.UTF16PtrFromString(label)
	_, _, _ = procAppendMenuW.Call(menu, flags, id, uintptr(unsafe.Pointer(ptr)))
}

func appendMenuSep(menu uintptr) {
	_, _, _ = procAppendMenuW.Call(menu, mfSeparator, 0, 0)
}

func boolFlag(checked bool) uintptr {
	if checked {
		return mfString | mfChecked
	}
	return mfString
}

func (tm *trayManager) showContextMenu() {
	cfg, _ := tm.rt.GetConfig()

	rootMenu, _, _ := procCreatePopupMenu.Call()
	defer procDestroyMenu.Call(rootMenu)

	// 1. 打开作战面板窗口
	appendMenuItem(rootMenu, mfString, cmdOpenWindow, "🖥️ 打开作战面板窗口")

	// 2. 数据源与同花顺 Key ▸
	dataSub, _, _ := procCreatePopupMenu.Call()
	appendMenuItem(dataSub, mfString, cmdDataOpenSetup, "打开 /setup 引导中心与同花顺 Key 配置")
	appendMenuItem(dataSub, mfString, cmdDataPickDir, "选择已有数据包目录…")
	appendMenuSep(dataSub)
	appendMenuItem(dataSub, boolFlag(strings.EqualFold(cfg.Mode, "DEMO")), cmdDataSwitchDemo, "切换 3 秒内置 DEMO 演示")
	appendMenuItem(dataSub, boolFlag(!strings.EqualFold(cfg.Mode, "DEMO")), cmdDataSwitchReal, "切换 REAL 真实数据模式")
	appendMenuItem(rootMenu, mfPopup, dataSub, "📂 数据源与同花顺 Key")

	// 3. 检查热更新 ▸
	updSub, _, _ := procCreatePopupMenu.Call()
	appendMenuItem(updSub, mfString, cmdUpdateCheckNow, "立即在线检查热更新")
	appendMenuItem(updSub, mfString, cmdUpdateOfflineZip, "导入本地离线补丁 (.zip)…")
	appendMenuItem(updSub, mfString, cmdUpdateRollback, "回退上一版本 (app.prev)")
	appendMenuItem(rootMenu, mfPopup, updSub, "🔄 检查热更新")

	// 4. 立即执行盘后日更
	appendMenuItem(rootMenu, mfString, cmdDailyNow, "📊 立即执行盘后日更")

	// 5. 偏好与自动化设置 ▸（6 个实时可勾选开关 + 外部浏览器）
	prefSub, _, _ := procCreatePopupMenu.Call()
	appendMenuItem(prefSub, boolFlag(cfg.IdleSleepEnabled), cmdPrefIdleSleep, "闲时自动休眠省内存")
	appendMenuItem(prefSub, boolFlag(cfg.AutoCheckUpdate), cmdPrefAutoCheck, "自动检查新版本并气泡提示")
	appendMenuItem(prefSub, boolFlag(cfg.AutoUpdateOnStart), cmdPrefAutoUpdStart, "启动前自动静默热更到最新版")
	appendMenuItem(prefSub, boolFlag(cfg.AutoDailyUpdate), cmdPrefAutoDaily, "交易日 16:15 自动执行盘后日更")
	appendMenuItem(prefSub, boolFlag(cfg.AutoOpenWindow), cmdPrefAutoOpenWin, "手动双击时自动打开面板窗口")
	appendMenuItem(prefSub, boolFlag(cfg.Autostart), cmdPrefAutostart, "开机自动启动")
	appendMenuSep(prefSub)
	appendMenuItem(prefSub, mfString, cmdOpenExternalWeb, "🌐 在外部浏览器中打开面板")
	appendMenuItem(rootMenu, mfPopup, prefSub, "⚙️ 偏好与自动化设置")

	// 6. 一键自检与复制脱敏排障卡
	appendMenuItem(rootMenu, mfString, cmdDiagCopy, "🩺 一键自检与复制脱敏排障卡")

	// 7. 打开目录 ▸
	dirSub, _, _ := procCreatePopupMenu.Call()
	appendMenuItem(dirSub, mfString, cmdDirData, "打开 data/ 数据目录")
	appendMenuItem(dirSub, mfString, cmdDirLogs, "打开 logs/ 日志目录")
	appendMenuItem(dirSub, mfString, cmdDirRoot, "打开程序根目录")
	appendMenuItem(rootMenu, mfPopup, dirSub, "📁 打开目录")

	appendMenuSep(rootMenu)
	// 8. 安全退出
	appendMenuItem(rootMenu, mfString, cmdSafeExit, "⏻ 安全退出")

	var pt winPoint
	_, _, _ = procGetCursorPos.Call(uintptr(unsafe.Pointer(&pt)))
	_, _, _ = procSetForegroundWindow.Call(tm.hwnd)
	cmdID, _, _ := procTrackPopupMenu.Call(
		rootMenu,
		tpmRightAlign|tpmBottomAlign|tpmReturnCmd,
		uintptr(pt.X),
		uintptr(pt.Y),
		0,
		tm.hwnd,
		0,
	)
	// KB135788：TrackPopupMenu 后发送空消息避免菜单失焦粘滞
	_, _, _ = procPostMessageW.Call(tm.hwnd, 0, 0, 0)
	if cmdID != 0 {
		tm.handleMenuCommand(int(cmdID))
	}
}

func (tm *trayManager) openMainOrSetup() {
	tm.rt.SyncExternalConfigIfChanged()
	cfg, paths := tm.rt.GetConfig()
	h := DetectDataHealth(paths, cfg)
	if !h.ReadyForPanel() || strings.TrimSpace(cfg.Mode) == "" {
		tm.rt.OpenOrActivateWindow("/setup", "作战面板 v2 · 引导设置")
		return
	}
	tm.rt.StartBackendAsync()
	tm.rt.OpenOrActivateWindow("/v2/", "作战面板 v2 · Battle Panel")
}

func (tm *trayManager) handleMenuCommand(id int) {
	switch id {
	case cmdOpenWindow:
		tm.openMainOrSetup()

	case cmdDataOpenSetup:
		tm.rt.OpenOrActivateWindow("/setup", "作战面板 v2 · 引导设置")

	case cmdDataPickDir:
		go func() {
			picked, err := PickFolderDialog("请选择作战面板数据包目录（包含 data/ 或 *.db）")
			if err != nil || strings.TrimSpace(picked) == "" {
				return
			}
			wsDir, dataDir, ok := ResolveSelectedDataDir(picked)
			if !ok {
				ShowMessageBox("目录未包含核心数据库", "所选文件夹中未找到核心行情数据库（amv_board.db）。\n\n若您是首次使用尚无旧数据包，请打开 /setup 引导中心，点击「立即 3 秒体验 DEMO」或「开始 19 步联网初始化」自动生成数据！", 0x30)
				return
			}
			_ = os.MkdirAll(filepath.Join(dataDir, "panel"), 0o755)
			_ = tm.rt.UpdateConfig(func(c *LauncherConfig) {
				c.Mode = "REAL"
				c.WorkspaceDir = wsDir
				c.DataDir = dataDir
			})
			tm.rt.StartBackendAsync()
			tm.rt.OpenOrActivateWindow("/v2/", "作战面板 v2 · Battle Panel")
		}()

	case cmdDataSwitchDemo:
		go func() {
			if err := tm.rt.RunSeedDemo(); err != nil {
				tm.showBalloon("切换 DEMO 失败", err.Error())
				return
			}
			tm.rt.OpenOrActivateWindow("/setup", "作战面板 v2 · 引导设置")
		}()

	case cmdDataSwitchReal:
		_ = tm.rt.UpdateConfig(func(c *LauncherConfig) {
			c.Mode = "REAL"
		})
		tm.openMainOrSetup()

	case cmdUpdateCheckNow:
		go tm.checkAndApplyUpdate(false)

	case cmdUpdateOfflineZip:
		go func() {
			zipPath, err := PickZipFileDialog("选择离线热更新补丁包 (.zip)")
			if err != nil || zipPath == "" {
				return
			}
			cfg, _ := tm.rt.GetConfig()
			err = ApplyPatchAtomic(
				tm.rt.Root, zipPath, nil, cfg.TrustedPublicKey, true,
				func() { tm.rt.StopBackend(false) },
				func(t time.Duration) error { return tm.rt.EnsureBackendRunning(t) },
			)
			if err != nil {
				ShowMessageBox("离线补丁导入失败", err.Error(), 0x10)
				return
			}
			tm.showBalloon("离线热更新成功", "补丁已原子替换并通过 10 秒健康检查")
		}()

	case cmdUpdateRollback:
		go func() {
			err := RollbackToPrevApp(
				tm.rt.Root,
				func() { tm.rt.StopBackend(false) },
				func(t time.Duration) error { return tm.rt.EnsureBackendRunning(t) },
			)
			if err != nil {
				ShowMessageBox("回退失败", err.Error(), 0x30)
				return
			}
			tm.showBalloon("已回退上一版本", "作战面板已安全切回 state/app.prev 快照")
		}()

	case cmdDailyNow:
		go func() {
			dec, err := tm.rt.RunDailyUpdate(false, false, false, false)
			if err != nil {
				ShowMessageBox("无法启动盘后日更", err.Error(), 0x30)
				return
			}
			if !dec.Allowed {
				ShowMessageBox("90/128 口径防串味拦截", dec.Reason+"\n\n将为您打开引导页完成配置。", 0x30)
				tm.rt.OpenOrActivateWindow("/setup", "作战面板 v2 · 引导设置")
				return
			}
			tm.showBalloon("盘后日更已启动", dec.Reason)
		}()

	case cmdPrefIdleSleep:
		_ = tm.rt.UpdateConfig(func(c *LauncherConfig) { c.IdleSleepEnabled = !c.IdleSleepEnabled })
	case cmdPrefAutoCheck:
		_ = tm.rt.UpdateConfig(func(c *LauncherConfig) { c.AutoCheckUpdate = !c.AutoCheckUpdate })
	case cmdPrefAutoUpdStart:
		_ = tm.rt.UpdateConfig(func(c *LauncherConfig) { c.AutoUpdateOnStart = !c.AutoUpdateOnStart })
	case cmdPrefAutoDaily:
		_ = tm.rt.UpdateConfig(func(c *LauncherConfig) { c.AutoDailyUpdate = !c.AutoDailyUpdate })
	case cmdPrefAutoOpenWin:
		_ = tm.rt.UpdateConfig(func(c *LauncherConfig) { c.AutoOpenWindow = !c.AutoOpenWindow })
	case cmdPrefAutostart:
		cfg, _ := tm.rt.GetConfig()
		next := !cfg.Autostart
		if err := SetAutostart(next); err != nil {
			ShowMessageBox("设置开机自启失败", err.Error(), 0x10)
		} else {
			_ = tm.rt.UpdateConfig(func(c *LauncherConfig) { c.Autostart = next })
		}

	case cmdOpenExternalWeb:
		url := fmt.Sprintf("http://127.0.0.1:%d/v2/", tm.rt.GatewayPort)
		tm.rt.StartBackendAsync()
		_ = exec.Command("rundll32", "url.dll,FileProtocolHandler", url).Start()

	case cmdDiagCopy:
		diag := tm.rt.BuildDiagSnapshot()
		card := BuildSanitizedDiagCard(diag)
		_ = CopyTextToClipboard(card)
		ShowMessageBox("已复制脱敏排障卡到剪贴板", card, 0x40)

	case cmdDirData:
		_, paths := tm.rt.GetConfig()
		_ = os.MkdirAll(paths.DataDir, 0o755)
		_ = exec.Command("explorer.exe", paths.DataDir).Start()
	case cmdDirLogs:
		_, paths := tm.rt.GetConfig()
		_ = os.MkdirAll(paths.LogsDir, 0o755)
		_ = exec.Command("explorer.exe", paths.LogsDir).Start()
	case cmdDirRoot:
		_ = exec.Command("explorer.exe", tm.rt.Root).Start()

	case cmdSafeExit:
		// 立即移除托盘图标并异步回收子进程，带 2 秒兜底强制退出，确保永不卡死
		var nid notifyIconDataW
		nid.cbSize = uint32(unsafe.Sizeof(nid))
		nid.hWnd = tm.hwnd
		nid.uID = 1
		_, _, _ = procShellNotifyIconW.Call(nimDelete, uintptr(unsafe.Pointer(&nid)))
		go func() {
			done := make(chan struct{})
			go func() {
				tm.rt.Shutdown()
				close(done)
			}()
			select {
			case <-done:
			case <-time.After(2 * time.Second):
			}
			os.Exit(0)
		}()
		_, _, _ = procDestroyWindow.Call(tm.hwnd)
	}
}

func (tm *trayManager) checkAndApplyUpdate(silent bool) {
	cfg, _ := tm.rt.GetConfig()
	m, _, err := FetchLatestManifest(context.Background(), cfg.UpdateSources)
	if err != nil {
		if !silent {
			ShowMessageBox("检查热更新失败", "暂无法连接更新源："+err.Error()+"\n\n您也可以使用「导入本地离线补丁 (.zip)」升级。", 0x30)
		}
		return
	}
	if m.Version == cfg.CurrentAppVersion {
		if !silent {
			tm.showBalloon("已是最新版本", "当前版本："+m.Version)
		}
		return
	}
	if silent && !cfg.AutoUpdateOnStart {
		tm.showBalloon("发现新版本 "+m.Version, m.Summary+"（右键托盘即可一键 1.5MB 热更新）")
		return
	}
	dlPath, err := DownloadToTempFile(context.Background(), m.URL, tm.rt.Root)
	if err != nil {
		if !silent {
			ShowMessageBox("下载热更新失败", err.Error(), 0x30)
		}
		return
	}
	defer os.Remove(dlPath)

	err = ApplyPatchAtomic(
		tm.rt.Root, dlPath, m, cfg.TrustedPublicKey, cfg.AllowUnsignedLocal,
		func() { tm.rt.StopBackend(false) },
		func(t time.Duration) error { return tm.rt.EnsureBackendRunning(t) },
	)
	if err != nil {
		if !silent {
			ShowMessageBox("热更新未应用（已保护当前版本）", err.Error(), 0x30)
		}
		return
	}
	_ = tm.rt.UpdateConfig(func(c *LauncherConfig) {
		c.CurrentAppVersion = m.Version
	})
	tm.showBalloon("热更新完成 · "+m.Version, m.Summary)
}

func trayWndProc(hwnd uintptr, msg uint32, wParam, lParam uintptr) uintptr {
	tm := globalTray
	if tm != nil && msg == tm.activateMsg && tm.activateMsg != 0 {
		tm.openMainOrSetup()
		return 0
	}
	switch msg {
	case wmTrayCallback:
		switch uint32(lParam) {
		case wmLButtonUp, wmLButtonDblClk:
			if tm != nil {
				tm.openMainOrSetup()
			}
		case wmRButtonUp, wmContextMenu:
			if tm != nil {
				tm.showContextMenu()
			}
		}
		return 0
	case wmCommand:
		if tm != nil {
			cmdID := int(wParam & 0xFFFF)
			if cmdID != 0 {
				tm.handleMenuCommand(cmdID)
			}
		}
		return 0
	case wmTrayUpdateIcon:
		if tm != nil {
			tm.updateIconAndTip(false)
		}
		return 0
	case wmTrayBalloon:
		if tm != nil {
			tm.balloonMu.Lock()
			title, body := tm.balloonTitle, tm.balloonBody
			tm.balloonMu.Unlock()
			tm.showBalloon(title, body)
		}
		return 0
	case wmDestroy:
		if tm != nil {
			var nid notifyIconDataW
			nid.cbSize = uint32(unsafe.Sizeof(nid))
			nid.hWnd = hwnd
			nid.uID = 1
			_, _, _ = procShellNotifyIconW.Call(nimDelete, uintptr(unsafe.Pointer(&nid)))
		}
		_, _, _ = procPostQuitMessage.Call(0)
		return 0
	}
	r, _, _ := procDefWindowProcW.Call(hwnd, uintptr(msg), wParam, lParam)
	return r
}

// RunTrayLoop 启动系统托盘消息循环（阻塞直到用户点击「安全退出」）。
func RunTrayLoop(rt *AppRuntime, openInitialWindow bool) error {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	hInst, _, _ := procGetModuleHandleW.Call(0)
	clsName, _ := syscall.UTF16PtrFromString("BattlePanelV2TrayWindowClass")
	winTitle, _ := syscall.UTF16PtrFromString("BattlePanelV2Tray")

	wc := wndClassExW{
		cbSize:        uint32(unsafe.Sizeof(wndClassExW{})),
		lpfnWndProc:   syscall.NewCallback(trayWndProc),
		hInstance:     hInst,
		lpszClassName: clsName,
	}
	_, _, _ = procRegisterClassExW.Call(uintptr(unsafe.Pointer(&wc)))

	hwnd, _, err := procCreateWindowExW.Call(
		0,
		uintptr(unsafe.Pointer(clsName)),
		uintptr(unsafe.Pointer(winTitle)),
		0, 0, 0, 0, 0, 0, 0, hInst, 0,
	)
	if hwnd == 0 {
		return fmt.Errorf("CreateWindowExW failed: %w", err)
	}

	actPtr, _ := syscall.UTF16PtrFromString(activateWindowMsgName)
	actMsg, _, _ := procRegisterWindowMessageW.Call(uintptr(unsafe.Pointer(actPtr)))

	tm := &trayManager{
		rt:          rt,
		hwnd:        hwnd,
		activateMsg: uint32(actMsg),
		icons: map[BackendState]uintptr{
			StateRunning:  createIconFromICOBytes(icoTrayRunning, 32),
			StateStarting: createIconFromICOBytes(icoTrayUpdating, 32),
			StateUpdating: createIconFromICOBytes(icoTrayUpdating, 32),
			StateSleeping: createIconFromICOBytes(icoTraySleeping, 32),
			StateStopped:  createIconFromICOBytes(icoTraySleeping, 32),
			StateError:    createIconFromICOBytes(icoTrayError, 32),
		},
	}
	globalTray = tm
	tm.updateIconAndTip(true)

	rt.SetCallbacks(
		func(_ BackendState) {
			_, _, _ = procPostMessageW.Call(hwnd, wmTrayUpdateIcon, 0, 0)
		},
		func(title, body string) {
			tm.balloonMu.Lock()
			tm.balloonTitle = title
			tm.balloonBody = body
			tm.balloonMu.Unlock()
			_, _, _ = procPostMessageW.Call(hwnd, wmTrayBalloon, 0, 0)
		},
	)

	// 启动后检查是否需要自动查更或开窗
	cfg, _ := rt.GetConfig()
	if cfg.AutoCheckUpdate || cfg.AutoUpdateOnStart {
		go func() {
			time.Sleep(3 * time.Second)
			tm.checkAndApplyUpdate(true)
		}()
	}
	if openInitialWindow {
		go func() {
			time.Sleep(150 * time.Millisecond)
			tm.openMainOrSetup()
		}()
	}

	var m winMsg
	for {
		ret, _, _ := procGetMessageW.Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(ret) <= 0 {
			break
		}
		_, _, _ = procTranslateMessage.Call(uintptr(unsafe.Pointer(&m)))
		_, _, _ = procDispatchMessageW.Call(uintptr(unsafe.Pointer(&m)))
	}
	return nil
}

// PickFolderDialog 调用原生文件夹选择对话框（TopMost 隐藏宿主窗体，防止藏在 WebView2 后面）。
func PickFolderDialog(desc string) (string, error) {
	ps := fmt.Sprintf(
		`Add-Type -AssemblyName System.Windows.Forms; $owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true; $owner.StartPosition = 'CenterScreen'; $f = New-Object System.Windows.Forms.FolderBrowserDialog; $f.Description = '%s'; $f.ShowNewFolderButton = $false; if ($f.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $f.SelectedPath }; $owner.Dispose()`,
		strings.ReplaceAll(desc, "'", "''"),
	)
	cmd := exec.Command("powershell.exe", "-NoProfile", "-STA", "-Command", ps)
	ApplyNoWindow(cmd)
	out, err := cmd.Output()
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(out)), nil
}

type openFileNameW struct {
	lStructSize       uint32
	hwndOwner         uintptr
	hInstance         uintptr
	lpstrFilter       *uint16
	lpstrCustomFilter *uint16
	nMaxCustFilter    uint32
	nFilterIndex      uint32
	lpstrFile         *uint16
	nMaxFile          uint32
	lpstrFileTitle    *uint16
	nMaxFileTitle     uint32
	lpstrInitialDir   *uint16
	lpstrTitle        *uint16
	Flags             uint32
	nFileOffset       uint16
	nFileExtension    uint16
	lpstrDefExt       *uint16
	lCustData         uintptr
	lpfnHook          uintptr
	lpTemplateName    *uint16
	pvReserved        unsafe.Pointer
	dwReserved        uint32
	FlagsEx           uint32
}

// PickZipFileDialog 使用原生 Win32 GetOpenFileNameW 选择离线 .zip 补丁包。
func PickZipFileDialog(title string) (string, error) {
	buf := make([]uint16, 1024)
	filter := utf16.Encode([]rune("离线热更新补丁 (*.zip)\x00*.zip\x00所有文件 (*.*)\x00*.*\x00\x00"))
	titlePtr, _ := syscall.UTF16PtrFromString(title)
	ofn := openFileNameW{
		lStructSize: uint32(unsafe.Sizeof(openFileNameW{})),
		lpstrFilter: &filter[0],
		lpstrFile:   &buf[0],
		nMaxFile:    uint32(len(buf)),
		lpstrTitle:  titlePtr,
		Flags:       0x00001000 | 0x00000800, // OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST
	}
	ok, _, _ := procGetOpenFileNameW.Call(uintptr(unsafe.Pointer(&ofn)))
	if ok == 0 {
		return "", nil
	}
	return syscall.UTF16ToString(buf), nil
}
