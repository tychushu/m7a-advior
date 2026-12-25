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

> 已解决的 `R4`–`R6s` 历史日志包（共 45 份）与对应处理记录已清理，需要追溯可查看 git 历史。

## 日志索引
| 日期 | 文件 | 大小 | 说明 |
| --- | --- | --- | --- |
| 2026-12-25 | `R6t_db7ef3fc_tx161-163通过fd74e839修复验证_tx164craft合成确认浮层页面UNKNOWN超时unknown_recover16次unstable保留锁_20261225_0340.zip` | ~511 KiB | db7ef3fc（含 fd74e839 键山归一首帧漏读容错）：Edge 初始 -1022 且 viewport 1920x928，经门户重进原局 3-1 并把窗口恢复 1280x720 visible/focus，原 Notebook 会话未新建；resume（run 20261225-033153-fe10，03:31:53–03:36:45，exit1）turn78 valid 17.168s，**tx161 s:5 先 sale_check reread button_moved 后 verified（empty_slots 3 polls）**，tx162/163 b verified；二次扫描 63.439s（12新/6复用）；**tx164 craft [折叠小刀,蓝钻,F4] drag sent 后停在 3-1 棋盘右侧合成确认浮层（折叠小刀+蓝钻→连击星徽，含 X/✓ 按钮，未点击）**，导航 24 帧 25.066s 超时转 unknown trigger=dispatch 停机；仅一次 recover（run 20261225-033723-0336）16 次 unstable，保留 `pending=[{id:164,unknown}]`、`interrupted_swap=false`、164 条；现场 9/9 HP92 Lv.9 12/84 金币35 浮层仍在；已由 `f5dfbabe` 修复，待实机复测 |
| 2026-12-25 | `R6u_76bb0ea8重连丢弃tx164浮层_直接resume自动对账16次unknown_BOARD未清锁_20261225_0355.zip` | ~469 KiB | 76bb0ea8（含 f5dfbabe 星徽缩放+合成确认浮层反推+INVENTORY_CRAFT只读对账）：云游戏 -1022 后经门户重进原局 3-1（1280x720），**重连后游戏自行丢弃 tx164 右侧合成确认浮层**（未手动点 X/✓），现场为普通棋盘 9/9、HP92、Lv.9 12/84、金币35，背包仍见折叠小刀×6/蓝钻×3；直接运行一次 resume（run 20261225-035301-3915，03:53:01–03:53:53，exit1）自动只读 recover tx164 `craft` 连续 16 次 unknown（4.5→50.4s），`receipt craft unknown polls=16 page=BOARD`，报“仍有未决动作，未重放输入”；账本保持 `pending=[{id:164,unknown}]`、`interrupted_swap=false`、164 条；未命中 f5dfbabe 新增的 `BOARD→INVENTORY_CRAFT` no_effect 分支，当前 BOARD→BOARD 仍需修复；脱敏日志/账本/2张截图；提醒开发读 DEV_AGENT_TIPS.md |
| 2026-12-25 | `R6v_9ac6f34c_tx164自动no_effect清锁_tx165通过_tx166mv弹出机心巧匠SVAROG_MODIFICATION_unknown_recover未清锁_20261225_0420.zip` | ~498 KiB | 9ac6f34c（含 95490168）：-1022 重连回原局 3-1 核对 9/9、HP92、Lv.9 12/84、金币35、pending tx164；一次 resume（run 20261225-041136-49d8，04:11:36–04:15:13，exit1）**tx164 自动对账第 3 轮 11532ms no_effect（trigger=craft_values_unchanged）清锁**，随后 shop_open/close verified、扫描 97.857s（18新/0复用）；turn79 valid 19.474s，tx165 mv R3→B8 verified（容量 9/9→8/9）；**tx166 mv B5→R3 后弹出「机心巧匠」三选一强化模态（反击/导弹/响指模组，页面 SVAROG_MODIFICATION）**，mv 回执 unknown 44119ms/16polls，interrupted_swap=true；仅一次 recover（run 20261225-041624-f206）16 次（13 target_unconfirmed/3 unstable）未清锁；现场模态保留未点选；脱敏日志/账本/2截图；提醒开发读 DEV_AGENT_TIPS.md |
| 2026-12-25 | `R6w_4a1ba632_7538b442机心巧匠实机resume自动对账16次unstable候选_两锁未清_20261225_0435.zip` | ~459 KiB | 4a1ba632（含 7538b442 机心巧匠叠层回执与换人对账）：-1022 后经门户重进原局，3-1【机心巧匠】三选一模态仍保留（反击/导弹/响指模组，未点选）；直接 resume（run 20261225-043135-830c，04:31:35–04:32:29，exit1）启动自动只读 recover tx166 `mv`，16 次轮询 10 次 unstable、6 次 candidate target_unconfirmed（slot R3），未取得连续稳定快照，`receipt mv unknown elapsed_ms=52687 polls=16 page=SVAROG_MODIFICATION`，未进入顾问请求/游戏输入；账本保持 `pending=[{id:166,unknown}]`、`interrupted_swap=true`、166 条；脱敏日志/账本/2截图；提醒开发读 DEV_AGENT_TIPS.md |
| 2026-12-25 | `R6x_d8bd2c39_3045e995实机验证tx166二轮清两锁_tx167-169通过3-1胜进3-2_奇兽花园tx170pick待确认unknown_recover未清锁与t83exchange超时_20261225_0700.zip` | ~818 KiB | d8bd2c39（含 3045e995 屏蔽机心巧匠暗化模态 BOARD_HP 误读抖动）：在 starrail-auto Notebook 既有会话续接（初始化草稿手动发送并收到「顾问就绪」，未新建）；**tx166 自动只读 recover 第 1/2 轮均 candidate overlay_verified（4975/7365ms），第 2 轮 receipt mv verified（polls=2、page=SVAROG_MODIFICATION），pending 与 interrupted_swap 两锁清空，3045e995 实机验证通过**；随后 turn80 因草稿未发报 advisor_not_ready exit1。第 2 次 resume（run 20261225-064835-3c66，06:48:35–06:55:12，exit1）：turn81 choice_pick valid 11.785s → **tx167 pick:1（反击模组）verified**（进 BOARD）；重扫 91.732s（18 新/0 复用）；turn82 prep_plan valid 14.803s → **tx168 eq 折叠小刀→R4 verified，tx169 fight verified**；3-1 挑战成功（连胜×3），点击继续挑战进入 **3-2 备战（HP94、金币45、Lv.9 14/84、9/9）**；06:54:27 turn83 奇兽花园 choice_pick 超时：45s 处 failure error=exchange（Gemini 页面随后已有合法 JSON `{"t":83,"ms":0,"rg":0,"ops":[{"pick":1}]}`，但扩展已弹「顾问请求已取消」，未生成 tx，pending=[]）。第 3 次 resume（run 20261225-065713-a99b，06:57:13–06:57:58，exit1）：turn84 choice_pick valid 11.440s → **tx170 pick:1（努努斯）在 page=GARDEN（奇兽花园）点击卡片后仅高亮，模态仍停留且「确认选择」可点，24 帧 19.933s timeout → pick unknown trigger=dispatch**，账本 pending=[{id:170,unknown}]、interrupted_swap=false、170 条。按约束只跑一次 recover（run 20261225-065832-c50f，06:58:32–06:59:22，exit1）：16 轮 13 unknown/3 unstable，receipt pick unknown 49419ms polls16 page=GARDEN，保留 tx170 锁与奇兽花园已选待确认现场，不再 resume；脱敏日志×4、账本 status/inspect、4 张遮挡截图；提醒开发读 DEV_AGENT_TIPS.md |
| 2026-12-25 | `R6y_b70c1dbe_-1022重连丢弃奇兽花园卡1高亮_确认选择禁用_resume自动recover_tx170_16次unknown保留锁_20261225_0718.zip` | ~338 KiB | b70c1dbe（含 f708bd82）：新巡检流程直接读本机 STATUS（未 git fetch/pull）；Edge 初始云游戏 -1022，经门户只恢复连接重进原局 3-2，发现 **重连后【奇兽花园】卡 1「努努斯」白框高亮被游戏自行清空，三卡均未选中，确认选择按钮灰色禁用**（与 STATUS 预期“已高亮现场”不一致）；未手动补点。按最新 STATUS 指引直接 resume（run 20261225-071616-afd2，07:16:16–07:17:01，exit1）自动只读 recover tx170：16 次 `recover_poll` 全为 unknown（41661ms，polls16，page=GARDEN），无 candidate/partial，`receipt pick unknown`，随后“仍有未决动作，未重放输入”；未进入顾问请求、无游戏输入；账本保持 `pending=[{"id":170,"status":"unknown"}]`、`interrupted_swap=false`、170 条、stage=3-2、shop=3-1、last_node=3-1；f708bd82 的 GARDEN partial 依赖 `selected_card:1` 白框仍在，重连丢失后不命中，请开发补重连清空高亮分支；脱敏日志×1、ledger status/inspect、3 张遮挡截图；提醒开发读 DEV_AGENT_TIPS.md |
