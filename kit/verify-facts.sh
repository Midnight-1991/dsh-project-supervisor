#!/usr/bin/env bash
# =============================================================================
# verify-facts.sh — 复检调研资料里的事实（链接 / GitHub 星数 / DSH 常量 / 补丁状态 / 规则面回归）
#
# 供 DSH 升级、分享包发布前、或隔一段时间后跑一遍；只读，不修改任何文件。
#
# 用法：
#   bash setup/verify-facts.sh             # 全量检查（需要联网）
#   bash setup/verify-facts.sh --offline   # 跳过联网部分，只查本地事实（DSH 常量 + 补丁状态 + 规则面回归）
#
# 检查项：
#   1) 引用链接：从 setup/research/*.md 抓取 https 链接、去重、确定性抽样 15 条（12–20 区间），
#      curl -sL -m 10 查 HTTP 状态；404/000/其他非 2xx/3xx 记 WARN。
#   2) GitHub 星数：抽查 5 个关键仓库，与文档快照（research/README.md 2026-10-24 抓取值）比对，
#      漂移 >±10% 记 WARN；API 限流/403 时跳过该仓库并记 WARN。
#   3) DSH 常量（按版本分支，任何缺失记 FAIL）：
#      · rc.5 起 Team 并入 base：<nm>/@deepseek-ai/dsh-agent-team/lib/index.js 存在时，检查
#        DEFAULT_MAX_TASKS = 256、REMOVED_CONFIG_KEYS 含 maxMembers/maxMessageBytes/
#        disposalTimeoutMs，并**负向断言** DEFAULT_MAX_MEMBERS 不存在（成员上限已改口径）。
#      · 只有旧包 <nm>/@deepseek-ai/dsh-experimental-agent-team/lib/index.js（rc.1）时，保留
#        DEFAULT_MAX_MEMBERS=16 / DEFAULT_MAX_TASKS=256 / DEFAULT_MAX_MESSAGE_BYTES=65536。
#      （DSH 0.2.2-rc.1 起已移除 DEFAULT_MAX_PENDING_MESSAGES，不再检查该常量）
#   4) 权限补丁状态：调用 python3 patch.py status，调用失败记 FAIL（已应用/未应用都算 PASS）；
#      rc.5 没有补丁目标文件（spawn_teammate 已移除）时补丁「不适用」，记 PASS/SKIP 不算 FAIL。
#   5) 上下文预算与许可证：AGENTS.md ≤ 8400B（内容目标 8,000B；2026-12-12 用户批准新规则可进 AGENTS）、主管 SKILL 整文件 ≤ 15000B（P0 轻量化：内容目标 14,600B）、模板 ≤ 80 行；P0 两脚本存在可执行；两技能 catalog 元数据（description+whenToUse）不超过
#      700/500 字符；improving-prompts 正文引用的 references/templates 文件都存在；LICENSE 与
#      THIRD_PARTY_NOTICES.md 含 MIT 版权行；主管技能 references/ 下 9 个 .md 存在且非空，
#      且 AGENTS.md/SKILL.md 里出现的 references/xxx.md 指针文件全部落盘。任何缺失记 FAIL。
#   6) 工作流硬化软检查：AGENTS.md 含「工作流硬化」或「红旗」关键词记 PASS，缺失只记 WARN（不阻塞）。
#   7) 规则面回归：AGENTS.md、主管 SKILL、主管手册、templates/、setup/安装说明.md 不得再出现
#      spawn_teammate / context="fresh" / maxMembers（rc.5 已移除旧 teammate 语义），命中记 FAIL。
#      只扫上面列出的路径，research/ 与 CHANGELOG 天然不在范围内；主管手册.md 的「版本记录」
#      表行（`| 1.8.6 | …`、`| **2.0.2** | …`）属历史快照，按「首格是版本号」的行正则豁免。
#
# 汇总 PASS/WARN/FAIL：仅 FAIL 时 exit 1（链接失效、星数漂移只警告不阻塞）。
# 环境变量：DSH_NM  DSH 的 node_modules 路径（默认按 `dsh` 命令所在位置向上查找，
#          找不到时回退到 ${DSH_HOME:-~/.dsh}/runtime/current/node_modules，
#          回退判据为其中存在 @deepseek-ai/dsh）。
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SETUP_DIR="$SCRIPT_DIR"

