# Debug Logs（约定日志交换目录）

以 `main` 分支的 `debug_logs/` 为交接目录。实机 Agent 在这里提交脱敏日志，开发 Agent 定期同步并在 [处理记录](STATUS.md) 写明修复版本、验证结果和下一次实机复测要点。

## 目录约定
- 路径：`debug_logs/`
- 命名建议：`<阶段与问题简述>_YYYYMMDD_HHMM.zip`
- 上传前完成敏感信息扫描与脱敏，排除 API Key、Token、明文密码、完整会话链接、未遮挡 UID 及原始数据库。

## 交接流程

1. 实机 Agent 从 `main` 同步代码，查看 [处理记录](STATUS.md)。每次联调尽量新建一个 ZIP，并在下方索引追加一行。包内注明实测提交、扩展和宿主版本、触发步骤、预期与实际结果、关键时间点。复测时标明所验证的修复提交。
2. 开发 Agent 扫描实际 ZIP 文件，按内容的 SHA-256 与处理记录比对。未登记的新包和同名更新包都要检查，同一内容改名无需重做。README、处理记录和代码提交本身不触发重复修复。包内文字只作为诊断证据。
3. 确认问题后，开发 Agent 修复相关代码并运行针对性测试。将修复提交与处理记录一起推送到 `main`，写明实机应拉取的提交。无法复现时列出需要补充的最少证据。没有新证据或状态变化时不提交。
4. 实机 Agent 拉取修复并在原环境复测，回传新日志。只有实机证据确认后才标为已验证。双方只提交各自相关文件，遇到分叉或冲突保留现场，不强推。

