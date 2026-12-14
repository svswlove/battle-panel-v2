// 职责：90 板块（同花顺 THS）与 128 板块（eltdx 开源）口径防串味硬锁。
// 上游：python_mgr.go 在执行 daily_update.py（手动日更 / 16:15 无人值守 / --init 初始化）前调用。
// 下游：绝不盲传 `--board-source auto`；已有 90 板块库缺 Key 时硬拦截 eltdx（交互态提示填 Key 或降级 --skip boards，无人值守自动降级 --skip boards）。
package main

import (
	"bytes"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// BoardLockDecision 描述本次 daily_update.py 允许使用的板块源参数。
type BoardLockDecision struct {
	Allowed         bool     `json:"allowed"`
	DetectedSource  string   `json:"detected_source"` // "ths_90" | "eltdx_128" | "none"
	BoardSourceArg  string   `json:"board_source_arg,omitempty"` // "ths" | "eltdx" | ""
	SkipBoards      bool     `json:"skip_boards"`
	NeedUserConfirm string   `json:"need_user_confirm,omitempty"` // "need_key_or_skip_boards" | "confirm_eltdx_128" | ""
	Reason          string   `json:"reason"`
	ExtraArgs       []string `json:"extra_args"`
}

func readFileHead(path string, maxBytes int64) []byte {
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	b, err := io.ReadAll(io.LimitReader(f, maxBytes))
	if err != nil {
		return nil
	}
	return b
}

// DetectExistingBoardSource 探测已有数据包是 90 板块（THS）还是 128 板块（eltdx）。
func DetectExistingBoardSource(dataDir string, cfgLock string) string {
	lock := strings.ToLower(strings.TrimSpace(cfgLock))
	if lock == "ths_90" || lock == "ths" {
		return "ths_90"
	}
	if lock == "eltdx_128" || lock == "eltdx" {
		return "eltdx_128"
	}

	// 1. 优先检查 ths_board.db：build_boards.py（eltdx 128）也会写 ths_board.db，但带 tdxhy-x2 标记
	thsPath := filepath.Join(dataDir, "ths_board.db")
	if fileExistsNonEmpty(thsPath) {
		head := readFileHead(thsPath, 4*1024*1024)
		if bytes.Contains(head, []byte("tdxhy-x2")) {
			return "eltdx_128"
		}
		return "ths_90"
	}

	// 2. 扫描 amv_board.db 中是否带同花顺 881xxx / ths 或 eltdx 口径标识（纯 Go 零 CGO，不锁库）
	amvPath := filepath.Join(dataDir, "amv_board.db")
	if fileExistsNonEmpty(amvPath) {
		head := readFileHead(amvPath, 4*1024*1024)
		if bytes.Contains(head, []byte("tdxhy-x2")) {
			return "eltdx_128"
		}
		if bytes.Contains(head, []byte("eltdx")) && !bytes.Contains(head, []byte("ths_board.db L2")) {
			return "eltdx_128"
		}
		if (bytes.Contains(head, []byte("board_source")) && bytes.Contains(head, []byte("ths"))) ||
			bytes.Contains(head, []byte(".TI")) {
			return "ths_90"
		}
	}
	return "none"
}

// ResolveBoardSourceLock 执行 90/128 口径防串味硬锁裁决。
// 参数：
// - isInit: 是否为从零 --init 联网初始化
// - unattended: 是否为 16:15 无人值守自动日更
// - hasTHSKey: 当前是否已配置有效 DPAPI 同花顺 Key
// - allowSkipBoards: 交互态用户是否显式同意本次降级 `--skip boards`
// - allowELTDX128: 从零初始化缺 Key 时，用户是否显式勾选了知情使用 128 板块开源口径
func ResolveBoardSourceLock(
	dataDir string,
	cfgLock string,
	isInit bool,
	unattended bool,
	hasTHSKey bool,
	allowSkipBoards bool,
	allowELTDX128 bool,
) BoardLockDecision {
	detected := DetectExistingBoardSource(dataDir, cfgLock)

	// 情况 1：已有同花顺 90 板块库
	if detected == "ths_90" {
		if hasTHSKey {
			return BoardLockDecision{
				Allowed:        true,
				DetectedSource: "ths_90",
				BoardSourceArg: "ths",
				Reason:         "已锁定同花顺 90 板块口径并检测到加密 API Key，使用 --board-source ths",
				ExtraArgs:      []string{"--board-source", "ths"},
			}
		}
		// 缺 Key：严禁降级为 eltdx 128 板块！
		if unattended || allowSkipBoards {
			return BoardLockDecision{
				Allowed:        true,
				DetectedSource: "ths_90",
				SkipBoards:     true,
				Reason:         "当前数据包为同花顺 90 板块口径但缺少 API Key，已安全降级为 --skip boards（跳过板块骨架更新，防止 128 板块串味污染）",
				ExtraArgs:      []string{"--skip", "boards"},
			}
		}
		return BoardLockDecision{
			Allowed:         false,
			DetectedSource:  "ths_90",
			NeedUserConfirm: "need_key_or_skip_boards",
			Reason:          "检测到已有同花顺 90 板块库，但尚未配置同花顺扶摇 API Key。为防止 128 板块口径串味污染历史序列，已拦截自动切换；请先配置同花顺 Key，或选择「仅更新非板块数据（--skip boards）」。",
		}
	}

	// 情况 2：已有 eltdx 128 板块库
	if detected == "eltdx_128" {
		return BoardLockDecision{
			Allowed:        true,
			DetectedSource: "eltdx_128",
			BoardSourceArg: "eltdx",
			Reason:         "已锁定 eltdx 128 板块开源口径，使用 --board-source eltdx",
			ExtraArgs:      []string{"--board-source", "eltdx"},
		}
	}

	// 情况 3：全新空库（--init 或首次构建）
	if hasTHSKey {
		return BoardLockDecision{
			Allowed:        true,
			DetectedSource: "none",
			BoardSourceArg: "ths",
			Reason:         "已配置同花顺扶摇 API Key，首次初始化锁定 90 板块口径（--board-source ths）",
			ExtraArgs:      []string{"--board-source", "ths"},
		}
	}

	// 全新空库且缺 Key：必须显式勾选 allow_eltdx_128
	if allowELTDX128 {
		return BoardLockDecision{
			Allowed:        true,
			DetectedSource: "none",
			BoardSourceArg: "eltdx",
			Reason:         "用户已显式确认使用开源 eltdx 128 板块口径（--board-source eltdx）",
			ExtraArgs:      []string{"--board-source", "eltdx"},
		}
	}

	if unattended {
		return BoardLockDecision{
			Allowed:         false,
			DetectedSource:  "none",
			NeedUserConfirm: "confirm_eltdx_128",
			Reason:          "尚未初始化板块口径且未配置同花顺 API Key，无人值守任务已跳过，请先打开引导页确认口径。",
		}
	}

	msg := "尚未配置同花顺扶摇 API Key。若暂不注册，请先勾选「我了解无 Key 将采用开源 eltdx 128 板块口径（与同花顺 90 板块不混用）」后再继续。"
	if isInit {
		msg = "从零联网初始化未检测到同花顺 API Key：请配置 Key（推荐 90 板块口径），或显式勾选「允许使用开源 eltdx 128 板块口径」后再启动。"
	}
	return BoardLockDecision{
		Allowed:         false,
		DetectedSource:  "none",
		NeedUserConfirm: "confirm_eltdx_128",
		Reason:          msg,
	}
}