OFFLINE=0
for arg in "$@"; do
  case "$arg" in
    --offline) OFFLINE=1 ;;
    -h|--help) sed -n '/^# 用法：/,/^# 汇总/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "错误：未知参数 ${arg}（可用：--offline / -h）" >&2; exit 2 ;;
  esac
done

TMP="$(mktemp -d "${TMPDIR:-/tmp}/ps-verify-facts.XXXXXX")"
TMP="$(cd "$TMP" && pwd)"
cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

PASS=0
WARN=0
FAIL=0
pass() { PASS=$((PASS + 1)); printf 'PASS  %s\n' "$1"; }
warn() { WARN=$((WARN + 1)); printf 'WARN  %s\n' "$1"; }
fail() { FAIL=$((FAIL + 1)); printf 'FAIL  %s\n' "$1"; }
skip() { printf 'SKIP  %s\n' "$1"; }

# 五个关键仓库 + 文档快照星数（research/README.md，2026-10-24 抓取；改文档数值时同步改这里）
GITHUB_SNAPSHOT="nTony46/DevSupervisor 27
github/spec-kit 142666
bmad-code-org/BMAD-METHOD 54493
openai/swarm 22073
langchain-ai/langgraph-supervisor-py 1657"

# 从 `dsh` 命令位置向上找 node_modules（与 patch.py 的推断口径一致）；失败时回退到
# ${DSH_HOME:-~/.dsh}/runtime/current/node_modules —— dsh 常是 ~/.dsh/bin/dsh 包装器。
detect_nm() {
  if [ -n "${DSH_NM:-}" ]; then
    printf '%s\n' "$DSH_NM"
    return 0
  fi
  local p
  p="$(command -v dsh || true)"
  if [ -n "$p" ]; then
    while [ -n "$p" ] && [ "$p" != "/" ] && [ "$p" != "." ]; do
      if [ "$(basename "$p")" = "node_modules" ] && [ -d "$p" ]; then
        printf '%s\n' "$p"
        return 0
      fi
      p="$(dirname "$p")"
    done
  fi
  local cand
  cand="${DSH_HOME:-$HOME/.dsh}/runtime/current/node_modules"
  # rc.5 起 Team 并入 base，旧包 dsh-experimental-agent-team 不再随包发货；
  # 用 @deepseek-ai/dsh 作为「这是一份 DSH 安装」的判据。
  if [ -d "$cand/@deepseek-ai/dsh" ]; then
    (cd "$cand" && pwd -P)
    return 0
  fi
  return 1
}

