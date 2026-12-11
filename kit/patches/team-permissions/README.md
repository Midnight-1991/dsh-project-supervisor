# team-permissions：给单个对话框指定沙箱范围与工具面（可选补丁 v3）

> **仅适用于 DSH 0.2.2-rc.1。** rc.5 已移除 `spawn_teammate`（teammate 并入具名 `subagent`），
> 补丁的 4 个目标文件不再存在，`subagent`/`subagent_fork` 也没有 `sandbox`/`tools` 参数——
> 在 rc.5 上 `status` 输出「状态: 不适用」、`selftest` 输出 `SKIP: …`（均 exit 0、不写任何文件），
> `apply`/`revert` 仍会因缺少目标文件被拒绝。下面是 rc.1 的历史说明。

DSH 0.2.2-rc.1 里，主管（Lead）派发任务时**无法为单个对话框设置权限范围**：
`spawn_teammate` 只有 `name / description / prompt / context` 四个参数，子会话权限在创建时固定
（沿用父会话的显式沙箱覆盖，审批策略固定 `never`）。补丁 v3 给 `spawn_teammate` 增加两个可选的
扁平参数：

| 参数 | 取值 | 效果 |
|---|---|---|
| `sandbox` | `read-only` | 只读沙箱：写文件、bash 写操作等被沙箱拒绝（调研/评审/检查类） |
| | `workspace-write` | 只能写当前工作区（默认推荐，实现类任务） |
| | `danger-full-access` | 不限制（只有用户明确要求时才用，无审批兜底） |
| `tools` | `read-only` | **执行拦截**：write/edit/apply_patch/bash/subagent/workflow 调用被 guard 拒绝；只读/查询与团队协作工具保留 |
| | `full` | 保持原生工具集（显式写出来等价于不传） |

两者都不传时行为与原生完全一致（继承父会话范围、原生工具集）。建议组合使用：
只读调研通常 `sandbox: "read-only", tools: "read-only"`；`tools` 只是执行拦截，**不是沙箱**，
真正的写保护由 `sandbox` 提供。

## 改了什么（3 个包，4 个文件）

| 包 | 文件 | 改动 |
|---|---|---|
| `@deepseek-ai/dsh-experimental-tool-agent-team` | `lib/index.js` | `spawn_teammate` schema 增加 `sandbox`（三档）与 `tools`（两档）；execute 把 `args.sandbox` 映射为请求的 `sandbox`，`tools: "read-only"` 映射为 `toolFilter: { deny: [...] }`；`context: "fork"` 且显式传参时**创建前**抛错 |
| `@deepseek-ai/dsh-experimental-agent-team` | `lib/index.js`、`lib/types/roster.js` | `startActivation` 的 request 透传 `request.sandbox` / `request.toolFilter` |
| `@deepseek-ai/dsh-subagent` | `lib/index.js` | `captureDelegatedPolicyOverrides(parent, request)` 优先取 `request.sandbox`，显式 sandbox 时清掉 `permissionPreset` 继承；descriptor 持久化 `toolFilter`；composition 携带 `toolFilter`；`applyChildOverrides` 安装 deny guard |

改动全部带 `[team-permissions-patch]` 标记（共 8 处），逐条唯一性断言；每个文件写盘前先做 ESM
语法校验；任何一步失败自动整体回滚。fork 拒绝发生在 `spawnTeammate` 之前，不会留下成员记录。

**不修改类型文件**：本补丁只改上述 4 个 JS，运行时字段由它们承载（`TARGET_FILES` 里没有
`.d.ts`）。TypeScript 消费端如需类型提示，可自行扩展类型声明；这是 v3 的已知差异。

## `tools: "read-only"` 的 guard 语义

0.2.2-rc.1 的 `tools.restrict()` 对未知名直接抛
`tools.restrict() names unknown global tool "..."`（`dsh-tools/lib/index.js:464-466`），固定 allow
名单在 `minimal` 等 preset 下会因工具缺失让 spawn 失败。v3 改用**执行期 deny guard**：

```js
if (composition.toolFilter !== void 0) childCtx.tools.guard((exec) => {
    const deny = composition.toolFilter?.deny;
    return deny !== void 0 && deny.includes(exec.name)
        ? "read-only subagent: tool blocked by team-permissions" : void 0;
});
```

