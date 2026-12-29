# Mahjong Copilot

> 雀魂（Mahjong Soul）对局实时 AI 助手 — 现代重构版：FastAPI + asyncio 后端、React 19 Web UI、Tauri 2 桌面壳。

[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)

本项目是 GPL-3.0 协议的 **MahjongCopilot** 的完整重构：把原来 Python + tkinter 的单体桌面程序拆成三层
（后端服务 / 现代 Web 界面 / Tauri 桌面外壳），保留本地 Mortal（PyTorch + riichi 引擎）、AkagiOT、MJAPI
三种 AI 来源，以及代理桥接、内置浏览器、HUD 覆盖层、自动打牌、自动加入等全套能力。

![Dashboard light](docs/images/dashboard-light.png)

| 深色主题 | 设置页 |
| --- | --- |
| ![Dashboard dark](docs/images/dashboard-dark.png) | ![Settings](docs/images/settings-light.png) |

## 功能特性

- **AI 提示**：实时把 Mortal / AkagiOT / MJAPI 的推荐动作（含候选项概率分布）显示在控制台与游戏内 HUD。
- **对局信息**：场次 / 本场 / 宝牌指示牌 / 手牌与摸牌 / 四家点数 / 立直与庄家标记，全部由后端状态推送。
- **自动打牌**：把 AI 决策翻译为可单独测试的鼠标/点击/拖拽/滚轮动作序列，并按拟人延迟与随机化执行。
- **自动加入**：对局结束后自动回大厅并按设定房间与模式加入下一局，支持前端定时停止。
- **网页 HUD 覆盖层**：独立 JS 注入页面，在游戏画面中绘制 AI 推荐与状态栏。
- **代理桥接**：内置 MITM 代理（HTTP / SOCKS5）解密雀魂 websocket；支持内置 Playwright 浏览器与外部客户端（Windows 可自动注入代理）。
- **设置 / 更新 / 帮助 / 日志**：配置分组校验与持久化（兼容旧 `settings.json`）、在线检查/下载/安装更新、在线帮助、实时日志流。
- **中英文界面**：所有界面文案由后端 locale 统一下发，切换语言立即生效。
- **现代工程化**：uv + pnpm 管理依赖，pytest / ruff / mypy / Vitest / ESLint / rust cargo check，GitHub Actions CI。

## 架构总览

```
┌────────────────────────────┐        ┌──────────────────────────────────────────┐
│  apps/desktop (Tauri 2)    │ spawn  │  backend/ (Python asyncio)               │
│  · 启动并托管后端进程       │──────▶ │  FastAPI REST + WebSocket /api/ws        │
│  · 退出时自动结束后端       │        │  BotManager 单事件循环                    │
│  · 窗口加载本地服务 UI      │        │   ├─ MITM 代理线程 → 消息队列             │
└────────────┬───────────────┘        │   ├─ GameSession（liqi → MJAI → AI）      │
             │ http://127.0.0.1:8765  │   ├─ Automation（Planner → 步骤执行器）    │
┌────────────▼───────────────┐        │   ├─ GameBrowser（Playwright async）      │
│  frontend/ (React 19)      │◀──────▶│   └─ Updater / i18n / ConfigStore         │
│  Vite 8 + TS + Tailwind 4  │  REST  └──────────────────────────────────────────┘
│  控制台 / 日志 / 设置 / 帮助 │  + WS
└────────────────────────────┘
```

详细设计、线程模型、协议解析、数据流与测试策略见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 目录结构