# ---- 1) 引用链接抽查 --------------------------------------------------------
check_links() {
  python3 - "$SETUP_DIR/research" >"$TMP/all-links.txt" <<'PY'
import re
import sys
from pathlib import Path

# 排除中英文常见尾随标点，避免把 `）` `。` 等带进 URL
pattern = re.compile(r'https?://[^\s<>"`)\]）】」,，;；]+')
urls = set()
for p in sorted(Path(sys.argv[1]).glob("*.md")):
    text = p.read_text(encoding="utf-8")
    for m in pattern.finditer(text):
        urls.add(m.group(0).rstrip(".,;:!?"))
for u in sorted(urls):
    print(u)
PY
  local total sample_n n url code
  total="$(wc -l <"$TMP/all-links.txt" | tr -d ' ')"
  if [ "$total" -eq 0 ]; then
    warn "setup/research/*.md 中未抓到任何 https 链接"
    return 0
  fi
  sample_n=15
  [ "$total" -lt "$sample_n" ] && sample_n="$total"
  awk -v n="$sample_n" '
    { all[NR] = $0 }
    END {
      c = NR
      if (c == 0) exit 0
      if (c <= n) { for (i = 1; i <= c; i++) print all[i]; exit 0 }
      step = c / n
      for (i = 1; i <= n; i++) {
        idx = int((i - 1) * step) + 1
        if (idx > c) idx = c
        print all[idx]
      }
    }' "$TMP/all-links.txt" >"$TMP/sample-links.txt"
  n="$(wc -l <"$TMP/sample-links.txt" | tr -d ' ')"
  if [ "$total" -lt 12 ]; then
    warn "可用链接仅 $total 条（少于 12 条），样本不足"
  fi
  echo "  去重后 $total 条链接，抽取 $n 条检查（curl -sL -m 10）"
  while IFS= read -r url; do
    [ -n "$url" ] || continue
    code="$(curl -sL -m 10 -o /dev/null -w '%{http_code}' "$url" 2>/dev/null || true)"
    [ -n "$code" ] || code=000
    case "$code" in
      2*|3*) pass "HTTP $code  $url" ;;
      000) warn "无法连接（000）  $url" ;;
      404) warn "链接 404  $url" ;;
      *) warn "HTTP $code  $url" ;;
    esac
  done <"$TMP/sample-links.txt"
  return 0
}

# ---- 2) GitHub 星数抽查 -----------------------------------------------------
check_github() {
  local repo expected resp stars ratio
  while read -r repo expected; do
    [ -n "$repo" ] || continue
    resp="$(curl -s -m 10 -H 'Accept: application/vnd.github+json' \
      "https://api.github.com/repos/$repo" 2>/dev/null || true)"
    if printf '%s' "$resp" | grep -qi 'rate limit'; then
      warn "GitHub API 限流/403，跳过 ${repo}（稍后重跑即可）"
    elif ! printf '%s' "$resp" | grep -q '"stargazers_count"'; then
      warn "无法读取 $repo 的星数（响应不含 stargazers_count）"
    else
      stars="$(printf '%s' "$resp" | sed -n 's/.*"stargazers_count"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' | head -n 1)"
      if [ -z "$stars" ]; then
        warn "无法解析 $repo 的星数"
      else
        ratio="$(awk -v a="$stars" -v b="$expected" 'BEGIN { d = (a - b) / b; if (d < 0) d = -d; print (d <= 0.10) ? "ok" : "drift" }')"
        if [ "$ratio" = "ok" ]; then
          pass "GitHub $repo: ${stars}★（文档快照 ${expected}★，在 ±10% 内）"
        else
          warn "GitHub $repo: ${stars}★ 与文档快照 ${expected}★ 漂移超过 ±10%"
        fi
      fi
    fi
    sleep 1
  done <<EOF
$GITHUB_SNAPSHOT
EOF
  return 0
}

# ---- 3) DSH 常量检查（rc.5 / rc.1 两条分支） --------------------------------
# rc.5：Team 并入 base 的 @deepseek-ai/dsh-agent-team —— 常量改名，成员上限不再有
# DEFAULT_MAX_MEMBERS（改由 subagent.maxActiveSubagents 控制），被移除的配置键进
# REMOVED_CONFIG_KEYS（传入即 TEAM_INVALID_CONFIG，写进 profile 会让 DSH 起不来）。
check_dsh_constants_rc5() {
  local file="$1" key block
  if grep -qE 'const DEFAULT_MAX_TASKS = 256;' "$file"; then
    pass "DSH 常量 DEFAULT_MAX_TASKS = 256"
  else
    fail "DSH 常量缺失或数值不符: DEFAULT_MAX_TASKS = 256（${file}）"
  fi

  # 取 REMOVED_CONFIG_KEYS 数组字面量（从赋值行到首个 `];`），逐个键检查。
  block="$(awk '/const REMOVED_CONFIG_KEYS = \[/{flag=1} flag{print} flag && /^\];/{exit}' "$file")"
  if [ -z "$block" ]; then
    fail "缺少 REMOVED_CONFIG_KEYS 数组定义（${file}）"
  else
    for key in maxMembers maxMessageBytes disposalTimeoutMs; do
      case "$block" in
        *\"${key}\"*) pass "DSH REMOVED_CONFIG_KEYS 含 ${key}" ;;
        *) fail "DSH REMOVED_CONFIG_KEYS 缺 ${key}（${file}）" ;;
      esac
    done
  fi

  # 负向断言：rc.5 不应再有 DEFAULT_MAX_MEMBERS（旧 rc.1 常量）。
  if grep -q 'DEFAULT_MAX_MEMBERS' "$file"; then
    fail "DSH 仍存在 DEFAULT_MAX_MEMBERS（rc.5 应已移除；${file}）"
  else
    pass "DSH 常量 DEFAULT_MAX_MEMBERS 不存在（负向断言：rc.5 已移除）"
  fi
  return 0
}

