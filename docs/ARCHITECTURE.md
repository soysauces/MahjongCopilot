# 架构文档

本文描述 Mahjong Copilot 重构后的整体结构、关键模块、事件循环/线程模型、协议与自动化流程，
以及前端与桌面壳的协作方式。

## 1. 分层结构

```
apps/desktop/src-tauri   Tauri 2 外壳：进程托管 + 窗口
        │  spawn / health-check / shutdown
frontend/                React 19 + TS + Vite 8 + Tailwind CSS 4 单页应用
        │  REST + WebSocket (/api/*)
backend/                 FastAPI + asyncio 服务：协议、AI、自动化、代理、配置、更新
        │  protobuf / MJAI / Playwright / PyTorch / mitmproxy
雀魂客户端（内置浏览器 或 外部客户端经本地代理）
```

同一份 `frontend/dist` 既可以被 Tauri 窗口加载（指向 `http://127.0.0.1:8765`），
也可以在开发时通过 Vite dev server（`pnpm dev`，`/api` 代理到后端）在普通浏览器里调试。

## 2. 后端模块

| 模块 | 职责 |
| --- | --- |
| `__main__.py` | CLI 入口：`mahjong-copilot [--host] [--port] [--open] [--log-level]`，uvicorn 运行 FastAPI |
| `api/app.py` | 应用工厂：REST 路由、错误信封、WebSocket 端点、静态前端托管、优雅关闭 |
| `api/events.py` | `EventBus`：线程安全发布/订阅，跨线程事件经 `loop.call_soon_threadsafe` 投递，慢订阅者丢最旧事件 |
| `manager.py` | `BotManager`：唯一常驻 asyncio 任务；消费 MITM 消息、驱动 `GameSession`、触发自动化、同步 HUD、广播状态 |
| `config.py` | Pydantic v2 `Settings` / `SettingsPatch`、`ConfigStore`（线程安全、原子写、旧 `settings.json` 宽松迁移、需要重启/重载字段判定） |
| `protocol/liqi_pb2.py` + `protocol/liqi.py` | 由 `proto/liqi.proto` 生成的 protobuf 描述符；`LiqiProtocol` 基于描述符动态解析/组装消息，不再依赖 `liqi.json` 查表 |
| `protocol/mjai.py` | 类型化 MJAI 常量、牌编码、`GameInfo`、`GameMode`、`cvt_ms2mjai`、softmax 等辅助函数 |
| `game/session.py` | `GameSession`：可测试的纯逻辑对局状态机；吃碰杠、立直、宝牌、点数、听牌同步等转换为 MJAI 事件并调用 Bot 推理 |
| `game/guide.py` | `build_guide`：把 MJAI reaction 转成人类可读推荐文本 + 候选项概率 |
| `game/automation.py` | 自动打牌/自动加入：`ActionStep` 原子步骤序列（Planner 产物）与 `Automation` 异步执行器；执行前校验 `last_op_step` 防过期操作 |
| `game/browser.py` | Playwright **async API** 持久化浏览器上下文；HUD 通过独立 `resources/overlay.js` 注入 |
| `game/img_proc.py` | 模板匹配等图像识别工具（启动自动加入/大厅操作） |
| `game/ui.py` | `UiState`、`GameClientType` |
| `net/mitm.py` | mitmproxy `DumpMaster` 独立线程；截获雀魂 websocket 帧 → `WSMessage` → 管理器队列；CA 证书生成/安装 |
| `net/certs.py` / `net/proxinject.py` | 证书检测与信任；Windows 客户端进程代理注入 |
| `bots/` | `Bot` 抽象与工厂；`local.py` + `riichi_loader.py`（4p/3p 统一加载）、`akagiot.py`、`mjapi.py`、`mortal_net.py` |
| `updater.py` | 版本检查、下载/解压更新包、生成重启脚本；在线帮助抓取与 HTML 净化 |
| `i18n.py` + `locales/*.json` | 文案、列表、牌名、帮助分节；`/api/meta` 下发给前端 |
| `paths.py` / `logging_setup.py` / `errors.py` | 数据目录布局；日志环形缓冲 + sink 推送（WebSocket 实时日志）；异常到本地化文案映射 |

