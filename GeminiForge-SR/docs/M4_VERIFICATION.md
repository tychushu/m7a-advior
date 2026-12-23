# M4 阶段验证记录（异常注入、遥测与运维）

对应 [M7A_GEMINI_WEB_PLAN.md](M7A_GEMINI_WEB_PLAN.md) 的 M4。分三部分：
① 异常注入回归（已离线完成）；② 实局验收（**需要真实对局，本次未做**）；③ 启动脚本与排查文档（已完成）。

日期：2026-12-17 · 上游基线：`moesnow/March7thAssistant@c0e3d55`
环境：macOS Apple Silicon，Python 3.13.15，Node v26.8.1，`$HOME=/Volumes/MX5002T/data`

---

## 1. 异常注入回归（已完成）

不 mock 单个函数，而是驱动**真实链路** `advise()` → `client.request()` → Unix socket → 假扮成 bridge 的故障服务器，
在故障真正发生的那一层注入（`m7a_advisor/tests/test_m4_injection.py`，10 项）：

| 计划的故障 | 注入方式 | 断言 | 结果 |
|---|---|---|---|
| 运行中关闭 Gemini 标签页 | 无 socket | `fallback` 且 `unattempted`，**<1 秒**返回 | 通过 |
| 断网 | 服务端收下请求后直接断开 | `fallback`，不挂起 | 通过 |
| 返回非 JSON 文本 | 服务端回文字 | `fallback` 且 `error` 含 `invalid`（与传输错误区分） | 通过 |
| 超过 45 秒不回复 | 服务端永不回复，预算 1.5s | 实际在 1.5s 内返回 | 通过 |
| 扩展上报错误 | 服务端回 `ok:false` | `fallback` 且保留原始错误码 | 通过 |
| 字段越界 | 回 `index:0`（1-based 非法） | `fallback`，**不把越界决策送进对局** | 通过 |
| 不重复买/卖 | 连续 10 轮失败 | 每轮都返回同一个「无答复」，不累积状态、不自行买牌 | 通过 |
| 硬上限 | `timeout=999` | 仍被夹到 ≤60s | 通过 |

补充：每次失败都计入遥测（`test_every_failure_is_recorded`），因此实局里能看出是哪类异常。

**关于"100% 回退"的边界**：以上证明的是**顾问侧任何故障都不会中断对局**。
它不等于"M7A 永不失败"——M7A 自身的 OCR/点击问题不在本模块责任范围（M7A `AGENTS.md` §0）。

## 2. 遥测（已完成，用于第 3 节采集数据）

`m7a_advisor/stats.py`，由 `M7A_ADVISOR_STATS` 启用（不设则完全不记录）：

- 记录：每场景调用次数、有效数、**主动弃权数**、回退数、平均/最大耗时、失败原因分组。
- 安全：`record()`/`flush()` 吞掉所有异常，**遥测故障不可能打断对局**（`test_m4_stats.py` 覆盖，含不可写路径）。
- 落盘：原子替换（先写 `.tmp` 再 `os.replace`），中途崩溃不会留下半个文件。
- 不含任何图像或提示词正文，只记计数/耗时/错误码（与 `bridge.log` 同规矩）。

## 3. 实局验收 —— ⚠️ **尚未进行**

计划要求"真实对局 1～2 局，记录调用次数、平均耗时、回退率、策略准确度"。
**本次没有跑真实对局**，所以下面这些数字目前**没有**，不能拿设计值冒充实测值。

已准备好、只等一局真机：
1. `./start_advisor.sh` 一次启动并打印需要导出的环境变量；
2. 打完一局后 `./report_advisor.sh` 直接给出次数/耗时/回退率/失败原因；
3. 验收判据（写进报告脚本的告警）：调用 5～12 次、回退率 ≤30%。

设计推算（**非实测**）：商店每节点 1 次 + 换位/配装共用每节点 1 次 + 若干多选一，
落在 5～12 次量级。这只是推算，实局可能明显不同（尤其长对局）。

