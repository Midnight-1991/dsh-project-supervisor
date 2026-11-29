#!/usr/bin/env node
/**
 * rc5-smoke: boot the supervisor plugin inside a REAL DSH 0.2.2-rc.5 process.
 *
 * Unlike smoke.mjs / host-smoke.mjs (fake contexts), this spawns the rc.5
 * `dsh web` binary against a throwaway DSH_HOME, loads the plugin through the
 * real profile/bundle/client pipeline, and hits its four HTTP routes plus the
 * served client bundle.
 *
 * Usage:
 *   node scripts/rc5-smoke.mjs --nm <path>   # path to an rc.5 node_modules
 *   DSH_RC5_NM=<path> node scripts/rc5-smoke.mjs
 *   node scripts/rc5-smoke.mjs --nm <path> --require
 *
 *   <path> must contain @deepseek-ai/dsh/lib/bin.js and be DSH 0.2.2-rc.5.
 *   Without a usable --nm/DSH_RC5_NM the script prints SKIP and exits 0
 *   (CI friendly); with --require it exits 1 instead.
 *
 * Cleanup: only the child PID it spawned is signalled (never pgrep); the
 * temporary DSH_HOME is removed in finally.
 */
import { spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const pluginDir = path.resolve(here, '..');
// Cold boot of the rc.5 host measures ~33-37s on the dev machine (baseline
// without this plugin is the same), so 30s is too tight; allow 60s.
const READY_TIMEOUT_MS = 60_000;
const FETCH_TIMEOUT_MS = 10_000;
const SKIP_MESSAGE = 'DSH_RC5_NM not set / not a DSH 0.2.2-rc.5 install';

function parseArgs(argv) {
  const options = { nm: '', require: false, help: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--nm') {
      options.nm = argv[i + 1] || '';
      i += 1;
    } else if (arg === '--require') {
      options.require = true;
    } else if (arg === '--help' || arg === '-h') {
      options.help = true;
    } else {
      console.error(`rc5-smoke: unknown argument: ${arg}`);
      console.error(usage());
      process.exit(2);
    }
  }
  return options;
}

function usage() {
  return [
    'Usage: node scripts/rc5-smoke.mjs --nm <path> [--require]',
    '       DSH_RC5_NM=<path> node scripts/rc5-smoke.mjs [--require]',
    '',
    '  --nm <path>   node_modules of a DSH 0.2.2-rc.5 install (must contain @deepseek-ai/dsh/lib/bin.js)',
    '  --require     exit 1 instead of SKIP when the rc.5 install is missing',
  ].join('\n');
}

