# 作战面板 v2 · 主题开发与导入指南（已升级至顶层 `themes/` v2 规范）

> 主题生态已正式收口至项目顶层独立子项目 **`themes/`**，支持 **设置页 `.zip` 一键导入** 与 **L1 单文件 `theme.json`（零 CSS / 零 JS）5 分钟开发**！

## 快速入口

- **普通用户导入 `.zip` 主题**：打开面板左下角 **设置 ⚙ → 主题风格 → 点击「📦 导入主题包 (.zip)」**，自动体检并启用。
- **3 分钟上手指南**：[`themes/README.md`](../themes/README.md)
- **《主题系统 v2 正式规范》唯一正本**（含 7 大模块预设、K 线 7 分支、新页面出生即合规契约与 AI 提示词）：[`themes/SPEC.md`](../themes/SPEC.md)
- **JSON Schema & Token 词典**：[`themes/schema/theme.v2.schema.json`](../themes/schema/theme.v2.schema.json)、[`themes/schema/tokens.catalog.json`](../themes/schema/tokens.catalog.json)
- **一键体检与打包**：
  ```powershell
  python themes/tools/validate_theme.py --all --strict
  python themes/tools/pack_theme.py themes/packs/<your-slug>
  ```
