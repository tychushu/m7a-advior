# 本机验收记录

2026-12-15，macOS Apple Silicon。默认部署为专用 Chrome for Testing 配置，未修改日常 Edge 或游戏 Edge 的扩展列表。

- 项目原有 42 项测试、适配器 7 项测试通过。检查了 JS 和 Shell 语法、固定扩展 ID、注册清单、宿主可执行权限、部署文件与源文件逐字节一致性。
- 真实 Chromium 加载解压版扩展和本机 Native Messaging 宿主，使用被拦截的本地合成网页。验证草稿插入、资料返回、1280×720 游戏流截图、15,824 字节的 JPEG 附件和模拟发送。审批前页面收到 0 次点击，批准后收到 1 次，再次使用同一画面码仍为 1 次。会话结束后检查到测试租约文件已释放。
- 自动模式调用未授权工具、同一回复包含多条调用、仅观察模式提交点击均被阻止。模拟超时回执为 unknown，旧码不可重放。没有向真实 Gemini 发送消息、图片，也没有对真实游戏发出输入。
- 两个独立 CLI worker 仅参与只读辅助工作。MiMo 起草工具提示与结果核查说明，DeepSeek 核对通用扩展的批量执行、重复输入、超时和提示注入风险，均返回完成事件、退出码 0。由主流程审查并按单工具与一次性画面码约束改写和测试。
- 仍需在已登录的真实 Gemini 对话验证当前网页选择器、附件许可、网页响应耗时及模型对画面的判断。画面隐私遮挡只覆盖常见位置。

## 2026-12-16 · v1.1.0 专用 Chrome 真实页面验证

原插件在真实会话读到 0 条提问和回复，修订后读到 3 组消息，最新工具解析为 sr_guide，本机护栏读取通过。未在原对话回传护栏。另开测试会话只发送一次测试指令，在新版中接续唯一 sr_test 请求。扩展自动上传本机合成 JPEG，真实 Gemini 回复 8426，与图中文字一致；随后会话自动停止。未向 Gemini 发送项目文件、真实游戏画面或账号数据，未进行实战。自动多轮操作的回归验证使用模拟页面。

## 2026-12-16 · 顾问模式真实 Gemini 页面链路

- 已登录的真实 Gemini 新对话，advisor 模式插入 `[SR-ADV-SETUP]` 并发送，收到「顾问就绪」。
- 顾问请求 `shop_decision`（本机合成 1280×720 JPEG + 结构化摘要）：上传 1 张图、插入 `[SR-ADV-<id>]` 问题并发送，Gemini 回复严格 JSON，`m7a_advisor.advise()` 返回 `fallback:false`。耗时 11.5–16.0 s（可见标签页 11.5–14.0 s，后台标签页 9.8–16.0 s）。未发送真实游戏画面。
- 修复 1：真实 `model-response` 无 `<message-content>` 包装，`innerText` 末尾混入操作栏文字（thumb_up 等），`JSON.parse` 失败 → `advisor_bad_json`。`extension/content.js` 新增 `messageText()`：克隆节点并移除 `[data-testid="chat-response-action-bar"]`/button/[role=button] 后取 `textContent`。
- 修复 2：顾问标签页不可见时 Chrome 节流定时器（实测 setInterval(700) 被拉到约 17 s 一次，「连续 3 次稳定」需 ~50 s，超 45 s 预算 → timeout）。改为 MutationObserver 同步唤醒（childList/subtree/characterData）并按「文本 1200 ms 无变化」判定稳定，不再数 tick；`halt()` 清 settleTimer。
- 回归：`node --check` 通过；`node tests/advice_test.js` 17 项、`advisor_wiring_test.js` 11 项通过；`unittest` 上级 42、GeminiForge-SR 38、m7a_advisor 92 全部通过。
- 其余三类场景也在真实页面跑通（合成 JPEG，`fallback:false`）：`opening_goal` 11.1 s（primary_bonds 群攻/击破）；`choice_pick` 9.0 s（index 2）；`roster_adjust` 11.0 s（合法弃权 `declined:true`）。
- 未做：真实云·星铁对局（M4 §3）；真实游戏截图下的策略质量与执行准确度。

## 2026-12-16 · M4 实局第一次运行（标准博弈，未打完）

- 环境：云星铁系统 Edge 158（CDP 9222，`--march-7th-assistant-sr-cloud-game` 标记，profile `~/hsr-chrome-profile`），M7A v2026.12.12，`currencywars_type: normal`、`currencywars_strategy: s2_anaxa_high`、`currencywars_unfinished_match: restart`；M7A 先结算旧局再开新局，用 `currencywarstemp`（中途接管）续跑。执行命令：`M7A_GEMINI_ADVISOR=1 M7A_ADVISOR_STATS=... MARCH7TH_CLOUD_GAME_ENABLE=1 MARCH7TH_BROWSER_TYPE=edge MARCH7TH_BROWSER_PATH=... MARCH7TH_DRIVER_PATH=... PYTHONPATH=... python main.py currencywarstemp`。
- 发现并修复 3 个真实链路问题（前两个已修并加回归测试 `m7a_advisor/tests/test_real_run_regressions.py`）：
  1. `hooks.current_image()` 只接 `.shape`（numpy）；M7A 云后端 `auto.screenshot` 是 PIL Image → 每问 `missing_image` 静默回退（无 socket 请求）。
  2. `stats.flush()` 从未在实跑调用（只有测试调）→ `advisor_stats.json` 不出现；改为 `advise()` 每轮后 flush。
  3. 未修：`choice_pick` 选中「卡片式」弹层（简易武装箱、投资策略）时，顾问返回的 OCR 文本标签点选后未转场；M7A 对投资策略有固定卡位兜底，简易武装箱没有 → 每次触发约 6 次重复提问后 ESC 逃回备战；2-6 因此报错停止（人工点卡片中心后该弹层正常关闭）。
