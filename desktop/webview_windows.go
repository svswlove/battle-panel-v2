// 职责：独立 WebView2 桌面窗口子模式（BattlePanel.exe --webview --url=<url> --title=<title>）与父进程窗口唤起管理。
// 上游：main.go 检测到 --webview 参数时直接进入 RunWebViewWindow；tray_windows.go 调用 OpenOrActivateWindow 拉起或置顶窗口。
// 下游：纯 Go CGO_ENABLED=0 调用 github.com/jchv/go-webview2，配置 PerMonitorV2 DPI、暗色标题栏、黑曜石背景、窗口坐标记忆、单窗口置顶唤醒，缺 Runtime 时优雅引导或回退 Edge --app。
package main

import (
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"unsafe"

	"github.com/jchv/go-webview2"
)

const (
	activateWindowMsgName = "BattlePanelV2.ActivateWindow"
	dwmwaUseImmersiveDark = 20
	wmSetIcon             = 0x0080
	iconSmall             = 0
	iconBig               = 1
	swShow                = 5
	swMaximize            = 3
	swRestore             = 9
)

var (
	dwmapiDLL                    = syscall.NewLazyDLL("dwmapi.dll")
	procDwmSetWindowAttribute    = dwmapiDLL.NewProc("DwmSetWindowAttribute")
	gdi32DLL                     = syscall.NewLazyDLL("gdi32.dll")
	procCreateSolidBrush         = gdi32DLL.NewProc("CreateSolidBrush")
	procSetProcessDpiAwareCtx    = user32DLL.NewProc("SetProcessDpiAwarenessContext")
	procRegisterWindowMessageW   = user32DLL.NewProc("RegisterWindowMessageW")
	procPostMessageW             = user32DLL.NewProc("PostMessageW")
	procSendMessageW             = user32DLL.NewProc("SendMessageW")
	procShowWindow               = user32DLL.NewProc("ShowWindow")
	procSetForegroundWindow      = user32DLL.NewProc("SetForegroundWindow")
	procGetForegroundWindow      = user32DLL.NewProc("GetForegroundWindow")
	procGetWindowThreadProcessId = user32DLL.NewProc("GetWindowThreadProcessId")
	procAttachThreadInput        = user32DLL.NewProc("AttachThreadInput")
	procGetWindowRect            = user32DLL.NewProc("GetWindowRect")
	procMoveWindow               = user32DLL.NewProc("MoveWindow")
	procIsZoomed                 = user32DLL.NewProc("IsZoomed")
	procSetClassLongPtrW         = user32DLL.NewProc("SetClassLongPtrW")
	procCreateIconFromResourceEx = user32DLL.NewProc("CreateIconFromResourceEx")
	procLookupIconIdFromDirEx    = user32DLL.NewProc("LookupIconIdFromDirectoryEx")
	procMessageBoxW              = user32DLL.NewProc("MessageBoxW")
	procFindWindowW              = user32DLL.NewProc("FindWindowW")
	procFindWindowExW            = user32DLL.NewProc("FindWindowExW")
	procIsIconic                 = user32DLL.NewProc("IsIconic")
	procGetCurrentThreadId       = kernel32DLL.NewProc("GetCurrentThreadId")
)

type winRect struct {
	Left, Top, Right, Bottom int32
}

type WindowState struct {
	X         int  `json:"x"`
	Y         int  `json:"y"`
	Width     int  `json:"width"`
	Height    int  `json:"height"`
	Maximized bool `json:"maximized"`
}

func loadWindowState(root string) WindowState {
	def := WindowState{Width: 1360, Height: 860}
	b, err := os.ReadFile(filepath.Join(root, "state", "window.json"))
	if err != nil {
		return def
	}
	var st WindowState
	if err := json.Unmarshal(b, &st); err != nil {
		return def
	}
	if st.Width < 720 || st.Height < 520 {
		return def
	}
	return st
}

