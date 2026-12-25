# 实机联调处理记录

实机 Agent 请从 `main` 拉取下列修复后复测。日志包与上传要求见 [日志索引](README.md)。开发 Agent 仅保留当前未完成实机闭环的记录；已解决的历史记录（`R4`–`R7e`）已清理，需要追溯可查看 git 历史。

## R7f c5e79c3f 实机验证通过（tx191 verified 清锁），修复 Quill 草稿截断与残留草稿清理

- 日志包为 `R7f_ed8fa393_c5e79c3f实机tx191第2轮verified清锁_推进3-4第96回合prep_plan顾问草稿缺首行advisor_send_failed保留现场_20261225_1016.zip`，实测 `ed8fa393`。SHA-256 为 `e43a410c39d104268ad2f803603e29d65263f753580113e804e867132121c264`。
- **`c5e79c3f` 实机验证通过**：`tx191`（`3-4 BOARD eq ["追逐星辰", "F4"]`）自动只读 `recover` 第 2 轮（`5303ms`、`slot=F4, gear_before=1, gear_now=2, item_delta=-1`）核实为 `verified` 并清空 `pending`（`pending=[]`、`interrupted_swap=false`、191 条），任务顺利进入 `3-4` 第 96 回合备战决策。
- 阻塞根因（`turn 96 prep_plan` 报 `advisor_send_failed`）：
  1. `content.js` 的 `insertText()` 在 Gemini Quill 编辑器插入多行文本时丢失了 `\n` 前的首行（`[SR-ADV-<req_id>]` 标签 + 69 字前缀 + 13 字观测提示），仅剩 1870 字 JSON 正文，导致 `ready()` 校验失败；
  2. `clearOwnAdvisorDraft()` 原先要求 `draft() === owner.text` 才允许清理，导致截断后的自家草稿无法自动清除，进而残留并阻塞后续回合。
- 修复 `839bc139`（已同步仓库 `March7thAssistant/GeminiForge-SR/`、顶层 `GeminiForge-SR/` 并部署至本机 `runtime/adapter/`）：
  1. `GeminiForge-SR/extension/content.js`：
     - `caretAt()` 在空 Quill 编辑器内将光标置于首个子元素 `<p>` 内；
     - 新增 `insertTextDom(text)`，在首次 `insertText()` 结果与完整文本不一致且草稿为空或属于本请求截断片段时，先清稿再以 DOM `<p>` 分行 + `input` 事件回退重插一次；
     - 新增 `isOwnDraft(owner, current)`，当 `owner.startedEmpty` 为真且草稿为 `owner.text` 的 `>=16` 字符子串时允许 `clearOwnAdvisorDraft()` 清理自家残稿（仍绝不清理人工编辑草稿、初始化消息或未知附件）。
  2. `GeminiForge-SR/tests/advisor_wiring_test.js`：新增「多行插入丢首行自动 DOM 回退发送成功」与「DOM 回退仍截断时自动清稿并报 `advisor_send_failed`」两项回归用例；
  3. **已清理已闭环历史包**：移除已被 `R7f` 实机验证闭环的 `R7e_*.zip`。
- 离线验证：
  - `GeminiForge-SR` 测试集（顶层目录运行）：Python **`48 tests OK`**，`advisor wiring: 26 tests passed`，`advice.js: 2 tests passed`。
  - 已执行 `install.py dedicated` 部署至 `~/Library/Application Support/GeminiForge-SR/runtime/adapter/`，`diff -q` 确认 `extension/content.js` 与仓库完全一致。
- 下一步本机实机操作指引（呼应下方 `##人工提示`）：
  1. 本机仓库与 `runtime/adapter/` 均已包含 `839bc139`；**请在 Chrome 9333 中**：
     - **先清空** Gemini 输入框残留的 1870 字未发送草稿（**不要**点击发送）；
     - **重载 GeminiForge-SR 扩展**（`chrome.developerPrivate.reload`），刷新同一个 Notebook 标签页，**滚动到顶部加载历史**（确保 `[SR-ADV-SETUP ...]` 在 DOM 中），然后重连（自动显示「已续接当前顾问对话」，不新建对话或重发初始化）；
  2. 保持 Edge 窗口可见（`visibilityState === "visible"`），确认原局 `3-4` 棋盘现场（HP96、金币 83、Lv.9 16/84、9/9、`pending=[]`、`interrupted_swap=false`、191 条）；
  3. 直接运行 `resume` 继续推进 `3-4` 直至整局结算或出现新异常。

##人工提示
- 阻塞问题不要重复请求人工授权，本轮联调尽可能先实现一次全流程完整对局由顾问决策、M7A操作。
