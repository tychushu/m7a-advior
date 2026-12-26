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

> 已解决的 `R4`–`R7g` 历史日志包与对应处理记录已清理，需要追溯可查看 git 历史。

## 日志索引
| 日期 | 文件 | 大小 | 说明 |
| --- | --- | --- | --- |
| 2026-12-25 | `R8a_4d9493f5_5136ae27实机recover核实tx192清锁_resume推进3-4战斗转3-5遭遇pick_tx196因藿藿整行OCR空标签unknown_recover16unstable保留锁_20261225_1115.zip` | ~1.86 MiB | 4d9493f5 / 5136ae27（SHA-256 `4b32eb6fd15d2a5ee936feb1b7a164ea130a96493e34b05b312b594d763ac966`）：`5136ae27` 实机验证通过（`tx192` `verified` 清锁、完成 `3-4` 首领战胜利与投资策略 `tx195` 并推进至 `3-5`）；`tx196` 落入 `3-5` 商店后第 3 列「藿藿」整帧空标签致 4 列 `UnstableFrame`；已由 `4c83555d` 修复（非空纹理槽空标签放行局部复读，两帧离线回放 `tx196` 均 `verified` 清锁），拉取后无需重载扩展，先 `recover` 清锁再 `resume` |
| 2026-12-25 | `R8b_11101b7a_4c83555d实机recover核实tx196清锁_resume推进3-5两次选择tx197tx198verified_再开商店第3列藿藿藿蕾局部OCR帧间抖动连续unstable保留断点_20261225_1138.zip` | ~2.51 MiB | 11101b7a / 4c83555d（SHA-256 `3d2a194d727ab06fe67661a58d60a51099ff82b6b8f401873c070dcdefd91b44`）：`4c83555d` 实机验证通过（recover `tx196` `pick` `verified` 清锁，3-5 商店 5 列完整解出）；resume 后 turn101 `pick 3`（tx197）与 turn102 `pick 2`（tx198）均 `verified`，再开 3-5 商店后 col3 空标签局部姓名 OCR 在「藿藿/藿蕾」间帧间抖动（shop_open 后 18 次局部读 10 藿藿/8 藿蕾，6 个三帧窗口全混合），`EdgeReader` 连抛 `UnstableFrame` 致 6 次 replan 后「SHOP 连续多次没有进展」保留断点；账本 records=198、`pending=[]`、`interrupted_swap=false`，Edge 停在 3-5 商店（金币 113，5 卡 绯英2/知更鸟2/藿藿4/乱破3/藿藿4） |
| 2026-12-25 | `R9a_4d67f238_v4-live-02新局execute_开局pick267买卡268verified_tx269景元mv回执unknown保留锁_20261225_2140.zip` | ~0.71 MiB | 4d67f238（SHA-256 `894059c59aae7d5aca836c197e5652cc96f8b058061a2f41deda12b23bf5efbd`）：v4-live-02 新局 execute，新 Notebook 顾问就绪/ADV；两条实际 Advisor 请求均携带 17 项 `locked_synergies`，但 `traits` 未传入（`prep_plan` 观测为 SHOP，提前 return 未写 traits）；`tx267 pick 2` 与 `tx268 b 4` verified；`tx269 mv B2景元→F1` 实际已生效但 `after.pieces` 漏 F1 致 `move_receipt` unknown（16 polls/34741 ms）保留锁；未 recover/resume（备席武装箱与 3-7 未到达）；开发请读 `DEV_AGENT_TIPS.md` |
| 2026-12-25 | `R9b_a726a41e_v4-live-02recover核销tx269verified_resume推进1-1至1-6_tx291换人首步F2mvB9实际生效回执unknown保留锁_20261225_2208.zip` | ~1.3 MiB | a726a41e（SHA-256 `0c3f381b40f3242b26f41337a64b1df89f3eda6b6d60a21393ed42757fe354f7`）：v4-live-02 原局续跑；`tx269` recover 2 polls `verified` 清锁（`pending=[]`），resume 推进 1-1→1-6（tx270–290 全 verified，四场战斗胜利）；Advisor 可读全量请求均携 17 项 `locked_synergies`，SHOP 实时 `traits` 透传与“云上五骁”OCR 别名实机通过；1-6 换人首步 `tx291 mv F2→B9` 实际生效（F2 空、B9 1★托帕 gear1）但 `after.pieces` 漏 B9 致 unknown（16 polls/37042 ms），`interrupted_swap=true` 保留锁未 recover/resume；备席 B1/B6 武装箱未触发 `choice_pick`，3-7 未到达；开发请读 `DEV_AGENT_TIPS.md` |
| 2026-12-25 | `R9c_094bce67_v4-live-02recover核销tx291verified_resume恢复换人至F2并验证备席武装箱choice_pick_tx297mvF2toB1实际生效回执unknown保留锁_20261225_2233.zip` | ~0.93 MiB | 094bce67（SHA-256 `515e5ba13df96f655c0ae08b5b8a6465d164991485dd34c538433e05dfc52db5`）：v4-live-02 原局续跑；Edge 空闲 -1022 后经门户回同一 1-6 存档，`tx291` recover 2 polls `verified` 清锁（`pending=[]`、`interrupted_swap=true`）；resume 自动 `restore_swap` `tx292 mv B9→F2` verified；B1/B6 两个「简易武装箱」均约 1s 进入 PAGE CHOICE「请选择1个」，t140/t141 `choice_pick`、`tx293 pick 3`/`tx294 pick 1` verified 并回 BOARD（备席武装箱→choice_pick 实机通过）；`tx295`/`tx296` verified，t142 SHOP 携 17 项 `locked_synergies`（与 goals 一致）及 7 项实时 `traits`；随后换人首步 `tx297 mv F2→B1` 实际生效（F2 空、B1 1★托帕 gear1）但 `after.pieces` 漏 B1 致 unknown（16 polls/37746ms），离线 B1 肖像摘要到 F2 94、对齐后 34>24 致 matches 空，`pending=[{id:297,unknown}]`、`interrupted_swap=true`（incoming B4/outgoing F2/spare B1），3-7 未到达，保留锁未再 recover/resume；开发请读 `DEV_AGENT_TIPS.md` |
| 2026-12-25 | `R9d_57050046_v4-live-02recover核销tx297verified_resume回滚B1至F2并验证F2至B1_tx300银狼B8至F2触发我来当策划HACK叠层mv回执unknown保留锁_20261225_2315.zip` | ~1.4 MiB | 57050046（SHA-256 `bfd1e65c81ecc100b379e51fdf7956a2d9cda3f81112aff173b2a1b48b5d4115`）：v4-live-02 原局续跑；空闲后 reload 云游戏标签回同一 1-6 存档，`tx297` recover 2 polls `verified` 清锁（`pending=[]`、`interrupted_swap=true`）；resume 自动 `restore_swap` `tx298 mv B1→F2` verified（5/5）；t143 SHOP 17 项 `locked_synergies` 与 goals 一致、7 项实时 `traits` 正常；`tx299 mv F2→B1` verified；`tx300 mv B8→F2` 拖拽后触发「我来当（？）策划」HACK 叠层（2 项骇入效果：破解芯片LV.1 / 炫酷墨镜LV.1，均未选），`after.page=HACK`、`allowed=['pick']`，`edge_board.receipt()` 未处理 BOARD→HACK 转场致 16 polls/30380ms unknown；随后 recover tx300 仍 16 polls/36031ms `target_unconfirmed`、`pending=[{id:300,unknown}]`、`interrupted_swap=true`（incoming B8/outgoing F2/spare B1），3-7 未到达，保留 HACK 叠层未选/未重试；开发请读 `DEV_AGENT_TIPS.md` |
