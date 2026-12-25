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

> 已解决的 `R4`–`R7f` 历史日志包与对应处理记录已清理，需要追溯可查看 git 历史。

## 日志索引
| 日期 | 文件 | 大小 | 说明 |
| --- | --- | --- | --- |
| 2026-12-25 | `R7g_db763dd2_839bc139实机清残稿重载扩展刷新续接成功_3-4第97回合tx192刷新商店第5列爻光OCR漏爻致收据unknown_recover16轮仍锁_20261225_1050.zip` | ~1.12 MiB | db763dd2 / 839bc139（SHA-256 `d6b941c617e7d0038eff7c4c66f90ea58b752665ad92fe50f6bd5b74ab92d2d7`）：`839bc139` 实机验证通过（清残稿、重载扩展 1.3.4、续接原对话、turn97 `prep_plan` 17372ms 返回合法 JSON）；第 5 列「爻光」整帧 OCR 漏「爻」致 `tx192`（`rf`）收据 unknown；已由 `5136ae27` 修复（报价核实后按需局部复读姓名区，离线回放两帧 `tx192` 均 `verified` 清锁），拉取后无需重载扩展，先 `recover` 清锁再 `resume` |
| 2026-12-25 | `R8a_4d9493f5_5136ae27实机recover核实tx192清锁_resume推进3-4战斗转3-5遭遇pick_tx196因藿藿整行OCR空标签unknown_recover16unstable保留锁_20261225_1115.zip` | ~1.86 MiB | 4d9493f5 / 5136ae27（SHA-256 `4b32eb6fd15d2a5ee936feb1b7a164ea130a96493e34b05b312b594d763ac966`）：`5136ae27` 实机验证通过——Edge 因 -1022 空闲断线后回原 3-4 并打开商店（金81，5卡含爻光3），recover `tx192`（`rf`）2 轮 verified 清锁（pending=[]，192 条）；resume turn98 prep_plan valid、`s` tx193 verified、`fight` tx194 verified（3-4 首领战胜利），turn99 投资策略 pick tx195 verified，turn100 遭遇 pick2 `tx196` 实际进入 3-5 商店（金110，绯英2/知更鸟2/藿藿4/乱破3/藿藿4）但第3列「藿藿」整行 OCR 标签为空导致 offers 仅4列→`read_visible` 抛 `UnstableFrame(有商品列无法确认)`，16 轮 unknown；recover 16/16 unstable，保留 tx196 锁与 3-5 商店现场（`offers()` 在局部复读前因 `labels=[]` continue） |
