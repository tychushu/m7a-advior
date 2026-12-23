# March7thAssistant × 网页版 Gemini（方案 B）混合架构开发计划

> **适用对象**：本计划面向自动化开发 Agent（Hermes）与项目维护者，描述如何在 Apple Silicon macOS 上引入 [`moesnow/March7thAssistant`](https://github.com/moesnow/March7thAssistant)（简称 **M7A**）负责确定性视觉状态机与游戏操作，仅在关键策略节点通过现有 **GeminiForge-SR 网页端扩展（方案 B）** 请求 Gemini 决策。

---

## 1. 项目目标与架构总览

### 1.1 核心定位
- **M7A（执行层）**：接管云·星穹铁道的日常循环、界面识别（OpenCV + RapidOCR）、战斗推进、采矿、开箱、基础鼠标/键盘输入与异常重连。
- **网页版 Gemini（决策层，方案 B）**：不再由模型逐帧发坐标点击，而是只在 **4 类高价值决策点**（开局定羁绊、商店买卖/刷新/升人口、投资环境/多选一、满席售卖与站位/装备）被 M7A 主动唤醒；每局请求从 30～50+ 轮压缩到 **5～12 次**，每次仅附带 **1 张当前裁剪/脱敏截图 + 精简结构化状态摘要**，彻底消除长对话上下文膨胀与超时中断。

### 1.2 端到端数据流（Push 顾问模式）

```mermaid
flowchart LR
  M7A["March7thAssistant<br/>(货币战争状态机 + 薄 Hook)"] -->|"1. Unix Socket<br/>advisor.sock (0600)"| Bridge["bridge.py<br/>(Advisor Broker)"]
  Bridge -->|"2. Native Messaging<br/>kind: advise + JPEG + 摘要"| BG["extension/background.js<br/>(advisor 会话)"]
  BG -->|"3. Port 消息"| CS["extension/content.js<br/>(上传截图 + 填表发送)"]
  CS -->|"4. 网页交互"| Web["gemini.google.com<br/>(网页版 Gemini)"]
  Web -->|"5. 严格 JSON 决策"| CS
  CS -->|"6. 解析并回传"| BG
  BG -->|"7. Native Messaging"| Bridge
  Bridge -->|"8. JSON 决策 / 超时回退"| M7A
  M7A -->|"9. 失败/超时/非法输出时"| Fallback["M7A 原生规则兜底"]
```

### 1.3 模块边界
| 模块 | 职责 | 禁止事项 |
|---|---|---|
| `March7thAssistant/` | 原生视觉识别、云游戏驱动、货币战争主循环、4 处极薄 Hook（总计 `<100` 行） | 禁止在 M7A 仓库内写复杂 Prompt、知识库解析或网页通信逻辑 |
| `m7a_advisor/`（新增独立目录） | 决策客户端、本地知识库融合（复用 `../cw_lookup.py`、`../play_journal.md`）、Schema 校验、超时与安全回退 | 禁止绕过 M7A 锁/租约直接操作游戏；禁止执行游戏外命令 |
| `GeminiForge-SR/`（现有扩展与宿主） | 新增 `advisor` 模式：Unix Domain Socket 服务、Native Messaging 主动推送、网页端传图发问与 JSON 回收 | 禁止新增 HTTP 监听端口；禁止暴露 CDP 9222 到非回环地址 |

---

## 2. M7A 浏览器驱动策略（Edge 优先 + M7A 内置 Chrome 降级）

结合本机已验证的经验（见 `../cloud_drive.py`：Chrome for Testing 在本机曾频繁崩溃，专用 Microsoft Edge 稳定运行于 `hsr-chrome-profile` + CDP 9222）以及 M7A 的云游戏驱动机制，采用 **三层探测与自动降级** 策略：

### 2.1 M7A 云游戏驱动能力基线
- M7A 原生通过 `module/game/cloud_game` 支持云·星穹铁道，配置项位于 `config.yaml`（参考 `config.example.yaml`）：
  - `cloud_game_enable: true`
  - `browser_type`: 支持 `"edge"`、`"chrome"`、`"integrated"`（自动下载管理 `3rdparty/WebBrowser/` 内核）
  - 环境变量覆盖：`MARCH7TH_BROWSER_PATH`、`MARCH7TH_DRIVER_PATH`
  - 典型启动参数：`--march-7th-assistant-sr-cloud-game`、`--app=https://sr.mihoyo.com/cloud`、`--disable-blink-features=AutomationControlled`、`--remote-debugging-port=9222`、`--user-data-dir=...`

### 2.2 三层浏览器选择与降级顺序
1. **Tier 1（首选：系统 Microsoft Edge + 专用 Profile / CDP 9222）**
   - 浏览器路径：`/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge`
   - 配置 `browser_type: "edge"`，并优先验证是否可直接复用现有 `~/hsr-chrome-profile`（或为 M7A 单独建立 `~/Library/Application Support/GeminiForge-SR/m7a-edge-profile` 避免与现有 `cloud_drive.py` 冲突）。
   - 若 M7A 启动 Edge 依赖 Selenium/WebDriver，通过 `MARCH7TH_BROWSER_PATH` 指向系统 Edge，并准备匹配主版本的 `msedgedriver`（可通过 `MARCH7TH_DRIVER_PATH` 指定）。
2. **Tier 2（备选：Edge CDP 轻适配层）**
   - 若 M7A 的 Selenium `msedgedriver` 在 Apple Silicon macOS 上存在版本漂移或后台截图/输入兼容性问题，但系统 Edge 本身通过 CDP 9222 稳定（已由 `../cloud_drive.py` 实测证明），可在 `m7a_advisor/` 中实现薄适配：复用 CDP `Page.captureScreenshot` 与 `Input.dispatchMouseEvent` / `Input.dispatchKeyEvent` 承接 M7A 的截图与输入接口。
3. **Tier 3（兜底：M7A 自带 `integrated` Chromium）**
   - 当且仅当 Tier 1 与 Tier 2 在实测中出现以下任一阻塞问题时，切换到 `browser_type: "integrated"`：
     - Edge 无法保持 `sr.mihoyo.com/cloud` 登录态或频繁触发风控验证码；
     - WebDriver / CDP 窗口焦点、1280×720 视口锁定或 `<video>` 流捕获失败；
     - 连续运行 30 分钟内出现渲染进程崩溃或输入丢失。

### 2.3 浏览器兼容性验收清单（M0 必须逐项签收）
- [ ] 能以 `1280×720` 固定视口稳定打开 `https://sr.mihoyo.com/cloud` 并保持登录态；
- [ ] M7A 截屏与 OCR 能正确识别货币战争大厅、备战期、商店、战斗节点；
- [ ] 鼠标点击、拖拽（布阵/穿装备）、按键（`f` / `esc` / `space`）均能准确落点且不抢占日常桌面焦点；
- [ ] 连续运行 30 分钟无浏览器崩溃或内存泄漏；
- [ ] 未将 `GeminiForge-SR` 扩展装入游戏浏览器配置（游戏浏览器与 Gemini 助手浏览器严格隔离）。

---

## 3. 方案 B 通信协议设计（Pull → Push 决策模式）

现有 `GeminiForge-SR`（v1.2.0）是 **Pull 模式**（Gemini 输出 `{"gf_tool": ...}` → 扩展执行本地工具并回传结果）。引入 M7A 后需要新增 **`advisor` 模式（Push 模式）**，让本地 Python 进程主动向网页版 Gemini 发起单轮策略问询并等待 JSON 决策。

### 3.1 本地传输通道：Unix Domain Socket
- Socket 路径：`~/Library/Application Support/GeminiForge-SR/advisor.sock`（权限 `0600`，仅当前用户可读写；**禁止监听任何 TCP/HTTP 端口**）。
- 帧格式：4 字节小端长度前缀（`=I`）+ UTF-8 JSON（与 Native Messaging 保持一致，上限 2 MB）。
- `bridge.py` 启动后（或仅在 `advisor` 会话激活时）开启后台监听线程，同时通过线程安全队列与 Native Messaging 主循环（`stdin`/`stdout`）通信：
  - Native Messaging 收到扩展发来的 `{"seq": ..., "tool": "sr_advise_ready", ...}` 或等待下一条 `advise` 请求时，与 `advisor.sock` 完成双向交接。
  - 若扩展未连接或当前非 `advisor` 模式，`advisor.sock` 立即返回 `{"ok": false, "fallback": true, "error": "advisor_not_connected"}`（不阻塞 M7A 主流程）。

### 3.2 Native Messaging 扩展协议扩展
- **Popup / Background 新增模式**：`mode: "advisor"`（「M7A 决策顾问」）。
- **连接流程**：
  1. 用户在专用 Chrome for Testing 打开新 Gemini 对话，选择「M7A 决策顾问」并点击连接；
  2. 扩展向 Gemini 插入简短的**顾问系统指令**（说明角色、4 类决策的 JSON 返回格式、严禁输出多余解释或数组），用户手动发送初始化消息建立上下文（也可在后台自动发送一条确认握手）；
  3. 后续每当 M7A 通过 `advisor.sock` 发来决策请求，`bridge.py` 经 `prepare()` **脱敏遮盖 UID** 并压缩为 JPEG 后，通过 Native Messaging 推送 `{kind: "advise", req_id, prompt, image}` 给 `background.js`；
  4. `content.js` 上传截图并填入 `[SR-ADV-<req_id>]` 提示词发送，等待 Gemini 回复稳定后解析严格 JSON 决策块，回传给 `bridge.py` → 返回 M7A。

### 3.3 四类决策请求与响应 Schema

#### 请求结构（M7A → `m7a_advisor` → `bridge.py`）
```json
{
  "req_id": "a1b2c3d4",
  "scene": "opening_goal | shop_decision | choice_pick | roster_adjust",
  "timeout_sec": 45,
  "state": {
    "node": "1-2",
    "gold": 18,
    "hp": 85,
    "level": 4,
    "xp": "4/10",
    "target_bonds": ["仙舟", "追击"],
    "shop_cards": [{"slot": 1, "name": "云璃", "cost": 3}],
    "bench": ["飞霄", "三月七"],
    "extra": "..."
  },
  "image_b64": "<1280x720 JPEG base64>"
}
```

#### 响应结构（Gemini → 扩展 → `bridge.py` → M7A）
- **`opening_goal`（开局定羁绊）**：
  ```json
  {"decision": "opening_goal", "primary_bonds": ["羁绊A", "羁绊B"], "avoid": ["..."], "reason": "简短依据"}
  ```
- **`shop_decision`（商店买牌 / 刷新 / 升经验）**：
  ```json
  {"decision": "shop_decision", "buy_slots": [1, 3], "roll": false, "buy_xp": false, "reason": "简短依据"}
  ```
- **`choice_pick`（投资环境 / 奖励多选一）**：
  ```json
  {"decision": "choice_pick", "index": 2, "label": "选项名称", "reason": "简短依据"}
  ```
- **`roster_adjust`（满席售卖 / 站位 / 装备）**：
  ```json
  {"decision": "roster_adjust", "sell": ["b4"], "moves": [["b1", "f2"]], "equips": [["i1", "f2"]], "reason": "简短依据"}
  ```

### 3.4 安全与零阻塞兜底护栏
1. **UID 脱敏**：所有发往 Gemini 的截图必须经过 `bridge.py` 的 `prepare()` 处理（强制 1280×720、剥离 EXIF、遮盖底部 UID 区域）。
2. **硬超时与自动回退**：单次 `advise` 请求默认超时 **45 秒**（可配置上限 60 秒）。超时、网页断连、Gemini 未输出合法 JSON 或字段越界（如 `buy_slots` 含非 `1..5`），`m7a_advisor` **立即返回 `fallback: true`**，由 M7A 按原生默认策略继续，**绝不卡死对局**。
3. **轮次上限与上下文控制**：单局顾问对话建议限制在 30 轮以内（正常每局 5～12 次，完全充裕）；若达到 25 轮则附加提示建议新开对话。
4. **本地规则不可逾越**：保留 `../AGENTS.md` 护栏——不允许 Gemini 自主决定开新局、退局、充值或修改本地文件。

---

## 4. M7A 极薄 Hook 隔离策略（防上游升级冲突）

M7A 随《崩坏：星穹铁道》版本更新频率较高，必须保证上游 `git pull` / `git rebase` 时的冲突最小化：

1. **M7A 源码定位**（在克隆仓库后先核实具体行号与函数签名）：
   - `tasks/weekly/currency_wars.py`（主流程控制、节点调度）
   - `tasks/weekly/currency_wars_strategy.py`（策略与阵容定义）
   - `tasks/weekly/currency_wars_ui.py`（界面识别与弹窗处理）
   - `dynamic_guide.py`（攻略与阵容读取）
2. **隔离原则**：
   - M7A 仓库内**只允许添加开关判断 + 单行函数调用**（总改动严格控制在 **100 行以内**），通过环境变量 `M7A_GEMINI_ADVISOR=1`（默认关闭）控制；
   - 当 `M7A_GEMINI_ADVISOR != "1"` 时，M7A 行为与上游原版 **100% 一致**；
   - 所有复杂逻辑（状态组装、调用 `../cw_lookup.py` 查询角色/配方/羁绊、读取 `../play_journal.md` 目标、Socket 通信、JSON 校验、回退映射）全部写在独立包 `m7a_advisor/` 中；
   - 建议将 M7A 侧的 Hook 补丁同时保存一份 `patches/m7a_hooks.patch`，方便上游升级后一键重放或核对。

---

## 5. 分阶段实施计划（M0～M4 里程碑）

总预估工作量：**5～7 人日**（含 M0 环境/浏览器验证与 M4 实局验收；MVP 仅接通 `opening_goal` + `shop_decision` + `choice_pick` 约 **3.5～4.5 人日**）。

### M0：M7A 环境搭建与浏览器驱动验证（0.5～1 人日）
- **任务**：
  1. 克隆 `moesnow/March7thAssistant` 到独立目录（例如 `/Volumes/MX5002T/data/Documents/starrail/March7thAssistant`），配置独立 Python 虚拟环境并安装依赖。
  2. 按第 2 节顺序测试浏览器驱动：优先验证系统 Edge（Tier 1 / Tier 2），记录是否存在登录态、OCR、截图或输入兼容性问题；若存在阻断，记录具体报错并切换验证 Tier 3（`integrated`）。
  3. 不接 Gemini，单独跑通 M7A 原生「货币战争」流程至少 1 个完整节点循环。
- **产出**：浏览器选型结论报告（Edge 可用 / 需 CDP 适配 / 降级 Integrated Chrome）与可运行的 M7A 基线配置。

### M1：GeminiForge-SR 双向推送改造（1.5～2 人日）
- **任务**：
  1. **`bridge.py`**：增加 `advisor.sock` Unix Domain Socket 服务端与请求/响应等待队列；保持 `prepare()` UID 遮挡和 `bridge.log` 元数据日志；严禁日志写入图像或资料正文。
  2. **`extension/background.js` & `popup.html` / `popup.js`**：新增 `advisor` 模式，支持持久连接、心跳保活、接收 Native Messaging 主动推送的 `advise` 任务并等待结果回传。
  3. **`extension/content.js`**：支持 `advise` 指令——上传图像、`[SR-ADV-<req_id>]` 提问、等待回复稳定、提取严格 JSON 并回传。
  4. 补充单元测试与模拟浏览器测试，验证超时/断连/非法 JSON 时扩展与 `bridge.py` 均能干净释放并返回错误而不崩溃。
- **产出**：GeminiForge-SR v1.3.0（向后兼容原有 `view` / `ask` / `auto` / `test` 模式）。

### M2：`m7a_advisor/` 独立决策客户端与知识库融合（1 人日）
- **任务**：
  1. 新建 `m7a_advisor/` 包（`client.py`、`schemas.py`、`context_builder.py`、`fallback.py`）。
  2. 实现 `advisor.sock` 客户端（带连接探测、45s 硬超时、断线即刻回退）。
  3. 在 `context_builder.py` 中按需调用 `../cw_lookup.py` 与 `../play_journal.md` 注入精简局势信息（如当前目标羁绊、未解锁奖励、关键配方提示），控制单次文本长度 `< 1500` 字。
  4. 实现 4 类决策的严格 Pydantic / 手写类型校验与越界过滤。
- **产出**：可独立脱离 M7A 进行 Mock 测试的 `m7a_advisor` 包及单元测试。

### M3：M7A 货币战争 Thin Hook 埋点与联调（1.5～2 人日）
- **任务**：
  1. 在 `tasks/weekly/currency_wars.py` 等文件中精准定位 4 类决策点并埋入受 `M7A_GEMINI_ADVISOR` 控制的 Thin Hook（`<100` 行）。
  2. 按顺序分步联调：先接通 `opening_goal` 与 `choice_pick`，再接通 `shop_decision`，最后补齐 `roster_adjust`。
  3. 确认每次 Hook 返回 `fallback: true` 时，M7A 都能无缝走回原版逻辑。
  4. 生成 `patches/m7a_hooks.patch` 固化补丁。
- **产出**：端到端打通的 M7A + Gemini 网页版混合流水线。

### M4：实局验收、异常注入与运维文档（1 人日）
- **任务**：
  1. **异常注入回归**：在运行中人为关闭 Gemini 标签页、断网、返回非 JSON 文本、超过 45 秒不回复，验证 M7A 100% 自动回退且不卡死、不重复买卡/卖卡。
  2. **实局验收**：在真实云·星穹铁道货币战争中完整运行至少 1～2 局，记录每局 Gemini 调用次数、平均耗时、回退率与实际策略执行准确度。
  3. 编写启动脚本（一键启动游戏 Edge/M7A + 专用 Gemini Chrome）与故障排查文档。
- **产出**：验收报告与更新后的 `README.md`。

---

## 6. 推荐目录结构与验收标准（DoD）

### 6.1 推荐目录结构
```text
/Volumes/MX5002T/data/Documents/starrail/
├── AGENTS.md                     # 项目护栏（不可随意更改）
├── play_journal.md               # 目标与交接状态
├── cw_lookup.py / cw_play.py     # 现有知识库与工具（只读复用）
├── March7thAssistant/            # 上游克隆仓库（仅含 <100 行 Thin Hook）
├── m7a_advisor/                  # 新增：独立决策客户端、Schema、知识库融合、回退逻辑
│   ├── client.py
│   ├── schemas.py
│   ├── context_builder.py
│   ├── fallback.py
│   └── tests/
└── GeminiForge-SR/               # 现有扩展与 Bridge（升级支持 advisor 模式）
    ├── bridge.py
    ├── extension/
    ├── docs/M7A_GEMINI_WEB_PLAN.md
    └── patches/m7a_hooks.patch
```

### 6.2 最终验收标准（Definition of Done）
1. **向后兼容**：`GeminiForge-SR` 原有单元测试与上级目录 42 项测试全部通过；原有 `view` / `ask` / `auto` / `test` 模式不受影响。
2. **驱动稳定**：在 macOS 上确认采用 Edge（优先）或 M7A Integrated Chrome，连续运行货币战争 ≥ 30 分钟无崩溃。
3. **无卡死保证**：任何网页端超时（>45s）、断连或非法输出均触发自动回退，M7A 主流程零挂起。
4. **可维护性**：M7A 仓库内总改动 `< 100` 行并保留 `.patch` 文件；`advisor.sock` 与 `bridge.log` 严格遵守 `0600` 权限与不记录敏感正文/图像规则。

---

## 7. 给 Hermes 的执行约束

1. **先读护栏**：开工前必须先阅读 `../AGENTS.md`、`../play_journal.md` 和 `GeminiForge-SR/README.md`。
2. **禁止破坏隔离**：绝不把 `GeminiForge-SR` 扩展加载到运行游戏的浏览器 profile 中；绝不开启任何 HTTP 监听或对非回环地址开放 CDP 9222。
3. **禁止越权测试**：自动化测试阶段（M1/M2）必须使用 Mock/合成页面，不得在未确认的情况下触发真实游戏开新局、退局、售卖或充值操作。
4. **变更验证**：每次修改代码后必须运行对应测试套件（`unittest` / `node --check`），并在完成 M0、M1、M3、M4 时分别输出阶段性验证记录。
