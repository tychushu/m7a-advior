# 顾问模式故障排查（V4）

V4 由 M7A 读取棋盘、校验计划、执行操作并核对回执，Gemini 网页只在选定的原对话里返回 JSON 决策，扩展不执行游戏输入。顾问出问题时 **M7A 不会静默回退到旧规则**：请求失败会停止任务并保留现场。遇到未决交易（`pending`）时保留原局和账本，先 `recover` 对账，不重放输入，不强行解锁。

先看数据，别猜：

```sh
./report_advisor.sh
```

M7A 侧接入与运行方式见 [M7A 接入说明](../../tools/currency_advisor/README.md)。

---

## 快速对照表

| 现象 | 常见原因 | 处理 |
|---|---|---|
| 报 `advisor_not_ready` | 输入框里还有未发送的 `[SR-ADV-SETUP]` 或 `[SR-ADV-` 草稿 | 见 §1 |
| 全部请求失败 | `advisor.sock` 缺失或扩展未连接 | 见 §2 |
| 请求超时（`advisor_cancelled`） | 网页端长时间未答、页面被节流、对话过长 | 见 §3 |
| 报 `advisor_not_json` / `advisor_bad_json` | 回了普通文字、拒答，或 JSON 后附加免责声明 | 见 §4 |
| 计划被校验拒绝 | JSON 合法但字段越界或与当前盘面不符 | 见 §5 |
| 中途断开 | 标签页被关闭、刷新或切换了对话 | 见 §6 |

---

## §1 扩展没连上或初始化草稿未发送

1. 手动打开已关联目标 Notebook 的**原对话**，不要从全局 New chat 启动。
2. 点扩展图标，选「M7A 决策顾问」并勾选外部知识库，点连接。
3. 若出现 `[SR-ADV-SETUP]` 初始化草稿，检查后**手动发送**，等待“顾问就绪”再运行。
4. 输入框里残留的旧 `[SR-ADV-` 草稿会阻塞后续请求（`advisor_not_ready`）：核对后发送或清除，不要叠加多份。

## §2 `advisor.sock` 不存在或拒绝连接

`advisor.sock` 只在顾问连接期间存在：

```sh
ls -l "$HOME/Library/Application Support/GeminiForge-SR/advisor.sock"
python scripts/check_advisor_runtime.py --timeout 3   # 在 March7thAssistant 目录运行
```

- 不存在：通常是扩展没有重新 arm，回到 §1 重新连接。
- 存在但连不上：上次异常退出留下的死文件，重启顾问浏览器后再连接。
- 权限应为 `0600`，属主是当前用户。

## §3 请求超时

- 对话过长会让回复明显变慢，必要时在**同一 Notebook 的原对话**里续接，不要自动新开会话。
- 顾问标签页尽量保持前台或可见，避免被浏览器节流。
- 迟到的回复不会被采用，M7A 不会重发或切换会话。
- 单次决策上限 60 秒，超时后保留现场，按需重新运行 `resume`。

## §4 回复不是 JSON

- 偶发：在原对话里提醒“只输出一个 JSON 对象”，再重新运行。
- 回复末尾附加 `Gemini is AI and can make mistakes.` 的情况由扩展自动剥离，仍会执行完整校验。
- 反复拒答（如“我只是一个语言模型……”）多为对话过长或上下文退化，请检查初始化消息与知识库是否仍挂载。

## §5 计划被校验拒绝

M7A 会校验节点、盘面、预算、槽位和动作合法性，不符则拒绝并保留现场。检查截图是否被遮挡、读数是否缺失，再根据日志里的拒绝原因处理，不要手动放宽校验。

## §6 中途断开

标签页关闭、刷新或切换对话都会中止连接。回到原对话重新 arm，必要时用 `resume` 续跑；存在未决交易时先 `recover` 对账。

---

## 一键复位（怀疑环境不干净时）

```sh
# 1. 重新部署扩展（不会动登录态）
./install.py dedicated

# 2. 确认部署与源码一致
diff -rq ./extension "$HOME/Library/Application Support/GeminiForge-SR/runtime/adapter/extension"

# 3. 重启顾问浏览器，选原对话重新连接
```

## 出问题时要留的证据

1. `./report_advisor.sh` 的输出；
2. `~/Library/Application Support/GeminiForge-SR/bridge.log` 最后 50 行；
3. M7A 的脱敏运行日志、账本摘要和出问题时的游戏截图（见仓库 `debug_logs/` 约定）。

**不要**把 Gemini 对话全文或 `advisor.sock` 内容贴到公开 issue，里面有对局局势与截图。
