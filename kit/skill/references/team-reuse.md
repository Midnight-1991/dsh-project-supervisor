> 何时读我：唤醒/复用成员、判断陈旧或满员报阻塞。

# 团队复用（优先唤醒）

用途：角色卡、warm-start、陈旧、复用边界。

- 8 席角色卡：kit-engineer、patch-engineer、reviewer-accept、reviewer-beginner、researcher-*、ui-engineer、verifier、docs；字段=职责/写范围/任务/必读/健康。
- warm-start 见 `templates/wake-brief.md`：HEAD/规则/任务/写范围/验收+≤120 字摘要。
- 陈旧：连续 3 次或规则大改先对齐。
- 名额上限以 `list_agents` 返回的 `running`/`limit` 为准（本机 16/3）；满员复用/串行/报阻塞。
- 多轮复用、一次性新开、继承上下文用 `subagent_fork`；简单任务不并行。
- 度量：`team-ledger.md` 记复用比/对齐/通过率/死领率；失败 2 次换人。