## 4. 修复：`declined` 与 `invalid_decision` 被混为一谈（本次发现）

做遥测时发现一处**会直接污染 M4 指标**的缺陷：

- `advisor.txt` 规则 5 明确要求模型在"没有合适选择"时输出空动作（`"buy_slots":[]`、`"sell":[]`）；
- 但 `schemas.py` 的 `shop_decision` / `roster_adjust` 用 `_require(not decision.empty)` **拒绝**这种回复；
- 结果：一个**完全正确**的弃权被记成 `invalid_decision`，回退率被系统性高估。

修复：区分两种"无动作"——
| 情况 | 处理 |
|---|---|
| 模型什么都没提交 | 合法弃权，`declined: true`，**不计入回退率** |
| 模型提交了内容但全被过滤掉（如 `buy_slots:[7]`、`sell:["zz"]`） | 仍然报 `invalid_decision`，因为模型确实答错了 |

实测对比（同一份 12 轮模拟数据）：修复前 `accepted=4, fallback_rate=66.7%`，
修复后 `accepted=8, declined=4, fallback_rate=33.3%`。**若不修，实局回退率会虚高约一倍。**

## 5. 启动脚本与排查文档（已完成）

| 文件 | 作用 |
|---|---|
| `start_advisor.sh` | 检查通道 → 启动浏览器 → 准备遥测 → 打印需导出的环境变量。支持 `--dry-run` / `--no-gemini` |
| `report_advisor.sh` | 读遥测文件，打印次数/耗时/回退率/失败原因，并对"调用过多""回退率偏高"给出告警 |

两个脚本都做了 `bash -n` 语法检查，并用真实遥测文件跑过一遍。

**脚本不做的事**：不启动游戏。启动游戏涉及账号/区服/云-本地选择，猜错比手点更糟。

## 6. 环境现状（影响实局验收）

1. **本机没有 Chrome for Testing**，只有 `/Applications/Microsoft Edge.app`。
   计划 §2 的 Tier 3（专用 Chrome）前提当前不成立；脚本会回退到 Edge 并提示"共用配置目录可能影响日常窗口"。
   实局前建议装 Chrome for Testing，否则登录态/扩展加载行为与计划假设不同。
2. 扩展已部署且与源码一致：`diff -rq` 无差异，`manifest.json` = 1.3.0（含 M1/M2 的 P0 修复）。
3. `m7a_advisor/` **不部署**到 `runtime/adapter/`——它是 M7A 的依赖，由 M7A 进程按路径导入，属于预期。

## 7. 尚未验证（明确列出）

1. **真实 Gemini 网页 DOM**：`parseAdvice` 仍未在真实 Gemini 页面上跑过；上传许可弹窗流程未验证。
2. **真实对局**：见第 3 节，完全未做。所有"每局 5～12 次"、"回退率"均为推算或模拟。
3. **Playwright 端到端**：本机未安装 Playwright，`browser_smoke.py` 未运行。浏览器侧仍靠 `advisor_wiring_test.js`（stub `chrome` API）覆盖。
4. **OCR / 截图 / 输入兼容性（M0）**：Edge 与专用 Chrome 的差异未验证。
5. **策略执行准确度**：计划要求的"实际策略执行准确度"需要人工判读对局录像，本次未做，也没有可自动化的判据。

## 8. 测试总览

| 套件 | 结果 |
|---|---|
| `m7a_advisor/tests`（含 M4 注入 10 + 遥测 10） | **92 通过** |
| `GeminiForge-SR/tests` | **38 通过** |
| 上级项目回归 | **42 通过** |
| `node tests/advice_test.js` | 17 通过 |
| `node tests/advisor_wiring_test.js` | 11 通过 |

P = `/Volumes/MX5002T/data/venvs/sr-venv/bin/python`
