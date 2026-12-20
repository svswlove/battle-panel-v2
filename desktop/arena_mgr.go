// 职责：桌面端按需托管 AI 伴侣网关（127.0.0.1:8819，tools.agent_arena serve）。
// 边界：仅当 AI 桌宠陪伴开启且存在席位（或用户显式请求启动）时拉起子进程；绑定 Windows Job Object，
// 随主进程退出/热更目录替换自动整树回收，绝不注册系统常驻服务、绝不干扰外部手动运行的 :8819 实例。
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

const ArenaGatewayPort = 8819

type arenaRegistryProbe struct {
	ArenaEnabled *bool          `json:"arena_enabled"`
	Agents       map[string]any `json:"agents"`
}

func arenaRegistryPaths(paths PortablePaths) []string {
	out := make([]string, 0, 2)
	if strings.TrimSpace(paths.DataDir) != "" {
		out = append(out, filepath.Join(paths.DataDir, "panel_v2", "agent_arena", "registry.json"))
	}
	if strings.TrimSpace(paths.WorkspaceDir) != "" {
		wsReg := filepath.Join(paths.WorkspaceDir, "data", "panel_v2", "agent_arena", "registry.json")
		if len(out) == 0 || !strings.EqualFold(out[0], wsReg) {
			out = append(out, wsReg)
		}
	}
	return out
}

// HasActiveArenaSeats 判断当前工作区是否开启了 AI 桌宠陪伴且至少存在 1 个席位。
func HasActiveArenaSeats(paths PortablePaths) bool {
	if !fileExistsNonEmpty(filepath.Join(paths.AppDir, "tools", "agent_arena", "cli.py")) {
		return false
	}
	for _, regPath := range arenaRegistryPaths(paths) {
		raw, err := os.ReadFile(regPath)
		if err != nil || len(raw) == 0 {
			continue
		}
		var doc arenaRegistryProbe
		if err := json.Unmarshal(raw, &doc); err != nil {
			continue
		}
		if doc.ArenaEnabled != nil && !*doc.ArenaEnabled {
			return false
		}
		if len(doc.Agents) > 0 {
			return true
		}
	}
	return false
}

// CheckArenaGatewayHealth 直连检测本机 :8819/arena/health（禁用代理防误走系统代理）。
func CheckArenaGatewayHealth(port int, timeout time.Duration) bool {
	if port <= 0 {
		return false
	}
	tr := &http.Transport{Proxy: nil}
	defer tr.CloseIdleConnections()
	cli := &http.Client{Timeout: timeout, Transport: tr}
	resp, err := cli.Get(fmt.Sprintf("http://127.0.0.1:%d/arena/health", port))
	if err != nil {
		return false
	}
	_ = resp.Body.Close()
	return resp.StatusCode == http.StatusOK
}

// isTCPPortOccupied 判断本机指定端口是否已有监听进程（区分端口被非 Arena 进程占用，避免每 30s 反复拉起失败子进程）。
func isTCPPortOccupied(port int, timeout time.Duration) bool {
	if port <= 0 {
		return false
	}
	if timeout <= 0 {
		timeout = 150 * time.Millisecond
	}
	conn, err := net.DialTimeout("tcp", fmt.Sprintf("127.0.0.1:%d", port), timeout)
	if err != nil {
		return false
	}
	_ = conn.Close()
	return true
}

// ArenaGatewayStatus 返回受管伴侣网关运行状态（供 /api/launcher/arena-gateway 查询）。
func (r *AppRuntime) ArenaGatewayStatus() map[string]any {
	_, paths := r.GetConfig()
	r.arenaMu.Lock()
	managed := r.arenaCmd != nil && r.arenaCmd.Process != nil
	r.arenaMu.Unlock()
	healthy := CheckArenaGatewayHealth(ArenaGatewayPort, 600*time.Millisecond)
	portConflict := !healthy && !managed && isTCPPortOccupied(ArenaGatewayPort, 150*time.Millisecond)
	return map[string]any{
		"ok":               true,
		"port":             ArenaGatewayPort,
		"healthy":          healthy,
		"managed":          managed,
		"port_conflict":    portConflict,
		"has_active_seats": HasActiveArenaSeats(paths),
	}
}

