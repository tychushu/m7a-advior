# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R7g`）已清理，需要追溯可查看 git 历史。

## R8a 4d9493f5/5136ae27 实机验证通过（tx192 verified 清锁并推进至 3-5），修复非空商店槽整帧空标签局部复读

- 日志包为 `R8a_4d9493f5_5136ae27实机recover核实tx192清锁_resume推进3-4战斗转3-5遭遇pick_tx196因藿藿整行OCR空标签unknown_recover16unstable保留锁_20261225_1115.zip`，实测 `4d9493f5 / 5136ae27`。SHA-256 为 `4b32eb6fd15d2a5ee936feb1b7a164ea130a96493e34b05b312b594d763ac966`。
- **`5136ae27` 实机验证通过**：`recover` 第 2 轮（`8531ms`）核实 `tx192`（`3-4` `rf`）为 `verified` 并清锁（`pending=[]`）；`resume` 顺利完成 `3-4` 第 98 回合（`s 7` `tx193`、`fight` `tx194` 首领战胜利）、投资策略（`pick 3` `tx195` `verified`），并推进至 `3-5`。
- 阻塞根因（`3-5` 遭遇节点 `pick 2` `tx196`）：
  - 点击后实际已进入 `3-5` 商店叠层（金币 `110`、5 张商品 `绯英2 / 知更鸟2 / 藿藿4 / 乱破3 / 藿藿4`），但第 3 列「藿藿」整帧 1x OCR 标签完全为空（`labels == ()`）；
  - `edge_perception.Frame.offers()` 在局部复读前因 `if not labels:` 直接 `continue`，导致 `5136ae27` 的局部复读兜底未触发、商品仅 4 列、`read_visible` 抛 `UnstableFrame("有商品列无法确认，已停止操作")`，`tx196` 回执与 `recover` 连续 16 轮均停在 `unknown`。
- 修复 `4c83555d`（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_perception.py`：`Frame.offers` 先判断 `shop_slot_empty(index)`；对无整帧标签但卡面纹理非纯色（`std(axis=(0, 1)).max() >= 13`）的槽位放行至局部报价+姓名复读（仅在 `price is not None` 或 `stars == 1 and labels` 时触发 `local_name` 局部 OCR），空白槽与纯色测试帧仍跳过。
  2. `tests/test_tasks/test_advisor_edge_perception.py`：新增 `shop_quote` 空标签配合局部报价恢复与 `Frame.offers` 非空纹理空标签触发局部复读、无报价不复读姓名、纯色空列不调 `read_local` 等回归测试。
  3. **已清理历史包**：移除已被 `R8a` 实机验证闭环的 `R7g_*.zip`。
- 离线验证：
  - `pytest -q tests/test_tasks/test_advisor_*.py tests/test_module/test_advisor_input.py tests/test_tasks/test_currency_wars_s2.py`：**`2104 passed`**。
  - 原图离线回放（两张 `R8a` 1080p 错误帧 `error_2026-12-25_11-13-36_095327.png`、`error_2026-12-25_11-14-42_007069.png` + 真实 `tx196` 记录 + 临时 SQLite）：两帧均准确读出完整 5 列 `绯英2/知更鸟2/藿藿4/乱破3/藿藿4`（`stage=3-5`、`gold=110`），`Runtime.recover(rollback_swap=True)` 均返回 **`verified`** 并清空 `pending`。
  - 前序 5 张历史 `Page.SHOP` 截图（`18-33-16`、`18-34-11`、`23-34-20`、`10-36-59`、`10-38-08`）回归检查通过，无退化。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 拉取 `main`（含 `4c83555d`），**无需重载 Chrome 扩展**；
  2. 保持 Edge 窗口可见且停在原 `3-5` 商店界面（金币 110、5 张商品 `绯英2/知更鸟2/藿藿4/乱破3/藿藿4`）；
  3. 直接先运行 `recover` 验证 `tx196` 核实为 `verified` 并清锁（`pending=[]`），确认清锁后继续 `resume` 推进 `3-5` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
