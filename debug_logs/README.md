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

> 已解决的 `R4`–`R7e` 历史日志包与对应处理记录已清理，需要追溯可查看 git 历史。

## 日志索引
| 日期 | 文件 | 大小 | 说明 |
| --- | --- | --- | --- |
| 2026-12-25 | `R7f_ed8fa393_c5e79c3f实机tx191第2轮verified清锁_推进3-4第96回合prep_plan顾问草稿缺首行advisor_send_failed保留现场_20261225_1016.zip` | ~1.03 MiB | ed8fa393（含 c5e79c3f；SHA-256 `e43a410c39d104268ad2f803603e29d65263f753580113e804e867132121c264`）：`c5e79c3f` 实机验证通过（`tx191` 第 2 轮 `verified` 清锁、`pending=[]`）；第 96 回合 `prep_plan` 因 Quill 丢首行且未清残稿报 `advisor_send_failed`；已由 `839bc139` 修复（DOM 分行回退 + 自家残稿清理）并部署至 `runtime/adapter/`，清空残留草稿、重载扩展并续接原对话后直接 `resume` 复测 |
| 2026-12-25 | `R7g_db763dd2_839bc139实机清残稿重载扩展刷新续接成功_3-4第97回合tx192刷新商店第5列爻光OCR漏爻致收据unknown_recover16轮仍锁_20261225_1050.zip` | ~1.12 MiB | db763dd2 / 839bc139（SHA-256 `d6b941c617e7d0038eff7c4c66f90ea58b752665ad92fe50f6bd5b74ab92d2d7`）：清 1870 字残稿（未发）→ chrome.developerPrivate.reload 扩展 1.3.4（含 `839bc139` DOM 回退插入修复）→ 刷新原 Notebook 页并滚顶加载历史 → 重 arm 命中已续接分支（不新建对话、无新 setup 草稿）；`check_advisor_runtime` 通过；恢复 3-4 后 resume，turn97 `prep_plan` 17372ms 返回合法 JSON（advisor 发送恢复），选择 `rf` tx192 后商店刷新可见（金 83→81，5 张新卡）但第5列「爻光」OCR 持续只读「光」→ offers 仅4列 → `read_visible` 抛 `UnstableFrame(有商品列无法确认)` 16 轮 unknown；recover 16 轮仍 unstable，保留锁与 3-4 商店现场 |
