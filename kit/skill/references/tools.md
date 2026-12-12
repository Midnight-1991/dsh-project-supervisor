> 何时读我：要交接、改 `setup/` 或发版、doctor 出现 FAIL 时读。

# 效率工具：体检 / 一键验收 / 交接单

用途：三命令用法；exit 0=无 FAIL、1=有 FAIL、2=用法错误，输出即证据。

## 体检 `bash setup/supervisor-doctor.sh`

- 开工（新会话/接管/环境异常）必跑，收尾、交接前各一次；选项 `--json`、`--no-network`。
- 逐项 PASS/WARN/FAIL/SKIP + 末行汇总；WARN 记 `LEDGER.md`，不阻塞。
- **FAIL 先处置再开工**：预算超限先精简（放宽走授权+DECISIONS）；套件不同步先同步；插件错误先修。

## 一键验收 `bash setup/supervisor-verify.sh`

- 每批收尾、独立评审前跑；日常 `--fast`，收尾/发布全量，`--json` 机器读。
- 覆盖：doctor→同步→事实复检→插件 smoke→mailbox→补丁→selftest→git/密钥；单步失败继续、最终 exit 1。
- 完整输出作 Gate 证据；评审复用同一份、不重复跑；范围外记 advisory。

## 交接单（handoff）

触发：上下文风险/长会话（>1200 条消息或日志 >4MiB）/需换对话框/用户离开前/会话可能中断。五步：

1. 复制 `templates/handoff.md` 为 `.dsh/handoff.md` 填满（目标/完成定义/状态/证据/未完成+命令/关键文件/阻塞/权限）。
2. `subagent` 接手。
3. 未完成任务 `team_task_update`（带 `expected_revision`）reassign/reopen。
4. 原会话降级协调/验收/收尾，不再写同一文件。
5. 新对话框先读 handoff+LEDGER+plan，复述再动手。

反模式：`subagent_fork` 顶替交接、口头交接、不 reassign、只看占用% 不看条数。

## 改 `setup/` 与发版

只经 `bash setup/sync-kit.sh` 生成副本，禁止手改 `setup/AGENTS.supervisor.md`、`setup/skill/**`；改后跑 `--check` 与 `selftest.sh`。预算阈值 doctor 与 verify-facts 两处四处同改。