function stripAnsi(text) {
  return text.replace(/\u001b\[[0-9;]*m/g, '');
}

function check(condition, label, detail) {
  if (!condition) {
    const error = new Error(label + (detail ? ` — ${detail}` : ''));
    error.label = label;
    throw error;
  }
  checks += 1;
  console.log(`PASS rc5-smoke: ${label}`);
}

let checks = 0;

async function fetchOk(url, init) {
  const response = await fetch(url, { signal: AbortSignal.timeout(FETCH_TIMEOUT_MS), ...init });
  return response;
}

async function fetchJson(url) {
  const response = await fetchOk(url);
  const text = await response.text();
  let json = null;
  try {
    json = JSON.parse(text);
  } catch {
    json = null;
  }
  return { response, text, json };
}

function profilePackageJson() {
  return {
    name: 'rc5-smoke-profile',
    private: true,
    dependencies: { 'dsh-project-supervisor': `link:${pluginDir}` },
    dsh: {
      profile: {
        bundles: ['@deepseek-ai/dsh-base', '@deepseek-ai/dsh-web-app', 'dsh-project-supervisor'],
      },
    },
  };
}

function linkDir(target, linkPath) {
  mkdirSync(path.dirname(linkPath), { recursive: true });
  symlinkSync(target, linkPath, process.platform === 'win32' ? 'junction' : 'dir');
}

function waitForExit(child, timeoutMs) {
  return new Promise((resolve) => {
    if (child.exitCode !== null || child.signalCode !== null) {
      resolve(true);
      return;
    }
    const timer = setTimeout(() => resolve(false), timeoutMs);
    child.once('exit', () => {
      clearTimeout(timer);
      resolve(true);
    });
  });
}

function parseServerUrl(text) {
  const match = stripAnsi(text).match(/https?:\/\/(?:127\.0\.0\.1|localhost|\[::1\]):\d+\/?\?token=[^\s"'<>]+/);
  return match ? match[0] : null;
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  if (options.help) {
    console.log(usage());
    return 0;
  }

  const nmRaw = options.nm || process.env.DSH_RC5_NM || '';
  const nmInput = nmRaw ? path.resolve(nmRaw) : '';
  // Accept either the node_modules directory itself or an install root that
  // contains node_modules (the staging layout `.dsh/compat-rc5/nm` is the latter).
  const nm = nmInput
    ? (existsSync(path.join(nmInput, '@deepseek-ai', 'dsh', 'lib', 'bin.js'))
      ? nmInput
      : path.join(nmInput, 'node_modules'))
    : '';
  const binPath = nm ? path.join(nm, '@deepseek-ai', 'dsh', 'lib', 'bin.js') : '';
  let version = '';
  if (nm && existsSync(binPath)) {
    try {
      version = String(JSON.parse(readFileSync(path.join(nm, '@deepseek-ai', 'dsh', 'package.json'), 'utf8')).version || '');
    } catch {
      version = '';
    }
  }
  const usable = Boolean(nm) && existsSync(binPath) && version === '0.2.2-rc.5';
  if (!usable) {
    console.log(`SKIP rc5-smoke: ${SKIP_MESSAGE}${nm ? ` (resolved: ${nm}, version: ${version || 'unknown'})` : ''}`);
    if (options.require) {
      console.error(`FAIL rc5-smoke: ${SKIP_MESSAGE} (--require)`);
      return 1;
    }
    return 0;
  }

  const tmpRoot = mkdtempSync(path.join(tmpdir(), 'rc5-smoke-'));
  const dshHome = path.join(tmpRoot, '.dsh');
  const profileDir = path.join(dshHome, 'profiles', 'web');
  const workspace = path.join(tmpRoot, 'ws');
  const childEnv = {
    ...process.env,
    DSH_HOME: dshHome,
    // The plugin only accepts cwd inside the (real) home tree. Point the
    // child's home at the throwaway root so the isolated workspace qualifies.
    HOME: tmpRoot,
    USERPROFILE: tmpRoot,
    NO_COLOR: '1',
    FORCE_COLOR: '0',
  };

  mkdirSync(workspace, { recursive: true });
  mkdirSync(profileDir, { recursive: true });
  writeFileSync(path.join(profileDir, 'package.json'), `${JSON.stringify(profilePackageJson(), null, 2)}\n`);
  writeFileSync(path.join(profileDir, 'cordis.patch.yml'), '[]\n');
  linkDir(path.join(nm, '@deepseek-ai'), path.join(profileDir, 'node_modules', '@deepseek-ai'));
  linkDir(pluginDir, path.join(profileDir, 'node_modules', 'dsh-project-supervisor'));

  let child = null;
  let stdout = '';
  let stderr = '';
  try {
    console.log(`INFO rc5-smoke: nm=${nm} (dsh ${version})`);
    console.log(`INFO rc5-smoke: temp dir ${tmpRoot}`);

    child = spawn(process.execPath, [binPath, '--profile', 'web', '--no-open', '--port', '0'], {
      cwd: workspace,
      env: childEnv,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    child.stdout.setEncoding('utf8');
    child.stderr.setEncoding('utf8');
    child.stdout.on('data', (chunk) => { stdout += chunk; });
    child.stderr.on('data', (chunk) => { stderr += chunk; });

    const deadline = Date.now() + READY_TIMEOUT_MS;
    let url = null;
    let exited = false;
    child.once('exit', () => { exited = true; });
    while (Date.now() < deadline && !url && !exited) {
      url = parseServerUrl(stdout) || parseServerUrl(stderr);
      if (!url) await new Promise((resolve) => setTimeout(resolve, 100));
    }
    check(Boolean(url) && !exited, 'server ready', exited ? 'child exited before printing URL' : `no URL within ${READY_TIMEOUT_MS}ms`);

    const parsed = new URL(url);
    const origin = parsed.origin;
    const token = parsed.searchParams.get('token') || '';
    const encodedWs = encodeURIComponent(workspace);
    const route = (name, query) => `${origin}/plugins/dsh-project-supervisor/${name}?${query}`;

    const config = await fetchJson(route('config', `cwd=${encodedWs}`));
    check(config.response.status === 200 && config.json && config.json.ok === true, 'config 200 + ok', `status=${config.response.status}`);

    const models = await fetchJson(route('models', `cwd=${encodedWs}`));
    check(models.response.status === 200, 'models 200', `status=${models.response.status}`);

    const autoWork = await fetchJson(route('auto-work', `cwd=${encodedWs}`));
    check(autoWork.response.status === 200, 'auto-work 200', `status=${autoWork.response.status}`);

    const board = await fetchJson(route('team-board', `cwd=${encodedWs}&session=none`));
    check(board.response.status === 200, 'team-board 200 (session=none)', `status=${board.response.status}`);

    const boardMissing = await fetchJson(route('team-board', `cwd=${encodedWs}`));
    check(boardMissing.response.status === 400, 'team-board 400 without session', `status=${boardMissing.response.status}`);

    // The launch token is exchanged on `/?token=…` for a 303 + Set-Cookie;
    // follow it manually because fetch has no cookie jar across redirects.
    const exchange = await fetchOk(`${origin}/?token=${encodeURIComponent(token)}`, { redirect: 'manual' });
    const setCookies = typeof exchange.headers.getSetCookie === 'function' ? exchange.headers.getSetCookie() : [];
    const cookieHeader = setCookies.map((cookie) => cookie.split(';')[0]).join('; ');
    const indexUrl = exchange.status === 303
      ? new URL(exchange.headers.get('location') || '/', `${origin}/`).href
      : `${origin}/`;
    const indexResponse = await fetchOk(indexUrl, cookieHeader ? { headers: { cookie: cookieHeader } } : undefined);
    const indexHtml = await indexResponse.text();
    check(indexResponse.status === 200, 'index 200', `status=${indexResponse.status} (token exchange ${exchange.status})`);
    const marker = 'dsh-project-supervisor/client.js';
    check(indexHtml.includes(marker), 'index references client bundle', `missing ${marker}`);

    const moduleMatch = indexHtml.match(/[^"'\s<>]*dsh-project-supervisor\/client\.js[^"'\s<>]*/);
    check(Boolean(moduleMatch), 'client bundle URL parsed', 'no module URL in index HTML');
    const moduleUrl = new URL(moduleMatch[0].replace(/&amp;/g, '&'), `${origin}/`);
    if (moduleUrl.protocol !== 'http:' && moduleUrl.protocol !== 'https:') {
      check(false, 'client bundle URL resolved', `unexpected protocol ${moduleUrl.protocol}`);
    }
    const bundleResponse = await fetchOk(moduleUrl.href, cookieHeader ? { headers: { cookie: cookieHeader } } : undefined);
    const bundleBody = Buffer.from(await bundleResponse.arrayBuffer());
    const contentType = String(bundleResponse.headers.get('content-type') || '');
    check(bundleResponse.status === 200, 'client bundle 200', `status=${bundleResponse.status}`);
    check(/javascript/i.test(contentType), 'client bundle is javascript', `content-type=${contentType || 'none'}`);
    check(bundleBody.length > 1000, 'client bundle > 1000 bytes', `bytes=${bundleBody.length}`);

    const pluginError = stripAnsi(stderr)
      .split('\n')
      .find((line) => /dsh-project-supervisor/i.test(line) && /cannot find|failed to import|error|Error:/i.test(line));
    check(!pluginError, 'no plugin import error on stderr', pluginError ? pluginError.trim() : '');

    console.log(`PASS rc5-smoke: ${checks} checks`);
    return 0;
  } catch (error) {
    console.error(`FAIL rc5-smoke: ${error.message}`);
    const tail = stripAnsi(`${stdout}${stderr}`).trim().split('\n').slice(-8).join('\n');
    if (tail) console.error(`INFO rc5-smoke: output tail\n${tail}`);
    console.error(`INFO rc5-smoke: temp dir ${tmpRoot} (removed on exit)`);
    return 1;
  } finally {
    if (child && child.exitCode === null && child.signalCode === null) {
      child.kill('SIGTERM');
      const exitedCleanly = await waitForExit(child, 5000);
      if (!exitedCleanly) child.kill('SIGKILL');
    }
    rmSync(tmpRoot, { recursive: true, force: true });
  }
}

const code = await main();
process.exitCode = code;