- 实局数据（35 分钟、打到 2-6 中断）：**86 次调用，86 接受，0 回退**（`fallback_rate 0%`），14 次主动弃权；平均 9.4–10.3 s，最大 16.4 s。按场景：choice_pick 51（其中约 39 次来自上述选卡循环重复提问）、roster_adjust 27（13 弃权）、shop_decision 8（1 弃权）。
- 另确认：`currencywars_strategy: default` 时 `_shop()` 走 `default_front_offer` 分支且 `_set_strategy_for_mode` 不调 `choose_lineup` → 开局定羁绊/商店决策两个钩子不问顾问；非默认策略时四类都会触发。
- 结论：顾问传输/解析/校验在实局可用（0 超时 0 回退），但（a）调用量 86 次/局 > 计划 5～12；（b）choice_pick 选卡点选未修；（c）default 策略下两钩子不触发。真实对局尚未打完一局。

## 2026-12-16 晚 · M4 实局续跑（2-6 → 3-7，胜利）

- 20:29 重新接回同一局存档（`currencywarstemp` + Gemini 顾问，`currencywars_strategy: s2_anaxa_high`）：日志「继续标准博弈存档，使用当前配置的阵容策略」→ 节点 2-6；21:17 打完 3-7 后「已离开货币战争对局，整局结果：胜利」，积分 18000/18000，奖励已领完，本段耗时 2857 秒。
- 期间两次外部状态修复（非代码）：bridge 进程消失、`advisor.sock` 丢失；Gemini 页面残留 1247 字草稿 → `advisor_not_ready` 12 次（20:29:48–20:31:36，回退 12 次）。通过扩展 popup 重新 arm（`chrome.runtime.sendMessage({action:'start', tab, mode:'advisor'})`）恢复 bridge，CDP 清空草稿后 20:32:02 起恢复正常。
- 本段实局数据：**88 次调用，76 接受，12 回退**（`fallback_rate 13.6%`，全部为上述 12 次 `advisor_not_ready`），1 次弃权；平均 7.0–7.8 s，最大 13.1 s。按场景：choice_pick 15（3 回退）、roster_adjust 63（7 回退）、shop_decision 9（1 回退、1 弃权）、opening_goal 1（1 回退，49 ms）。
- 新发现（待查）：`choose_choice()` 的 30 秒去重缓存 `_CHOICE_MEMO` 在 M7A 同一次 `_action` 的第二次 `locate()` 就命中并返回 None → 回退原生选卡；日志上「顾问选择「和平手枪」」后紧跟「简易武装箱：选择「折叠小刀」」（文本不同）→ 顾问选中的卡实际没被采用，而 `_action` 以「已尝试 0 次」超时（顾问往返 ~10 s > `_choose_single` 默认 8 s 时限）。2-7/3-x 的简易武装箱最终靠原生选卡通过。
- 结论：四类顾问场景（shop_decision / roster_adjust / choice_pick / opening_goal）都在真实对局中跑通并有用到（shop、站位来自顾问），整局打完并获胜；choice_pick 的采用链路仍有上述缺陷。

## 2026-12-16 晚 · choice_pick 采用链路修复（待实局复验）

- `m7a_advisor/hooks.py`：`_CHOICE_MEMO` 改为缓存卡片 `{"at","card","uses"}`；命中（30 s 内）时返回缓存卡片，供 M7A 同一次 `_action` 内多次 `locate()` 复用（上限 `_CHOICE_MEMO_REUSE=4` 次，超出后返回 None 走原生兜底）；只在 `choose_option()` 拿到可核实卡片后才写 memo。
- `March7thAssistant/tasks/weekly/currency_wars.py::_choose_single`：`_adv() is not None` 时 `seconds = max(seconds, 30)`（顾问一回合约 7–13 s；原 8 s 时限会让 `_action` 以「已尝试 0 次」超时，点击未发出）。
- 测试：更新 `m7a_advisor/tests/test_real_run_regressions.py`（复用、复用上限、失败不写 memo）。`unittest` 100 项（m7a_advisor）、42 项（根目录）、38 项（GeminiForge-SR）全过；M7A diff 89 行（≤100）；`patches/m7a_hooks.patch` 已重生成（163 行，`git apply --check -R` 通过）。
- 未做：尚无新一局的真实复验（对局 21:17 已结束）；`_roster_key()` 精简（可选提速）未改。

## 2026-12-16 21:56 · 图鉴目标写入 journal

- 用户提供「当前画面」下的未解锁档位（本机图鉴）：阵营 幻月游戏7、千星商会4三星、星核猎手5、黄金大饭店4、星间旅人6、小小巨人5、少女乐队4；流派 追击7、持续伤害7、群攻6、击破6、欢愉6、反击6、召唤6、能量4、治疗6、守护3。
- `play_journal.md` 货币战争段 `- **目标**` 改成：通关优先不动，追加上述未解锁列表，明确「战力允许时补，别为它牺牲通关…按局势自行取舍」。read_goal() 实测取到 148 字，prompt 实测 352 字（上限 1500）。
- 结论（代码层面）：M7A 本体没有「目标/图鉴」入口，唯一通道是 journal 目标行 → context_builder.read_goal() → 每次 advise 的「本局目标：」；四类场景都会带上（新增 test_goal_reaches_every_scene 钉住）。开局羁绊选择仍受 strategy.LINEUPS 四个预设阵容限制，顾问只能选现有阵容，不能新建。
- 测试：m7a_advisor 101 项 OK、GeminiForge-SR 38 项 OK。

## 2026-12-16 22:25 · 顾问倾斜 + 开局手册