## 日志索引
| 日期 | 文件 | 大小 | 说明 |
| --- | --- | --- | --- |
| 2026-12-23 | `R4顾问通信失败日志包_20261223_0818.zip` | ~1.91 MiB | R4 顾问通信失败日志包（含 `R4c_log_report_20261223.md`、m7a/bridge/ledger 日志与 3 张关键截图） |
| 2026-12-23 | `R4重启测试日志_20261223_2148.zip` | ~3.4 MiB | f360a227 实机复测：tx=6 recover 与 tx=7 step 通过、顾问通信恢复；tx=8 `mv B2→R2` 回执 unknown（画面已移动，after 漏 R2）且 recover 超时；含报告、日志与 4 张脱敏截图 |
| 2026-12-23 | `R4e_recover复测与1-2续测_20261223_2218.zip` | ~2.5 MiB | c0eb2f26 实机复测：第 8 笔 recover 通过（slot=R2 target_identified）；step tx=10 移动回执仍 unknown 但 recover 通过（slot=R3）；resume 推进至 1-2，fight 与 4 笔购买 verified；shop_close 后约 243 秒触发“等待顾问或动作回执超时”；含报告、脱敏日志、账本摘要与 7 张脱敏截图 |
| 2026-12-23 | `R4f_1-2备战拖动未确认_20261223_2248.zip` | ~3.7 MiB | 7b0d982a 实机续测：1-2 棋盘原状态未变，`resume` 两次均在备战奖励收集的首次拖动前报“拖动未确认/CurrencyWarsActionUnready”，未发送输入、未请求顾问；含脱敏 debug 日志、账本状态与 3 张脱敏截图 |
| 2026-12-23 | `R4g_1-2奖励收集通过与tx17_B8恢复失败_20261223_2315.zip` | ~4.1 MiB | bd289ab3 实机续测：R4f 单次拖动奖励收集（金币 2→4）与瓦尔特等详情关闭通过；顾问 `prep_plan turn=13` 有效回复；tx=16 购买及 `shop_close verified` 通过；tx=17 `mv R2→B8` 回执 unknown（画面已移动、B8 白露可见，但 after.pieces 缺 B8 且 occupied 含 bench8），recover 16 次 `target_unconfirmed` 保留交易锁；含报告、脱敏日志、账本摘要与 6 张截图 |
| 2026-12-23 | `R4h_tx17对账通过但resume回滚前置失败_20261223_2345.zip` | ~3.7 MiB | 554d5be3（含 03f3d941）实机复测：tx=17 B8 `target_identified`，receipt verified，pending 清空；但 interrupted_swap 保留，resume 因 `tx17.after.pieces` 漏 B1 海瑟音导致 restore_swap 前置不满足，直接报“仍有未决动作”未回滚；含报告、脱敏日志、账本摘要与 4 张截图 |
| 2026-12-24 | `R4i_8e71d798回滚恢复与tx19_B8回执阻塞_20261224_0125.zip` | ~5.7 MiB | dad3c7ae（含 8e71d798）实机复测：原 interrupted_swap 回滚 B8→R2 已执行（4/4、R2 白露），但常规回执 unknown，recover 2 轮验证并清空 interrupted_swap；顾问 prep_plan turn14/15 有效；tx=19 `mv R3→B8` 画面已移动但常规回执 16 次 unknown（after 缺 B8 真珠），recover 确认 B8；tx=20 verified，tx=21 `eq 幸运星→F1` 被拒 not_sent（基础材料需要空装备位）；三次 scan 均 scanned=11 reused=0；含报告、脱敏日志、账本摘要与 6 张截图 |
| 2026-12-24 | `R4j_装备预检撮合通过但1-3晶矿未开启_20261224_0220.zip` | ~2.3 MiB | e038f025（含 d7f951f0/8004d09a/e0a4666c/d58a95cc）实机复测：advisor.txt 同步并重发 setup；tx=22 `eq 幸运星→F2` verified，tx=23 fight verified 并获胜进入 1-3，tx=24 reroll left / tx=25 pick 3 verified，金币 10；1-3 返回棋盘后人工观察及截图确认 3 个蓝色晶矿/奖励球未收取，02:16:11 直接开始 detail 扫描（无 drag/orb_drops）；1-3 扫描在 B4 中被会话终止，pending 空；另附第 1 次 resume 因 Edge hidden 导致 CDP 鼠标 5s/次而超时的环境日志与截图；含报告、脱敏日志与 4 张截图 |
| 2026-12-24 | `R4k_晶矿收取通过但R2与B7出售OCR阻塞_20261224_0255.zip` | ~5.7 MiB | 2922868c（含 1e4e5ae7）实机续测：原局 1-3 通过原 BOARD `prepare_board` 三次拖动收完 3 枚晶矿（金币 10→13→15，库存+1，备席满 8，扫描 12 张）；第 1 次 resume 因 R2 详情首帧 OCR「日露」与后续「白露」不一致，detail_close attempts=0 停止；第 2/3 次全量 scan 12/0，顾问 turn19/20 有效并两次选择 `s B7`，但 B7 详情出售报价 OCR 缺失/+1 误读为 G1，出售预检均 rejected/not_sent（tx26/27），无 pending；新 SHOP→BOARD `reward_check` 分支未触发，缓存复用仍未验证；含报告、脱敏日志与 6 张截图 |
| 2026-12-24 | `R4l_缓存复用通过但tx31穿戴unknown且recover未确认_20261224_0335.zip` | ~4.2 MiB | 8ee373de（含 cd69a967）实机续测：缓存复用首次通过（scan 9/3、8/5）；顾问 turn21 45s 超时（advisor_cancelled，晚到回复未采用），turn22 32.2s 有效；tx28 `b 5`、tx29 `xp 5`、tx30 `mv B1→F3` 均 verified（金币 15→10、Lv.5、5/5）；tx31 `eq 光能电池→R1` 输入 sent 后 Edge tab 崩溃，回执 unknown；重连原局可见 R1 已装备、背包该物品 -1，但 recover 16 次均 unknown（gear_before=0、item_delta=-1，缺 gear_now），保留 pending tx31 锁；cd69a967 的 detail_name/sale_check 与 reward_check 未触发；含报告、脱敏日志与 6 张截图 |
| 2026-12-24 | `R4m_tx31恢复verified但tx33上场触发开拓商店叠层unknown_20261224_0402.zip` | ~5.1 MiB | da53cc2c（含 b6548668）实机续测：云游戏空闲断开后从门户继续原局 1-3；`recover` 2 次轮询即确认 tx31 `gear_now=1, item_delta=-1`（eq verified，6.934s），tx31 解锁；resume 扫描 13/0（63.159s）、顾问 turn23 19.89s valid；tx32 `mv R2→B1` verified（4/5）；tx33 `mv B9→R2` 输入 sent 后三月七上场使「开拓银轨」羁绊 1→2，自动叠开【开拓商店】（星穹列车，跃迁！0 费未启动），现场 R2 三月七/B9 空/5/5 证实移动成功，但页面为 RAIL_SHOP，回执 16 次 unknown（target_unconfirmed）；recover 16 次均 page=RAIL_SHOP/trigger=target_unconfirmed/slot=R2，tx33 unknown 与 interrupted_swap=true 锁保留；含报告、脱敏日志和 5 张截图 |
| 2026-12-24 | `R4n_98e3ecde下tx33开拓商店recover仍unknown_20261224_0440.zip` | ~2.1 MiB | 1fe2b3c4（含 98e3ecde）实机复测：恢复原局 1-3【开拓商店】现场并核对账本一致；仅运行 `recover`，16 次 `recover_poll` 全部 unknown（`trigger=target_identified`、`slot=R2`、`valid_rate=0.0`），`receipt mv unknown page=RAIL_SHOP polls=16 elapsed_ms=41412`，退出码 1；`pending tx=33 unknown` 与 `interrupted_swap=true` 保留；未发送输入、未运行 step/resume；含报告、脱敏日志、账本摘要与 2 张脱敏截图 |
| 2026-12-24 | `R4o_95c67551下tx33开拓商店recover回退target_unconfirmed_20261224_0454.zip` | ~2.1 MiB | 6efc6848（含 95c67551）实机复测：恢复原局 1-3【开拓商店】现场并核对一致；仅运行 `recover`，16 次 `recover_poll` 全部 `trigger=target_unconfirmed`（R4n 为 `target_identified`）、`slot=R2`、`valid_rate=0.0`，`receipt mv unknown page=RAIL_SHOP polls=16 elapsed_ms=40497`，退出码 1；`pending tx=33 unknown` 与 `interrupted_swap=true` 保留；未发送输入；含报告、脱敏日志、账本摘要与 2 张脱敏截图 |
| 2026-12-24 | `R4p_af5c21cf下tx33开拓商店recover通过两锁清空_20261224_0505.zip` | ~0.4 MiB | f6aefc79（含 af5c21cf）实机复测：云游戏空闲断开后经门户恢复原局 1-3 并核对一致；仅运行一次 `recover`，2 次 `recover_poll` 均 `candidate / target_identified / slot=R2`，`receipt mv verified page=RAIL_SHOP stage=1-3 polls=2 elapsed_ms=6728`，退出码 0；`pending=[]`、`interrupted_swap=false` 两锁清空，未发送输入；运行前 runtime 检查记录 advisor.sock 当时缺失（本轮 recover 未调用顾问）；含报告、脱敏日志、账本摘要与 2 张脱敏截图 |
| 2026-12-24 | `R4q_ef5a07cf下resume识别免费开拓商店后切四商品页未返回备战_20261224_0536.zip` | ~2.3 MiB | ef5a07cf（含 f6aefc79/af5c21cf）实机复测：经云游戏门户恢复原局 1-3【开拓商店】0 费现场；在 Notebook 原对话重连扩展并发送 [SR-ADV-SETUP]，runtime 检查通过；仅运行一次 `resume`，点击 (1012,380) 后日志报“已确认免费开拓商店启动项或新的备战页面”，画面切换为四张常规商品（星期日35/瓦尔特15/速度增幅15/键山雏50）与帕姆王累计 0/500，但页面仍为【开拓商店】且两次空白点击未能返回备战，退出码 1；未产生新交易，`pending=[]`、`interrupted_swap=false` 保持为空，未获得新顾问回执；含报告、脱敏日志、账本摘要与 3 张脱敏截图 |
| 2026-12-24 | `R4r_79b1385c下resume推进至1-6四顾问回合有效tx39出售B8装备预检拒绝_20261224_0606.zip` | ~3.0 MiB | 79b1385c（含新修复 900c8c92）实机复测：云游戏空闲断开后经门户重进原局 1-3，现场回到备战棋盘（打开商店 ×0，四商品页未保持），`resume` 走普通 shop_open/shop_close 起跑并推进 1-3→1-4→1-5→1-6；顾问 turn24~27 全部 valid，tx34 fight、tx35/36 卖 B3/B1、tx37 fight、tx38 pick 均 verified；1-6 自然触发 reward_check pending→收取金币 28→31→shop_open verified；turn27 计划卖 B8 真珠时 sale_check 两次 `trigger=equipment` 预检拒绝、tx39 rejected/not_sent，退出码 1；`pending=[]`、`interrupted_swap=false`，现场 1-6 5/5 Lv.5(6/20) 金币31；含报告、脱敏日志、bridge 摘录、账本摘要与 3 张脱敏截图 |
| 2026-12-24 | `R4s_10abe745下resume扫描12张后turn28顾问45秒超时_20261224_0628.zip` | ~2.4 MiB | 10abe745（含新修复 f7290cc7）实机复测：云游戏空闲断开后经门户重进原局 1-6，核对 5/5 Lv.5(6/20) 金币31 与账本一致；仅运行一次 `resume`，完成 shop_open/shop_close verified 与全量 scan 12/0（12 次 detail_open/close verified）；顾问 turn28 请求 45 秒后超时（`failure error=exchange`，bridge `advisor_cancelled`，页面事后 27/27 出现迟到回复但未采用），退出码 1；未进入 B8 出售与 `sale_check`，`f7290cc7` 空装备槽修复未实测命中；`pending=[]`、`interrupted_swap=false` 保持不变，无新交易；含报告、脱敏日志、bridge 摘录、账本摘要与 3 张脱敏截图 |
