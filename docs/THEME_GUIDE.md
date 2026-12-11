# 作战面板 v2 · 开源主题包贡献指南（Drop-in Theme Pack SDK）

作战面板 v2 将主题体系抽离为独立的 **`app/web/themes/`** 模块，支持 **「一个文件夹 = 一套完整主题」** 的零冲突热插拔模式。社区贡献者无需修改任何核心文件或业务插件，只需新增一个目录即可上线新主题。

## 1. 目录结构

```text
app/web/themes/
├── engine.js          # 主题注册、/api/themes 发现、CSS 注入、FX 驱动热插拔
├── base_craft.css     # 全站 19 个插件的公共质感底座（顶高光、表格悬停微光、浮层毛玻璃）
└── packs/
    ├── _template/     # 起步模板（下划线开头，不会被自动扫描）
    ├── dark/          # 内置 ① 琉璃暗夜（Obsidian Glass）
    ├── light/         # 内置 ② 晴雪丝绸（Daylight Silk）
    ├── eyecare/       # 内置 ③ 松烟暖纸（Warm Paper）
    └── <your-slug>/   # 你的新主题包
        ├── theme.json # 必填：元数据与色卡预览
        ├── tokens.css # 社区主题必填：仅覆盖 [data-theme="<your-slug>"] 变量
        └── fx.js      # 可选：主题专属 Canvas 背景与点击特效驱动
```

## 2. 2 分钟创建一个新主题包

1. 复制 `app/web/themes/packs/_template/` 为 `app/web/themes/packs/<your-slug>/`（`slug` 仅限小写字母、数字、`-`、`_`，长度 1–32）。
2. 修改 `theme.json`：
   - `id` 必须与目录名完全一致。
   - `base` 填 `"dark"` 或 `"light"`：未覆盖的语义 token 会自动继承对应基座，K 线图也会自动同步深/浅色判定。
   - `swatches` 填 4–5 个展示色点（建议顺序：`[bg, card, accent, up, down]`）。
   - 如果不需要自定义特效，删除 `fx.js` 并移除 `theme.json` 中的 `"fx"` 字段。
3. 修改 `tokens.css`：
   - 所有变量写在 `[data-theme="<your-slug>"] { ... }` 内，禁止修改全局选择器或布局宽高。
   - 必须保证 `--fg` 在 `--card` 上的 WCAG 对比度 `>= 4.5:1`。
   - **A 股铁律**：`--up` 必须保持偏红（涨）、`--down` 必须保持偏绿（跌），严禁互换。
4. 可选：编写 `fx.js`：
   - 纯 ESM，**禁止裸写 `#hex` 或 `rgb()/rgba()`**，所有颜色从传入的 `palette` 读取。
   - 导出统一生命周期函数：
     ```js
     export function createThemeFx({ width, height, dpr, palette }) {
       return {
         resize(w, h, dpr) {},
         onClick({ x, y, isVivid, palette }) {},
         render({ bgCtx, burstCtx, width, height, dpr, dt, t, isVivid, pointer, palette }) {},
         destroy() {},
       };
     }
     ```
5. 刷新浏览器，打开左下角「设置 → 主题风格」即可看到你的主题卡片并一键切换。

## 3. 提交 PR 前自检

```powershell
python -m pytest app/tests/test_theme_packs.py app/tests/test_fe_motion_shield.py app/tests/test_fe_shell_fx.py -q
```

自动化测试会自动校验：
- `GET /api/themes` 能否发现你的主题包且 schema 合法；
- `fx.js` 零裸色、ESM 语法通过且导出 `createThemeFx`；
- A 股红涨绿跌色相正确、`--fg` / `--card` 对比度达标（`>= 4.5:1`）。