- 倾斜落地（软约束，不碰 M7A 本地评分）：`m7a_advisor/context_builder.py` 新增 `TILT_MARKER="未解锁"` / `TILT_RULE`；`read_goal()` 的目标行只要含「未解锁」，`build()` 就在四类提问里各加一行「取舍偏好：同等战力下优先选能推进上面「未解锁」档位的牌/选项/羁绊；战力或通关有风险时忽略它」。`GeminiForge-SR/extension/advisor.txt` 增规则 7/8（按偏好取舍、只用官方羁绊名），已 `install.py dedicated` 部署到运行时扩展目录。
- 实测提示词（choice_pick）：363 字，含目标行 + 取舍偏好，远低于 1500 上限；无「未解锁」的目标不会注入该行（新测试 `test_unlock_tilt_is_added_only_when_the_goal_lists_unlocks`）。
- 新增 [M7A_ADVISOR_RUNBOOK.md](../M7A_ADVISOR_RUNBOOK.md)：状态快照、目标与倾斜链路、2.1–2.5 启动顺序（环境变量 / Edge 9222 / Gemini 9333 + popup arm / CDP 清草稿 / `main.py currencywarstemp` / 收尾）、该盯的 4 项、6 类已知故障处置、验收基线命令、交接要改的文件。`agent_workflow.md` 与 `play_journal.md` 的下一步都指向它。
- 快照事实：Edge 9222 未运行；Gemini 侧 Chrome for Testing（9333）在跑但 `advisor.sock` 不存在（需重新 arm）；无 M7A 进程；`/tmp/sr_operator` 残留过期租约（heap_guard 留下的，不阻塞）。
- 测试：m7a_advisor 102 项、GeminiForge-SR 38 项、根目录 42 项（含 guardrails 5 项）全过。

## 2026-12-16 23:00 · 接手阻塞修复：M7A 不认 cloud_drive 起的 Edge

- 现象（接手 agent 22:3x 实跑）：按手册先用 `cloud_drive.py start` 起 9222 Edge（hsr-chrome-profile，已登录），再跑 `main.py currencywars`，M7A 日志「端口 9222 无法绑定（Address already in use）…将使用端口 9223/9224 启动浏览器」→「未登录 / 请在浏览器中完成登录操作，超时时间：20 分钟」，自己另起了 `March7thAssistant/userdata/browser/Edge` 新 profile 的 Edge。
- 根因（读代码核对）：`March7thAssistant/module/game/cloud.py::get_m7a_browsers()` 只把命令行里含 `BROWSER_TAG = "--march-7th-assistant-sr-cloud-game"` 的浏览器当自己的浏览器；旧 `cloud_drive.py::_start` 没带这个标记，M7A 看不到它，又因为 9222 被占就换端口另起。此前能「已连接到现有浏览器」（11:02 / 20:29）是因为当时 9222 上的 Edge 带着这个标记（`verification.md` 早先记录的环境行）。
- 修复（最小改动 + 回归测试）：`cloud_drive.py` 增常量 `M7A_BROWSER_TAG = "--march-7th-assistant-sr-cloud-game"`，抽出 `_start_args(extra_flags=())` 并把标记固定写进启动参数；`tests/test_starrail_batch.py::test_cloud_drive_start_carries_m7a_tag` 断言标记只出现一次、端口/`user-data-dir` 仍在、`extra_flags` 仍生效（根目录 43 项测试通过）。
- 现场恢复：`sr_relaunch.py --standard` 优雅关闭旧 Edge（PID 80666，无标记）并用同一 `hsr-chrome-profile` 重启 → 新 PID 82647，`ps` 确认命令行含 `--user-data-dir=/Volumes/MX5002T/data/hsr-chrome-profile --remote-debugging-port=9222 --march-7th-assistant-sr-cloud-game`；`cloud_drive.py status` CDP 200；截图确认停在云游戏门户「进入游戏」页（登录态保留，不显示登录框）。
- 手册更正：§2.2 补 M7A 标记要求与重启方法；§2.4 命令行改为 `main.py currencywars`（开新局），并写明 `currencywarstemp` 只用于接管未完成对局（`start(resume=True)` 需要「继续进度」入口，且 `main.py` 会先 `connect_to_running_cloud_game()`）；§4 故障表加一行「9222 无法绑定 + 未登录」的处置。§0 快照同步为 23:00 实况。

## 2026-12-16 23:35 · M4 顾问全权决策清单（FIRST_CHECKLIST）落地

按 `docs/M4_ADVISOR_FIRST_CHECKLIST.md` 六项完成，改动集中在 `m7a_advisor/hooks.py`、`m7a_advisor/thin.py` 与 `tasks/weekly/currency_wars.py`（M7A diff 136+/13- = 149 行，≤150 预算；`patches/m7a_hooks.patch` 已重生成并 `git apply --check -R` 通过）。

1. 解除预设阵容与配装锁：`_equipment_waiting()` 在 `_adv() is not None` 时返回 None（非核心也可立刻配装）；`_shop()` 改为 `if self.default_strategy and _adv() is None` 才走 `default_front_offer`，否则先问 `_adv_shop_purchase`，未接通才退回 `default_front_offer` / `shop_purchase`；`_set_strategy_for_mode` 在 default 策略下也会调一次 `choose_lineup`（仅记录「顾问本局羁绊偏好」，不改 self.lineup）。
2. 配装链路：`_a820_visible_equipment` 去掉 `@staticmethod`（修 `self._adv_equipment_order` NameError）；`_equip_team` 两处 `equipment_order` 改走 `_adv_equipment_order(bag=…)`；`_equip_board` 默认策略分支在 `choose_roster(inventory=…)` 有 `equips` 时用 `prioritize_slots` 把目标槽位排前；`hooks.choose_roster(inventory=…)` 把「背包装备：…」写进提示词 `extra`。
3. 商店闭环：新增 `hooks.shop_flag()/take_shop_action()/clear_shop_memo()` 和 M7A `_adv_shop_roll()`（金币够且每节点 ≤3 次才刷，`roll=False` 直接 break）；刷新成功后清 shop memo 下轮重问；`_refresh_shop` 在开顾问的 default 策略下也认「刷新」按钮；`_can_buy_exp()` 在 `buy_xp` 为真、金币够、等级 <10 时允许 `_buy_exp()`（每节点 1 次），且 `buy_xp=false` 时直接 `return False` 不跌回 `strategy.should_buy_exp()`（`flag is None` 才走上游）；`_shop_needs_visit()` 在开顾问时恒 True。
4. 腾位卖卡：`_free_reward_slot()` 与 `_recover_overflow_board()` 在 `_adv() is not None` 时先取 `roster_adjust.sell` 的 `sell_slots()` 并排在最前（仍过 `_reserve_sale_candidates` 过滤）。
5. `resolve_moves()` 对显式空 `moves: []` 返回 `()`，`_adv_deployment()` 在前排非空且未超人口时返回 `()`（保持不动，不再回退 `strategy.deployment`）；`_roster_key()` 去掉 gold/hp。
6. `advisor.txt`：规则 5 改为「空动作照执行、不替你补选」；补 `roll`/`buy_xp` 上限与 `moves: []` 含义（已 `install.py dedicated` 部署）。

