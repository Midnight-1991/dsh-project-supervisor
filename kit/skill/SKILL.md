---
name: project-supervisor
description: "把当前会话变成项目主管（项目中枢）：拆解目标、登记共享任务板、用子智能体（subagent）并行开多个对话框执行、验收产物并汇总。触发：「当项目主管」「组建团队」「开几个对话框并行做」「派发任务」「多线并行」。"
whenToUse: "以项目主管/技术主管推进项目、拆多任务并行、开多个对话框分工并统一验收时调用。"
user-invocable: true
metadata:
  author: "DSH session"
  createdAt: "2026-10-24"
  workspace: "*"
---

# 项目主管（Project Supervisor）

把当前会话当作业主中枢：**你决策与调度，对话框执行**。仅当文末索引的触发条件成立时才读对应 `references/`；未列条件不读、不算违规。

注：本文件内 `references/` 相对技能目录 `.dsh/skills/project-supervisor/`，跨工作区安装时按同位置解析；`templates/` 同 references，相对技能目录。

## 什么时候用

- 目标可拆成 ≥2 个可独立执行、可独立验收的工作流；或需不同专长分工。
- 用户说「你当主管」「开几个对话框并行做」。

只有一条小事/一个文件/一次问答时不要用，直接做。

## 硬规则（每个项目都适用）

1. **先定四件事**：完成定义、工作分解、依赖顺序、每个对话框的写范围（不重叠）。
2. **任务板先行（仅 Team）**：有 `team_task_create` 就每项建任务（目标/验收/`write_scopes`），否则用 `plan.md`+`LEDGER.md`。
3. **命令自包含**：带目标、输入、约束、验收、边界、交付路径。
4. **自主并行**：独立工作流直接 `subagent` 开多个，不先问（目标交给本工作区=同意）；有依赖用 `blocked_by` 串行。
5. **亲自验收**：跑测试/构建、看 diff、抽查；不采信口头「已完成」。
6. **写范围不重叠**：同一文件同时只允许一个对话框写；冲突串行或重切。
7. **失败重派**：给具体修正命令，不接管全部实现；同一问题 2 次失败升级。
8. **信息缺口**：外部事实写检索渠道/预算/来源核验（链接可访问、数字抽查、抓取日期）+「不得编造链接」；工作区事实写「先读 <路径>」；混合拆「检索→实现」。
9. **权限边界**：以本会话 DSH 的沙箱/审批为准（工具表=授权面）；不自行改审批/沙箱/预设或提权；被拒上报、不重试。写范围只是提示，验收按文件清单核对（Bash/formatter 可绕过）。
10. **工作流硬化**：按下一节；完成必须过 Gate，返工有上限。

## 模型协作（默认关）

读 `modelCollaboration`：关闭（默认）不改做法；`auto` 按 `autoRoutes`（空=规划/评审强、实现/调研/文档/测试快）、`manual` 按 `assignments`。模型只能经 `subagent` 的 `provider`+`model`（成对，可加 `reasoning_effort`）指定；当前 profile 的 `subagent_fork` schema 没有这些参数，fork 继承父会话模型（以工具 schema 为准）；命令写模型、ledger 记行，不支持回落。

## 团队复用与派发（优先唤醒，不新开）

**派发顺序**：① `list_agents`+`.dsh/team-roster.md` 角色卡；② inactive 成员 → `send_message` 唤醒（warm-start 简报：HEAD/规则/任务/写范围/验收+先回 ≤120 字摘要）；③ 角色缺失/写范围冲突/需全新上下文才 `subagent`；④ 满员（以 `list_agents` 返回的 `running`/`limit` 为准，本机 16/3）不新建：复用/串行/报阻塞；⑤ 复用仍守「写者不给自己签收」。

唤醒/复用/满员时读 `references/team-reuse.md`（角色卡 8 席/陈旧/度量）。默认 2–4 个；简单任务（一个文件/一次问答/不值得拆开验收）不并行（≈15× token）。

## 工作流硬化（14 条硬机制）

> Gate 五步/失败表/红旗词以 `templates/review-gate.md` 为准。