# rc.1：旧包 @deepseek-ai/dsh-experimental-agent-team，三个常量原样保留。
check_dsh_constants_rc1() {
  local file="$1" name want
  while read -r name want; do
    [ -n "$name" ] || continue
    if grep -qE "const ${name} = ${want};" "$file"; then
      pass "DSH 常量 $name = $want"
    else
      fail "DSH 常量缺失或数值不符: $name = ${want}（${file}）"
    fi
  done <<EOF
DEFAULT_MAX_MEMBERS 16
DEFAULT_MAX_TASKS 256
DEFAULT_MAX_MESSAGE_BYTES 65536
EOF
  return 0
}

check_dsh_constants() {
  local nm new_file old_file
  nm="$(detect_nm || true)"
  if [ -z "$nm" ]; then
    fail "未找到 DSH 安装（可用 DSH_NM 指定 node_modules 路径）"
    return 0
  fi
  echo "  DSH 安装: $nm"
  new_file="$nm/@deepseek-ai/dsh-agent-team/lib/index.js"
  old_file="$nm/@deepseek-ai/dsh-experimental-agent-team/lib/index.js"
  if [ -f "$new_file" ]; then
    check_dsh_constants_rc5 "$new_file"
  elif [ -f "$old_file" ]; then
    check_dsh_constants_rc1 "$old_file"
  else
    fail "缺少文件: $new_file 与 $old_file 都不存在（预期 DSH 0.2.2-rc.5 或 0.2.2-rc.1 安装）"
  fi
  return 0
}

# ---- 4) 权限补丁状态 --------------------------------------------------------
check_patch_status() {
  local patch_py out line
  patch_py="$SETUP_DIR/patches/team-permissions/patch.py"
  if [ ! -f "$patch_py" ]; then
    fail "缺少文件: $patch_py"
    return 0
  fi
  if out="$(python3 "$patch_py" status 2>&1)"; then
    line="$(printf '%s\n' "$out" | grep -E '^状态:' | head -n 1)"
    pass "patch.py status: ${line:-执行成功}"
    return 0
  fi
  # 补丁只针对 rc.1 的 spawn_teammate；rc.5 没有目标文件 → 「不适用」，不算 FAIL。
  case "$out" in
    *"状态: 不适用"*|*"缺少目标文件"*)
      skip "patch.py status: 不适用（本补丁仅针对 DSH 0.2.2-rc.1；rc.5 已移除 spawn_teammate）"
      ;;
    *)
      fail "patch.py status 执行失败"
      printf '%s\n' "$out" | tail -n 5 | sed 's/^/      /'
      ;;
  esac
  return 0
}