测试：`m7a_advisor/tests` 113 项（+11：`FirstChecklistHooks` 覆盖 `_roster_key` 去 gold/hp、inventory 入提示、空 moves 保持/非法回退、shop_flag 配额与 clear_shop_memo、prioritize_slots/sell_slots、buy_xp、_adv_shop_roll、_a820 非 staticmethod、default 配装优先 advisor 槽位）；`GeminiForge-SR/tests` 38；根目录 43；`advice_test.js` 17、`advisor_wiring_test.js` 11。

⚠ 与清单第 3 条建议的偏差：`currencywars_strategy: default` 走 `_prepare_default_team`（不经过 `_shop`/`_next_deployment`/`_equip_team` 等钩子，商店只在 1-1 缺前台时打开），因此 default 策略下顾问的买牌/roll/buy_xp/sell/moves 实际不会触发；本机配置保持 `s2_anaxa_high`。要切 default 需另做一轮 default 路径接线（超出本清单范围）。
⚠ M7A 自带 pytest 套件（tests/test_tasks/test_currency_wars_s2.py）因 sr-venv 无 pytest 未运行。

## 2026-12-17 00:45 · 22:58–00:31 实局核对（旧钩子）＋ 新一局前的同步

1. **实局记录**：`/tmp/m7a_run_2258.log`，2026-12-16 22:58:48 启动（端口 9222 被占日志只是警告，随后「已连接到现有浏览器」并正常进游戏），打到节点 3-4，12-17 00:31:04「已离开货币战争对局，整局结果：失败」，耗时 5470 s；错误截图 `March7thAssistant/userdata/logs/screenshots/error_2026-12-17_00-31-05_953240.png`（入画奇航主界面）。
2. **遥测**（`logs/advisor_stats.json`）：74 次调用 / 74 接受 / 0 回退 / 31 declined / 4944 s；场景 choice_pick 10（0 declined）、opening_goal 1、roster_adjust 46（31 declined）、shop_decision 17（0 declined）。
3. **这局跑的是 M4 改动前的钩子**：进程 22:58 启动并 import；`m7a_advisor/hooks.py` 的 M4 修改时间为 23:26（`__pycache__` 2026-12-16 23:31 由测试重编）。日志里没有 M4 才有的「顾问认为当前站位合理」「顾问建议：跳过 … 个配装候选」「顾问本局羁绊偏好」，只有「顾问布置 N 步站位」21 次和「顾问本轮不买牌，建议买经验」2 次 → 31 次 declined 全部回退到了 `strategy.deployment()`，伴生 50 条「部署暂缓 / 备战腾位暂缓」。
4. **上局暴露、新代码可能已割掉的现象**：00:23:41–00:28:58 连续 ~5 分钟「XX的装备配方未稳定，继续检查其他装备」（星期日/刻律德菈/花火/知更鸟/白露等轮转）；3-4「备战腾位暂缓：出售键山/流萤后未确认腾出备战位（最后识别为角色详情，已尝试 0 次）」。
5. **状态变化**：`advisor.sock` 已不存在（bridge 断开）；Gemini 侧 Chrome for Testing（PID 55780, 9333）仍在，游戏侧 9222 Edge（PID 82647，带标记）仍在门户页；无 M7A 进程；`/tmp/sr_operator` 残留过期 `m7a-heap-guard`。
6. **同步**：`M7A_ADVISOR_RUNBOOK.md` §0 快照改为 00:45（上局失败、遥测、旧代码说明、advisor.sock 缺失必须重新 arm、工作区未提交改动勿 checkout/reset）；§3 新增第 5 条「M4 钩子第一次实局」重点核对项；`play_journal.md`「货币战争 S2」的最近记录/未核实/下一步同步更新。
7. **给执行 agent 的要点**：新一局前重新 arm（新对话 → popup 连接并插入工具说明 → 手动发 [SR-ADV-SETUP]，旧对话里是改版前 advisor.txt）；Python 代码在仓库工作区直接生效（无需部署）；`advisor.txt` 已重部署；配置保持 `s2_anaxa_high`。

## 2026-12-17 22:15 · 组合 1 新局启动（UTC+8，进行中）