```
.
├── backend/                    # Python 后端（FastAPI + asyncio）
│   ├── pyproject.toml          # uv 管理依赖；uv.lock 锁定版本
│   ├── proto/liqi.proto        # 雀魂 liqi 协议定义
│   ├── src/mahjong_copilot/
│   │   ├── api/                # REST 路由 + WebSocket 事件总线
│   │   ├── bots/               # Local(Mortal) / AkagiOT / MJAPI 与工厂
│   │   ├── game/               # GameSession / automation / browser / guide / img_proc
│   │   ├── net/                # MITM 代理 / 证书 / proxinject
│   │   ├── protocol/           # liqi protobuf 描述符解析 + 类型化 MJAI 模块
│   │   ├── locales/            # zh-CN / en 文案（前后端唯一来源）
│   │   ├── resources/          # HUD overlay.js、模板图等
│   │   ├── config.py / manager.py / updater.py / i18n.py ...
│   └── tests/                  # pytest 测试
├── frontend/                   # React 19 + TypeScript + Vite 8 + Tailwind CSS 4
│   ├── src/pages/              # Dashboard / Logs / Settings / Help
│   ├── src/components/         # UI 基础组件、图标、Tile 牌面、Toast
│   ├── src/lib/                # 纯函数：事件归约、设置 diff、日志清理
│   └── dist/                   # 构建产物（由后端静态托管）
├── apps/desktop/src-tauri/     # Tauri 2 桌面壳（Rust）
├── docs/                       # 架构文档与截图
└── .github/workflows/ci.yml    # 后端 + 前端 + 桌面壳 CI
```

## 环境要求

| 组件 | 要求 |
| --- | --- |
| Python | 3.11+（本仓库内置的 `riichi` 编译轮子为 **cp312**，实际运行建议 3.12） |
| uv | 管理后端依赖与虚拟环境 |
| Node.js / pnpm | Node 20+，pnpm 9 |
| Rust | 稳定版工具链 + Tauri 2 系统依赖（仅构建桌面壳时需要） |
| Playwright | 内置浏览器功能需要 Chromium（`uv run playwright install chromium`） |

## 快速开始

### 1. 后端

```bash
cd backend
uv sync --extra capture          # 安装后端依赖（capture：mitmproxy / playwright / cryptography）
uv run playwright install chromium   # 可选：仅“启动网页客户端”功能需要

uv run mahjong-copilot --open    # 启动于 http://127.0.0.1:8765 并打开浏览器
```

`mahjong-copilot` 会启动 FastAPI 后端；若 `frontend/dist` 已构建，则直接在同一端口托管界面。
首次运行会自动生成 `settings.json`，并尝试安装本地 MITM 根证书（首次建议以管理员身份运行）。

### 2. 前端开发调试

```bash
cd frontend
pnpm install
pnpm dev                         # http://localhost:5173，/api（含 WebSocket）代理到 127.0.0.1:8765
pnpm build                       # 产出 dist/，随后由后端直接托管
```

界面所需的全部文案来自 `/api/meta` 下发的 locale，新增文案请同时修改
`backend/src/mahjong_copilot/locales/zh-CN.json` 与 `en.json`（前端单测会校验键一致性）。

### 3. 桌面壳（Tauri 2）

```bash
cd apps/desktop
pnpm install
pnpm --dir ../../frontend build   # 先生成 frontend/dist（Tauri 编译时校验该路径）
pnpm dev                         # 开发运行：自动拉起 backend/.venv 中的后端并打开窗口
pnpm build                       # 打包桌面应用
```

后端进程解析顺序：`MC_BACKEND_CMD` 环境变量 → 可执行文件旁的 sidecar（`mahjong-copilot-backend(.exe)` /
`resources/` 下）→ 开发目录 `backend/.venv`。应用退出时先请求 `POST /api/app/exit` 优雅关闭，超时后强制结束子进程。

环境变量：

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `MC_PORT` | 后端监听端口（后端与桌面壳共用） | `8765` |
| `MC_HOST` | 后端绑定地址 | `127.0.0.1` |
| `MC_DATA_DIR` | 数据目录（settings / logs / models / browser_data） | 各平台用户数据目录 |
| `MC_PORTABLE=1` | 数据目录改为当前工作目录 | 关闭 |
| `MC_STATIC_DIR` | 前端静态文件目录（覆盖自动探测的 `frontend/dist`） | 自动 |
| `MC_BACKEND_CMD` | 桌面壳启动后端的自定义命令 | 自动探测 |

