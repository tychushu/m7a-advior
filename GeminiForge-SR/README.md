# GeminiForge · 星铁

在 Mac 上让网页版 Gemini 通过独立的 Manifest V3 扩展读取星铁画面、查询本地资料和操作云游戏。游戏仍由现有专用 Edge 运行。使用前读 [项目护栏](../AGENTS.md) 和 [游戏目标](../play_journal.md)。

## 顾问模式（v1.3.0，M7A × 网页 Gemini）

新增 `advisor` 模式：方向与上面相反，由本地的 March7thAssistant（M7A）**主动**向网页版 Gemini 提问并等一个 JSON 决策。M7A 负责视觉状态机与游戏操作，只在 4 类关键节点发问（开局定羁绊、商店买卖/刷新/升经验、多选一、满席调整），每局约 5～12 次。

- **传输**：`~/Library/Application Support/GeminiForge-SR/advisor.sock`（Unix 域套接字，权限 `0600`，4 字节长度前缀 + JSON）。**没有新增任何 TCP/HTTP 端口**，CDP 9222 保持原配置。
- **只在会话激活时存在**：选择「M7A 决策顾问」并点连接才会创建该 socket；停止连接即删除。没有顾问会话时 M7A 拿不到端点，立即回退本地规则。
- **顾问模式不授予游戏输入**：`background.js` 对 `advisor` 会话的 `permitted` 判定恒为 `false`，因此顾问会话不可能点击、买卡、卖卡或结算。它只上传截图、发问、回传 JSON。
- **零挂死**：单次请求硬超时 45 秒（上限 60 秒）。超时、断连、网页回普通文字、JSON 越界都会返回 `fallback: true`，由 M7A 原生策略继续，对局不受影响。
- **截图仍经 `prepare()`**：强制 1280×720、剥离元数据、遮盖底部 UID 区域；比例或内容不合规的图会被拒绝，不会外发。
- 首次使用：选「M7A 决策顾问」→ 点「连接并插入工具说明」→ **手动发送**那条初始化消息建立上下文。之后由 M7A 触发提问。
- 需要 M7A 侧设置 `M7A_GEMINI_ADVISOR=1` 才会启用（默认关闭，未设置时 M7A 行为与上游一致）。

### M7A 侧接入（M3）

M7A 仓库内只改 `tasks/weekly/currency_wars.py`（**89 行**，远低于计划的 100 行上限），补丁见 [patches/m7a_hooks.patch](patches/m7a_hooks.patch)。所有适配、校验与回退都在本目录的 `../m7a_advisor/`：

| 场景 | M7A 落点 | 回退行为 |
|---|---|---|
| 开局定羁绊 | `_set_strategy_for_mode()` | 保持 `config.yaml` 里配置的阵容 |
| 商店决策 | `_shop()` → `_adv_shop_purchase()` | `strategy.shop_purchase()` |
| 多选一 | `_choice_option()` | `_choice_option_native()`（原实现） |
| 满席调整 | `_adv_deployment()` / `_adv_equipment_order()` | `strategy.deployment()` / `equipment_order()` |

上游升级后重放补丁并重跑测试：

```sh
cd ../March7thAssistant && git apply ../GeminiForge-SR/patches/m7a_hooks.patch
cd .. && "$P" -m unittest discover -s m7a_advisor/tests -q   # 含 90/100 行预算断言
```

注意：`opening_goal` 只能在已配置的策略（`strategy.LINEUPS`）里改选，不会凭空生成新阵容。

## 一键启动与验收（M4）

```sh
./start_advisor.sh              # 检查通道 + 启动浏览器 + 准备遥测，并打印要导出的环境变量
./start_advisor.sh --dry-run    # 只看会做什么，不执行
./start_advisor.sh --no-gemini  # 不接顾问，纯 M7A 原生行为
```

跑完一局看数据：

```sh
./report_advisor.sh
```

输出提问次数、平均/最大耗时、回退率、按场景分布和失败原因。判据：**调用 5～12 次/局**、**回退率 ≤30%**。

- `declined` 是模型主动弃权（"这轮不用改"），正常回答，**不计入回退率**。
- 遥测由 `M7A_ADVISOR_STATS` 启用，不设则完全不记录；记录失败也不会打断对局。
- 顾问任何故障都会自动回退，详见 [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)。

脚本**不启动游戏**——账号/区服/云-本地得由你决定。

## 自检与重新连接（v1.2.0）

