// 职责：Windows 系统代理感知（环境变量优先 + 注册表 HKCU\Internet Settings 兜底）与热更专用 HTTP Transport（快速失败超时）。
// 上游：updater.go（FetchLatestManifest / DownloadPatchWithFallback）。
// 下游：零 CGO、零外部依赖，纯 syscall 调 advapi32.dll 读注册表；回环与内网地址一律直连，不走任何代理。
package main

import (
	"crypto/tls"
	"net"
	"net/http"
	"net/url"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

var (
	advapi32DLL          = syscall.NewLazyDLL("advapi32.dll")
	procRegOpenKeyExW    = advapi32DLL.NewProc("RegOpenKeyExW")
	procRegQueryValueExW = advapi32DLL.NewProc("RegQueryValueExW")
	procRegCloseKey      = advapi32DLL.NewProc("RegCloseKey")
)

const (
	hkeyCurrentUser        = uintptr(0x80000001) // HKEY_CURRENT_USER
	keyRead                = uint32(0x20019)     // KEY_READ
	regDWORD               = uint32(4)           // REG_DWORD
	windowsInternetSetting = `Software\Microsoft\Windows\CurrentVersion\Internet Settings`
)

// readWindowsSystemProxy 读取 HKCU\...\Internet Settings 的 ProxyEnable 与 ProxyServer。
// 读取失败或 ProxyEnable=0 时返回 enabled=false（调用方直连）。
func readWindowsSystemProxy() (proxyServer string, enabled bool) {
	subKey, err := syscall.UTF16PtrFromString(windowsInternetSetting)
	if err != nil {
		return "", false
	}
	var hKey uintptr
	ret, _, _ := procRegOpenKeyExW.Call(
		hkeyCurrentUser,
		uintptr(unsafe.Pointer(subKey)),
		0,
		uintptr(keyRead),
		uintptr(unsafe.Pointer(&hKey)),
	)
	if ret != 0 || hKey == 0 {
		return "", false
	}
	defer procRegCloseKey.Call(hKey)

	// 1) ProxyEnable (REG_DWORD)
	nameEnable, _ := syscall.UTF16PtrFromString("ProxyEnable")
	var valType, valSize uint32
	var dword uint32
	valSize = uint32(unsafe.Sizeof(dword))
	ret, _, _ = procRegQueryValueExW.Call(
		hKey,
		uintptr(unsafe.Pointer(nameEnable)),
		0,
		uintptr(unsafe.Pointer(&valType)),
		uintptr(unsafe.Pointer(&dword)),
		uintptr(unsafe.Pointer(&valSize)),
	)
	if ret != 0 || valType != regDWORD || dword == 0 {
		return "", false
	}

	// 2) ProxyServer (REG_SZ)：先查询字节长度，再一次性读入
	nameServer, _ := syscall.UTF16PtrFromString("ProxyServer")
	valType, valSize = 0, 0
	ret, _, _ = procRegQueryValueExW.Call(
		hKey,
		uintptr(unsafe.Pointer(nameServer)),
		0,
		uintptr(unsafe.Pointer(&valType)),
		0,
		uintptr(unsafe.Pointer(&valSize)),
	)
	if ret != 0 || valSize == 0 || valSize > 16*1024 {
		return "", false
	}
	buf := make([]uint16, valSize/2+1)
	valSize = uint32(len(buf) * 2)
	ret, _, _ = procRegQueryValueExW.Call(
		hKey,
		uintptr(unsafe.Pointer(nameServer)),
		0,
		uintptr(unsafe.Pointer(&valType)),
		uintptr(unsafe.Pointer(&buf[0])),
		uintptr(unsafe.Pointer(&valSize)),
	)
	if ret != 0 {
		return "", false
	}
	return strings.TrimSpace(syscall.UTF16ToString(buf)), true
}

// shouldBypassProxy 判断目标主机是否属本机回环或内网直连地址（这些地址绝不走代理）。
func shouldBypassProxy(host string) bool {
	h := strings.ToLower(strings.TrimSpace(host))
	h = strings.TrimSuffix(h, ".")
	if h == "" {
		return false
	}
	if h == "localhost" || strings.HasSuffix(h, ".localhost") {
		return true
	}
	if ip := net.ParseIP(strings.Trim(h, "[]")); ip != nil {
		if ip.IsLoopback() || ip.IsPrivate() || ip.IsLinkLocalUnicast() || ip.IsUnspecified() {
			return true
		}
	}
	return false
}

// normalizeProxyEntry 把单条代理地址补全为带 scheme 的 URL 字符串。
// 裸 host:port 补 http://；socks 补 socks5://；已带 scheme 的原样返回。
func normalizeProxyEntry(key, value string) string {
	v := strings.TrimSpace(value)
	if v == "" {
		return ""
	}
	if strings.Contains(v, "://") {
		return v
	}
	if strings.HasPrefix(key, "socks") {
		return "socks5://" + v
	}
	return "http://" + v
}

func parseProxyURLOrNil(raw string) *url.URL {
	u, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || u.Host == "" {
		return nil
	}
	return u
}

// parseProxyServerString 解析 Windows ProxyServer 字符串，按请求 scheme 选中代理。
// 兼容：裸 host:port、分号分隔的 http=...;https=...;socks=...；https 请求次选 http 键，再退 socks。
func parseProxyServerString(proxyServer, scheme string) *url.URL {
	raw := strings.TrimSpace(proxyServer)
	if raw == "" {
		return nil
	}
	entries := strings.FieldsFunc(raw, func(r rune) bool {
		return r == ';' || r == ' ' || r == '\t' || r == '\n' || r == '\r'
	})
	byKey := map[string]string{}
	var bare string
	for _, e := range entries {
		e = strings.TrimSpace(e)
		if e == "" {
			continue
		}
		if idx := strings.IndexByte(e, '='); idx > 0 {
			k := strings.ToLower(strings.TrimSpace(e[:idx]))
			v := strings.TrimSpace(e[idx+1:])
			if v != "" {
				byKey[k] = v
			}
			continue
		}
		if bare == "" {
			bare = e
		}
	}
	if len(byKey) == 0 {
		if bare == "" {
			return nil
		}
		return parseProxyURLOrNil(normalizeProxyEntry("http", bare))
	}

	order := []string{}
	if scheme != "" {
		order = append(order, strings.ToLower(scheme))
	}
	order = append(order, "http", "socks")
	tried := map[string]bool{}
	for _, k := range order {
		if tried[k] {
			continue
		}
		tried[k] = true
		v, ok := byKey[k]
		if !ok || v == "" {
			continue
		}
		if u := parseProxyURLOrNil(normalizeProxyEntry(k, v)); u != nil {
			return u
		}
	}
	return nil
}

// parseSystemProxy 把 ProxyEnable + ProxyServer 解析为指定请求目标的代理地址。
// ProxyEnable=0、ProxyServer 为空、目标为回环/内网地址时一律返回 nil（直连）。
func parseSystemProxy(proxyServer string, proxyEnable bool, reqURL *url.URL) *url.URL {
	if !proxyEnable || reqURL == nil {
		return nil
	}
	if shouldBypassProxy(reqURL.Hostname()) {
		return nil
	}
	return parseProxyServerString(proxyServer, strings.ToLower(reqURL.Scheme))
}

// resolveProxyForRequest 是代理选择的可注入核心：回环/内网直连 → 环境变量 → Windows 系统代理 → 直连。
func resolveProxyForRequest(
	req *http.Request,
	envProxy func(*http.Request) (*url.URL, error),
	sysProxy func() (string, bool),
) (*url.URL, error) {
	if req == nil || req.URL == nil {
		return nil, nil
	}
	if shouldBypassProxy(req.URL.Hostname()) {
		return nil, nil
	}
	if envProxy != nil {
		u, err := envProxy(req)
		if err != nil || u != nil {
			return u, err
		}
	}
	if sysProxy != nil {
		if server, enabled := sysProxy(); enabled {
			if u := parseSystemProxy(server, true, req.URL); u != nil {
				return u, nil
			}
		}
	}
	return nil, nil
}

// systemProxyFunc 热更专用 Transport 的 Proxy 选择函数（环境变量优先，注册表兜底）。
func systemProxyFunc(req *http.Request) (*url.URL, error) {
	return resolveProxyForRequest(req, http.ProxyFromEnvironment, readWindowsSystemProxy)
}

// newHotfixTransport 构造热更专用 HTTP Transport：
// 支持系统代理 + 连接快速失败（拨号 / TLS 握手 / 响应头各自限时），避免国内裸连 GitHub 时黑洞傻等 120 秒。
func newHotfixTransport(dialTimeout, tlsHandshakeTimeout, responseHeaderTimeout time.Duration) *http.Transport {
	return &http.Transport{
		Proxy: systemProxyFunc,
		DialContext: (&net.Dialer{
			Timeout:   dialTimeout,
			KeepAlive: 30 * time.Second,
		}).DialContext,
		TLSHandshakeTimeout:   tlsHandshakeTimeout,
		ResponseHeaderTimeout: responseHeaderTimeout,
		ExpectContinueTimeout: 1 * time.Second,
		IdleConnTimeout:       30 * time.Second,
		ForceAttemptHTTP2:     false,
		TLSNextProto:          make(map[string]func(string, *tls.Conn) http.RoundTripper),
	}
}