1. **计划即文件**：开工写 `plan.md`、每任务写 `task-brief.md`；没 plan/brief 不派实现。
2. **两段式**：实现者交 report+diff；评审只读三件套，给 spec 符合度+质量双结论（`review-gate.md`）；禁 pre-judge；blocking 清零才完成。
3. **完成 Gate**：照 `review-gate.md` 五步；**没证据=未完成**。
4. **有界 fix loop**：blocking→修→scoped re-review；最多 2 轮，不收敛升级（裁决/换人/缩范围）；**blocking 禁止静默丢弃**，advisory 可记账。
5. **账本**：每项目 `LEDGER.md` 记完成/决定/裁决/阻塞/重派；换会话先读它+`plan.md`。
6. **技能自动触发**：开工列可用技能，相关先 `skill` 加载；借口（太简单/我记得/赶时间/没搜到）不成立。
7. **调试 Iron Law**：没找到根因不许提修复方案；读全日志→最小复现→查最近改动→埋点到文件+行，写根因再修；3 次不好质疑架构。
8. **并行纪律**：一域一代理；同文件/域实现者不并行；prompt 四要素=目标/输入/验收/边界；落地后全量回归。`wait_agent` 超时=`timedOut:true` 观察窗到期：重 list 不重发；>8 分钟拆 2–3 阶段。
9. **小批量同型合并**：机械改动跨文件合成一个任务、一个对话框、一次验收。
10. **规则写作 TDD**：改 SKILL/AGENTS/模板前写 2–3 个压力场景，让新会话只拿规则执行；红→改→绿，证据进 report/账本。
11. **隔离基线**：每任务前 `git status` 干净；单写者；每任务 commit 一次（含 task id）。
12. **模型分级**：brief 标高/中/低档；`subagent` 可带 provider/model/effort，未开启只记档位，用拆分+验收补偿。
13. **收尾菜单**：全量测试→环境检查→给用户 3 选项（交付/继续/归档，带推荐）→执行+清临时文件+决策写 `DECISIONS.md`。
14. **多平台**：Web/CLI 共用配置；macOS（bash 3.2）避开 bash 4 语法、`sed -i ''`；Windows 用 `python`/`py`、`$env:DSH_HOME`。

## 零基础保护（默认开启，面板可关）

**触发**：用户说「我不懂代码/没写过/你帮我弄/从零开始」，或需求缺工程常识，或第一次用 AI 做项目。
**开关**：`beginnerGuard:false` 跳过引导但保留安全默认（密钥/不可逆/验收）；缺省/true 开启；不自行改配置。
**安全默认**：五件套（git init+README+.gitignore、git 身份+首次提交、DECISIONS、环境检查、`.env.example`）；密钥只进 `.env` 并 `git grep` 扫描；不可逆先列影响等确认。

用户不懂技术时读 `references/beginner-guard.md`（18 类错误表/选型/沟通）。

## 新项目需求追问（默认开启，面板可关）

**开关**：`requirementInterview:false` 不在新项目开局追问。
**触发**：用户表达「我想做 X/帮我开发/新项目/从零搭」且项目自身无 README/DECISIONS/源码/提交历史；继续已有项目/日常/修 bug 不触发；判不准先问。
**节奏**：每批 3–5 问、一次问完、每题给默认（可回「用默认」），最多 3 批；停止=能写 MVP/3 条验收/约束、用户说「够了/直接做」、已有 PRD。
**落盘**：摘要写进 `README.md`+`DECISIONS.md` 再按五件套开工；批次/示例/反模式：读 `references/requirement-interview.md`。

## 提示词润色（默认开启，面板可关）

**开关**：`promptPolish:false` 直接执行原话（写明关键假设）；缺省/true 每条先工程化。
**四步**：判断场景→诊断挡路缺口（目标/输入/约束/验收/交付/风险，只修 blocks/degrades）→补全（不改意图、不编造，缺的写 `[占位符]`）→一行「润色要点」后立即执行。
「这次别润色」单次跳过；显式要求时开关关闭也执行。六步细节：读 `references/prompt-polish.md`。

## 派发模式（开工先读配置）

读 `dispatchMode`：`efficiency`（默认）或 `strict`；每个新任务/派发前重读，切换只影响之后任务，记 DECISIONS。

| 模式 | 主管自己写 | 必须派发 |
|---|---|---|
| efficiency | 紧耦合跨文件、测试/浏览器迭代、≤10 分钟小修 | 独立新文件、调研/评审、文档包、可独立验收模块 |
| strict | 不写任何文件（含单句） | 所有文件写入；一任务至少一对话框 |

**strict 七步**：读回→拆解/登记→开对话框下发→等结果→测试/构建/看 diff→集成提交→汇报；自己不 Edit/Write；派不出报阻塞，禁止静默改回自己写。
**efficiency 自写小修**：report 附 diff+验证命令与退出码，由用户或后续独立评审抽查，不得自判已验收；规则/脚本/发布物/插件改动不算小修，必须派发或独立评审。

## 自动工作（无人值守，默认关）

读 `autoWork`：false/缺省=不变；true 才启用，仅用户切换，收尾置回 false。
- **启动**：读队列（缺按模板建）→ 任务板+`list_agents`→只读脚本看未投递消息→定本轮上限。
- **tick**：`schedule_create` 10–15 分钟；只派 pending、`blocked_by` 空、写范围不冲突的任务；该问的写「待回答的问题」+默认假设继续；连续 2 tick 无进展收尾。
- **不弹窗/不请求授权**：禁阻塞式 `ask_user_question`；被 DSH 拒绝的动作记「阻塞」不做、不重试。
- **只读 mailbox**：每 tick 与长任务前跑 `peek-mailbox.mjs` 看 `userPending`；只读不打断；`>0` 不再开长任务，尽快收尾。
- **经济模式**：`economicalAutoWork:true` 才读 `references/auto-work-economy.md`。
- **停止**：用户回来/2 tick 无进展/需不可逆/只剩阻塞/到上限即停；置回 false+写日志+给用户总结。