- **停止原因留存与本地日志**：扩展通过 `chrome.storage.local` 持久化最近一次停止原因、轮次与工具名，Service Worker 休眠重启后仍可在弹窗看到；网页异常提示条保持常驻（点击关闭）。本地宿主会在 `~/Library/Application Support/GeminiForge-SR/bridge.log` 记录轻量元数据日志（自动轮转，不含截图或资料正文）。
- **可恢复拒绝与心跳续期**：当本机返回 `status: "refused"`（未执行游戏输入，如画面码过期或参数校验未通过）时，扩展会将拒绝回执发回 Gemini 让其重新 `sr_observe`，连续拒绝 3 次或遇到 `unknown`/断连才终止会话；Gemini 生成回复期间页面会定期发送心跳续期（总上限 300 秒），并配合 `MutationObserver` 减轻后台标签页定时器节流。
- **续接当前对话**：在已有对话中打开扩展弹窗，点击「续接当前对话（先观察）」即可直接执行一次 `sr_observe` 并回传最新画面，无需重插完整系统提示词，也不会重放旧点击。对话达到 40 轮起每隔 10 轮会附带交接摘要提示。
- 「本机自检（不发送）」只检查当前页面结构和本机护栏可读性。已有对话看 queries、replies 和 parsed。空白草稿时 send 为 false 属正常现象。不会执行历史游戏指令。
- 「收发测试（只发合成图）」用于新对话，点连接后手动发送生成的测试指令。仅允许一次 sr_test，返回固定合成图，无游戏输入、截图或文档传输。若上次只有一条同格式测试提问和一条 sr_test 回复，重新选择该模式并点连接将直接回传合成图。
- 正常工作模式把具体任务和插入的工具说明放在同一条消息中发送。若 Gemini 只回复普通文字，插件会结束该轮会话。继续时重新连接，不会重放旧指令。插件与后台版本不匹配时，退出专用 Chrome 并用启动器重开。
- 已验证网页版本的消息容器为 section[data-test-id="user-query"] 和 section[data-test-id="model-response"]，兼容旧标签。新版使用表单内的发送按钮与图片上传控件。若重新出现已发指令但 0 轮，先自检并查看插件停止原因。

## 第一次使用

1. 如游戏未启动，双击 [启动游戏门户.command](启动游戏门户.command)。手动登录并进入云游戏，停在可操作的游戏画面。脚本只打开或复用本机 Edge 门户，不开新局。已在游戏中就跳过。
2. 双击 [启动星铁助手.command](启动星铁助手.command)。它将本地脚本和资料按清单刷新到用户目录，使用本机 Playwright 缓存里的 Apple 芯片版 Chrome for Testing，单独的 profile 自动加载扩展。首次需自行登录 Gemini。不要用此窗口打开星铁。
3. 打开 Gemini 新对话，在浏览器扩展菜单固定「GeminiForge · 星铁」。初次建议选择「仅观察与查资料」，点「连接并插入工具说明」。它只插入草稿。检查内容，在末尾添加任务，手动发送第一条。上传许可弹窗需本人处理。若连接停止，检查草稿、移除旧附件，再新开聊天连接。
4. 完成测试后可开新对话，选「游戏输入逐次确认」。工具栏显示问号时点扩展，核对工具名、参数和最新游戏画面，只批准这一次。自动模式允许模型直接操作当前游戏，包括可能发生误点、售卖或结算，默认不开。
5. 随时点「停止并释放」或关闭对话。已发出的操作无法撤回，重新连接要先看图。结束时检查原项目的 `cloud_drive.py status`。无会话时扩展不自动工作。

建议的首次任务：

> 阅读项目护栏、目标与货币战争操作指南。用 sr_observe 获取当前画面，描述节点、人口、金币和可用操作。缺失读数明确标为未知，不进行游戏输入，随后结束。

第二次任务可用：

> 根据最新存档继续货币战争。最终摘要汇总操作依据，按指令格式一轮一个工具。对比前后画面，无法判断则停。没有存档、新开、退出、支付或结算需要我决定时停止并说明。

## 权限和操作边界

