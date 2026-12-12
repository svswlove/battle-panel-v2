# 作战面板 v2 · 主题工坊子项目（`themes/`）

欢迎来到作战面板 v2 的独立主题子项目！这里集中存放**主题规范、Schema、模板、官方主题包与一键体检/打包工具**，与核心业务代码完全解耦。

---

## 一、普通用户：30 秒导入 `.zip` 主题包

1. 打开作战面板，点击左下角 **设置 ⚙**；
2. 在 **「主题风格」** 区块点击 **「📦 导入主题包 (.zip)」**，选择 `.zip` 或 `.paneltheme.zip` 文件；
3. 系统会自动体检（对比度、A 股红涨绿跌、安全扫描）并一键启用；
4. 若不再需要，点击该主题卡片右上角 **✕** 即可卸载（内置 3 套主题永久受保护）。

---

## 二、开发者 / 设计师 / AI：5 分钟开发并打包新主题

### 第 1 步：复制 L1 单文件起步模板（零 CSS / 零 JS）
```powershell
Copy-Item -Recurse themes\templates\l1-minimal themes\packs\my-cool-theme
```
编辑 `themes/packs/my-cool-theme/theme.json`，只需改 `id`（与目录名一致）、`name`、`base`（`dark`/`light`）、`preset` 和 `colors` 4 个核心色（`bg / card / fg / accent`）。

> 需要定制独家背景粒子或精细 CSS 变量？复制 `themes/templates/l2-full` 即可（详见 [`SPEC.md`](./SPEC.md)）。

### 第 2 步：运行一键体检（纯 Python，无需额外依赖）
```powershell
python themes/tools/validate_theme.py --pack themes/packs/my-cool-theme --strict
```
体检器会自动检查 Schema、A 股红涨绿跌、WCAG `>= 4.5:1` 对比度、安全边界并给出清晰中文修复建议。

### 第 3 步：3 秒启动零数据 DEMO 实时预览
```powershell
python tools/start_panel.py --demo --reuse-demo
```
在浏览器打开 `http://127.0.0.1:8810/v2/?theme=my-cool-theme`（无痕直达预览，不污染平时设置），或在设置抽屉点 **「↻ 重载」** 刷新主题列表。

### 第 4 步：打包成 `.zip` 分享给任何人一键导入
```powershell
python themes/tools/pack_theme.py themes/packs/my-cool-theme
```
生成的 `.paneltheme.zip` 可直接发给其他用户在设置抽屉一键导入！

---

## 三、目录导航

- [`SPEC.md`](./SPEC.md) — **《主题系统 v2 正式规范》唯一正本**（7 大模块预设、K 线 7 分支、新页面出生即合规契约、AI 生成提示词）
- [`schema/theme.v2.schema.json`](./schema/theme.v2.schema.json) — JSON Schema（VS Code / AI 自动补全与校验）
- [`schema/tokens.catalog.json`](./schema/tokens.catalog.json) — 60+ 语义 CSS 变量完整中文词典
- [`schema/derive_rules.json`](./schema/derive_rules.json) — 4 核心色确定性 sRGB 混色公式（JS/Python 单源共用）
- [`templates/`](./templates/) — `l1-minimal/`（零代码单文件）与 `l2-full/`（高定脚本模板）
- [`packs/`](./packs/) — 内置与官方主题包（每人一目录，零冲突）
- [`tools/validate_theme.py`](./tools/validate_theme.py) & [`tools/pack_theme.py`](./tools/pack_theme.py) — 一键体检与打包工具