func saveWindowState(root string, hwnd uintptr) {
	if hwnd == 0 {
		return
	}
	var rc winRect
	r, _, _ := procGetWindowRect.Call(hwnd, uintptr(unsafe.Pointer(&rc)))
	if r == 0 {
		return
	}
	zoomed, _, _ := procIsZoomed.Call(hwnd)
	w := int(rc.Right - rc.Left)
	h := int(rc.Bottom - rc.Top)
	if w < 400 || h < 300 {
		return
	}
	st := WindowState{
		X:         int(rc.Left),
		Y:         int(rc.Top),
		Width:     w,
		Height:    h,
		Maximized: zoomed != 0,
	}
	p := filepath.Join(root, "state", "window.json")
	_ = os.MkdirAll(filepath.Dir(p), 0o755)
	if b, err := json.MarshalIndent(st, "", "  "); err == nil {
		_ = os.WriteFile(p, append(b, '\n'), 0o644)
	}
}

func enablePerMonitorV2DPI() {
	// DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
	neg4 := ^uintptr(3)
	_, _, _ = procSetProcessDpiAwareCtx.Call(neg4)
}

func applyDarkTitleBarAndObsidianBg(hwnd uintptr) {
	if hwnd == 0 {
		return
	}
	dark := int32(1)
	_, _, _ = procDwmSetWindowAttribute.Call(hwnd, dwmwaUseImmersiveDark, uintptr(unsafe.Pointer(&dark)), unsafe.Sizeof(dark))
	// #0f1218 -> COLORREF BGR = 0x0018120F
	brush, _, _ := procCreateSolidBrush.Call(0x0018120F)
	if brush != 0 {
		// GCLP_HBRBACKGROUND = -10
		gclpBg := ^uintptr(9)
		_, _, _ = procSetClassLongPtrW.Call(hwnd, gclpBg, brush)
	}
}

// createIconFromICOBytes 从多帧 .ico 字节中解码指定尺寸的 HICON。
func createIconFromICOBytes(ico []byte, desired int) uintptr {
	if len(ico) < 22 {
		return 0
	}
	count := int(ico[4]) | int(ico[5])<<8
	if count <= 0 || len(ico) < 6+count*16 {
		return 0
	}
	bestIdx := 0
	bestDiff := 99999
	for i := 0; i < count; i++ {
		off := 6 + i*16
		w := int(ico[off])
		if w == 0 {
			w = 256
		}
		diff := w - desired
		if diff < 0 {
			diff = -diff
		}
		if diff < bestDiff {
			bestDiff = diff
			bestIdx = i
		}
	}
	off := 6 + bestIdx*16
	size := int(ico[off+8]) | int(ico[off+9])<<8 | int(ico[off+10])<<16 | int(ico[off+11])<<24
	imgOff := int(ico[off+12]) | int(ico[off+13])<<8 | int(ico[off+14])<<16 | int(ico[off+15])<<24
	if imgOff < 0 || size <= 0 || imgOff+size > len(ico) {
		return 0
	}
	hIcon, _, _ := procCreateIconFromResourceEx.Call(
		uintptr(unsafe.Pointer(&ico[imgOff])),
		uintptr(size),
		1,          // TRUE = icon
		0x00030000, // version
		uintptr(desired),
		uintptr(desired),
		0,
	)
	return hIcon
}

func setWindowIcons(hwnd uintptr, ico []byte) {
	if hwnd == 0 || len(ico) == 0 {
		return
	}
	if hSmall := createIconFromICOBytes(ico, 16); hSmall != 0 {
		_, _, _ = procSendMessageW.Call(hwnd, wmSetIcon, iconSmall, hSmall)
	}
	if hBig := createIconFromICOBytes(ico, 32); hBig != 0 {
		_, _, _ = procSendMessageW.Call(hwnd, wmSetIcon, iconBig, hBig)
	}
}