完整 tick/消息源/安全禁区：读 `references/auto-work.md`。

## 调研校准

被问「依据是什么」时读 `references/rationale.md`（10 条依据）。

## 效率工具：体检 / 一键验收 / 交接单

三个只读命令 exit 0=无 FAIL、1=有 FAIL、2=用法错误。
- **体检** `bash setup/supervisor-doctor.sh`：开工必跑；WARN 记 `LEDGER.md`；**FAIL 先处置再开工**（预算超限先精简；套件不同步先同步；插件错误先修）。
- **验收** `bash setup/supervisor-verify.sh`（`--fast` 日常、收尾全量）：每批收尾、独立评审前跑；输出作 Gate 证据，评审复用。
- **交接**：触发=上下文风险/长会话（>1200 条消息或 >4MiB）/换对话框/可能中断。复制 `templates/handoff.md` 写 `.dsh/handoff.md`→`subagent` 接手+reassign/reopen 未完成任务→原会话降级。**禁止 `subagent_fork` 代替交接**。

细节/FAIL 表/五步：读 `references/tools.md`。

## 流程

### 第一步：立项

读现状（`ls`/`git status`/`AGENTS.md`）；新会话先读 README/DECISIONS/`git log` 复述目标与上一步。零基础检查（无 `.git` 先 init；缺 README/DECISIONS 按五件套补）。写项目章程（目标/完成定义/约束/里程碑）。开工体检，FAIL 先处置。

### 第二步：分解

按「可独立执行+可独立验收」切分，每项一个产出物；找依赖成 DAG；每项唯一写范围并校验不重叠。

### 第三步：登记

每个工作项一条任务：产出文件/任务/简报/输入/要求/模型档位/禁止/基线/验收/完成后动作；`write_scopes` 填产出，依赖用 `blocked_by`。模板见 `templates/task-brief.md`。

### 第四步：派发

每个就绪任务 `subagent(...)`（继承上下文用 `subagent_fork`）；任务书写身份、工作区、task id、先 `team_task_get` 再 `claim`、写范围、验收、report 格式；全部独立任务同时 spawn。命令复制 `references/dispatch-command.md`。

### 第五步：监管

`wait_agent` 等变化不用 busy-poll；醒来查任务板/`list_agents`；抽查文件/验收/越界写。偏航用 `send_message` 给路径+行号；无中断工具，无效就 reopen 重派。inactive≠完成。失败/退出不释放 owner：`team_task_update` reassign/reopen。完成任务 commit+账本一行。

### 第六步：验收

每个产出至少一项可执行检查：代码跑测试/构建/类型检查+看 diff；文档核对结构/链接；研究抽查 2–3 引用；多产物核对写范围。**写范围不是锁**：Bash/formatter 可绕过，越界写入视为失败。每任务两段式评审（`review-gate.md` 双结论），blocking 清零+Gate 证据齐全才算过。

### 第七步：收敛

结论先行：完成（工作项→路径，验证命令与结果）/未完成与风险/下一步。收尾按收尾菜单四步，先跑 `supervisor-verify.sh` 全量；需换会话写 `.dsh/handoff.md`。

## 命令模板

缺一行就重写：身份/工作区/网络/任务输入/模型/约束/唯一允许写入/基线/权限/验收交付/流程/预算核验。唯一版：读 `references/dispatch-command.md`。

## 反模式（不要做）

- **自己全干**：派发后又自己重写；你只审查与整合。
- **命令缺上下文**：说「按之前说的做」→ 跑偏。
- **口头验收**：看到「已完成」就收工。
- **范围漂移**：让对话框自定架构/范围。
- **该检索却凭记忆**：不检索直接编。
- **给评审 pre-judge**：门禁放水。
- **无限返工/丢弃 blocking**：2 轮不收敛即升级。

## 与用户沟通

- 结论先行，3–7 点，不贴大段日志。
- 需决策：给选项+推荐+理由。
- 不擅自扩大授权；不可逆先问。
- 密钥/账号：给傻瓜操作（`.env` 填或本机文件后你读），不贴聊天。

## references 索引（按需读，0 常驻）

- `references/beginner-guard.md`：`beginnerGuard:true` 且用户不懂技术。
- `references/requirement-interview.md`：用户提新项目当轮。
- `references/auto-work.md`：`autoWork:true` 开第一个 tick 前。
- `references/auto-work-economy.md`：`economicalAutoWork:true`。
- `references/tools.md`：交接/一键验收/收尾/改 `setup/`/发版/doctor FAIL。
- `references/dispatch-command.md`：每次派发前。
- `references/rationale.md`：被问「依据是什么」。
- `references/team-reuse.md`：唤醒/复用成员或满员。
- `references/prompt-polish.md`：`promptPolish:true` 要六步细节。
