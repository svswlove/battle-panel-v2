# 选股公式插槽使用与外部 Agent 导入指南

> 零面板 AI 负担、零 MCP 冗余：面板本身只提供「公式插槽切换 + 目录自动发现 + 一键复制提示词」，把写公式/翻译通达信公式的工作交给用户自己的外部 Agent（Antigravity / WorkBuddy / Claude Code / Cursor / ChatGPT / DeepSeek 等）。

---

## 1. 插槽机制与目录隔离

| 插槽 ID | 类型 | 快照路径 | 说明 |
|---|---|---|---|
| `default` | 本机私有 | `data/panel/selection_latest.json` | 本机主力选股快照（个人生产主力快照或独立部署默认输出） |
| `public_classic` | 通用选股 | `data/panel_v2/selection/slot_public_classic.json` | GitHub 公开通用版经典徽标去重公式（B1/B2/B3/B4/单针/砖形图三档/动能/周B1，0 绿砖、0 重叠） |
| `<custom_id>` | 自定义 Python | `data/panel_v2/selection/slot_<id>.json` | 对应公式脚本 `data/panel_v2/selection/formulas/<id>.py` |

- 所有非默认插槽的配置、脚本与快照均落在 `data/panel_v2/selection/`，**绝不触碰生产 `data/panel/selection_latest.json`**。

---

## 2. 推荐导入流程（交给外部 Agent）

1. 打开选股页，点击右上角 **`⚙`** 打开「选股公式插槽设置」；
2. 点击 **`📋 复制外部 Agent 提示词`**，把提示词粘贴给你的外部 AI / Agent，并在末尾附上你的通达信选股公式或自然语言选股条件；
3. 按外部 AI 的能力二选一：
   - **有本地文件权限的 Agent**：直接写入 `data/panel_v2/selection/formulas/<slot_id>.py` 并执行 `python tools/selection_engine.py --slot <slot_id>` 自检；回面板点 **`↻ 扫描目录`** 即可一键切换查看。
   - **网页聊天 AI**：复制它生成的 `.py` 代码，在面板点 **`+ 粘贴/新建公式`** 粘入并点击 **`保存并立即重算`**。

---

## 3. 单文件公式契约

```python
SLOT_META = {
    "name": "我的低吸策略",
    "desc": "一句话说明核心条件",
    "groups": [("低吸买点", ("MY_LOW",))],
    "sig_meta": {"MY_LOW": ("低吸", "y", "白线>黄线 + J<20 + 红砖确认")},
}


def evaluate(bars, ctx):
    # bars: 升序 [(date8, open, high, low, close, vol), ...]（前复权）
    # ctx : {code, code6, name, is_st, float_shares, mcap_yi, pct, vol_ratio, helpers}
    ...
```

- `ctx["helpers"]` 内置通达信原语：`MA`, `EMA`, `SMA`, `HHV`, `LLV`, `REF`, `SUM`, `STD`, `CROSS`, `COUNT`, `EVERY`, `BARSLAST`, `VALUEWHEN`, `compute_brick_series`, `base_vars`, `yellow_white_lines`。
- 返回值支持：`[]` / `False`（不命中）、`True` / `"SIG"` / `["SIG"]`（命中）、或 `{"sigs": ["SIG"], "hint": "触发理由"}`。
- 红线：仅用 Python 标准库、零网络请求、零写盘、严格因果（零未来函数）。

---

## 4. 命令行自检与手动重算

```powershell
# 重算内置公用版公式插槽（不触碰 selection_latest.json）
python tools/selection_engine.py --slot public_classic

# 重算指定自定义 Python 插槽
python tools/selection_engine.py --slot my_low_buy
```
