## 动机 / Motivation

公开仓的 kit 仍停在 **2.0.2 / 插件 1.0.2**，落后于源工作区当前版本（kit **2.4.0** / 插件 **1.2.0**）。本 PR 把 2.0.2 之后的全部套件改动同步到发布形态，使三处一致（源、`kit/`、Release 说明）。

## 变更 / What changed

- **kit 2.0.2 → 2.4.0**：
  - 2.3.0 上下文轻量化（P0）：`AGENTS.md` 12,889B → **6,991B**（路由索引+不变量）；`SKILL.md` 37,988B → **14,174B**（正文 13,551B）；低频流程外置 `references/` **9 文件 / 16,132B / 0 常驻**；catalog `description` → 105 字符。
  - 2.4.0：权限口径改为「随当前 DSH 会话权限范围」（12 处，删掉自我设限：不改工作区外/不发布删除花钱/审批 never/git commit-push 禁止）；常驻预算放宽 `AGENTS` 内容 8,000B / 门禁 8,400B（`supervisor-doctor.sh` 与 `verify-facts.sh` 四处同值）。
  - 打包/安装链带上 `references/`：`sync-kit.sh`、`install-supervisor.{sh,mjs}`、`build-dist.sh`、`selftest.sh`、`build-public-repo.sh`；`templates/` 7 个不变。
- **plugin 1.0.2 → 1.2.0**：快捷动作整合为 4 组 + 开工口令自动安装（host `POST /install` 受控执行）；DSH 0.2.2-rc.5 兼容（team-board `ownerName`、`peers` 语义）；面板分区折叠；i18n 225 keys ×2。
- 文档：`README/SECURITY/AI_POLICY/CONTRIBUTING` 与 `kit/` 内的手册、CHANGELOG 同步到 2.4.0 口径。

## 影响 / Impact

- 安装后的新工作区加载更轻的常驻规则（约 −45.8% 字节），流程细节按需从 `references/` 读取。
- 门禁阈值变化：`AGENTS.md` 超 8,400B、`SKILL.md` 超 15,000B 会 FAIL（旧 13,000/38,000）。
- 权限行为变化：规则不再硬编码「禁止发布/删除/提交」，改由宿主（DSH）权限与任务写范围决定。
- 无 API/数据迁移；旧工作区重跑安装器即可，`--check` 会报 `references/` 差异。

## 测试 / Verification

在源工作区（macOS, DSH 0.2.2-rc.5）实测：

```
bash setup/sync-kit.sh --check      → 结果: 全部一致（69 个文件）
bash setup/supervisor-doctor.sh     → PASS 14 / WARN 2 / FAIL 0
DSH_NM=… bash setup/verify-facts.sh --offline → PASS 15 / WARN 0 / FAIL 0
bash setup/selftest.sh              → PASS 24 / FAIL 0
bash setup/supervisor-verify.sh     → PASS 12 / FAIL 0 / SKIP 0
bash setup/build-dist.sh            → 必需文件 51/51，zip 1,383,332B
bash setup/build-public-repo.sh     → 断言通过（无本机路径/无密钥/JS+JSON 合法/kit 齐全）
node research/…/check-coverage.mjs  → 20/20 不可删规则、33/33 标题、17/17 指针
```

本 PR 内容由 `bash setup/build-public-repo.sh` 生成（脱敏后），未手改生成物。

## AI 披露 / AI disclosure

- **工具**：DeepSeek Harness（模型 deepseek-flash）+ 多个子智能体（实现/评审/探针）。
- **程度**：规则裁剪与迁移方案、脚本改动、文档口径以 AI 为主生成；独立只读评审两轮（方案/原型、落地/2.4.0）均记录在工作区 `research/` 并已归档；人类提交者（Midnight-1991）审阅并批准「按 P0 落地」「允许新规则进 AGENTS.md」两次决策。
- **验证**：上述命令与输出为实际执行结果（selftest/selftest 内部含安装器、dist 打包、跨平台 compat 检查）；外部引用共 8 个链接，抽查 4 个可达（200）。
