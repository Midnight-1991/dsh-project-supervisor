# Security Policy

This is a **stable (v1.2.1)** project. Please review the code yourself before using
it in security-critical environments.

## Reporting a vulnerability

Please report security issues **privately** via GitHub Security Advisories
("Security" tab → "Report a vulnerability"). Do not open a public issue for
vulnerabilities.

We aim to acknowledge reports within 7 days. This project is maintained by
volunteers, so timelines may vary.

## Scope notes

- The plugin host half exposes five same-origin endpoints under
  `/plugins/dsh-project-supervisor/`: `config` (read/write supervisor config),
  `models` (read-only model list), `auto-work` (read-only queue view),
  `team-board` (read-only team/task board) and `install` (controlled kit install).
  Config writes are validated under `os.homedir()`, request bodies are capped at
  8 KB, and handler errors are converted to JSON responses instead of being
  thrown into the DSH process.
- `install` is the only endpoint that writes kit files. It accepts only `{cwd}`,
  requires the target to be an existing directory inside the user home, runs a
  fixed installer with `--with-research --with-setup` (no `--force`) through
  `spawn(..., { shell: false })`, kills it after 120 s, and looks up the kit only
  from trusted plugin-adjacent paths (or `DSH_SUPERVISOR_KIT`).
- The client half writes only local UI state and the same config endpoint; it does
  not send data to third parties.
- The supervisor kit installers write only inside the target workspace/profile
  directories (dry-run available).