// BringWindowToFront 使用 AttachThreadInput 强力抢前台，解决 Windows 后台进程无法置顶问题。
func BringWindowToFront(hwnd uintptr) {
	if hwnd == 0 {
		return
	}
	iconic, _, _ := procIsIconic.Call(hwnd)
	if iconic != 0 {
		_, _, _ = procShowWindow.Call(hwnd, swRestore)
	} else {
		_, _, _ = procShowWindow.Call(hwnd, swShow)
	}
	fg, _, _ := procGetForegroundWindow.Call()
	curTid, _, _ := procGetCurrentThreadId.Call()
	var fgTid uintptr
	if fg != 0 {
		fgTid, _, _ = procGetWindowThreadProcessId.Call(fg, 0)
	}
	if fgTid != 0 && fgTid != curTid {
		_, _, _ = procAttachThreadInput.Call(curTid, fgTid, 1)
		_, _, _ = procSetForegroundWindow.Call(hwnd)
		_, _, _ = procAttachThreadInput.Call(curTid, fgTid, 0)
	} else {
		_, _, _ = procSetForegroundWindow.Call(hwnd)
	}
}

// bringWebviewToFront 只把已存在的 WebView2 面板窗口置顶（绝不发广播消息，避免唤醒消息自激循环）。
func bringWebviewToFront() bool {
	for _, title := range []string{"作战面板 v2 · Battle Panel", "作战面板 v2 · 引导设置"} {
		tPtr, _ := syscall.UTF16PtrFromString(title)
		hwnd, _, _ := procFindWindowW.Call(0, uintptr(unsafe.Pointer(tPtr)))
		if hwnd != 0 {
			BringWindowToFront(hwnd)
			return true
		}
	}
	return false
}

// BroadcastActivateWindow 唤醒已运行的托盘主管家：精准投递 activateMsg 给托盘窗口类（class）的所有顶层窗口，
// 再按标题把已打开的面板窗口置顶。
// 严禁改回 HWND_BROADCAST：那会把唤醒消息广播给全系统每个顶层窗口（包括托盘窗口自己 + 另一个实例的托盘），
// 托盘收到又回广播 → 自激回环（窗口不断被重新拉起、点 × 秒复活、全系统消息队列被灌满卡死）。
func BroadcastActivateWindow() {
	ptr, _ := syscall.UTF16PtrFromString(activateWindowMsgName)
	msg, _, _ := procRegisterWindowMessageW.Call(uintptr(unsafe.Pointer(ptr)))
	if msg != 0 {
		cls, _ := syscall.UTF16PtrFromString(trayWindowClassName)
		var after uintptr
		for {
			hwnd, _, _ := procFindWindowExW.Call(0, after, uintptr(unsafe.Pointer(cls)), 0)
			if hwnd == 0 {
				break
			}
			_, _, _ = procPostMessageW.Call(hwnd, msg, 0, 0)
			after = hwnd
		}
	}
	bringWebviewToFront()
}

func resolveWebViewDataDir(root string) string {
	dir := filepath.Join(root, "state", "webview2_data")
	if err := os.MkdirAll(dir, 0o755); err == nil {
		probe := filepath.Join(dir, ".probe")
		if os.WriteFile(probe, []byte("ok"), 0o644) == nil {
			_ = os.Remove(probe)
			return dir
		}
	}
	local := os.Getenv("LOCALAPPDATA")
	if local == "" {
		local = os.TempDir()
	}
	fb := filepath.Join(local, "BattlePanelV2", "WebView2Data")
	_ = os.MkdirAll(fb, 0o755)
	return fb
}

// ShowMessageBox 弹出 Win32 消息框；默认附加 MB_SETFOREGROUND | MB_TOPMOST，
// 避免弹窗被置顶的 WebView2 窗口盖在背后看不见。
func ShowMessageBox(title, body string, flags uintptr) int {
	const (
		mbSetForeground = 0x00010000
		mbTopMost       = 0x00040000
	)
	tPtr, _ := syscall.UTF16PtrFromString(title)
	bPtr, _ := syscall.UTF16PtrFromString(body)
	r, _, _ := procMessageBoxW.Call(0, uintptr(unsafe.Pointer(bPtr)), uintptr(unsafe.Pointer(tPtr)), flags|mbSetForeground|mbTopMost)
	return int(r)
}