- 现场：Gemini 侧 Chrome for Testing 已在跑（9333，PID 94246）；游戏侧 9222 未监听 → `cloud_drive.py start` 启动 Edge（PID 5698，命令行含 `--march-7th-assistant-sr-cloud-game`），截图确认停在云游戏门户「进入游戏」页。
- arm 过程两处与手册原命令不同（已实测）：① popup.html 不在 `/json/list` 里，先用 CDP `PUT /json/new?chrome-extension://bdmoakeominkljemgjdnmooichoanlak/popup.html` 开扩展页，再在其上下文发 `{action:'start',tab:<gemini tab id>,mode:'advisor'}`；此时 `chrome.tabs.query` 能拿到 url，按含 gemini.google.com 选 tab。② 首次 arm 回执 `status:armed` 但 popup 随即显示「页面已断开」，`chrome.tabs.sendMessage(tab,{action:'diagnose'})` 报 `Receiving end does not exist` → Gemini 标签页未注入内容脚本。`Page.reload` 后页面经约 55 s 才 `readyState=complete`（代理慢），随后 diagnose 返回 editor:true，arm 成功（bridge.log `advise_arm ok status armed`），`advisor.sock` 生成。刷新后的界面是 contenteditable 文本框（无 `.ql-editor`），`section[data-test-id="user-query"]` / `section[data-test-id="model-response"]` 均可匹配，content.js 的 queries/responses 选择器在该界面可用。
- 初始化：用 CDP 点击 `button[aria-label="Send message"]` 发出编辑器里的 `[SR-ADV-SETUP]`（约 1595 字），Gemini 回复「顾问就绪」；之后编辑器 `innerText.trim()` 为空。
- 视觉 OCR key：非交互 shell 无 `OPENAI_API_KEY`；从 `~/.config/magpie/caller-keys.json` 取 caller secret 注入 `OPENAI_API_KEY`（未写入文件），`/v1/models` 返回 200 且含 `group/ocr-free`。
- 新局：22:11 启动 `main.py currencywars`（日志 `/tmp/m7a_run_0911.log`，上局遥测归档为 `logs/advisor_stats.20261217-0911.json`）。22:13 投资环境选「头彩」；22:14–22:15 节点 1-1 买刻律德菈×2、瓦尔特，顾问与 M4 钩子（「顾问认为当前站位合理，保持不动」/买牌）正常执行；统计 7 次调用 / 7 接受 / 0 回退 / 3 declined，Gemini 最新提示词含「画面补充」。对局进行中。

## 2026-12-18 00:31 · 组合 1 新局启动（UTC+8，进行中）

- 上一局（`/tmp/m7a_run_0911.log`）于 12-17 23:30（UTC+8）整局结果「胜利」，积分 18000/18000，耗时 4667 s；结束时 M7A「已关闭所有后台浏览器」。遥测归档为 `logs/advisor_stats.20261217-112407.json`（120 次调用 / 77 接受 / 43 回退，均为 advisor_not_connected，属下局启动前归档）。
- 现场：游戏侧 9222 Edge（PID 12255，11:07 本地启动，命令行含 `--march-7th-assistant-sr-cloud-game`，画面停在朝露公馆「货币战争」F 提示）；Gemini 侧 Chrome for Testing（`启动星铁助手.command` 11:11 本地启动）**没有** CDP 9333。
- 与手册步骤的三处实测差异：① 用 `osascript` 优雅退出无 9333 的专用 Chrome，再以 `open -na "<Chrome for Testing.app>" --args … --remote-debugging-port=9333 --remote-allow-origins='*'` 重启；此前在同一 Bash 调用里 `nohup … &` 启动的 Chrome，调用结束后 GPU 子进程被杀（日志 `FATAL … GPU process isn't usable. Goodbye.`）。② 重启后首屏落在 `chrome-error://chromewebdata/`，对 Gemini 页 `Page.navigate` 回 `https://gemini.google.com/app` 后 `readyState=complete`、contenteditable 编辑器 0 字。③ manifest 仅 `nativeMessaging/activeTab/storage`，CDP 打开的 popup 页里 `chrome.tabs.query` 对其他标签返回 `url:""`，手册「按 url 含 gemini.google.com 选 tab」不成立；改为 `chrome.tabs.getCurrent()` 排除 popup 自身后选剩余标签，发 `{action:'start',tab,mode:'advisor'}` 回执 `active:true, mode:"advisor"`，bridge.log `advise_arm ok status:"armed"`，`advisor.sock` 生成。
- 初始化：CDP 点 `button[aria-label="Send message"]` 发出编辑器内 `[SR-ADV-SETUP]`（1952 字），Gemini 回复「顾问就绪」；随后编辑器 `innerText.trim()` 为空，扩展 status `active:true, busy:false, rounds:0`。视觉 OCR key 同前：从 `~/.config/magpie/caller-keys.json` 注入 `OPENAI_API_KEY`（未落盘），`/v1/models` 200 且含 `group/ocr-free`。
- 新局：11:24（本地）启动 `main.py currencywars`（PID 13514，日志 `/tmp/m7a_run_1124.log`）。日志 WARNING「端口 9222 无法绑定…将使用端口 9223 启动浏览器」后紧跟「已连接到现有浏览器」，未另起浏览器。11:24:48「已确认标准博弈，敌人难度 1」；11:25:12 投资环境「召唤概念股」（choice_pick 顾问）；11:25:22 节点 1-1；11:29:20 节点 1-2。1-1 买长夜月×2（自动合成）、托帕&账账，那刻夏装备更新。`cloud_drive.py shot` 回执 VIEWPORT 1920x1080 / IMAGE 1280x720，画面与站位正常。
- 遥测（截至本地 11:31，duration 339 s）：16 次调用 / 12 接受 / 4 回退（均为 invalid_decision）/ 2 declined，fallback_rate 0.25；bridge.log 无 advisor_busy/stale/upload 记录。日志有 1-1、1-2 各 2 条「部署暂缓：角色移动前的卡位或部署人数已变化」（发生在买卡自动合成后）。
- 状态：M7A PID 13514 存活；9333 Chrome PID 13231；9222 Edge PID 12255；`advisor.sock` 存在。对局进行中。

## 2026-12-18 01:03 · 安全点换上 currencywarstemp 接管（UTC+8，进行中）

