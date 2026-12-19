// 职责：Windows Job Object 进程树托管封装（JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE + CREATE_NO_WINDOW）。
// 上游：main.go 创建全局 JobObject，python_mgr.go 与 webview 进程启动后立即绑定。
// 下游：保证 BattlePanel.exe 任何正常退出或异常崩溃时，所有 Python / WebView2 子进程树由内核自动回收，零僵尸进程。
package main

import (
	"fmt"
	"os/exec"
	"syscall"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const (
	createNoWindowFlag                  = 0x08000000
	jobObjectBasicAccountingInformation = 1
)

var procQueryInformationJobObject = kernel32DLL.NewProc("QueryInformationJobObject")

// jobBasicAccountingInfo 对应 Win32 JOBOBJECT_BASIC_ACCOUNTING_INFORMATION（48 字节）。
type jobBasicAccountingInfo struct {
	TotalUserTime             int64
	TotalKernelTime           int64
	ThisPeriodTotalUserTime   int64
	ThisPeriodTotalKernelTime int64
	TotalPageFaultCount       uint32
	TotalProcesses            uint32
	ActiveProcesses           uint32
	TotalTerminatedProcesses  uint32
}

// ProcessJob 封装 Windows Job Object 句柄。
type ProcessJob struct {
	handle windows.Handle
}

// NewProcessJob 创建一个带 KILL_ON_JOB_CLOSE 标志的 Windows Job Object。
func NewProcessJob() (*ProcessJob, error) {
	h, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return nil, fmt.Errorf("CreateJobObject failed: %w", err)
	}
	info := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{
		BasicLimitInformation: windows.JOBOBJECT_BASIC_LIMIT_INFORMATION{
			LimitFlags: windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
		},
	}
	_, err = windows.SetInformationJobObject(
		h,
		windows.JobObjectExtendedLimitInformation,
		uintptr(unsafe.Pointer(&info)),
		uint32(unsafe.Sizeof(info)),
	)
	if err != nil {
		_ = windows.CloseHandle(h)
		return nil, fmt.Errorf("SetInformationJobObject failed: %w", err)
	}
	return &ProcessJob{handle: h}, nil
}

// AssignPID 将已启动的子进程 PID 绑定进 Job Object。
func (j *ProcessJob) AssignPID(pid int) error {
	if j == nil || j.handle == 0 || pid <= 0 {
		return nil
	}
	ph, err := windows.OpenProcess(windows.PROCESS_SET_QUOTA|windows.PROCESS_TERMINATE, false, uint32(pid))
	if err != nil {
		return err
	}
	defer windows.CloseHandle(ph)
	return windows.AssignProcessToJobObject(j.handle, ph)
}

// waitJobZeroProcesses 轮询等待 Job Object 内全部进程（含孙进程）彻底退出并释放内核句柄。
func waitJobZeroProcesses(h windows.Handle, timeout time.Duration) {
	if h == 0 {
		return
	}
	deadline := time.Now().Add(timeout)
	for time.Now().Before(deadline) {
		var info jobBasicAccountingInfo
		var retLen uint32
		r1, _, _ := procQueryInformationJobObject.Call(
			uintptr(h),
			jobObjectBasicAccountingInformation,
			uintptr(unsafe.Pointer(&info)),
			unsafe.Sizeof(info),
			uintptr(unsafe.Pointer(&retLen)),
		)
		if r1 == 0 || info.ActiveProcesses == 0 {
			return
		}
		time.Sleep(15 * time.Millisecond)
	}
}

// Close 主动终止并关闭 Job Object 句柄（等待整棵绑定子进程树归零后再释放句柄）。
func (j *ProcessJob) Close() {
	if j != nil && j.handle != 0 {
		h := j.handle
		j.handle = 0
		_ = windows.TerminateJobObject(h, 1)
		waitJobZeroProcesses(h, 2500*time.Millisecond)
		_ = windows.CloseHandle(h)
	}
}

// ApplyNoWindow 为 exec.Cmd 注入 CREATE_NO_WINDOW，确保全程零黑框闪屏。
func ApplyNoWindow(cmd *exec.Cmd) {
	if cmd.SysProcAttr == nil {
		cmd.SysProcAttr = &syscall.SysProcAttr{}
	}
	cmd.SysProcAttr.HideWindow = true
	cmd.SysProcAttr.CreationFlags |= createNoWindowFlag
}
