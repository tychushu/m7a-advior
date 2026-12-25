# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R7f`）已清理，需要追溯可查看 git 历史。

## R7g db763dd2/839bc139 实机验证通过（清残稿续接成功），修复商店卡片姓名漏字局部复读

- 日志包为 `R7g_db763dd2_839bc139实机清残稿重载扩展刷新续接成功_3-4第97回合tx192刷新商店第5列爻光OCR漏爻致收据unknown_recover16轮仍锁_20261225_1050.zip`，实测 `db763dd2 / 839bc139`。SHA-256 为 `d6b941c617e7d0038eff7c4c66f90ea58b752665ad92fe50f6bd5b74ab92d2d7`。
- **`839bc139` 实机验证通过**：清残稿、重载 Chrome 扩展 `1.3.4`、刷新并滚顶加载历史后原 Notebook 顺利续接（无新建对话或重发初始化）；`3-4` 第 97 回合 `prep_plan` 正常发出（`17372ms`）并返回合法 JSON（`valid_rate=1.0`）。
- 阻塞根因（`3-4` 第 97 回合 `tx192` `rf` 刷新商店）：
  - 实际刷新已生效（金币 `83 → 81`，第 1–4 列更新为忘归人/黄泉/镜流/白露），第 5 列为「爻光」（3 费），但整帧 1x OCR 漏读生僻字「爻」仅得「光」，导致 `shop_quote` 拒绝、`offers` 仅 4 列、`read_visible` 抛 `UnstableFrame("有商品列无法确认，已停止操作")`，回执与 `recover` 连续 16 轮均停在 `unknown`。
- 修复 `5136ae27`（仅修改 `March7thAssistant` Python，**无需重载 Chrome 扩展**）：
  1. `tasks/weekly/currency_advisor/edge_perception.py`：`shop_quote()` 新增可选 `local_name` 参数；仅在报价与冲突校验全部通过、原整帧姓名未通过员工名校验、且 `text` 不含未核实数字或 `+` 时，允许用局部复读姓名（要求整帧可见残片为局部复读结果的子串，如 `光` ⊂ `爻光`）。`Frame.offers` 仅在整帧 `shop_quote` 失败且 `stars == 1` 或已取得合法局部报价时，按需调用 `read_local((x + 12, 288, x + 170, 324))` 复读该列姓名区。
  2. `tests/test_tasks/test_advisor_edge_perception.py`：新增 `local_name` 恢复、价格/残片/加号保护及 `Frame.offers` 仅在失败列触发局部复读等回归测试。
  3. **已清理历史包**：移除已被 `R7g` 实机闭环的 `R7f_*.zip` 以及索引残留的旧误命名包 `R7g_79b4b8e7..._20261225_1044.zip`。
- 离线验证：
  - `pytest -q tests/test_tasks/test_advisor_*.py tests/test_module/test_advisor_input.py tests/test_tasks/test_currency_wars_s2.py`：**`2102 passed`**。
  - 原图离线回放（两张 `R7g` 1080p 错误帧 `error_2026-12-25_10-36-59_426769.png`、`error_2026-12-25_10-38-08_253401.png` + 真实 `tx192` 记录 + 临时 SQLite）：两帧均准确读出完整 5 列 `忘归人1/黄泉4/镜流3/白露2/爻光3`（`gold=81`），`Runtime.recover(rollback_swap=True)` 均返回 **`verified`** 并清空 `pending`。
  - 历史 3 张 `Page.SHOP` 截图（`18-33-16`、`18-34-11`、`23-34-20`）回归检查通过，无退化。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 拉取 `main`（含 `5136ae27`），**无需重载 Chrome 扩展**（`GeminiForge-SR` 无改动）；
  2. 保持 Edge 窗口可见且停在原 `3-4` 商店界面（金币 81、5 张商品卡含第 5 列「爻光」）；
  3. 直接先运行 `recover` 验证 `tx192` 核实为 `verified` 并清锁（`pending=[]`），确认清锁后继续 `resume` 推进 `3-4` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