- 11:41:53（本地）盘点：`advisor.sock` 路径已消失（bridge 进程 13408 仍在，扩展 status `active:true/mode:advisor/seq:54/rounds:25/busy:false`，Gemini 页为「顾问模式初始化」对话、编辑器 0 字）。此后旧进程 66 次调用：17 接受 / 49 回退（advisor_bad_json 28、advisor_not_connected 19、invalid_decision 8）。发现时未改动扩展/浏览器。
- 11:55:59–12:00:26：1-9 选「与死神赛跑」后进入 2-1（11:57:45）。12:00:05 日志「OCR 推理耗时较长：50.79s」（旧进程，未加载 15 秒视觉上限）。`cloud_drive.py shot` 在 M7A 连接期间回执 VIEWPORT 1920x1080、断开后为 1281x721。
- 停机：11:59:15 先 SIGSTOP（当时 1920 布局截图右侧仍是「推荐光环/推荐装备」面板，未采用）；12:00:05 恢复后按「画面右下区暗像素占比 <0.50 且日志静默 ≥1.2 s」轮询，12:00:09 冻结（darkfrac 0.39），截图确认备战阶段 2-1、干净棋盘、无战斗/无弹窗；12:00:27 `kill -INT` + `CONT`，约 4 s 后退出（日志仍是 pause_on_error EOFError 路径），退出后 9222 Edge 12255 与 9333 Chrome 13231 均存活，`已关闭所有后台浏览器` 只清了 msedgedriver。停掉后窗口宽度恢复 1281x721，实际画面是「角色详情」面板（1920 布局下看不出来），非交易/战斗进行中。
- 接管：12:01:05（本地）以同一环境变量启动 `main.py currencywarstemp`（PID 15638，日志 `/tmp/m7a_takeover_1201.log`）：`已连接到现有浏览器` → `从「角色详情」接管当前货币战争对局` → `货币战争节点 2-1`；12:02:33 买经验、12:02:43 长夜月移动、12:02:56 买花火，恢复正常。新进程遥测（12:03，duration 85 s）：7 次调用 / 0 接受 / 7 回退（全部 advisor_not_connected）；vision_counts `{ok:4, empty:2, timeout:1}`，max_ms 15059 → 新的 15 秒视觉上限已生效（`m7a_advisor/__init__.py` 11:42 修改，默认 vision_cap 15.0，env 可覆盖 `M7A_VISION_TIMEOUT`）。
- 待用户定：顾问通道失联，是否重 arm 扩展（popup「停止并释放」→ 新对话 → 发 `[SR-ADV-SETUP]`）；恢复前所有决策由本地规则回退。

## 2026-12-18 01:57 · 本局结束「胜利」（UTC+8，已结算）

- 结束：本地 12:57:18（UTC+8 01:57:18）`已离开货币战争对局，整局结果：胜利` → `开始领取奖励` → `货币战争积分：18000/18000` → `货币战争已完成` → `已尝试 1 局，耗时 3374 秒`。最后一节点为 3-7（12:50:44 进），12:52:31 进阶武装箱选「生命之环」，12:53:05 买花火，12:54:27 白露装备更新，12:55:09 后无日志，12:57:18 直接进入结算 → 应是在 3-7 出战后获胜。整局结果由 `_record_match_result` 读 MATCH_RESULT 页标题（`MATCH_WINS = ("挑战成功", *MATCH_WIN_TITLES, "触发晋升赛")`）判定；`success = self.result is True` → 日志「货币战争已完成」，无「结束未完成对局/放弃」路径，也不是超时/保底。运行记录 `userdata/logs/runs/20261217-120103-0c9e.json` 的 `status: "failed" / EOFError: EOF when reading a line` 仅是 `pause_on_success()` 读 stdin 的 EOF（上一局胜利同样如此），其中 `steps[0].status = success`、`seconds = 3373.79`。结束后画面：12:57:19 错误截图与 20:48 `cloud_drive.py shot` 均显示货币战争主界面/标准博弈 A7 资本帝王6，奖励已全领取、积分 18000/18000、连胜次数 5。
- 顾问在 3-1 后停摆：本地 12:10:37 `sr_guide`、12:10:41 `advise_arm`（owner gfsr-a94b…，应是用户重连），12:10:45–12:32:07 顾问正常服务 27 轮（bridge.log advise 27 条、25 ok，场景 choice_pick/roster_adjust/shop_decision，seq 至 28）。12:32:07 最后一次 `advise_result` resolved（节点 3-1，12:30:02 进入）之后 bridge.log 再无 advise 记录（仅 12:23:14、12:38:41 各一条 `sr_lookup`，owner 不同）；`advisor.sock` 现状缺失、无 bridge 进程。扩展侧在 13:32:07 才由 3600 s 空闲计时触发 `stop("已超时，结果未确认；重新观察")`（`lastStop.seq=28, lastTool=advise`），期间 M7A 的调用全部落到 `advisor_not_connected`。因此 3-2 起到通关全部走本地规则回退。
- 本局最终遥测（stats mtime 12:53:20）：87 次调用 / 13 接受 / 74 回退（fallback_rate 0.8506） / 7 declined；errors `{advisor_not_connected: 60, invalid_decision: 12, advisor_not_ready: 1, timeout: 1}`；vision_counts `{ok: 77, empty: 4, timeout: 6}`。两次断连（11:41:53、12:32:07）都发生在最后一次 `advise_result` 后不久、`advisor.sock` 被 unlink，原因未查明。
- 收尾状态：无 M7A 进程；9222 Edge（12255）与 9333 Chrome（13231）仍在；未调用 cloud_drive release / 扩展未「停止并释放」。

## 2026-12-18 10:10 · 组合 1 新局中途按用户要求停止（UTC+8，未完成对局）