### 4. 测试与检查

```bash
# 后端
cd backend
uv run pytest -q
uv run ruff check .
uv run mypy src

# 前端
cd frontend
pnpm lint && pnpm typecheck && pnpm test && pnpm build

# 桌面壳
cd apps/desktop
pnpm check                       # cargo check
```

## 配置说明

设置保存在数据目录的 `settings.json`（字段名兼容旧版），可通过界面或 `PATCH /api/settings` 修改：

| 分组 | 主要字段 |
| --- | --- |
| 通用 | `language`、`update_url` |
| 浏览器 | `auto_launch_browser`、`ms_url`、`browser_width`、`browser_height`、`enable_chrome_ext` |
| 代理与桥接 | `mitm_port`、`upstream_proxy`、`enable_proxinject`、`inject_process_name`（修改需重启生效） |
| AI 模型 | `model_type`（`Local`/`AkagiOT`/`MJAPI`）、`model_file`、`model_file_3p`、`akagi_ot_*`、`mjapi_*`（修改后下局前自动重载） |
| 快捷控制 | `enable_overlay`、`enable_automation`、`auto_join_game`、`auto_join_level`、`auto_join_mode` |
| 自动打牌 | `auto_idle_move`、`auto_random_move`、`auto_reply_emoji_rate`、`auto_emoji_intervel`、`auto_dahai_drag`、`ai_randomize_choice`、`delay_random_lower/upper`、`auto_retry_interval` |

本地模型：将 Mortal 权重 `mortal.pth`（四麻）与 `mortal_3p.pth`（三麻）放入数据目录的 `models/` 目录，
在「设置 → AI 模型」中选择即可。远程推理服务（AkagiOT / MJAPI）需自行填写地址与凭据。

## API 与事件

所有接口位于 `/api`，错误统一返回 `{"error": {"code", "detail"}}`：

- `GET /api/health`、`GET /api/meta`（版本、路径、locale、模型类型等）
- `GET|PATCH /api/settings`、`POST /api/settings/reset`
- `GET /api/status`、`POST /api/browser/start|stop`、`POST /api/bot/reload`
- `GET /api/logs`、`GET /api/models`、`POST /api/open/{models|logs|logfile|data}`
- `GET /api/update`、`POST /api/update/check|download|install`、`GET /api/help`、`POST /api/help/refresh`
- `POST /api/app/exit`
- `WS /api/ws`：连接后先收到 `snapshot`，随后持续推送 `status`（0.5s）、`update`、`help`、`log`、`toast` 事件。

完整字段与事件流见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 打包说明

- **后端**：可用 PyInstaller 将 `mahjong_copilot.__main__` 打成单文件/单目录可执行程序，命名为
  `mahjong-copilot-backend(.exe)` 放到桌面应用可执行文件旁或 `resources/` 下，桌面壳会自动识别。
- **前端**：`pnpm build` 后把 `frontend/dist` 一并放入后端资源目录（或设置 `MC_STATIC_DIR`）。
- **桌面壳**：`apps/desktop` 中执行 `pnpm build`；`tauri.conf.json` 的 `bundle` 可按需追加
  `externalBin` / `resources` 将后端可执行文件随安装包分发。

## 致谢与许可

- 本项目以 **GPL-3.0-or-later** 协议发布，完整条款见 [LICENSE](LICENSE)。
- 重构自 MahjongCopilot（原作者及贡献者保留署名）。
- 使用/参考了 MJAI 协议、[Mortal](https://github.com/Equim-chan/Mortal) 模型、来自 Akagi 的 `riichi` 引擎、
  以及 proxinject 注入组件。原项目仅供学习交流，请遵守游戏用户协议。