- deny 名单（`patch.py` 的 `DENY_TOOLS`）：核心 6 个 `write`、`edit`、`apply_patch`、`bash`、
  `subagent`、`workflow`；另按名字预置写/副作用类工具：`generate_image`、`generate_images`、
  `edit_image`、`oil_ui_image`、`audio_asset`、`diagram_apply`、`schedule_create`、`schedule_edit`、
  `job_kill`、`plugin_manager`、`guizang_library_add` 与 `motion_*`（project/render/export/
  audio/audio_verify/sfx/task/sync/voice/assets/spec）。工具仍可见，但调用被拒（错误信息含
  `read-only subagent: tool blocked`）。guard 只比较名字，名单里不存在的工具无副作用。
- **按名字拦截**：未来新增工具或工作区自定义插件工具不会被自动覆盖；需要时把它们加入
  `DENY_TOOLS` 后 `revert` + `apply`。
- 团队协作工具（`send_message`、`team_task_*`、`wait_agent`、`list_agents` 等）在成员 own scope
  注册，guard 不拦截，只读对话框照样能汇报；`spawn_teammate`/`interrupt_agent` 仍受
  `TEAM_LEAD_REQUIRED` 限制。
- **不提供全量工具面控制**：没有 allow 白名单，工作区自定义工具不会被隐藏；要收窄整个工具面需
  上游 preset 能力，本补丁不移植。
- guard 是执行拦截而非沙箱；`bash` 被 deny 后只读命令也跑不了，只读调研如需 `bash` 只读命令，
  请单用 `sandbox: "read-only"` 而不加 `tools: "read-only"`。

`toolFilter` 写入子会话 descriptor（`{ allow?, deny? }` 校验），冷恢复（DSH 重启后继续）时从
descriptor 读回并重装 guard，因此工具面保持到该对话框结束（`dsh-subagent/lib/index.js:1410-1417`、
`:2168-2198`）。

## 用法

```bash
# 在补丁目录里执行（需要 python3 + node）
python3 patch.py selftest     # 临时副本上验证：可应用、语法通过、可完整回滚
python3 patch.py status       # DSH 版本是否匹配、4 个文件是否已应用
python3 patch.py apply        # 应用（自动备份到 ~/.dsh/patches/team-permissions/）
# 完整重启 DSH 后生效（当前进程已加载旧模块，刷新页面不会重载模块）
python3 patch.py status
python3 patch.py revert       # 回滚到原始文件（先全量预检备份，失败 0 写入）
```

- 自动定位 DSH 安装：`dsh` 命令反查 `node_modules` → `DSH_HOME/runtime/current/node_modules`
  回退（0.2.2 起 `dsh` 是 `~/.dsh/bin/dsh` 包装器）；也可 `--nm /path/to/node_modules`。
- **rc.5（无目标文件）**：`status` 打印「状态: 不适用」并 exit 0，`selftest` 打印
  `SKIP: 当前 DSH 不含 team-permissions 目标文件（仅 0.2.2-rc.1）` 并 exit 0；
  `apply`/`revert` 仍要求目标文件，缺文件直接拒绝（0 写入）。
- 备份与清单：`~/.dsh/patches/team-permissions/backup-<时间戳>/manifest.json`
  （`--dsh-home` 或 `DSH_HOME` 可改位置，staging 测试指向临时目录）。
- 重复 `apply` 幂等；部分应用（异常状态）提示先 `revert` 再重跑。
- `revert` 会先校验 `manifest.nodeModules` 与 `--nm` 一致，不一致直接报错、0 文件被改；
  `DSH_HOME=""` 按未设处理（回退 `~/.dsh`）。

重启后主管这样派发（其余参数不变）：

```text
spawn_teammate({ name: "reviewer", description: "只读评审", prompt: "...", context: "fresh",
                 sandbox: "read-only", tools: "read-only" })
spawn_teammate({ name: "builder",  description: "实现",     prompt: "...", context: "fresh",
                 sandbox: "workspace-write" })
```

`context: "fork"` 不能带 `sandbox`/`tools`（fork 继承父上下文，不支持独立 preset/sandbox）；
显式传入会返回 `UNSUPPORTED_CAPABILITY: context "fork" cannot override sandbox/tools`，且不创建会话。

## DSH 版本支持

| DSH 版本 | 补丁版本 | 说明 |
|---|---|---|
| 0.2.2-rc.1 | v3（本脚本） | 支持；`EXPECTED_DSH_VERSION = "0.2.2-rc.1"` |
| 0.2.2-rc.5 | — | **不适用**：已无 `spawn_teammate`，无目标文件；`status` 打印「状态: 不适用」、`selftest` 打印 `SKIP`（均 exit 0） |
| 0.2.0-rc.2 | v2 | **不再支持**；本脚本会拒绝 apply（`--force` 也会因锚点不匹配整体回滚）。需用旧版补丁 |