## 3. 事件循环与线程模型

- **主事件循环**：uvicorn 驱动的 asyncio 循环上运行 `BotManager._run`、自动化任务、适配器与 updater。
  `_run` 是事件驱动的：无消息时阻塞在 `_inbox.get()` 上，只在消息到达或下一个 0.5s 事务 tick 时被唤醒；
  该 tick 负责桥接健康检查、HUD 同步、待处理自动化重试与状态广播（无 WebSocket 订阅者时不构建状态快照）。
  空闲时每秒仅约 2 次唤醒（旧实现为 20ms 轮询，约 50 次/秒），`status.loop_lag_ms` 即 tick 迟到毫秒数。
- **MITM 线程**：mitmproxy 需要自身事件循环/线程；拦截到的 websocket 帧通过线程安全 sink
  （`loop.call_soon_threadsafe`）进入 `BotManager._inbox` 队列，由主循环串行处理，避免共享状态竞争。
- **Bot 推理**：`GameSession.input` 与 Bot 创建/关闭通过 `asyncio.to_thread` 执行，PyTorch 计算不阻塞 API。
- **按需加载模型**：`Local` Bot 在启动时只校验模型文件存在，首次进入对应模式对局时才导入 torch 并加载权重，
  且只保留当前模式的一份引擎（切换模式释放旧引擎）；显式“重新加载模型”会立即预热引擎并暴露加载错误。
  空闲后端因此不占用 torch 运行时（实测约 200MB RSS）与模型内存。
- **Playwright**：全部使用 async API，直接在事件循环内 await；HUD 内容在消息处理后与 tick 时刷新，
  相同内容由 `GameBrowser` 跳过，不再需要固定 10Hz 定时器。
- **配置存储**：`ConfigStore` 使用 RLock + 临时文件 `os.replace` 原子写入；内部变更（如 MJAPI 凭据回写）走 `apply_internal`。
- **UI 推送**：`EventBus` 广播 `status` / `update` / `help` / `log` / `toast`；WebSocket 连接建立时先发送聚合 `snapshot`。

## 4. 协议与对局流程

1. 客户端（内置浏览器或外部客户端）流量经本地代理进入 `MitmController`。
2. 雀魂 websocket 帧交给 `LiqiProtocol`：依据 protobuf 文件描述符按 `method` 查找消息类型并解码为 dict（保留原始字段结构）。
3. `BotManager` 区分大厅流（`oauth2Login`）与对局流（`authGame`）：
   - 大厅流：`Automation` 根据 `UiState` 与模板匹配决定是否自动加入/结束返回。
   - 对局流：交给 `GameSession`，维护 `KyokuState`（场风、自风、手牌、摸牌、宝牌、立直状态），
     把 liqi 动作转换为 MJAI 事件并调用 Bot，得到 reaction 后生成 `Guide` 并进入自动化。
4. `Guide` 同时用于：控制台 AI 提示卡片（`status.guide`）与 HUD 覆盖层（`overlay.showGuide`）。
5. 池内文本/木牌均通过后端 locale 转换（牌名、动作名、风名），前端只做展示与少量几何计算。

## 5. 模型与 AI 来源

| 类型 | 说明 |
| --- | --- |
| `Local` | PyTorch 加载 Mortal 权重（兼容 v1–v4 检查点，首次对局时按需加载、单模式常驻）；`riichi_loader` 屏蔽原生库导入横幅；4p 使用内置 `riichi`（cp312 轮子），3p 在可用时加载 `libriichi3p`；两份推理入口合并为统一接口 |
| `AkagiOT` | 远程推理服务，填写服务器地址与 API Key |
| `MJAPI` | 远程 MJAPI 服务，支持用户名/密钥登录、模型列表刷新与用量记录 |

`bots/factory.py` 根据 `settings.model_type` 创建工作线程安全的 Bot 实例；模型不支持当前对局模式时抛出
`BotNotSupportingMode` 并通过 `errors.describe_error` 映射为本地化错误与 toast。

## 6. 自动化（自动打牌 / 自动加入）

- **Planner**：`Automation.steps_*` 系列纯函数把 reaction + `GameInfo` 规划为 `list[ActionStep]`
  （移动、点击、按下/抬起、拖拽、滚轮、延迟），执行器与规划逻辑解耦，可独立单测。
