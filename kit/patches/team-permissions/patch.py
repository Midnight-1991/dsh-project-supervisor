#!/usr/bin/env python3
"""team-permissions: opt-in per-dialog sandbox scope and tool surface for DSH `spawn_teammate`.

Upstream DSH 0.2.2-rc.1 fixes a teammate's permission state at creation time:
the child inherits the Lead session's explicit sandbox override and the approval
policy is pinned to `never`. This patch adds two optional flat parameters to the
model-facing `spawn_teammate` tool and threads them through the Team roster into
the subagent delegation seed:

  sandbox: "read-only" | "workspace-write" | "danger-full-access"
      per-dialog sandbox scope (filesystem / bash sandbox level).
  tools: "read-only" | "full"
      per-dialog tool surface: "read-only" installs a pre-execute guard that
      denies write, edit, apply_patch, bash, subagent and workflow calls while
      leaving read/query and Team collaboration tools available; "full" keeps
      the native tool set. Omitted = native behavior.

`tools: "read-only"` is an execution guard, not a sandbox: it blocks those tool
calls, but the child still inherits the Lead's sandbox (use `sandbox` for
filesystem containment). The guard is persisted as `toolFilter.deny` in the
child's `subagent/descriptor`, so a cold-resumed teammate keeps its surface.

Approval stays pinned to `never` on purpose (nobody answers approval prompts in
a background dialog); `danger-full-access` is therefore an explicit opt-in with
no approval backstop. The patch is intentionally small, idempotent and fully
reversible: every file is backed up before the edit and `revert` restores the
exact original bytes. `context: "fork"` cannot override sandbox/tools (the fork
provider inherits the parent context) and is rejected before any child exists.

Target: DSH 0.2.2-rc.1 only (0.2.0-rc.2 needs the v2 patch). `status` prints the
detected version; `apply` refuses a different version unless `--force` is passed.

DSH 0.2.2-rc.5 removed `spawn_teammate` entirely (teammates are now named
`subagent` entries), so the four target files no longer exist there. On such an
install `status` prints `状态: 不适用` and `selftest` prints `SKIP: ...` (both
exit 0, nothing is written); only `apply`/`revert` still require the target
files. The rc.1 behavior above is unchanged when the targets are present.

Usage:
    python3 patch.py status|apply|revert|selftest [--nm PATH] [--dsh-home PATH] [--force]
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MARK = "[team-permissions-patch]"

TOOL_FILE = "@deepseek-ai/dsh-experimental-tool-agent-team/lib/index.js"
TEAM_FILE = "@deepseek-ai/dsh-experimental-agent-team/lib/index.js"
ROSTER_FILE = "@deepseek-ai/dsh-experimental-agent-team/lib/types/roster.js"
SUB_FILE = "@deepseek-ai/dsh-subagent/lib/index.js"
TARGET_FILES = [TOOL_FILE, TEAM_FILE, ROSTER_FILE, SUB_FILE]

DSH_PACKAGE_JSON = "@deepseek-ai/dsh/package.json"
EXPECTED_DSH_VERSION = "0.2.2-rc.1"
PATCH_VERSION = "3"

SANDBOX_MODES = ["read-only", "workspace-write", "danger-full-access"]
TOOL_SCOPES = ["read-only", "full"]

# Tools a `tools: "read-only"` child must not execute. Implemented as a
# pre-execute guard (`childCtx.tools.guard`) instead of `tools.restrict`:
# restrict() rejects any name it does not find in the child view's inherited
# global set, which makes fixed allowlists fragile across presets (minimal
# removes read/write registrations). A deny guard only inspects the name at
# execution time, so missing/renamed tools simply never match. Team
# collaboration tools stay available (own scope) — that is how a read-only
# teammate reports back.
DENY_TOOLS = [
    "apply_patch",
    "bash",
    "edit",
    "subagent",
    "workflow",
    "write",
    # Other write/side-effect tools that may be present in a given profile.
    # A deny guard matches by name only, so unknown names are harmless here.
    "schedule_create",
    "schedule_edit",
    "job_kill",
    "diagram_apply",
    "generate_image",
    "generate_images",
    "edit_image",
    "oil_ui_image",
    "audio_asset",
    "motion_project",
    "motion_render",
    "motion_export",
    "motion_audio",
    "motion_audio_verify",
    "motion_sfx",
    "motion_task",
    "motion_sync",
    "motion_voice",
    "motion_assets",
    "motion_spec",
    "plugin_manager",
    "guizang_library_add",
]


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def die(message: str) -> "None":
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def require_node() -> str:
    node = shutil.which("node")
    if node is None:
        die("node 未找到；请先安装 Node.js（语法校验需要 node --check）。")
    return node


def syntax_check(node: str, path: Path, text: str) -> None:
    """Parse `text` as an ES module through a .mjs temp copy (independent of package.json)."""
    with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as fh:
        fh.write(text)
        tmp = Path(fh.name)
    try:
        result = subprocess.run([node, "--check", str(tmp)], capture_output=True, text=True)
    finally:
        tmp.unlink(missing_ok=True)
    if result.returncode != 0:
        raise RuntimeError(f"语法校验失败 {path}:\n{result.stderr.strip()}")


# --------------------------------------------------------------------------
# the three edits
# --------------------------------------------------------------------------

def patch_tool(text: str) -> str:
    """Add optional `sandbox`/`tools` params; forward `sandbox` and `toolFilter`."""
    anchor = "\t\t\toutput: jsonOutput(SPAWN_VALUE_SCHEMA),"
    if text.count(anchor) != 1:
        raise RuntimeError("spawn_teammate 的 output 锚点未唯一匹配")
    close = "\t\t\t},\n"
    pos = text.rindex(close, 0, text.index(anchor))
    if text[pos - 2:pos] != "}\n":
        raise RuntimeError("spawn_teammate 参数块结束位置异常")
    sandbox_enum = ", ".join(json.dumps(mode) for mode in SANDBOX_MODES)
    tools_enum = ", ".join(json.dumps(mode) for mode in TOOL_SCOPES)
    block = (
        ",\n"
        f"\t\t\t\t// {MARK} optional per-dialog sandbox scope\n"
        "\t\t\t\tsandbox: {\n"
        '\t\t\t\t\ttype: "string",\n'
        f"\t\t\t\t\tenum: [{sandbox_enum}],\n"
        '\t\t\t\t\tdescription: "Optional per-dialog sandbox scope: read-only blocks all writes, workspace-write limits writes to the workspace, danger-full-access is unrestricted. Defaults to inheriting the Lead session\'s scope."\n'
        "\t\t\t\t},\n"
        f"\t\t\t\t// {MARK} optional read-only execution guard (not a sandbox)\n"
        "\t\t\t\ttools: {\n"
        '\t\t\t\t\ttype: "string",\n'
        f"\t\t\t\t\tenum: [{tools_enum}],\n"
        '\t\t\t\t\tdescription: "Optional per-dialog tool surface: read-only denies write, edit, apply_patch, bash, subagent and workflow calls while keeping read/query and Team collaboration tools; full keeps the normal tool set. This is an execution guard, not a filesystem sandbox. Defaults to the normal tool set."\n'
        "\t\t\t\t}\n"
    )
    # Insert before the newline that follows the last parameter (context).
    text = text[:pos - 1] + block + text[pos:]

    ctx_line = '\t\t\t\tconst context = args.context ?? "fresh";'
    if text.count(ctx_line) != 1:
        raise RuntimeError("spawn_teammate execute 的 context 行未唯一匹配")
    text = text.replace(
        ctx_line,
        ctx_line
        + "\n"
        + f"\t\t\t\t// {MARK} fork inherits the parent context: explicit overrides are unsupported\n"
        + '\t\t\t\tif (context === "fork" && (args.sandbox !== void 0 || args.tools !== void 0)) {\n'
        + "\t\t\t\t\tconst err = new Error('UNSUPPORTED_CAPABILITY: context \"fork\" cannot override sandbox/tools; use context \"fresh\"');\n"
        + '\t\t\t\t\terr.code = "UNSUPPORTED_CAPABILITY";\n'
        + "\t\t\t\t\tthrow err;\n"
        + "\t\t\t\t}",
    )

    req_anchor = (
        "\t\t\t\t\tcontext,\n"
        '\t\t\t\t\tprovider: context === "fork" ? config.forkProvider : config.freshProvider,'
    )
    if text.count(req_anchor) != 1:
        raise RuntimeError("spawn_teammate execute 的 request 块未唯一匹配")
    deny = json.dumps(DENY_TOOLS)
    injected = (
        "\t\t\t\t\tcontext,\n"
        f"\t\t\t\t\t// {MARK} per-dialog sandbox scope and read-only guard\n"
        "\t\t\t\t\t...(args.sandbox === void 0 ? {} : { sandbox: args.sandbox }),\n"
        f"\t\t\t\t\t...(args.tools !== \"read-only\" ? {{}} : {{ toolFilter: {{ deny: {deny} }} }}),\n"
        '\t\t\t\t\tprovider: context === "fork" ? config.forkProvider : config.freshProvider,'
    )
    return text.replace(req_anchor, injected)


def _patch_activation_request(text: str, label: str) -> str:
    """Forward `request.sandbox` / `request.toolFilter` into startActivation."""
    pattern = re.compile(r"(?m)^([ \t]*)prompt: request\.prompt,\n([ \t]*)parent: root(,?)\n")
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise RuntimeError(f"{label} 的 startActivation request 块未唯一匹配（{len(matches)} 处）")
    m = matches[0]
    indent = m.group(1)
    injected = (
        f"{indent}prompt: request.prompt,\n"
        f"{indent}parent: root,\n"
        f"{indent}// {MARK} per-dialog sandbox scope / read-only guard\n"
        f"{indent}...(request.sandbox === void 0 ? {{}} : {{ sandbox: request.sandbox }}),\n"
        f"{indent}...(request.toolFilter === void 0 ? {{}} : {{ toolFilter: request.toolFilter }}),\n"
    )
    return text[:m.start()] + injected + text[m.end():]


def patch_team_index(text: str) -> str:
    return _patch_activation_request(text, TEAM_FILE)


def patch_roster(text: str) -> str:
    return _patch_activation_request(text, ROSTER_FILE)


def patch_subagent(text: str) -> str:
    """Honor a requested sandbox/toolFilter; install the read-only deny guard."""
    old_sig = "function captureDelegatedPolicyOverrides(parent) {"
    if text.count(old_sig) != 1:
        raise RuntimeError("captureDelegatedPolicyOverrides 函数签名未唯一匹配")
    text = text.replace(
        old_sig,
        f"function captureDelegatedPolicyOverrides(parent, request) {{ // {MARK}",
    )

    old = '\t\tsandboxMode: parent.ctx.get("sandboxPolicy")?.overrideOf(parent.session),'
    if text.count(old) != 1:
        raise RuntimeError("captureDelegatedPolicyOverrides 的 sandboxMode 行未唯一匹配")
    text = text.replace(
        old,
        '\t\tsandboxMode: request?.sandbox ?? parent.ctx.get("sandboxPolicy")?.overrideOf(parent.session),',
    )

    old = '\t\tpermissionPreset: preset === "auto" || preset === "danger-full-access" ? preset : void 0,'
    if text.count(old) != 1:
        raise RuntimeError("captureDelegatedPolicyOverrides 的 permissionPreset 行未唯一匹配")
    text = text.replace(
        old,
        '\t\tpermissionPreset: request?.sandbox !== void 0 ? void 0 : (preset === "auto" || preset === "danger-full-access" ? preset : void 0),',
    )

    old = "const delegatedPolicies = captureDelegatedPolicyOverrides(parent);"
    if text.count(old) != 1:
        raise RuntimeError("captureDelegatedPolicyOverrides 调用点未唯一匹配")
    text = text.replace(
        old,
        f"const delegatedPolicies = captureDelegatedPolicyOverrides(parent, request); // {MARK}",
    )

    old = '\t\t\t...agentReasoningEffort !== void 0 ? { agentReasoningEffort } : {}\n\t\t});'
    if text.count(old) != 1:
        raise RuntimeError("snapshotSubagentDescriptor 调用块未唯一匹配")
    text = text.replace(
        old,
        '\t\t\t...agentReasoningEffort !== void 0 ? { agentReasoningEffort } : {},\n'
        "\t\t\t...request.toolFilter !== void 0 ? { toolFilter: request.toolFilter } : {}\n"
        "\t\t});",
    )

    old = "composition: { agentPreset: request.agentPreset },"
    if text.count(old) != 1:
        raise RuntimeError("composition.agentPreset 行未唯一匹配")
    text = text.replace(
        old,
        "composition: { agentPreset: request.agentPreset, toolFilter: request.toolFilter },",
    )

    old = "\tif (composition.toolFilter !== void 0) childCtx.tools.restrict(composition.toolFilter);"
    if text.count(old) != 1:
        raise RuntimeError("applyChildOverrides 的 toolFilter 行未唯一匹配")
    text = text.replace(
        old,
        "\tif (composition.toolFilter !== void 0) childCtx.tools.guard((exec) => {\n"
        "\t\tconst deny = composition.toolFilter?.deny;\n"
        '\t\treturn deny !== void 0 && deny.includes(exec.name) ? "read-only subagent: tool blocked by team-permissions" : void 0;\n'
        "\t});",
    )
    return text


PATCHERS = {
    TOOL_FILE: patch_tool,
    TEAM_FILE: patch_team_index,
    ROSTER_FILE: patch_roster,
    SUB_FILE: patch_subagent,
}

# Needles every patched output must contain (selftest guard against a patcher
# that silently stops injecting one of the two new behaviors).
EXPECTED_MARKERS = {
    TOOL_FILE: [
        "sandbox: {",
        "tools: {",
        "args.sandbox",
        "toolFilter: { deny:",
        'context "fork" cannot override',
    ],
    TEAM_FILE: [
        "...(request.sandbox === void 0",
        "...(request.toolFilter === void 0",
    ],
    ROSTER_FILE: [
        "...(request.sandbox === void 0",
        "...(request.toolFilter === void 0",
    ],
    SUB_FILE: [
        "(parent, request) {",
        "request?.sandbox ??",
        "toolFilter: request.toolFilter",
        "tools.guard((exec)",
        "read-only subagent: tool blocked",
    ],
}


# --------------------------------------------------------------------------
# discovery / backups
# --------------------------------------------------------------------------

def detect_node_modules(explicit: str | None, require_targets: bool = True) -> Path:
    """Locate the DSH node_modules.

    `require_targets=False` is for read-only commands (`status`/`selftest`) that
    must still report something on a DSH release without the rc.1 teammate
    files (0.2.2-rc.5 removed `spawn_teammate`); `apply`/`revert` keep requiring
    every target file so they can never write into an unexpected install.
    """
    if explicit:
        nm = Path(explicit).expanduser().resolve()
    elif os.environ.get("DSH_NM"):
        nm = Path(os.environ["DSH_NM"]).expanduser().resolve()
    else:
        dsh = shutil.which("dsh")
        nm = None
        if dsh is not None:
            for parent in [Path(dsh).resolve()] + list(Path(dsh).resolve().parents):
                if parent.name == "node_modules":
                    nm = parent
                    break
        if nm is None:
            # dsh 常是 ~/.dsh/bin/dsh 包装器（exec $DSH_HOME/runtime/current/dsh），
            # 其路径上没有 node_modules；回退到 runtime/current 并用目标文件校验。
            home = Path(os.environ.get("DSH_HOME") or "~/.dsh").expanduser()
            cand = home / "runtime" / "current" / "node_modules"
            if cand.is_dir() and (not require_targets or all((cand / rel).is_file() for rel in TARGET_FILES)):
                nm = cand.resolve()
        if nm is None:
            die(
                "无法从 dsh 命令推断 node_modules。\n"
                "  可用 --nm 指定，或设 DSH_HOME 指向包含 runtime/current 的目录（默认 ~/.dsh）。\n"
                '  例：--nm "$DSH_HOME/runtime/current/node_modules"'
            )
    if not nm.is_dir():
        die(f"--nm 不是目录：{nm}")
    if not require_targets:
        return nm
    missing = [rel for rel in TARGET_FILES if not (nm / rel).is_file()]
    if missing:
        die(
            f"{nm} 下缺少目标文件（预期 DSH 0.2.2-rc.1 安装）: {', '.join(missing)}\n"
            "请确认 dsh 版本与安装位置，或用 --nm 指向正确的 node_modules；"
            "也可设 DSH_HOME 让脚本回退查找 runtime/current/node_modules。"
        )
    return nm


def read_dsh_version(nm: Path) -> str | None:
    """Read the DSH package version, or None when it cannot be determined."""
    path = nm / DSH_PACKAGE_JSON
    if not path.is_file():
        return None
    try:
        data = json.loads(read(path))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    version = data.get("version")
    return version if isinstance(version, str) and version else None


def dsh_home(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    return Path(os.environ.get("DSH_HOME") or "~/.dsh").expanduser().resolve()


def backup_root(home: Path) -> Path:
    return home / "patches" / "team-permissions"


def backup_dir(home: Path) -> Path:
    root = backup_root(home)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = root / f"backup-{stamp}"
    i = 0
    while candidate.exists():
        i += 1
        candidate = root / f"backup-{stamp}-{i}"
    candidate.mkdir(parents=True)
    return candidate


def manifests(home: Path) -> list[Path]:
    """Backup manifests, newest first."""
    root = backup_root(home)
    if not root.is_dir():
        return []
    found = [path for path in root.glob("backup-*/manifest.json") if path.is_file()]
    found.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return found


def load_manifest(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def latest_manifest(home: Path) -> Path | None:
    found = manifests(home)
    return found[0] if found else None


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------

def status(nm: Path, home: Path) -> int:
    print(f"DSH node_modules: {nm}")
    version = read_dsh_version(nm)
    if version is None:
        print(f"DSH 版本: 未知（未找到 {DSH_PACKAGE_JSON}）")
    elif version == EXPECTED_DSH_VERSION:
        print(f"DSH 版本: {version}（匹配本补丁目标版本 {EXPECTED_DSH_VERSION}）")
    else:
        print(f"DSH 版本: {version}（不匹配：本补丁只针对 {EXPECTED_DSH_VERSION}，apply 会拒绝，除非 --force）")

    missing = [rel for rel in TARGET_FILES if not (nm / rel).is_file()]
    if missing:
        # rc.5 起 spawn_teammate 已移除，本补丁没有可改的目标；正常状态，不是错误。
        print("状态: 不适用（本补丁仅针对 DSH 0.2.2-rc.1；rc.5 已移除 spawn_teammate）")
        print(f"  缺少目标文件: {', '.join(missing)}")
        return 0

    patched = 0
    for rel in TARGET_FILES:
        path = nm / rel
        text = read(path)
        has = MARK in text
        patched += has
        print(f"  {'PATCHED  ' if has else 'unpatched'}  {rel}")
    if patched == len(TARGET_FILES):
        print("状态: 已应用（重启 DSH 后生效）")
    elif patched == 0:
        print("状态: 未应用（原生行为）")
    else:
        print("状态: 部分应用（异常，建议 revert 后重跑 apply）")

    manifest_path = latest_manifest(home)
    if manifest_path is not None:
        manifest = load_manifest(manifest_path) or {}
        applied_version = manifest.get("version")
        detail = f"最近备份清单: {manifest_path}（补丁 v{applied_version if applied_version is not None else '?'}"
        if manifest.get("appliedAt"):
            detail += f"，applied {manifest['appliedAt']}"
        if manifest.get("revertedAt"):
            detail += f"，已于 {manifest['revertedAt']} 回滚"
        if manifest.get("dshVersion"):
            detail += f"，dsh {manifest['dshVersion']}"
        detail += "）"
        print(detail)
        if patched == len(TARGET_FILES) and not manifest.get("revertedAt"):
            if applied_version is not None and str(applied_version) != PATCH_VERSION:
                print(f"提示: 已应用的是 v{applied_version}，本脚本是 v{PATCH_VERSION}；升级方式：先 revert 再 apply。")
    return 0


def apply_patch(nm: Path, home: Path, force: bool) -> int:
    version = read_dsh_version(nm)
    if version is None:
        print(f"警告: 未找到 {DSH_PACKAGE_JSON}，无法确认 DSH 版本；按未知版本继续。", file=sys.stderr)
    elif version != EXPECTED_DSH_VERSION and not force:
        print(f"ERROR: 当前 DSH 版本 {version} 与本补丁目标版本 {EXPECTED_DSH_VERSION} 不一致。", file=sys.stderr)
        print("本补丁按该版本的文件内容与布局编写；在其他版本上断言可能失败（失败会自动整体回滚，不会写坏文件）。", file=sys.stderr)
        print("确认仍要在当前版本上尝试，请加 --force：python3 patch.py apply --force", file=sys.stderr)
        return 1

    patched_now = []
    already = []
    for rel in TARGET_FILES:
        path = nm / rel
        text = read(path)
        if MARK in text:
            already.append(rel)
        else:
            patched_now.append(rel)

    if not patched_now:
        print("已应用过，无改动（幂等）。重启 DSH 后生效。")
        manifest_path = latest_manifest(home)
        if manifest_path is not None:
            manifest = load_manifest(manifest_path) or {}
            applied_version = manifest.get("version")
            if applied_version is not None and str(applied_version) != PATCH_VERSION:
                die(
                    f"检测到旧版补丁 v{applied_version} 正在生效（清单: {manifest_path}）。"
                    "请先用旧版脚本 revert，再运行本脚本 apply（0 文件被改）。"
                )
        return 0
    if already:
        print(
            "ERROR: 部分文件已打补丁、部分未打（状态不一致）。请先 `revert` 回到原始文件，再重新 `apply`。",
            file=sys.stderr,
        )
        return 1

    # A legacy v1/v2 manifest may still sit in the backup root after its revert;
    # that is fine. An unknown version means we cannot reason about its backup
    # layout, so refuse before writing anything.
    manifest_path = latest_manifest(home)
    old_manifest = load_manifest(manifest_path) if manifest_path is not None else None
    if old_manifest is not None:
        old_version = str(old_manifest.get("version", "?"))
        if old_version not in {"1", "2", "3"}:
            die(f"无法识别的备份清单版本 v{old_version}: {manifest_path}；拒绝写前继续（0 文件被改）。")
        if old_version in {"1", "2"} and not old_manifest.get("revertedAt"):
            recorded_nm = old_manifest.get("nodeModules")
            if isinstance(recorded_nm, str) and recorded_nm == str(nm):
                die(
                    f"检测到未回滚的旧版 v{old_version} 备份清单（{manifest_path}）；"
                    "请先用旧版脚本 revert 撤销，再运行本脚本 apply（0 文件被改）。"
                )
            print(f"提示: 最近清单是旧版 v{old_version}（{recorded_nm or '未知安装'}），与当前安装不同；按新安装继续。")

    node = require_node()
    bdir = backup_dir(home)
    manifest = {
        "version": PATCH_VERSION,
        "dshVersion": version,
        "appliedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "nodeModules": str(nm),
        "files": [],
    }

    try:
        for rel in patched_now:
            path = nm / rel
            before = sha256(path)
            backup = bdir / rel.replace("/", "__")
            shutil.copy2(path, backup)
            new_text = PATCHERS[rel](read(path))
            syntax_check(node, path, new_text)  # validate before writing
            write(path, new_text)
            manifest["files"].append({
                "rel": rel,
                "backup": str(backup),
                "sha256Before": before,
                "sha256After": sha256(path),
            })
            print(f"  patched  {rel}")
    except Exception as exc:  # noqa: BLE001 - always restore on any failure
        print(f"打补丁失败，正在回滚: {exc}", file=sys.stderr)
        for entry in manifest["files"]:
            path = nm / entry["rel"]
            shutil.copy2(Path(entry["backup"]), path)
        print("已回滚到原始文件。", file=sys.stderr)
        return 1

    for rel in already:
        print(f"  skip     {rel}（已有标记）")

    (bdir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"\n完成。备份与清单: {bdir}")
    print("注意: 当前 DSH 进程已加载旧模块，必须完整重启 DSH 才会生效。")
    print("回滚: python3 patch.py revert")
    return 0


def revert(nm: Path, home: Path) -> int:
    manifest_path = latest_manifest(home)
    if manifest_path is None:
        die("没有找到补丁备份清单；无需回滚。")
    manifest = load_manifest(manifest_path)
    if manifest is None:
        die(f"备份清单无法解析: {manifest_path}")
    print(f"使用备份清单: {manifest_path}（补丁 v{manifest.get('version', '?')}）")
    if manifest.get("revertedAt"):
        print(f"最新备份已回滚过（{manifest['revertedAt']}），不重复操作。")
        return 0

    # Refuse to restore bytes from another DSH installation: tarring a backup
    # over a different node_modules would silently downgrade that install.
    recorded_nm = manifest.get("nodeModules")
    if not isinstance(recorded_nm, str) or recorded_nm != str(nm):
        die(
            f"备份清单记录的目标安装为 {recorded_nm or '未知'}，当前 --nm 是 {nm}；"
            "拒绝回滚（0 文件被改）。请用 --nm 指向清单对应的安装。"
        )

    # Preflight every entry before copying a single file, so a missing or
    # tampered backup cannot leave the install half-reverted.
    version = str(manifest.get("version", "?"))
    if version not in {"1", "2", "3"}:
        die(f"无法识别的备份清单版本 v{version}: {manifest_path}；拒绝回滚（0 文件被改）。")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        die(f"备份清单没有 files 列表: {manifest_path}；拒绝回滚（0 文件被改）。")
    problems: list[str] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            problems.append(f"files[{index}] 不是对象")
            continue
        rel = entry.get("rel")
        backup = entry.get("backup")
        expected = entry.get("sha256Before")
        if rel not in TARGET_FILES:
            problems.append(f"files[{index}].rel 未知: {rel!r}")
            continue
        if not isinstance(backup, str):
            problems.append(f"{rel}: 缺少 backup 路径")
            continue
        backup_path = Path(backup)
        if not backup_path.is_file():
            problems.append(f"{rel}: 备份缺失 {backup}")
            continue
        if version in {"2", "3"} and not isinstance(expected, str):
            problems.append(f"{rel}: 清单缺少 sha256Before")
            continue
        if isinstance(expected, str) and sha256(backup_path) != expected:
            problems.append(f"{rel}: 备份哈希不符（备份被改动）")
    if problems:
        die("回滚预检失败，0 文件被改:\n  - " + "\n  - ".join(problems))

    for entry in entries:
        target = nm / entry["rel"]
        backup = Path(entry["backup"])
        shutil.copy2(backup, target)
        current = sha256(target)
        expected = entry.get("sha256Before")
        if isinstance(expected, str) and current != expected:
            die(f"回滚后校验失败 {entry['rel']}: {current} != {expected}")
        if not isinstance(expected, str):
            print(f"  WARN     {entry['rel']}: v1 清单无 sha256Before，已复制备份但未做哈希校验")
        print(f"  restored {entry['rel']}")
    manifest["revertedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n已回滚（清单: {manifest_path}）。重启 DSH 后恢复原生行为。")
    return 0


# --------------------------------------------------------------------------
# selftest: prove the edits + syntax + restore round-trip on a temp copy
# --------------------------------------------------------------------------

def original_sources(nm: Path, home: Path) -> tuple[dict[str, Path], list[str], list[str], dict[str, Path]]:
    """Pick the pre-patch bytes for every target file.

    Preference order per file: the latest verified backup original from a
    manifest (a patched install cannot supply its own originals), then the
    current file when it is unpatched. A patched file with no verified backup is
    reported as unresolvable instead of being tested against itself.
    """
    backed_up: dict[str, Path] = {}
    source_manifests: dict[str, Path] = {}
    for manifest_path in manifests(home):
        manifest = load_manifest(manifest_path)
        if manifest is None:
            continue
        for entry in manifest.get("files", []) or []:
            if not isinstance(entry, dict):
                continue
            rel = entry.get("rel")
            backup = entry.get("backup")
            expected = entry.get("sha256Before")
            if rel not in TARGET_FILES or rel in backed_up or not isinstance(backup, str):
                continue
            backup_path = Path(backup)
            if not backup_path.is_file():
                continue
            if isinstance(expected, str) and sha256(backup_path) != expected:
                continue  # tampered/mismatched backup: never test against it
            backed_up[rel] = backup_path
            source_manifests[rel] = manifest_path

    sources: dict[str, Path] = {}
    used_backup: list[str] = []
    unresolved: list[str] = []
    for rel in TARGET_FILES:
        current = nm / rel
        # An unpatched current file is authoritative. Old backups may belong to
        # a different DSH installation (e.g. the npx cache) and must not be
        # tested against the current runtime's anchors.
        if MARK not in read(current):
            sources[rel] = current
        elif rel in backed_up:
            sources[rel] = backed_up[rel]
            used_backup.append(rel)
        else:
            unresolved.append(rel)
    return sources, used_backup, unresolved, source_manifests


def selftest(nm: Path, home: Path) -> int:
    missing = [rel for rel in TARGET_FILES if not (nm / rel).is_file()]
    if missing:
        # 与 status 一致：rc.5 没有 spawn_teammate，补丁无从应用，自测按 SKIP 通过。
        print("SKIP: 当前 DSH 不含 team-permissions 目标文件（仅 0.2.2-rc.1）")
        for rel in missing:
            print(f"  - {rel}")
        return 0

    node = require_node()
    sources, used_backup, unresolved, source_manifests = original_sources(nm, home)

    if unresolved:
        print("SELFTEST FAILED")
        for rel in unresolved:
            print(f"  - {rel}: 已打补丁但没有可验证的备份原件，无法确定原始内容")
        print("  请先 `revert`（备份可用时）或重新安装 DSH 后再测。")
        return 1

    if used_backup:
        shown = sorted({str(path) for path in source_manifests.values()})
        print(f"selftest 输入: 使用备份原件 {len(used_backup)}/{len(TARGET_FILES)}（备份清单: {', '.join(shown)}）")
        for manifest_path in {path for path in source_manifests.values()}:
            manifest = load_manifest(manifest_path) or {}
            recorded = manifest.get("nodeModules")
            if isinstance(recorded, str) and recorded != str(nm):
                print(f"警告: 备份记录的目标安装为 {recorded}，当前 --nm 是 {nm}；若失败请对原安装重跑 selftest。")
    else:
        print("selftest 输入: 当前安装文件（无可用备份；按未打补丁的原始文件处理）")

    with tempfile.TemporaryDirectory(prefix="team-permissions-selftest-") as tmp:
        tmp_nm = Path(tmp) / "node_modules"
        for rel in TARGET_FILES:
            dst = tmp_nm / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sources[rel], dst)
            pkg_json = nm / rel
            pkg_json = pkg_json.parents[1] / "package.json"  # <nm>/@deepseek-ai/<pkg>/package.json
            if pkg_json.is_file():
                shutil.copy2(pkg_json, dst.parents[1] / "package.json")

        before = {rel: sha256(tmp_nm / rel) for rel in TARGET_FILES}
        failures = []

        for rel in TARGET_FILES:
            try:
                new_text = PATCHERS[rel](read(tmp_nm / rel))
                syntax_check(node, tmp_nm / rel, new_text)
                write(tmp_nm / rel, new_text)
                patched_text = read(tmp_nm / rel)
                if MARK not in patched_text:
                    failures.append(f"{rel}: 标记缺失")
                    continue
                for needle in EXPECTED_MARKERS[rel]:
                    if needle not in patched_text:
                        failures.append(f"{rel}: 补丁输出缺少预期片段 {needle!r}")
            except Exception as exc:  # noqa: BLE001
                failures.append(f"{rel}: {exc}")

        for rel in TARGET_FILES:
            shutil.copy2(sources[rel], tmp_nm / rel)  # restore from the selected originals
            if sha256(tmp_nm / rel) != before[rel]:
                failures.append(f"{rel}: 回滚后哈希不一致")

        # negative 1: DSH_HOME="" must fall back to ~/.dsh, not a literal ""
        saved_home = os.environ.get("DSH_HOME")
        os.environ["DSH_HOME"] = ""
        try:
            if dsh_home(None) != Path("~/.dsh").expanduser().resolve():
                failures.append('负例: DSH_HOME="" 未回退到 ~/.dsh')
        finally:
            if saved_home is None:
                os.environ.pop("DSH_HOME", None)
            else:
                os.environ["DSH_HOME"] = saved_home

        # negative 2: a manifest for another installation must refuse before
        # touching a single file.
        bad_home = Path(tmp) / "home-mismatch"
        bad_manifest = bad_home / "patches" / "team-permissions" / "backup-bad" / "manifest.json"
        bad_manifest.parent.mkdir(parents=True)
        bad_manifest.write_text(
            json.dumps({"version": "3", "nodeModules": "/other/node_modules", "files": []}),
            encoding="utf-8",
        )
        before_neg = {rel: sha256(tmp_nm / rel) for rel in TARGET_FILES}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                neg_rc = revert(tmp_nm, bad_home)
            except SystemExit as exc:
                neg_rc = int(exc.code or 1)
        if neg_rc == 0:
            failures.append("负例: nodeModules 不符时 revert 未拒绝")
        if {rel: sha256(tmp_nm / rel) for rel in TARGET_FILES} != before_neg:
            failures.append("负例: nodeModules 不符时文件被改动")

        if failures:
            print("SELFTEST FAILED")
            for item in failures:
                print(f"  - {item}")
            return 1
        print("SELFTEST PASS: 4 个文件补丁可应用、语法通过、可完整回滚。")
        print(f"（基于真实安装: {nm}；原始文件来源: {'备份原件' if used_backup else '当前未打补丁文件'}）")
        return 0


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="team-permissions patch for DSH Agent Teams")
    parser.add_argument("command", choices=["status", "apply", "revert", "selftest"])
    parser.add_argument("--nm", help="DSH node_modules 目录（默认从 `dsh` 命令推断，或读 DSH_NM）")
    parser.add_argument("--dsh-home", help="DSH_HOME（备份位置，默认 ~/.dsh）")
    parser.add_argument("--force", action="store_true", help="apply 时允许 DSH 版本不匹配（默认拒绝）")
    args = parser.parse_args(argv)

    nm = detect_node_modules(args.nm, require_targets=args.command in {"apply", "revert"})
    home = dsh_home(args.dsh_home)
    if args.command == "status":
        return status(nm, home)
    if args.command == "apply":
        return apply_patch(nm, home, args.force)
    if args.command == "revert":
        return revert(nm, home)
    return selftest(nm, home)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
