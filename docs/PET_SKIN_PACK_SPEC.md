# 桌宠皮肤扩展包规范（Pet Skin Pack Spec v1）

> **设计目标**：主仓库 `panel-v2` 保持 100% 纯净 MIT 开源，内置 8 款零图片、零依赖的 16×16 纯内联 SVG 像素宠（自动跟随暗色 / 亮色 / 护眼 / 星河主题变色）；任何高精 Q 版立绘、自研角色或社区二创形象，均以**外置皮肤扩展包**形式即插即用，互不污染协议与热更包体积。

---

## 1. 安装位置（零重启热识别）

将皮肤扩展包（**单文件 `.zip`** 或 **已解压目录**）放入以下任一路径即可（面板每 4 秒自动热扫描识别，无需重启）：

```text
<工作区>/data/panel_v2/agent_arena/skin_packs/
├── my-custom-pets.zip          # 方式 A：单文件 .zip（推荐，面板只读内存直出）
└── my-dev-pack/                # 方式 B：解压目录（自研画图时方便实时改图看效果）
    ├── skin_pack.json
    ├── LICENSE.md              # 可选：扩展包自身许可与署名说明
    └── my_cat/
        ├── idle.webp           # 必需（支持 .webp / .png / .svg）
        ├── blink.webp          # 可选，缺失时自动回退 idle
        └── ...
```

---

## 2. 清单格式（`skin_pack.json`）

```json
{
  "schema_version": 1,
  "id": "my-custom-pets",
  "name": "我的自研桌宠包",
  "version": "1.0.0",
  "author": "你的署名",
  "license": "MIT",
  "description": "一句话介绍这套皮肤风格",
  "skins": [
    {
      "id": "my_cat",
      "label": "招财战猫",
      "model": "通用",
      "badge": "原创像素风",
      "default_color": "amber",
      "voice_lines": [
        "今天也一起盯紧主线节奏～",
        "看中哪只票，直接拖给我聊！"
      ]
    }
  ]
}
```

### 字段约束
- `id`（扩展包与皮肤）：仅允许小写字母、数字、`_`、`-`，首位为字母或数字，长度 `1~48`。
- `default_color`：可选，对应 8 款内置语义战袍色（`amber` / `cyan` / `violet` / `coral` / `mint` / `sakura` / `cobalt` / `tangerine`）。
- `voice_lines`：可选，点击摸头时的自定义台词列表（最多 8 条，每条 ≤ 120 字）。

---

## 3. 标准 18 态姿势清单（按需提供，缺省自动回退 `idle`）

| 姿势键名 | 触发场景 | 是否必需 |
|---|---|---|
| `idle` | 默认站立呼吸 | **必需** |
| `blink` | 站立/坐姿自然眨眼叠层 | 可选 |
| `sit` | 停靠窗台 / 卡片顶部坐姿 | 可选 |
| `run` | 巡游散步 / 空中跳跃 | 可选 |
| `grab` | 被鼠标拎起拖拽挣扎 | 可选 |
| `dizzy` | 绑定会话断开待接续 | 可选 |
| `think` / `read` / `search` | 思考看盘 / 翻研报 / 查行情 | 可选 |
| `happy` / `proud` / `pat` | 异动出手 / 盈利得意 / 摸头反馈 | 可选 |
| `sleep` | 休市 / 休战 / 睡眠状态 | 可选 |
| `edge_l` / `peek_l` / `edge_r` / `peek_r` | 左右视口贴边栖息与悬停探头 | 可选 |
| `avatar` | 卡片标题栏与管理台头像缩略图 | 可选 |

> **极简自研起步**：只要画 1 张透明底 `idle.webp`（或 `.png` / `.svg`，建议 `160×160`~`256×256` 正方形）+ 写好 `skin_pack.json`，即可立刻在面板里活起来，其余 17 个姿势后续随时增量补齐。

---

## 4. 协议隔离说明

- 扩展包仅存于用户本地 `data/panel_v2/agent_arena/skin_packs/`，**不进入主代码仓库，也不随热更包分发**。
- 使用第三方非商业素材（如 CC BY-NC-SA 4.0）制作的皮肤包请仅在对应许可范围内分发，并在包内保留 `LICENSE.md` 署名文件。

---

## 5. 面板内一键在线安装与本地拖入导入

面板内 **AI 伙伴管理台 → `⋯ 管理` → `📦 皮肤扩展包中心`**（或在招募/档案皮肤画廊下方点击 **「📦 在线获取 / 导入皮肤包」**）支持两种零门槛安装方式：

1. **在线精选包一键安装 / 更新 / 卸载**：
   - 桌面版通过本机 `/api/launcher/skin-packs/*`（支持系统代理自动识别 + 多线路并发竞速，含 `gh-proxy.com`、`ghproxy.net` 与 GitHub Releases）自动拉取 `catalog.json` 并按 SHA256 校验后原子落盘；
   - 源码开发模式优先走 `:8819` 伴侣网关的 `/arena/skin_packs/*`，未启动 `:8819` 时自动走 `:8810` 面板自身的 `/api/p/agent_arena/skin_packs/upload` 与 `/uninstall`（浏览器直拉 CORS 镜像后经后端 SHA256 校验落盘，仅限回环源 + `X-Requested-With` 防 CSRF 校验）。
2. **本地 `.zip` 拖拽 / 选择一键导入**：
   - 将自研或分享的 `.zip` 皮肤包直接拖入弹窗虚线框即可完成格式校验、安全后缀白名单校验（仅允许 `.json/.webp/.png/.svg/.md/.txt`，上限 32MB，禁路径穿越）与即时热生效，**无需重启面板**。

### 发布新自研皮肤包到在线目录

在 GitHub Releases 维护固定标签 `skin-packs`，上传新 `<pack_id>.zip` 并更新同标签下的 `catalog.json` 即可（也可通过环境变量 `BATTLEPANEL_SKIN_CATALOG_URL` 指定自定义测试目录地址）：

```json
{
  "schema_version": 1,
  "updated_at": "2026-12-20",
  "packs": [
    {
      "id": "my-studio-pack",
      "name": "自研原创萌宠包",
      "version": "1.0.0",
      "author": "Your Studio",
      "license": "MIT",
      "notice": "原创自研皮肤说明",
      "skin_count": 4,
      "size_bytes": 512000,
      "sha256": "<lowercase-sha256>",
      "download_url": "https://github.com/<owner>/<repo>/releases/download/skin-packs/my-studio-pack.zip",
      "mirrors": [
        "https://gh-proxy.com/https://github.com/<owner>/<repo>/releases/download/skin-packs/my-studio-pack.zip",
        "https://ghproxy.net/https://github.com/<owner>/<repo>/releases/download/skin-packs/my-studio-pack.zip"
      ]
    }
  ]
}
```