func openFallbackBrowser(targetURL string) {
	// 优先尝试 Edge --app 模式，再回退系统默认浏览器
	edgeCandidates := []string{
		filepath.Join(os.Getenv("ProgramFiles(x86)"), "Microsoft", "Edge", "Application", "msedge.exe"),
		filepath.Join(os.Getenv("ProgramFiles"), "Microsoft", "Edge", "Application", "msedge.exe"),
	}
	for _, p := range edgeCandidates {
		if fileExistsNonEmpty(p) {
			cmd := exec.Command(p, "--app="+targetURL)
			_ = cmd.Start()
			return
		}
	}
	_ = exec.Command("rundll32", "url.dll,FileProtocolHandler", targetURL).Start()
}

// RunWebViewWindow 运行独立 WebView2 桌面软件子进程（--webview 模式）。
func RunWebViewWindow(root, targetURL, title string) int {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	enablePerMonitorV2DPI()
	if strings.TrimSpace(title) == "" {
		title = "作战面板 v2 · Battle Panel"
	}
	dataPath := resolveWebViewDataDir(root)
	st := loadWindowState(root)

	w := webview2.NewWithOptions(webview2.WebViewOptions{
		Debug:     true, // 支持 F12 DevTools 与 F5 刷新
		AutoFocus: true,
		DataPath:  dataPath,
		WindowOptions: webview2.WindowOptions{
			Title:  title,
			Width:  uint(st.Width),
			Height: uint(st.Height),
			IconId: 1,
			Center: st.X == 0 && st.Y == 0,
		},
	})
	if w == nil {
		// 缺少 WebView2 Runtime：优雅弹窗引导并回退 Edge --app / 默认浏览器
		const mbIconWarning = 0x30
		const mbYesNo = 0x04
		const idYes = 6
		ans := ShowMessageBox(
			"未检测到 WebView2 桌面引擎",
			"当前电脑尚未安装 Microsoft Edge WebView2 Runtime。\n\n点击「是」将用无地址栏浏览器模式立即打开面板（同时可前往 https://go.microsoft.com/fwlink/p/?LinkId=2124703 安装官方引擎）；点击「否」直接退出。",
			mbIconWarning|mbYesNo,
		)
		if ans == idYes {
			openFallbackBrowser(targetURL)
		}
		return 0
	}
	defer w.Destroy()

	hwnd := uintptr(w.Window())
	applyDarkTitleBarAndObsidianBg(hwnd)
	setWindowIcons(hwnd, icoApp)

	if st.X > -2000 && st.Y > -2000 && (st.X != 0 || st.Y != 0) {
		_, _, _ = procMoveWindow.Call(hwnd, uintptr(st.X), uintptr(st.Y), uintptr(st.Width), uintptr(st.Height), 1)
	}
	if st.Maximized {
		_, _, _ = procShowWindow.Call(hwnd, swMaximize)
	}
	BringWindowToFront(hwnd)

	// 注入 F5 快捷刷新兼容 + /v2/ 页内可收起的暗夜琉璃悬浮胶囊（直跳 /setup 引导与更新）
	w.Init(`window.addEventListener('keydown', function(e){ if(e.key==='F5'){ e.preventDefault(); location.reload(); } });
document.addEventListener('DOMContentLoaded', function(){
  if (!location.pathname.startsWith('/v2')) return;
  if (document.getElementById('bp-setup-capsule')) return;
  var box = document.createElement('div');
  box.id = 'bp-setup-capsule';
  box.style.cssText = 'position:fixed;right:14px;bottom:14px;z-index:2147483000;display:flex;align-items:center;gap:6px;padding:6px 10px;border-radius:999px;background:rgba(15,18,24,0.86);border:1px solid rgba(138,180,248,0.28);backdrop-filter:blur(10px);box-shadow:0 8px 24px rgba(0,0,0,0.45);font-family:"Microsoft YaHei UI",sans-serif;font-size:12px;color:#dbe7f8;';
  var go = document.createElement('button');
  go.textContent = '⚙️ 引导与更新';
  go.style.cssText = 'border:none;background:transparent;color:#dbe7f8;cursor:pointer;padding:0;font-size:12px;font-weight:600;';
  go.onclick = function(){ location.href = '/setup'; };
  var hide = document.createElement('button');
  hide.textContent = '×';
  hide.title = '收起';
  hide.style.cssText = 'border:none;background:transparent;color:#8a9bb5;cursor:pointer;padding:0 2px;font-size:13px;line-height:1;';
  hide.onclick = function(){ box.style.display = 'none'; };
  box.appendChild(go);
  box.appendChild(hide);
  document.body.appendChild(box);
});
window.addEventListener('load', function(){
  if (!location.pathname.startsWith('/v2')) return;
  var dr = document.getElementById('drawer');
  if (!dr) return;
  try {
    if (window.getComputedStyle(dr).position !== 'fixed') {
      if (sessionStorage.getItem('bp_css_auto_heal') !== '1') { sessionStorage.setItem('bp_css_auto_heal', '1'); location.reload(); }
    } else {
      sessionStorage.removeItem('bp_css_auto_heal');
    }
  } catch (e) {}
});`)
	w.Navigate(targetURL)
	w.Run()

	saveWindowState(root, hwnd)
	return 0
}

