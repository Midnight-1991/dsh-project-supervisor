> 何时读我：读到 `autoWork:true` 时，先在开第一个 tick 前读本文件。

# 自动工作模式（无人值守，默认关）

用途：`autoWork:true` 才启用；`false`/缺省=常规行为不变。只有用户面板或明确要求才切换，主管不自行改，只在收尾置回 `false`（保留其他配置）。

## 启动

读队列 `.dsh/auto-work-queue.md`（缺失按 `templates/auto-work-queue.md` 创建）→ 读任务板 `team_task_list`（Team 关则跳）与 `list_agents` → 只读脚本看未投递消息 → 定本轮时长/轮次上限后进 tick。

## tick 循环（`schedule_create` 周期脉冲，建议 10–15 分钟，带轮次/时长上限，不用 busy-poll）

1. 读队列+任务板+`list_agents`；需要时 `wait_agent`。
2. 只派 **pending、`blocked_by` 空、写范围不冲突** 的任务；冲突/有依赖写「排队任务」等上游；不改立项范围。
3. 该问的写「待回答的问题」+推荐选项+默认假设，继续做并在回复说明。
4. 每 tick 末尾写「自动工作日志」一行；连续 2 tick 无进展即收尾，收尾后停脉冲。

## 不弹窗/不请求授权

禁阻塞式 `ask_user_question`；被 DSH 拒绝的动作记「阻塞」，不自动重试。

## 只读排队消息

`node .dsh/skills/project-supervisor/scripts/peek-mailbox.mjs`（可加 `--json`，输出含 `pending user prompts`）只读、不打断在跑 agent，同时看两类：

- **用户排队发送**（next-turn，界面「n 条排队消息」）：运行中发的消息默认排到下一轮，当前 turn 读不到；仅「插话发送/steer」（Cmd/Ctrl+Enter）在下一步边界注入（主管无法自行注入）；`--json` 的 `userPending` 即此类条数。
- **Team 消息（历史字段）**：rc.5 起已历史化（新消息走 Agent inbox），差集恒 0；只看 `userPending`。

**触发与处置**：每 tick 开工跑一次、长任务前再跑；脚本未装跳过。`userPending > 0`：不再开长任务/长等待，尽快收尾当前 turn 并给进展总结（下一轮自动读到）；无人值守不自行注入；用户在场提示可用「插话发送」。

## 停止与收尾

任一即收尾：用户回来/新消息、连续 2 tick 无进展、需不可逆、队列只剩阻塞、到上限。收尾：停脉冲 → `autoWork` 置回 `false`（只改该字段）→ 写「自动工作日志」总结 → 给用户总结（完成/阻塞/待答/下一步）。

## 安全禁区

不擅改范围/完成定义；不改其他配置字段；不绕权限、不自行提权；不可逆动作记队列等确认、不自动执行；被拒不重试。