# ---- 5) 上下文预算与许可证 ------------------------------------------------
check_context_and_license() {
  local agents_bytes
  agents_bytes="$(wc -c < "$SETUP_DIR/../AGENTS.md" 2>/dev/null | tr -d ' ')"
  # 门禁 = 内容目标 + 400B 余量（内容目标 8,000B → 门禁 8,400B；2026-12-12 用户批准新规则可进 AGENTS）。
  # 与 setup/supervisor-doctor.sh 的 BUDGET_AGENTS 必须同改，否则 doctor 与 verify-facts 口径打架。
  if [ -n "$agents_bytes" ] && [ "$agents_bytes" -le 8400 ] 2>/dev/null; then
    pass "AGENTS.md 常驻体量 ${agents_bytes}B ≤ 8400B"
  else
    fail "AGENTS.md 常驻体量 ${agents_bytes:-?}B 超过 8400B 预算（优先外置到 .dsh/skills/project-supervisor/references/，确需常驻再加，注意 8,000B 内容目标）"
  fi

  local skill_bytes
  skill_bytes="$(wc -c < "$SETUP_DIR/../.dsh/skills/project-supervisor/SKILL.md" 2>/dev/null | tr -d ' ')"
  # 门禁 = 内容目标 + 400B 余量（P0 轻量化后：SKILL 内容目标 14,600B → 门禁 15,000B）。
  # 与 setup/supervisor-doctor.sh 的 BUDGET_SKILL 必须同改，否则 doctor 与 verify-facts 口径打架。
  if [ -n "$skill_bytes" ] && [ "$skill_bytes" -le 15000 ] 2>/dev/null; then
    pass "主管 SKILL 体量 ${skill_bytes}B ≤ 15000B"
  else
    fail "主管 SKILL 体量 ${skill_bytes:-?}B 超过 15000B 预算（把细节移进 .dsh/skills/project-supervisor/references/，别塞回 SKILL 正文）"
  fi

  local tpl_file tpl_lines
  for tpl_file in "$SETUP_DIR/../.dsh/skills/project-supervisor/templates"/*.md; do
    [ -f "$tpl_file" ] || continue
    tpl_lines="$(wc -l < "$tpl_file" | tr -d ' ')"
    if [ "$tpl_lines" -gt 80 ] 2>/dev/null; then
      warn "模板 $(basename "$tpl_file") 有 ${tpl_lines} 行（建议 ≤80 行）"
    fi
  done

  local p0_script
  for p0_script in supervisor-doctor.sh supervisor-verify.sh; do
    if [ -f "$SETUP_DIR/$p0_script" ] && [ -x "$SETUP_DIR/$p0_script" ]; then
      pass "P0 脚本存在且可执行：$p0_script"
    else
      fail "P0 脚本缺失或不可执行：setup/$p0_script"
    fi
  done

  if python3 - "$SETUP_DIR/.." <<'PYEOF'
import re, sys
from pathlib import Path
root = Path(sys.argv[1])
limits = {
    '.dsh/skills/improving-prompts/SKILL.md': 700,
    '.dsh/skills/project-supervisor/SKILL.md': 500,
}
problems = []
for rel, limit in limits.items():
    path = root / rel
    if not path.exists():
        problems.append(f'缺少 {rel}')
        continue
    text = path.read_text(encoding='utf-8')
    front = text.split('---', 2)[1] if text.startswith('---') else ''
    total = 0
    for key in ('description', 'whenToUse'):
        m = re.search(rf'^{key}:\s*"?(.*?)"?\s*$', front, re.M)
        if m:
            total += len(m.group(1))
    if total > limit:
        problems.append(f'{rel} catalog 元数据 {total} 字符 > {limit}')
skill = root / '.dsh/skills/improving-prompts/SKILL.md'
if skill.exists():
    body = skill.read_text(encoding='utf-8')
    for m in re.finditer(r'references/[A-Za-z0-9._/-]+\.md|templates/[A-Za-z0-9._/-]+', body):
        target = root / '.dsh/skills/improving-prompts' / m.group(0)
        if not target.exists():
            problems.append(f'improving-prompts 正文引用缺失: {m.group(0)}')
license_path = root / '.dsh/skills/improving-prompts/LICENSE'
if not license_path.exists() or 'Igor Wnek' not in license_path.read_text(encoding='utf-8', errors='replace'):
    problems.append('improving-prompts LICENSE 缺失或无 Copyright (c) 2026 Igor Wnek')
notices = root / 'setup/THIRD_PARTY_NOTICES.md'
if not notices.exists() or 'Igor Wnek' not in notices.read_text(encoding='utf-8', errors='replace'):
    problems.append('setup/THIRD_PARTY_NOTICES.md 缺失或不含第三方版权行')
for item in problems:
    print(item)
sys.exit(1 if problems else 0)
PYEOF
  then
    pass "上下文预算与许可证自检（体量/catalog/引用/LICENSE）全部通过"
  else
    fail "上下文预算或许可证自检失败（见上）"
  fi

  # 主管技能 references 完整性：P0 轻量化把细节移进 references/，缺文件即规则断链（只读）。
  local refs_dir ref_name ref_file ref_missing ref_empty
  refs_dir="$SETUP_DIR/../.dsh/skills/project-supervisor/references"
  ref_missing=0
  ref_empty=0
  for ref_name in auto-work-economy auto-work beginner-guard dispatch-command prompt-polish rationale requirement-interview team-reuse tools; do
    ref_file="$refs_dir/$ref_name.md"
    if [ ! -f "$ref_file" ]; then
      ref_missing=$((ref_missing + 1))
      printf '      缺少 .dsh/skills/project-supervisor/references/%s.md\n' "$ref_name"
    elif [ ! -s "$ref_file" ]; then
      ref_empty=$((ref_empty + 1))
      printf '      空文件 .dsh/skills/project-supervisor/references/%s.md\n' "$ref_name"
    fi
  done
  if [ "$ref_missing" -eq 0 ] && [ "$ref_empty" -eq 0 ]; then
    pass "主管技能 references 9 个 .md 均存在且非空"
  else
    fail "主管技能 references 不完整（缺 ${ref_missing} 个 / 空 ${ref_empty} 个；见上）"
  fi

  # 指针文件：AGENTS.md 写全路径、SKILL.md 写相对技能目录的 references/xxx.md，两种都要落盘。
  local ptr_file ptr_target ptr_hit ptr_bad
  ptr_bad=0
  for ptr_file in "$SETUP_DIR/../AGENTS.md" "$SETUP_DIR/../.dsh/skills/project-supervisor/SKILL.md"; do
    [ -f "$ptr_file" ] || continue
    while IFS= read -r ptr_target; do
      [ -n "$ptr_target" ] || continue
      ptr_hit=0
      for ref_file in "$SETUP_DIR/../$ptr_target" "$SETUP_DIR/../.dsh/skills/project-supervisor/$ptr_target"; do
        if [ -f "$ref_file" ]; then ptr_hit=1; fi
      done
      if [ "$ptr_hit" -eq 0 ]; then
        ptr_bad=$((ptr_bad + 1))
        printf '      %s 指向不存在的 %s\n' "$(basename "$ptr_file")" "$ptr_target"
      fi
    done <<EOF
$(grep -oE 'references/[A-Za-z0-9._/-]+\.md' "$ptr_file" 2>/dev/null | sort -u || true)
EOF
  done
  if [ "$ptr_bad" -eq 0 ]; then
    pass "AGENTS.md / 主管 SKILL 的 references/ 指针文件全部存在"
  else
    fail "AGENTS.md / 主管 SKILL 有 ${ptr_bad} 处 references/ 指针指向不存在的文件（见上）"
  fi
  return 0
}

# ---- 6) 工作流硬化软检查（缺失只 WARN，不阻塞） ----------------------------
check_agents_hardening_soft() {
  local agents="$SETUP_DIR/../AGENTS.md"
  if [ ! -f "$agents" ]; then
    warn "找不到 AGENTS.md，无法检查工作流硬化关键词"
    return 0
  fi
  if grep -qE '工作流硬化|红旗' "$agents"; then
    pass "AGENTS.md 含「工作流硬化」/「红旗」规则（14 条硬化已写入常驻规则）"
  else
    warn "AGENTS.md 未发现「工作流硬化」或「红旗」关键词（可能尚未写入，不阻塞）"
  fi
  return 0
}

# ---- 7) 规则面回归（rc.5 语义） --------------------------------------------
# rc.5 已移除 spawn_teammate（并 subagent）、context 参数与 maxMembers 配置键；
# 规则面若还写这些词，照做就会失败。只扫列出的路径（research/、CHANGELOG 天然不在其中）；
# 主管手册.md 的「版本记录」表行是历史快照（`| 1.8.6 | …`、`| **2.0.2** | …`），
# 按「首格是版本号」的行正则豁免，避免把历史记录误判成现行规则。
check_rules_regression() {
  local ws report line total shown
  ws="$(cd "$SETUP_DIR/.." && pwd)"
  # 第二个参数是 setup 目录自身（安装包解压后目录可能不叫 setup，不能用 <root>/setup 硬拼）。
  report="$(python3 - "$ws" "$SETUP_DIR" <<'PY'
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
setup_dir = Path(sys.argv[2])
targets = [
    root / "AGENTS.md",
    root / ".dsh/skills/project-supervisor/SKILL.md",
    root / "主管手册.md",
    root / ".dsh/skills/project-supervisor/templates",
    setup_dir / "安装说明.md",
]
pattern = re.compile(r'spawn_teammate|context="fresh"|maxMembers')
# 版本记录表行：首格是版本号（可加粗），如 `| 1.8.6 | …` / `| **2.0.2** | …`。
version_row = re.compile(r'^\|\s*\**\d+\.\d+')
MANUAL = "主管手册.md"

for base in targets:
    if base.is_dir():
        files = sorted(p for p in base.rglob("*.md") if p.is_file())
    elif base.is_file():
        files = [base]
    else:
        print(f"MISSING {base.relative_to(root)}")
        continue
    for path in files:
        rel = path.relative_to(root)
        for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not pattern.search(text):
                continue
            if path.name == MANUAL and version_row.match(text):
                continue
            print(f"{rel}:{number}:{text.strip()}")
PY
)"
  total=0
  while IFS= read -r line; do
    case "$line" in
      '') continue ;;
      'MISSING '*) warn "规则面回归缺少目标文件：${line#MISSING }"; continue ;;
    esac
    total=$((total + 1))
  done <<EOF
$report
EOF
  if [ "$total" -eq 0 ]; then
    pass '规则面回归：无 spawn_teammate / context="fresh" / maxMembers（rc.5 语义已就位）'
    return 0
  fi
  fail "规则面回归：${total} 处旧语义（spawn_teammate / context=\"fresh\" / maxMembers）"
  shown=0
  while IFS= read -r line; do
    case "$line" in
      ''|'MISSING '*) continue ;;
    esac
    shown=$((shown + 1))
    if [ "$shown" -le 5 ]; then
      printf '      %s\n' "$line"
    fi
  done <<EOF
$report
EOF
  return 0
}

# ============================================================================
echo "== 1/7 引用链接抽查 =="
if [ "$OFFLINE" -eq 1 ]; then
  skip "--offline：跳过联网检查（链接 + GitHub 星数）"
else
  check_links
fi

echo
echo "== 2/7 GitHub 星数抽查 =="
if [ "$OFFLINE" -eq 1 ]; then
  skip "--offline：跳过 GitHub API 检查"
else
  check_github
fi

echo
echo "== 3/7 DSH 常量检查 =="
check_dsh_constants

echo
echo "== 4/7 权限补丁状态 =="
check_patch_status

echo
echo "== 5/7 上下文预算与许可证 =="
check_context_and_license

echo
echo "== 6/7 工作流硬化软检查 =="
check_agents_hardening_soft

echo
echo "== 7/7 规则面回归（rc.5 语义） =="
check_rules_regression

echo
echo "== 汇总 =="
printf 'PASS: %d  WARN: %d  FAIL: %d\n' "$PASS" "$WARN" "$FAIL"
if [ "$FAIL" -gt 0 ]; then
  echo "结果: 失败（FAIL $FAIL 项需要处理；WARN 仅提示）"
  exit 1
fi
echo "结果: 通过（WARN ${WARN} 项仅提示，不阻塞）"