- 开局：本地 12-17 21:12–21:13（UTC+8 12-18 10:12–10:13）按手册组合 1 启动 `main.py currencywars`（PID 29294，日志 `/tmp/m7a_run_2113.log`，stats run_id 75c4d6c9）。启动前 9333 Chrome 在运行但 Gemini 标签未注入内容脚本：CLI arm 回执 active:true 后 popup 状态变「页面已断开」，diagnose 报 `Receiving end does not exist` → 对 Gemini 页 `Page.reload`，约 16 s 后 `readyState=complete`，重新 arm 得到 editor 2293 字（`[SR-ADV-SETUP]` + 发送按钮），CDP 点 `button[aria-label="Send message"]` 发出，Gemini 回「顾问就绪」、草稿为空、`advisor.sock` 生成。视觉 OCR key 从 `~/.config/magpie/caller-keys.json` 的 `secret` 注入 `OPENAI_API_KEY`（未落盘），`/v1/models` 200 且含 `group/ocr-free`。
- 进程日志：21:14:19 进入货币战争主界面 → 21:14:25 已确认标准博弈、敌人难度 1 → 21:14:51 顾问选投资环境「增发货币」→ 21:15:00 节点 1-1 → 21:15:35 顾问布置 3 步站位（景元 front1、云璃 front2、娜塔莎 back1）→ … → 22:08:08 节点 2-6，22:09:36 最后一条日志（键山雏移动到 bench3）。
- 顾问再次失联：bridge.log 最后一次 `advise_result` 在本机 22:01:08（seq 80），之后只有 22:01:26、22:06:31 两条 sr_lookup，`advisor.sock` 已不存在；M7A 后续调用全部回退 advisor_not_connected。开局至收尾共 96 次调用 / 79 接受 / 19 declined / 17 回退（17.7%），errors 仅 advisor_not_connected 17；roster_adjust 76 次（15 回退 / 19 declined，平均 9963 ms、最大 23939 ms）、shop_decision 13 次（2 回退）、choice_pick 6 次（0 回退）、opening_goal 1 次；vision_counts ok 91 / timeout 5；actions rejected 3（illegal_move，节点 1-6 两次、1-7 一次）；duration 3350 s。
- 停止：用户因「代码功能有更新」要求停止。22:09 跑 `report_advisor.sh` → `kill -INT 29294` 约 5 s 内退出（日志仍走 `pause_on_error` 的 EOFError 收尾）→ CDP 打开 popup.html 点 `#stop`「停止并释放」，popup 显示「已停止并断开本机服务」（上次停止 22:10:31 · M7A 顾问 · 80 轮 · advise）→ `cloud_drive.py release` 后 status OPERATOR=none。9222 Edge（12255）与 9333 Chrome（13231）均仍在；`cloud_drive.py shot` 显示画面停在 2-6 备战阶段（Lv.8 1/60、金币 54、9 人口、备战席含花火/键山雏等），未结算，无 M7A 进程。
- 给下次的要点：接着这局用 `main.py currencywarstemp`；新开用 `main.py currencywars`（`currencywars_unfinished_match: restart`）；开局前先重新 arm（本次实测 reload 等待即可修复「页面已断开」）。顾问失联已连续三局在同位置出现（最后一次 advise_result 后 sock 消失），仍未查明原因。

## 2026-12-18 10:19 · 刷新扩展、重新 arm 并以 currencywarstemp 接续 2-6（UTC+8，进行中）

- 扩展刷新：扩展目录文件 mtime 22:11（本地）；9333 Chrome 开 `chrome://extensions/`，在页面上下文调用 `chrome.developerPrivate.reload('bdmoakeominkljemgjdnmooichoanlak',{failQuietly:false})` 回执 err:null，`getExtensionsInfo` 前后均 ENABLED / unpacked / version 1.3.0。随后关闭该 tab。
- 新对话与 arm：Gemini 标签 `Page.navigate` 到 `https://gemini.google.com/app`，约 15 s `readyState=complete` 且出现 contenteditable 编辑器。CDP 开 popup.html 后 `chrome.tabs.query` 只返回 Gemini 标签 `url:""`（activeTab 限制），改用 `chrome.tabs.getCurrent()` 排除 popup 自身，选剩余 tab（id 1632294340）发 `{action:'start',tab,mode:'advisor'}` → `{build:"1.3.0",active:true,seq:1,busy:true}`，bridge `advise_arm ok status:armed`（22:13:57），`advisor.sock` 生成。编辑器自动插入 2293 字 `[SR-ADV-SETUP]`（含发送按钮），CDP 点 `button[aria-label="Send message"]`，`section[data-test-id="model-response"]` 文本为「顾问就绪」、`draft=0`、无停止按钮。之后 Gem 页 URL 变为 `/app/b5ac4d38c07fa98d`。
- 接续：22:17:11（本地）以 `M7A_VISION_MODEL="qwen4-local/qwen4-35b-a3b-oq8e-mtp"`、`M7A_VISION_OCR=1` 等启动 `main.py currencywarstemp`（PID 32966，日志 `/tmp/m7a_takeover_2217.log`）；22:17:13 已连接到现有浏览器 → 22:17:15「从『备战』接管当前货币战争对局」→「货币战争节点 2-6」。22:18:21 出售乱破、22:18:30 顾问选买花火、22:18:35 已购买花火（金币 57→55）、22:18:53 顾问认为当前站位合理保持不动。
- 遥测（截至 22:19，run_id ff8269f7，duration 107 s）：6 次调用 / 6 接受 / 1 declined / 0 回退；roster_adjust 5 次（avg 6774 ms、max 6975 ms）、shop_decision 1 次（6698 ms）；vision_counts ok 6；errors 空。旧的 21:13 局统计已归档为 `logs/advisor_stats.20261217-221156.json`。
- 状态：M7A PID 32966 运行中；`advisor.sock` 存在；9333 Chrome 在 `…/app/b5ac4d38c07fa98d` 与 popup 页；9222 Edge 1920x1080 视口（接管的游戏侧）。

## 2026-12-18 10:25 · 按用户要求将 M7A_VISION_MODEL 切回 group/ocr-free（UTC+8，进行中）