- 只在 gemini.google.com 顶层注入。插件弹窗绑定一个标签页，按对话路径和轮次核对。每轮仅接受一个严格 JSON 代码块。切换对话、遇到多条调用、回执不明、上传失败或 200 次请求后停止。连接后首次等待最多 180 秒，此后空闲约 105 秒，审批窗口 55 秒。浏览器定时器可能延迟。
- **隐私**：一旦手动发送初始任务，后续观察结果、请求的指南和游戏截图将自动进入 Google Gemini 对话，包括只读模式。请先检查资料。常见底部 UID 区域已遮盖，不能保证覆盖所有昵称、聊天、其他账号信息。勿在含敏感内容的场景启用。门户、登录提示、断线或无播放视频时会尝试拒绝捕获。这不是通用敏感信息检测。
- Native Messaging 仅注册本扩展 ID。无通用 run、外部路径读取、文件写入、剪贴板、系统桌面截屏、通用 JS 或 MCP 服务。没有新增 HTTP 监听，现有游戏 CDP 9222 保持原配置。适配器是同用户进程，工具白名单不等于 OS 沙箱。不要将不可信代码放进项目或替换部署副本。
- 当前用户部署目录为 `~/Library/Application Support/GeminiForge-SR/`。profile 只给 Gemini，runtime 为脚本及资料快照。源目录修改后，退出专用助手浏览器再重新运行启动器。不会读取浏览器配置、备份、Shell 历史或上传任意本地文件。游戏交接仅在 Gemini 回复中生成摘要，不自动改原项目。
- 每个本机连接独立随机 SR_OPERATOR，共用原项目的批处理锁与 90 秒租约。连接退出仅释放自己的租约。异常终止可能需等过期。输入必须引用上一张截图的 frame，60 秒有效且单次使用，禁止跨重载操作。截图并不会冻结游戏，动画和延迟仍可能改变目标。对话等待期间不自动保活或重连。
- 适配器使用原项目的 cloud_drive、dc_input、starrail_batch、cw_play 和 cw_lookup，直接通过游戏标签页取图。OCR 临时文件仅在 RAM 盘私有随机目录，正常返回即清理。游戏输入避免使用原驱动可能重放超时事件的 DOM 兜底。attempted 仅表示已尝试，需视觉核对；异常时不自动重发。

## 工具

完整示例和参数见 [插件提示](extension/prompt.txt)。坐标固定 1280×720。查询类工具不续画面码。

| 工具 | 范围 |
|---|---|
| sr_guide | rules、goals、workflow、currency、strategy、universe 六份固定文档 |
| sr_lookup | 本地角色、配方、羁绊、规则，按名称或关键词查询 |
| sr_observe | 新 JPEG、OCR 状态、卡片、经验来源及画面码 |
| sr_battle、sr_wait | 等 1～20 秒再观察一次，不出战、结算或保活 |
| sr_click、sr_move、sr_drag、sr_key | 游戏内点击、移动、拖动、键盘和方向组合键 |
| sr_action | 买卡、买经验、刷新、开关商店。提交前重新核对节点、余额和开店状态，买卡额外核对槽位名称。OCR 缺失会拒绝 |

## 手动安装与检查

在此目录运行。原项目虚拟环境固定为本机路径，迁移机器时要同步修改 host.sh 和启动器。找不到 Chrome for Testing 时可在独立的普通 Edge 配置中使用开发者模式加载部署目录下的 runtime/adapter/extension。不要把扩展装进运行游戏的 CDP 配置。

```sh
P=/Volumes/MX5002T/data/venvs/sr-venv/bin/python
"$P" install.py dedicated
# 可选，使用普通 Edge 的本机宿主注册
"$P" install.py edge
# 按实际注册方式移除，仅移除匹配的宿主清单，不删 profile
"$P" install.py edge --remove
"$P" install.py dedicated --remove
```

若出现 host not found，确认启动时所用 user-data-dir 里的 NativeMessagingHosts 目录有本机清单。扩展 ID 为 bdmoakeominkljemgjdnmooichoanlak。切勿把游戏 CDP 端口暴露到外网。

```sh
"$P" -m unittest discover -s tests -q
(cd .. && "$P" -m unittest discover -q)
# 顾问模式（M2）离线测试：不依赖 M7A 仓库、游戏或 Gemini。须在上级目录运行。
(cd .. && "$P" -m unittest discover -s m7a_advisor/tests -q)
# 顾问回复解析的纯 Node 测试（无浏览器、无 DOM）
node tests/advice_test.js
# 运行浏览器测试前先注册 dedicated，另需安装有 Playwright 的 Python 和本机 Chrome for Testing
python3 tests/browser_smoke.py
```

浏览器测试使用临时 profile 和独立端口，截获两个网站的请求并使用合成页面，验证真实扩展、Native Messaging 和截图链路。未登录真实 Gemini，未验证实时游戏战斗、Google 账号许可或额度。

## 来源

基于 [Fluxenith/GeminiForge ed3220e](https://github.com/Fluxenith/GeminiForge/tree/ed3220eb41499cd7caa8d2a1d137cc339bf3c1de) 的插件模式。保留 Quill 插入逻辑、图片上传流程、部分选择器与图标，改写工具执行、授权和对话控制。原许可见 [LICENSE](LICENSE)。
