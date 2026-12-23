# 顾问模式故障排查

顾问（Gemini 网页版）出问题时，**对局不会中断**——每次决策都会自动回退到 M7A 本地规则。
所以绝大多数情况下你要做的不是"抢救这一局"，而是打完这局再按下面排查。

先看数据，别猜：

```sh
./report_advisor.sh
```

它会告诉你提问了几次、多少次回退、回退的主要原因是什么。对照下面的表。

---

## 快速对照表

| 现象 | 报告里的 `errors` | 原因 | 处理 |
|---|---|---|---|
| 一次都没提问 | （空） | `M7A_GEMINI_ADVISOR` 没导出，或 M7A 进程不是从导出了该变量的终端启动的 | 在同一终端 `export M7A_GEMINI_ADVISOR=1` 后再启动 M7A |
| 全部回退 | `advisor_not_connected` | 扩展没连上：浏览器没开、没登录 Gemini、或扩展没选「M7A 决策顾问」 | 见下方 §1 |
| 全部回退 | `socket_error:2` / `socket_error:61` | `advisor.sock` 不存在或拒绝连接 | 见下方 §2 |
| 部分回退 | `timeout` | 网页端超过 45 秒没答（长上下文、网络慢、页面卡） | 见下方 §3 |
| 部分回退 | `reply_not_json` | 模型回了文字/带代码块，不是纯 JSON | 见下方 §4 |
| 部分回退 | `invalid_decision:...` | 回了 JSON 但字段越界（如 `buy_slots:[7]`） | 见下方 §5 |
| 中途开始回退 | `connection_closed` | 标签页被关/刷新/切走了 | 见下方 §6 |
| 提问次数远多于 12 | — | 缓存没生效，或对局节点很多 | 见下方 §7 |

> `declined` 单独统计：那是模型**主动**说"这轮不用改"，属于正常回答，不算失败。
> 只有 `fallbacks` 才是真回退。

---

## §1 扩展没连上（`advisor_not_connected`）

按顺序确认：

1. **顾问专用浏览器开着**：双击 `启动星铁助手.command`（Chrome for Testing，
   二进制在 `~/Library/Caches/ms-playwright/chromium-1248/chrome-mac-arm64/`，
   profile 为 `~/Library/Application Support/GeminiForge-SR/profile`）。
   这个 profile 只能由该启动器打开，**不要用 Edge/日常 Chrome 指定这个 profile**。
2. **已登录** Gemini 网页版（`gemini.google.com`），且能正常发一条消息。
3. 点扩展图标 → 模式下拉选 **「M7A 决策顾问」** → 点连接。
   - 选错成 `view`/`ask`/`auto` 都不会建立顾问通道。
   - 顾问模式下弹窗会显示"不授予任何游戏操作权限"，这是正常的。
4. 首次连接后，**手动发送**那条 `[SR-ADV-SETUP]` 初始化消息建立上下文。
   之后才由 M7A 主动提问。

仍然不行 → 看 `~/Library/Application Support/GeminiForge-SR/bridge.log`，
里面会写 native messaging 是否连上、扩展有没有发心跳。

## §2 socket 不存在 / 拒绝连接

`advisor.sock` 只在**顾问会话作用期间**存在，平时没有是正常的。真出问题时：

```sh
ls -l "$HOME/Library/Application Support/GeminiForge-SR/advisor.sock"
```

- **不存在**：说明 M7A 侧没进入顾问会话（多半是 §1 的扩展没连上），或 `bridge.py` 没跑起来。
- **存在但连不上**：上次异常退出留下的死文件。重启 M7A 与浏览器；仍不行则删除该文件后重试
  （`bridge.py` 在 arm 时会重建）。
- 权限应为 `0600`、属主是你自己。若被别的用户占用，删掉重建。

## §3 超时（`timeout`）

网页版 Gemini 在上下文很长时会明显变慢。按影响从大到小：

1. **开新对话**：聊得太久会让每条回复都变慢。顾问模式每局建议新开一次对话。
2. **关掉不用的标签页**，尤其是同时开着多个 Gemini 会话。
3. 确认网络正常（顾问只在内网 socket 上走，但模型请求要出网）。
4. 标签页被切到后台时 Chrome 会节流网页定时器（实测 700ms 定时器被拉到约 17 秒）。
   现行 `content.js` 已改为 DOM 变化驱动 + 文本 1.2 秒稳定判定，后台标签页也验证过能正常作答；
   若仍频繁超时，可把 Gemini 标签页切回前台复测。
5. 硬上限是 60 秒（`client.MAX_TIMEOUT`），超过就必然回退——这是设计，不是 bug。

## §4 回了文字而不是 JSON（`reply_not_json`）

模型有时会加"好的，我建议……"或 ` ```json ` 代码块。当前解析器要求**整条回复就是纯 JSON**。

- 手动在对话里补一句："只输出 JSON，不要解释、不要代码块。"通常立刻恢复。
- 如果反复出现，说明 `extension/advisor.txt` 的约束被上下文冲淡了——**开新对话**重新插入 `advisor.txt`。
- 这条回复不会被采用，也不会影响对局；不需要为它重开一局。

## §5 字段越界（`invalid_decision`）

例如 `buy_slots: [7]`（商店只有 1～5 栏）、`index: 0`（选项从 1 开始）、
槽位名写成 `r3` 以外的东西。属于模型答错，本次决策回退。

- 偶发：正常，忽略。
- 频繁：多半是截图看不清或摘要里字段是「未知」。检查截图是否被遮挡（`prepare()` 会遮 UID 区）。
- **注意**：`buy_slots: []`（空数组）是**合法**的弃权，不会出现在这里。
  只有"提交了内容但全部不可用"才会报 `invalid_decision`。

## §6 中途断开（`connection_closed`）

标签页被关闭、刷新、或切到了别的页面。已经建立的会话随之失效。

- 打完当前对局，重新按 §1 连接。
- 不要在对局中途手动刷新 Gemini 页面。

## §7 提问次数过多（> 12 次/局）

计划预期是 5～12 次。超出说明重复提问：

1. 确认用的是 **v1.3.0** 及之后的扩展：`grep version .../adapter/extension/manifest.json`。
2. 同一节点内商店应只问 **1 次**、换位与配装共用 **1 次**（M3 复审已修）。
   若仍是每买一张问一次，说明补丁没打到 M7A：
   `cd March7thAssistant && git diff --stat` 应显示 `tasks/weekly/currency_wars.py`。
3. 长对局节点本来就多，次数会上浮；只要不出现"同节点连续追问"就属正常。

---

## 一键复位（怀疑环境脏的时候）

```sh
# 1. 重新部署扩展（不会动你的登录态）
./install.py dedicated

# 2. 确认部署与源码一致
diff -rq ./extension "$HOME/Library/Application Support/GeminiForge-SR/runtime/adapter/extension"

# 3. 重启浏览器，重新选「M7A 决策顾问」，开新对话重新插入 advisor.txt
```

## 想临时关掉顾问

不导出 `M7A_GEMINI_ADVISOR` 就是完整的 M7A 原生行为（已用测试证明：该变量未设时
`m7a_advisor` 的任何模块都不会被导入）。也可以 `./start_advisor.sh --no-gemini`。

## 出问题时要留的证据

1. `./report_advisor.sh` 的输出（次数/回退率/失败原因）；
2. `~/Library/Application Support/GeminiForge-SR/bridge.log` 最后 50 行；
3. 出问题那一刻的游戏截图（不用发给我，自己留着对照摘要即可）。

**不要**把 Gemini 对话全文或 `advisor.sock` 内容贴到公开 issue——里面有对局局势与截图。