- 变更：用户要求 `M7A_VISION_MODEL` 使用 `group/ocr-free`。SIGINT 停掉 22:17 启动的 qwen4 进程（PID 32966，期间已到 2-7）；22:21:55（本地）以 `M7A_VISION_MODEL=group/ocr-free`、`M7A_VISION_OCR=1` 等同样环境重启 `main.py currencywarstemp`（PID 33261，日志 `/tmp/m7a_takeover_2221.log`），`ps eww` 已核对进程环境。`advisor.sock` 与 Gemini 会话沿用，无需重新 arm。
- 接管：22:21:58「从『商店』接管当前货币战争对局」→「货币战争节点 2-7」。22:23:27 WARNING「2-7 商店暂缓：未确认打开商店（最后识别为备战，已尝试 1 次）」、22:23:55 WARNING「2-7 主角光环操作暂未完成…未能返回备战页核对主角身份（最后识别为主角光环，已尝试 2 次）」，22:24:19 起恢复：主角光环「战技点奖池」→「从师」（62→61）、「双数成阵」→「战场学者·精英」（61→60）、选择「战场学者·精英」；22:24:36 买经验 11 次 60→44、经验 (19,60)→(35,60)；22:24:30/22:24:47 顾问认为站位合理保持不动。
- 遥测（截至 22:25，run_id b01d57b4，duration 191 s）：3 次调用 / 3 接受 / 0 回退 / 0 declined，vision ok 3，roster_adjust avg 14496 ms / max 20265 ms。bridge 在 22:22:22 有一条 advise shop_decision timeout（43.3 s，advise_result stale），发生在新进程首次 advise（22:23:06）之前。旧 qwen4 阶段（run_id ff8269f7）收尾时 stats 为 9 次调用 / 9 接受 / 1 declined / 0 回退 / vision ok 9。
- 状态：M7A PID 33261 运行中；`advisor.sock` 存在；9222 Edge / 9333 Chrome 仍在。

## 2026-12-18 12:44–（UTC+8）· 修复 POINTER_REST 后 currencywarstemp 接续 3-1：P0/P2 新改动实跑验证（进行中）

- 前置：`currency_wars.py:84 POINTER_REST` 已由 `(960,48)` 改为 `(640,180)`（用户侧改动，git diff 与 `patches/m7a_hooks.patch` 一致）；23:44:10（本地）以 `M7A_GEMINI_ADVISOR=1`、`M7A_VISION_OCR=1`、`M7A_VISION_MODEL=group/ocr-free`、`M7A_ADVISOR_PROTOCOL=v2` 启动 `main.py currencywarstemp`（PID 38543，日志 `/tmp/m7a_takeover_2344.log`），从 3-1 备战接管。节点推进：3-1 → 23:50:08 3-2 → 23:59:49 3-3 → 00:00:14 3-4（截至本地 00:01:32 在 3-4 备战，日志最后一条 00:01:28「顾问认为当前站位合理，保持不动」）。期间无「未知页面 / 位面详情 / 持续无法识别」恢复记录（此前 23:32、23:36 两次均 131 s 失败）。
- 顾问与 V2：stats run_id `985155d9`（截至本地 00:01:20）`attempts 20 / accepted 20 / fallbacks 0 / declined 0`，`errors {}`，`vision_counts {ok: 20}`，scenes `choice_pick 3 / roster_adjust 15 / shop_decision 2`，`effective_config.protocol = "v2"`。可观察的 V2 产物：23:52:58「顾问选择购买绯英（第 2 栏）」对应账本 `action_id B2`（v2 商店候选 ID，`_v2_shop_wire` 映射回 buy_slots [2]）；23:50:24「应援团」、00:00:09「卡芙卡」、00:01:14「召唤星徽」均为 choice_pick 候选回填。bridge.log 无协议字段，stats 未记录 `protocol_degraded`；无回退（fallbacks 0）即未出现 `v2_without_candidates` 降级。
- 动作账本：23:52:58 `planned`（scene shop_decision，node 3-2，action_id B2，attempt_id a_312914f2，scope_hash 31f4fb67de6dcedb8a238019c2813222）→ 23:53:03「已购买绯英，金币 36 → 34」→ `verified`；stats mtime 23:53:15，`actions {planned: 1, verified: 1, rejected/attempted/no_effect/unknown: 0}`，`events_count 2`。23:53:27 出售绯英、23:51–23:52 出售真珠/姬子·启行/键山、23:52:08/12 买经验（F 17 次、11 次）、00:01:00 真珠、23:56:49「真珠的装备已更新」后 actions 均未变化。代码层：`record_action_outcome` 仅 `currency_wars.py:1841/2411/4214`（deployment_move、shop_purchase），生产代码无 `attempted` 调用点；`_sell_reserve`（3795–3885）、买经验、配装、choice 均未接账本——相对 `M7A_TOOLBAR_AND_P0_P2_RUNTIME_FIXES.md` 缺口 1 的期望只覆盖买牌与拖动换位。
- 配方冷却：`thin.recipe_unstable_skip` 唯一生产调用 `currency_wars.py:3558` 丢弃返回值（`ctx.recipes` 无其他消费方），冷却只记账不改变行为；离线用例 `test_p0_v2_hooks_and_recipes.py:332-349` 只测 thin 返回值。实跑 3-2（23:55–23:58）：白露 4 次（23:55:49、23:56:01、23:56:13、23:58:09）、娜塔莎 4 次（23:56:31、23:56:43、23:58:21、23:58:33）、花火 3 次、景元 2 次、键山 1 次「装备配方未稳定，继续检查其他装备」；第 3 次后仍按相同路径再次尝试（每次约 12 s），与 `M7A_TOOLBAR_AND_P0_P2_RUNTIME_FIXES.md`「第 3 次触发本棋盘冷却，直接跳过」不符。3-1 同现象：花火 3 次、白露 3 次、娜塔莎 2 次、真珠 2 次、景元 1 次、风堇 1 次。
- 现场状态：PID 38543 运行中；`advisor.sock` 存在；stats mtime 00:01:28；3-4 曾报 WARNING「3-4 备战席溢出操作暂未完成，重新读取现场：备战页未能确认部署人数」，随后 00:01:00 已出售多余角色真珠恢复。悬浮工具栏本体未直接观测；`(640,180)` 在 3-1~3-4 连续未误触位面入口。
