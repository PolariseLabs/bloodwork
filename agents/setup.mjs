// Explicit setup only. npm installation itself never changes agent preferences.
import { createHash, randomUUID } from 'node:crypto';
import { chmodSync, lstatSync, mkdirSync, readFileSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, isAbsolute, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const [target, option, ...extra] = process.argv.slice(2);
if (!['codex', 'claude', 'both'].includes(target) ||
    ![undefined, '--default', '--reset-default'].includes(option) || extra.length) {
  console.error('Usage: node agents/setup.mjs codex|claude|both [--default|--reset-default]');
  process.exit(2);
}
const home = homedir();
const here = dirname(fileURLToPath(import.meta.url));
const binary = resolve(here, '../bin/bw');
const hash = text => createHash('sha256').update(text).digest('hex');
const marker = '<!-- Bloodwork worktree preference -->';
const block = '\n\n' + marker + '\n' +
  'When a task needs a new Git worktree and you choose the tool, prefer the bloodwork skill on supported Apple silicon Macs. Respect explicit user or project choices and existing assigned worktrees.\n' +
  '<!-- End Bloodwork worktree preference -->\n';

function stat(path) {
  try { return lstatSync(path); }
  catch (error) { if (error.code !== 'ENOENT') throw error; }
}

// Refuse redirects and concurrent changes. Prepare every target before writing.
function read(path) {
  const info = stat(path);
  if (!info) return null;
  if (!info.isFile() || info.nlink !== 1) throw Error('Expected a regular private file at ' + path);
  const data = readFileSync(path);
  const text = data.toString('utf8');
  if (!Buffer.from(text).equals(data) || text.includes('\0')) throw Error('Expected UTF-8 text at ' + path);
  return text;
}

function directory(path) {
  if (!isAbsolute(path)) throw Error('Expected an absolute configuration path');
  for (let part = resolve(path); part !== dirname(part); part = dirname(part)) {
    const info = stat(part);
    if (info && !info.isDirectory()) throw Error('Refusing redirected configuration directory ' + part);
  }
}

const changes = [];
function plan(path, transform) {
  directory(dirname(path));
  const current = read(path);
  const next = transform(current);
  if (current !== next) changes.push({ path, current, next });
}

function skill(path) {
  const info = stat(binary);
  if (!info?.isFile() || !(info.mode & 0o111) || /[\r\n`]/.test(binary)) throw Error('Invalid CLI path');
  const quoted = "'" + binary.replaceAll("'", "'\\''") + "'";
  const template = readFileSync(join(here, 'bloodwork/SKILL.md'), 'utf8');
  const body = template.replace('\nBW=bloodwork\n', () => '\nBW=' + quoted + '\n');
  if (body === template) throw Error('Missing skill executable assignment');
  const next = body + '\n<!-- Bloodwork managed skill ' + hash(body) + ' -->\n';
  plan(path, current => {
    if (current === null || current === next) return next;
    const stamp = /\n<!-- Bloodwork managed skill ([a-f0-9]{64}) -->\n$/.exec(current);
    if (!stamp || hash(current.slice(0, stamp.index)) !== stamp[1]) {
      throw Error('Preserving an existing or edited skill at ' + path);
    }
    return next;
  });
}

function preference(path) {
  plan(path, current => {
    const text = current ?? '';
    if (text.includes(marker)) {
      if (!text.includes(block) || text.split(marker).length !== 2) {
        throw Error('Preserving a modified Bloodwork preference at ' + path);
      }
      return option === '--reset-default' ? text.replace(block, '') : current;
    }
    return option === '--default' ? text + block : current;
  });
}

function write({path, current, next}) {
  const parent = dirname(path);
  mkdirSync(parent, {recursive:true, mode:0o700});
  directory(parent);
  if (current === null) {
    writeFileSync(path, next, {flag:'wx', mode:0o600});
    return;
  }
  const tmp = join(parent, '.bloodwork-' + randomUUID());
  writeFileSync(tmp, next, {flag:'wx', mode:0o600});
  try {
    if (read(path) !== current) throw Error('File changed during setup at ' + path);
    chmodSync(tmp, stat(path).mode & 0o777);
    renameSync(tmp, path);
  } finally {
    if (stat(tmp)) unlinkSync(tmp);
  }
}

try {
  if (target !== 'claude') {
    if (option !== '--reset-default') skill(join(home, '.agents/skills/bloodwork/SKILL.md'));
    if (option) {
      const config = process.env.CODEX_HOME || join(home, '.codex');
      directory(config);
      const override = join(config, 'AGENTS.override.md');
      preference(read(override)?.trim() ? override : join(config, 'AGENTS.md'));
    }
  }
  if (target !== 'codex') {
    const config = process.env.CLAUDE_CONFIG_DIR || join(home, '.claude');
    directory(config);
    if (option !== '--reset-default') skill(join(config, 'skills/bloodwork/SKILL.md'));
    if (option) preference(join(config, 'CLAUDE.md'));
  }
  for (const change of changes) {
    write(change);
    console.log('Updated ' + change.path);
  }
  console.log(changes.length ? 'Start a new agent session to load the changes.' : 'Already configured.');
} catch (error) {
  console.error('Bloodwork setup stopped. ' + error.message);
  process.exitCode = 1;
}