- `status` 读取 `<node_modules>/@deepseek-ai/dsh/package.json` 的 `version`，打印是否匹配。
- `apply` 版本不一致默认拒绝；`--force` 只用于临时试验，断言失败会整体回滚。
- 备份清单版本 `PATCH_VERSION="3"`。**v1/v2 清单**：若旧补丁仍在生效，先跑旧版脚本 `revert`；
  本脚本遇到"文件已打补丁 + 清单版本非 3"会明确报错并 0 写入；未知清单版本（非 1/2/3）同样拒绝。
  v1/v2 回滚按 `manifest.version` 分派：v2/v3 先全量校验备份存在且 sha256 与 `sha256Before` 一致；
  v1 无哈希时复制备份并打 `WARN`（无法校验）；任何缺失/不符都在写前失败，0 文件被改。

## selftest：输入选择

`selftest` 在临时目录跑完整流程（应用 → `node --check` → 检查标记 → 从原始文件恢复 → 哈希回环），
不碰真实安装。

- 当前文件**未打补丁** → 以当前文件为原件（即使存在旧 npx 安装的备份，也不会拿错版本测锚点）。
- 当前文件**已打补丁** → 从最新备份清单取备份原件，并校验其 sha256 与 `sha256Before` 一致；
  校验失败或缺失则明确失败，不拿补丁后的文件自欺欺人。
- 已应用和未应用两种状态都应 PASS。

## staging 验证（不写真实安装）

```bash
ST=.dsh/version-bump/impl-tmp
mkdir -p "$ST/nm/@deepseek-ai/dsh"
NM=~/.dsh/runtime/0.2.2-rc.1/node_modules
for rel in @deepseek-ai/dsh-experimental-tool-agent-team/lib/index.js \
           @deepseek-ai/dsh-experimental-agent-team/lib/index.js \
           @deepseek-ai/dsh-experimental-agent-team/lib/types/roster.js \
           @deepseek-ai/dsh-subagent/lib/index.js \
           @deepseek-ai/dsh/package.json; do
  mkdir -p "$ST/nm/$(dirname "$rel")"; cp "$NM/$rel" "$ST/nm/$rel"
done
python3 patch.py apply --nm "$PWD/$ST/nm" --dsh-home "$PWD/$ST/home" --force
# 期望：4 个文件 patched、exit 0；grep -ro team-permissions-patch 为 8
python3 patch.py revert --nm "$PWD/$ST/nm" --dsh-home "$PWD/$ST/home"
# 期望：4 个 restored，sha256 与复制前全等
```

## 边界与限制

- **审批策略仍固定 `never`，有意设计**：后台对话框无人应答审批；`danger-full-access` 因此是显式
  opt-in、没有审批兜底。需要人工审批的动作请由用户在父会话执行。
- **`tools` 是执行拦截，不是安全边界**：真正的写保护来自 `sandbox`；也不要拿 `tools` 代替权限控制。
- **`read-only` 沙箱是沙箱级只读**：文件工具与 bash 写操作被拒，不是网络隔离。
- **`write_scopes` 仍只是提示**，不是锁；本补丁不管文件范围。
- **deny 按名字拦截**，不覆盖未来新增工具；`tools: "read-only"` 也不隐藏工具，只是执行拒绝。
- **多个 `npx` 缓存时**，默认只补丁 `dsh` 实际使用的那一份；有疑问用 `--nm` 指定。
- `selftest` 只验证"能应用、语法通过、能回滚"，不覆盖运行期 guard 效果；重启后建议用一个只读小
  任务验证（让只读对话框尝试 `write`，应收到 blocked 错误）。
- Windows ACL 行为未验证（本补丁只在 macOS 0.2.2-rc.1 上做过 staging）。

## 附：文件清单与变更记录

```text
patch.py      # 全部逻辑：status / apply / revert / selftest
README.md     # 本文件
```

v3 变更：目标版本 0.2.2-rc.1；`startContinuable` → `startActivation` 新 seam；`permission` 字段
拆为 `sandbox`/`toolFilter`；`tools: "read-only"` 从 `restrict(allow)` 改为执行期
`tools.guard(deny)`（避开未知名抛错）；新增 fork 显式拒绝；descriptor 持久化 `toolFilter`；清单升 3，
revert 全量预检（v1/v2/未知分别处理，且校验 `nodeModules` 与 `--nm` 一致）；fork 拒绝改为结构化
`UNSUPPORTED_CAPABILITY`；deny 名单扩到写/副作用类工具；`DSH_HOME=""` 按未设处理；selftest 优先
当前未打补丁文件并内置两个负例（空 DSH_HOME、清单/安装不符）；新增 staging 验证与版本支持表。