// OpenOrActivateWindow 由主管家调用：若已有 WebView2 独立窗口则置顶唤醒，否则拉起 --webview 子进程。
func (r *AppRuntime) OpenOrActivateWindow(path string, title string) {
	r.TouchActivity()
	if !strings.HasPrefix(path, "/") {
		path = "/" + path
	}
	targetURL := fmt.Sprintf("http://127.0.0.1:%d%s", r.GatewayPort, path)

	r.webviewMu.Lock()
	if r.webviewCmd != nil && r.webviewCmd.Process != nil {
		samePath := r.webviewPath == path
		oldCmd := r.webviewCmd
		if samePath {
			r.webviewMu.Unlock()
			// 同路径只置顶已有窗口，绝不再发唤醒广播（否则会与托盘 activateMsg 互相触发形成无限循环）
			bringWebviewToFront()
			return
		}
		// 目标路径变化（如 /v2/ ↔ /setup）：关闭旧窗口进程并切换到新页面
		r.webviewCmd = nil
		r.webviewPath = ""
		r.webviewMu.Unlock()
		_ = oldCmd.Process.Kill()
		r.webviewMu.Lock()
	}
	exe, err := os.Executable()
	if err != nil {
		r.webviewMu.Unlock()
		openFallbackBrowser(targetURL)
		return
	}
	if strings.TrimSpace(title) == "" {
		title = "作战面板 v2 · Battle Panel"
	}
	cmd := exec.Command(exe, "--webview", "--url="+targetURL, "--title="+title)
	cmd.Dir = r.Root
	if err := cmd.Start(); err != nil {
		r.webviewMu.Unlock()
		openFallbackBrowser(targetURL)
		return
	}
	if r.Job != nil {
		_ = r.Job.AssignPID(cmd.Process.Pid)
	}
	r.webviewCmd = cmd
	r.webviewPath = path
	r.webviewMu.Unlock()

	go func(c *exec.Cmd) {
		_ = c.Wait()
		r.webviewMu.Lock()
		isActive := r.webviewCmd == c
		if isActive {
			r.webviewCmd = nil
			r.webviewPath = ""
		}
		r.webviewMu.Unlock()
		if !isActive {
			return
		}

		// 首次点 × 缩进托盘时弹一次轻气泡提示
		cfg, _ := r.GetConfig()
		if !cfg.FirstTrayTipShown {
			_ = r.UpdateConfig(func(c *LauncherConfig) {
				c.FirstTrayTipShown = true
			})
			r.notify("已缩进系统托盘", "窗口内存已 100% 释放，作战面板管家仍在右下角静默守护，点击图标可随时再次打开")
		}
	}(cmd)
}

func (r *AppRuntime) CloseWebView() {
	r.webviewMu.Lock()
	cmd := r.webviewCmd
	r.webviewCmd = nil
	r.webviewMu.Unlock()
	if cmd != nil && cmd.Process != nil {
		_ = cmd.Process.Kill()
	}
}
