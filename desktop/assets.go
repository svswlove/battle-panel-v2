// 职责：通过 Go //go:embed 将方案 A 曜石流光主图标、4 态托盘图标与内置 /setup 引导页编译进单二进制。
// 上游：desktop/assets/*.ico（@icon-artist 产出）与 desktop/ui/setup.html。
// 下游：tray_windows.go、webview_windows.go、gateway.go 直接读取嵌入字节，零外部静态资源依赖。
package main

import _ "embed"

//go:embed assets/icon_app.ico
var icoApp []byte

//go:embed assets/tray_running.ico
var icoTrayRunning []byte

//go:embed assets/tray_updating.ico
var icoTrayUpdating []byte

//go:embed assets/tray_sleeping.ico
var icoTraySleeping []byte

//go:embed assets/tray_error.ico
var icoTrayError []byte

//go:embed ui/setup.html
var setupPageHTML string