// EnsureArenaGatewayRunning 按需启动受管 :8819 网关；若外部实例已健康运行则直接复用。
func (r *AppRuntime) EnsureArenaGatewayRunning(force bool) error {
	if r.IsBackendFrozen() {
		return errBackendFrozen
	}
	cfg, paths := r.GetConfig()
	if !fileExistsNonEmpty(filepath.Join(paths.AppDir, "tools", "agent_arena", "cli.py")) {
		return nil
	}
	if !force && !HasActiveArenaSeats(paths) {
		return nil
	}
	if CheckArenaGatewayHealth(ArenaGatewayPort, 700*time.Millisecond) {
		return nil
	}
	if !force && isTCPPortOccupied(ArenaGatewayPort, 150*time.Millisecond) {
		return nil
	}

	r.arenaMu.Lock()
	if r.IsBackendFrozen() {
		r.arenaMu.Unlock()
		return errBackendFrozen
	}
	if r.arenaCmd != nil && r.arenaCmd.Process != nil {
		// 受管子进程已存在但暂未健康，先避免并发重复拉起
		r.arenaMu.Unlock()
		return nil
	}
	pyExe, err := ResolvePythonExe(r.Root, cfg)
	if err != nil {
		r.arenaMu.Unlock()
		return err
	}

	panelPort := r.GatewayPort
	if panelPort <= 0 {
		panelPort = 8810
	}
	_ = os.MkdirAll(paths.LogsDir, 0o755)
	logFile, _ := os.OpenFile(filepath.Join(paths.LogsDir, "arena_gateway.log"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)

	ctx, cancel := context.WithCancel(context.Background())
	cmd := exec.CommandContext(ctx, pyExe,
		"-X", "utf8",
		"-m", "tools.agent_arena",
		"--panel-url", fmt.Sprintf("http://127.0.0.1:%d", panelPort),
		"serve",
		"--transport", "http",
		"--host", "127.0.0.1",
		"--port", fmt.Sprintf("%d", ArenaGatewayPort),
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
		r.arenaMu.Unlock()
		return err
	}

	arenaJob, _ := NewProcessJob()
	if r.Job != nil {
		_ = r.Job.AssignPID(cmd.Process.Pid)
	}
	if arenaJob != nil {
		if assignErr := arenaJob.AssignPID(cmd.Process.Pid); assignErr != nil {
			arenaJob.Close()
			arenaJob = nil
		}
	}

	doneCh := make(chan struct{})
	r.arenaCmd = cmd
	r.arenaCancel = cancel
	r.arenaJob = arenaJob
	r.arenaDone = doneCh
	r.arenaMu.Unlock()

	go func(c *exec.Cmd, lf *os.File, aj *ProcessJob, dc chan struct{}) {
		_ = c.Wait()
		close(dc)
		if lf != nil {
			_ = lf.Close()
		}
		if aj != nil {
			aj.Close()
		}
		r.arenaMu.Lock()
		if r.arenaCmd == c {
			r.arenaCmd = nil
			r.arenaCancel = nil
			r.arenaJob = nil
			r.arenaDone = nil
		}
		r.arenaMu.Unlock()
	}(cmd, logFile, arenaJob, doneCh)

	return nil
}

// StopArenaGateway 仅停止由桌面端拉起的受管 :8819 伴生子进程，绝不碰外部手动启动的网关。
func (r *AppRuntime) StopArenaGateway() {
	r.arenaMu.Lock()
	cmd := r.arenaCmd
	cancel := r.arenaCancel
	arenaJob := r.arenaJob
	doneCh := r.arenaDone
	r.arenaCmd = nil
	r.arenaCancel = nil
	r.arenaJob = nil
	r.arenaDone = nil
	r.arenaMu.Unlock()

	if cmd != nil || cancel != nil || arenaJob != nil {
		killBackendTree(cmd, cancel, arenaJob, doneCh)
	}
}

// SyncArenaGatewayOnDemand 根据席位与总开关状态按需启停受管 :8819 网关（无席位或已关闭总开关时零占用）。
func (r *AppRuntime) SyncArenaGatewayOnDemand() {
	if r.IsBackendFrozen() || r.State() != StateRunning {
		return
	}
	_, paths := r.GetConfig()
	if HasActiveArenaSeats(paths) {
		_ = r.EnsureArenaGatewayRunning(false)
		return
	}
	r.StopArenaGateway()
}

// handleArenaGateway 提供 /api/launcher/arena-gateway 查询或按需启停受管 :8819 网关。
func (g *GatewayServer) handleArenaGateway(w http.ResponseWriter, r *http.Request) {
	if r.Method == http.MethodGet {
		writeJSONResp(w, http.StatusOK, g.rt.ArenaGatewayStatus())
		return
	}
	if !g.requireLauncherToken(w, r) {
		return
	}
	var req struct {
		Action string `json:"action"` // "start" | "stop" | "sync"
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil && !errors.Is(err, context.Canceled) {
		req.Action = "start"
	}
	switch strings.ToLower(strings.TrimSpace(req.Action)) {
	case "stop":
		g.rt.StopArenaGateway()
	case "sync":
		g.rt.SyncArenaGatewayOnDemand()
	default:
		if err := g.rt.EnsureArenaGatewayRunning(true); err != nil {
			writeJSONResp(w, http.StatusConflict, map[string]any{"ok": false, "error": err.Error()})
			return
		}
	}
	writeJSONResp(w, http.StatusOK, g.rt.ArenaGatewayStatus())
}
