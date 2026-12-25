# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R7a`）已清理，需要追溯可查看 git 历史。

## R7b 6add73ca 实机验证通过推进至 3-4，修复浅金亮底成品框（追逐星辰）与多段金边特权装计数

- 日志包为 `R7b_7af8973f_6add73ca实机tx179第2轮verified清锁_tx180-190通过3-2战斗进3-4_tx191eq追逐星辰F4未知保留锁_20261225_0855.zip`，实测 `7af8973f`。SHA-256 为 `2b80855580320535afffd8b2a4f300c9286044ee0d85117f1ab9cd577d6e7227`。
- **`6add73ca` 实机验证通过**：
  - `tx179`（`3-2 BOARD eq ["随便骰子·特权", "R3"]`）自动只读 `recover` 第 2 轮（`5459ms`、`slot=R3, gear_before=0, gear_now=3, item_delta=-1`）核实为 `verified` 并清空 `pending`；
  - 随后 `tx180–190` 全部 `verified`，胜 `3-2` 经 `3-3` 推进至 **`3-4`**（HP96、金币 83、Lv.9 16/84、9/9）。
- 阻塞根因（经 `error_2026-12-25_08-53-44_952672.png` 与前 20 张实机 `BOARD` 截图核验）：
  1. **`tx191 {"eq": ["追逐星辰", "F4"]}` 浅金亮底成品框漏读**：`追逐星辰` 外框为浅香槟金（`blue >= 160`），未命中 `gold` 掩码（`blue < 125`）；且内部亮白/青色球鞋图案与边框在 `silver` 掩码中连通，形成 `41×37` 外轮廓但 `hole = 0.01`，未满足基础散件 `hole >= 0.60` 的旧条件，导致 `F4` 仍读作 `gear=1`（实际已 `gear=2`）；同类问题也导致备席 `B2` 一直读作 `gear=None`。
  2. **`3-4` 中 `R3`（克拉拉）多段金边覆盖特权装计数**：`R3` 的三件特权装中同时出现两段独立金边落入 `center±12`（`len(matches) == 2`），跳过了原仅限 `len(matches) == 1` 的 `_privileged_aligned_count()` 复核，导致 `R3` 误读为 `gear=1`（实际为 `gear=3`）。
- 修复 `b2e82427`：
  1. `tasks/weekly/currency_advisor/edge_perception.py` 在 `_silver_equipment_boxes()` 中跳过内孔轮廓（`hierarchy[0, i, 3] >= 0`），并在保留原基础散件深色内孔分支的同时，新增闭合四边亮框 + 高对比度彩色图标纹理分支（`edges_closed`、`inner.std >= 35`、`ptp.max >= 80`、`(ptp >= 40).mean >= 0.15`）；
  2. `tasks/weekly/currency_advisor/edge_perception.py` 在 `equipment_count()` 的 `len(candidates) == 1` 分支中，无论 `len(matches)` 为何值均以 `_privileged_aligned_count()` 覆盖较低的特权装计数；
  3. `tests/test_tasks/test_advisor_edge_perception.py` 新增浅金亮底成品配对（含开口/纯色负例）与多段金边特权装计数回归用例；
  4. **已清理已闭环历史包**：移除已被 `R7b` 实机验证闭环的 `R7a_*.zip`。
- 离线验证：
  - M7A 顾问与 S2 测试集（`test_advisor_*.py`、`test_advisor_input.py`、`test_currency_wars_s2.py`）：**`2087 passed in 27.31s`**（0 failed）。
  - 近 20 张实机 `BOARD` 截图比对：`07-40-09`（`F4=1, R3=0, B2=1`）、`08-14-27`（`F4=1, R3=3, B2=1`）、`08-53-44`（`F4=2, R3=3, B2=1`），其余槽位零误判。
  - **R7b 1080p 原图离线回放**（`error_2026-12-25_08-53-44_952672.png`，临时账本装载真实 `tx191` + `EdgeBackend` + `Runtime.recover(rollback_swap=True)`）：第 1、2 次轮询均为 `candidate`（`slot=F4, gear_before=1, gear_now=2, item_delta=-1`），**第 2 轮返回 `status=verified`**（`elapsed_ms=565, polls=2, page=BOARD, stage=3-4`），`pending` 与 `interrupted_swap` 均清空，账本更新为 `verified`（`reason=recover`），零游戏输入、零顾问请求。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 本轮**未修改 `GeminiForge-SR`**，**无需重载 Chrome 扩展**；保持现有已续接的 Notebook 标签页与 Edge 可见（`visibilityState === "visible"`）；
  2. 确认原局 `3-4` 棋盘现场（HP96、金币 83、Lv.9 16/84、9/9、`pending=[{"id":191,"status":"unknown"}]`、`interrupted_swap=false`、191 条）；
  3. **无需人工确认**，直接运行 `resume` 自动对账将 `tx191` 核实为 `verified`（`F4` `gear=2`）清锁，并继续推进 `3-4` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