- **执行器**：`_run_task` 在 asyncio 任务中逐步 await Playwright 操作；每个游戏内步骤前检查
  `last_op_step`，若局面已变化立即中止，避免误操作。
- **拟人化**：延迟随机区间、移动路径随机化、概率性表情回复、空闲鼠标移动、选项随机化去重均由设置控制。
- **重试**：`automate_retry_pending` 在主循环按 `auto_retry_interval` 重试未完成的动作。
- **HUD**：`resources/overlay.js` 以幂等方式注入页面，创建全屏 canvas 绘制推荐框与状态文本，由 Playwright 调用其 `showGuide/clearGuide/setStatus`。

## 7. 前端设计

- **数据来源**：启动时并行请求 `GET /api/meta` 与 `GET /api/settings`；实时状态通过 `useLive` 维护的 WebSocket
  （指数退避重连 + 20s 心跳 ping）消费；纯事件归约在 `src/lib/events.ts`（可单测）。
- **文案与本地化**：后端下发完整 locale 包（strings / lists / mjai2str / helpSections），`I18nProvider` 注入 `t/list/mjai`；
  单测会扫描源码中的字面量 key 并在中英文 locale 中校验存在性。
- **主题**：Tailwind CSS 4 的 `@theme inline` 语义色变量 + `.dark` 覆盖；`index.html` 首屏脚本避免主题闪烁；
  `useTheme` 支持浅色/深色/跟随系统并持久化。
- **页面**：
  - **控制台**：状态摘要四宫格、错误/警告横幅、AI 推荐（主推荐 + 概率条）、对局信息（场次/宝牌/手牌/摸牌/点数）、
    快捷控制（浏览器启停、HUD/自动打牌/自动加入开关与房间/模式/倒计时）、模型状态与重载。
  - **日志**：实时日志流（级别着色、自动滚动、刷新、打开日志文件）。
  - **设置**：通用 / 浏览器 / 代理与桥接 / AI 模型 / 自动打牌 / 软件更新 / 目录维护；仅 PATCH 变更字段，
    显示重启或重载提示，支持恢复默认。
  - **帮助**：本地内置分节 + 后端净化后的在线帮助 + 打开官网。
- **交互组件**：`Tile` 使用 Unicode 麻将牌面并按赤宝牌着色；`Toast` 响应后端 `toast` 事件与本地操作反馈；
  `ConfirmDialog` 用于退出/恢复默认确认。

## 8. 桌面壳（Tauri 2）

1. `setup` 中按优先级解析后端：`MC_BACKEND_CMD` → 旁侧 sidecar / `resources` → 向上查找 `backend/.venv`（设置 `PYTHONPATH=backend/src`）。
2. Windows 下以 `CREATE_NO_WINDOW` 启动，避免弹出控制台窗口；轮询 `GET /api/health`（最长 25s）。
3. 使用 `WebviewWindowBuilder` 创建 1320×900 主窗口（最小 960×640），加载 `http://127.0.0.1:{MC_PORT}/`。
4. `app.run` 回调监听 `RunEvent::ExitRequested` / `RunEvent::Exit`：先 HTTP `POST /api/app/exit` 请求优雅退出，
   等待最多约 1.5s，随后 `kill` 子进程兜底，保证后端不会残留。

## 9. 测试与 CI

| 层 | 工具 | 范围 |
| --- | --- | --- |
| 后端 | pytest / ruff / mypy | 协议解析、GameSession、自动化菜单、配置迁移、API 与 WebSocket、事件总线、更新器；85 项测试 |
| 前端 | Vitest / ESLint / tsc | 牌面排序与座位风计算、设置 diff、日志事件归约与上限、格式化工具、locale 一致性与源码 key 校验 |
| 桌面壳 | cargo check | 编译检查（CI 先构建前端产物以满足 `frontendDist`） |

CI（`.github/workflows/ci.yml`）包含三个并行任务：`backend`（uv + 3.12 + lint/type/test）、
`frontend`（pnpm + lint/typecheck/test/build）、`desktop`（Rust + Linux WebKitGTK 依赖 + cargo check）。
