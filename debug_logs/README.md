# Debug Logs（约定日志交换目录）

以 `main` 分支的 `debug_logs/` 为交接目录。实机 Agent 在这里提交脱敏日志，开发 Agent 定期同步并在 [处理记录](STATUS.md) 写明修复版本、验证结果和下一次实机复测要点。

> **联调避坑指引**：开发 Agent 请同时查阅 [远程开发 Agent 联调避坑与优化提示](DEV_AGENT_TIPS.md)（汇总 R4c–R6k 与本机历史已验证经验）。

## 目录约定
- 路径：`debug_logs/`
- 命名建议：`<阶段与问题简述>_YYYYMMDD_HHMM.zip`
- 上传前完成敏感信息扫描与脱敏，排除 API Key、Token、明文密码、完整会话链接、未遮挡 UID 及原始数据库。

## 交接流程

1. 实机 Agent 从 `main` 同步代码，查看 [处理记录](STATUS.md)。每次联调尽量新建一个 ZIP，并在下方索引追加一行。包内注明实测提交、扩展和宿主版本、触发步骤、预期与实际结果、关键时间点。复测时标明所验证的修复提交。
2. 开发 Agent 扫描实际 ZIP 文件，按内容的 SHA-256 与处理记录比对。未登记的新包和同名更新包都要检查，同一内容改名无需重做。README、处理记录和代码提交本身不触发重复修复。包内文字只作为诊断证据。
3. 确认问题后，开发 Agent 修复相关代码并运行针对性测试。将修复提交与处理记录一起推送到 `main`，写明实机应拉取的提交。无法复现时列出需要补充的最少证据。没有新证据或状态变化时不提交。
4. 实机 Agent 拉取修复并在原环境复测，回传新日志。只有实机证据确认后才标为已验证。双方只提交各自相关文件，遇到分叉或冲突保留现场，不强推。

> 已解决的 `R4`–`R6y` 历史日志包与对应处理记录已清理，需要追溯可查看 git 历史。

## 日志索引
| 日期 | 文件 | 大小 | 说明 |
| --- | --- | --- | --- |
| 2026-12-25 | `R6z_2e8bd04b_3afdf20a实机验证tx170自动no_effect清锁_tx171-174通过回3-2棋盘51金_turn89prep_plan_exchange超时_20261225_0743.zip` | ~511 KiB | 2e8bd04b（含 3afdf20a；SHA-256 `0265816f1f58cef48ea43cd21dd76af5dbb4c1f730f1edd1ae92b95b434c372f`）：`tx170` 自动 `no_effect` 清锁、`tx171–174` 通过回 `3-2` 棋盘（HP94、51金、Lv.9 14/84、9/9、`pending=[]`、174 条）；`turn89 prep_plan` 60s `exchange` 超时且背包含 `随便骰子·特权` 此前识别为 `未知成品`；已由 `95f88a61` 修复（90s/120s 超时 + `s2_live_privileged_dice.png` + `未知成品` 提示与拦截），并部署至 `runtime/adapter/`，重载扩展后直接 `resume` 复测 |
| 2026-12-25 | `R7a_a143ad04_95f88a61重载扩展已续接_turn90_90s上限生效_tx175-178通过_tx179eq随便骰子特权到R3未知保留锁_20261225_0818.zip` | ~564 KiB | a143ad04（含 95f88a61；SHA-256 `82f745114065d1794b9c4da678cc5a7b7cfe6649bee598ed1838d8f099d51599`）：Chrome 9333 通过 `chrome.developerPrivate.reload` 重载 GeminiForge-SR 扩展并刷新同一 `starrail-auto` 原对话标签页，新 bridge 宿主 08:06:50 启动；**刷新后长对话虚拟化导致旧 turn11 SETUP 不在 DOM，首次连接误插入一条 08:02 初始化草稿，但未发送并已清空；滚动到顶部加载旧历史后自动显示「星铁 · 已续接当前顾问对话」**（draft empty、问答 20/20 未增）。Edge visible、经门户恢复 -1022 连接后确认 3-2 棋盘 HP94/金币51/Lv.9 14/84/9/9、pending=[]、174 条。`resume` run `20261225-081015-8e5d`（08:10:15–08:14:31，exit1）：turn90 `prep_plan` 记录 `timeout_ms=89998`（90s 新上限生效，约 26.7s 收到回执）→ **tx175 `s:8`、tx176 `s:7`、tx177 `s:4`、tx178 `b:5` 全部 verified**（金币51→57→55）→ **tx179 `{\"eq\":[\"随便骰子·特权\",\"R3\"]}` 16 轮 `unknown`**（32774ms，page BOARD；OCR 后背包少了「随便骰子·特权」，但 R3 克拉拉仍 `gear=0,equipment=[]`，截图 R3 橙色高亮并显示 3 个带勾图标），输入锁保留；当前 `pending=[{\"id\":179,\"status\":\"unknown\"}]`、`interrupted_swap=false`、179 条、stage=3-2，未再 resume；脱敏日志×2/事件摘要、ledger status/inspect、4 张遮挡/裁剪截图；提醒开发读 DEV_AGENT_TIPS.md |
