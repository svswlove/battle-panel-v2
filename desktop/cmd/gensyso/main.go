// 职责：PE 图标与 PerMonitorV2 DPI 清单资源生成器（生成 desktop/rsrc_windows_amd64.syso）。
// 上游：desktop/assets/icon_app.ico（由 @icon-artist / tools/make_icon.ps1 生成）。
// 下游：go build 编译 BattlePanel.exe 时自动链接 rsrc_windows_amd64.syso，实现资源管理器高清图标与高分屏清晰渲染。
package main

import (
	"flag"
	"fmt"
	"os"
	"path/filepath"

	"github.com/tc-hib/winres"
)

const appManifestXML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0" xmlns:asmv3="urn:schemas-microsoft-com:asm.v3">
  <assemblyIdentity version="2.0.0.0" processorArchitecture="amd64" name="BattlePanel.Desktop" type="win32"/>
  <description>Battle Panel v2 Desktop Launcher</description>
  <dependency>
    <dependentAssembly>
      <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
    </dependentAssembly>
  </dependency>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <asmv3:application>
    <asmv3:windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2, PerMonitor</dpiAwareness>
      <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
    </asmv3:windowsSettings>
  </asmv3:application>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
    </application>
  </compatibility>
</assembly>
`

func main() {
	icoPath := flag.String("ico", filepath.Join("assets", "icon_app.ico"), "path to application .ico file")
	outPath := flag.String("out", "rsrc_windows_amd64.syso", "output .syso file path")
	flag.Parse()

	f, err := os.Open(*icoPath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "[gensyso] open icon %s failed: %v\n", *icoPath, err)
		os.Exit(1)
	}
	defer f.Close()

	ico, err := winres.LoadICO(f)
	if err != nil {
		fmt.Fprintf(os.Stderr, "[gensyso] parse ICO %s failed: %v\n", *icoPath, err)
		os.Exit(1)
	}

	rs := &winres.ResourceSet{}
	if err := rs.SetIcon(winres.ID(1), ico); err != nil {
		fmt.Fprintf(os.Stderr, "[gensyso] set icon failed: %v\n", err)
		os.Exit(1)
	}
	if err := rs.Set(winres.RT_MANIFEST, winres.ID(1), 0x0409, []byte(appManifestXML)); err != nil {
		fmt.Fprintf(os.Stderr, "[gensyso] set manifest failed: %v\n", err)
		os.Exit(1)
	}

	outFile, err := os.Create(*outPath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "[gensyso] create %s failed: %v\n", *outPath, err)
		os.Exit(1)
	}
	defer outFile.Close()

	if err := rs.WriteObject(outFile, winres.ArchAMD64); err != nil {
		fmt.Fprintf(os.Stderr, "[gensyso] write COFF object failed: %v\n", err)
		os.Exit(1)
	}
	fmt.Printf("[gensyso] wrote %s from %s\n", *outPath, *icoPath)
}
