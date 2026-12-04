import { test, expect } from 'e2e';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const python = process.env.HIVE_PYTHON || 'python';
const env = { ...process.env, PYTHONPATH: resolve('src') };
function hive(store: string, ...args: string[]) {
  return JSON.parse(execFileSync(python, ['-m', 'hive', '--store', store, ...args], { env, encoding: 'utf8', timeout: 30000 }));
}

test('operator recovers an audit, drains past a blocker and reuses a workflow after restart', async () => {
  const base = mkdtempSync(join(tmpdir(), 'hive-orders-'));
  const store = join(base, 'state');
  const site = (name: string) => {
    const path = join(base, name); mkdirSync(path);
    writeFileSync(join(path, 'index.html'), `<link rel="stylesheet" href="main.css"><p>${name}</p>`);
    writeFileSync(join(path, 'main.css'), 'body { background: url(image.svg) }');
    writeFileSync(join(path, 'image.svg'), '<svg xmlns="http://www.w3.org/2000/svg"/>');
    return path;
  };
  const contract = (input: string, name: string) => {
    const file = join(base, `${name}.json`);
    writeFileSync(file, JSON.stringify({ goal: 'Deliver a checked site preview', input, steps: [{ capability: 'site.audit' }, { capability: 'site.preview' }], save_as: 'preview' }));
    return file;
  };
  const invalid = site('changed');
  const blocked = hive(store, 'work', 'submit', '--contract', contract(invalid, 'blocked'));
  writeFileSync(join(invalid, 'index.html'), 'changed after submission');
  const done = hive(store, 'work', 'launch', '--contract', contract(site('first'), 'first'));
  expect(done.state).toBe('VERIFIED');
  expect(hive(store, 'work', 'inspect', blocked.job_id).state).toBe('BLOCKED');
  expect(done.steps[0].attempts.map((a: any) => a.action)).toEqual(['page', 'styles']);
  expect(readFileSync(done.steps[0].accepted, 'utf8')).toContain('image.svg');
  const queued = hive(store, 'work', 'reuse', 'preview', site('second'));
  hive(store, 'work', 'start', '--once');
  const reused = hive(store, 'work', 'inspect', queued.job_id);
  expect(reused.state).toBe('VERIFIED');
  expect(reused.steps[0].attempts.map((a: any) => a.action)).toEqual(['styles']);
  expect(hive(store, 'work', 'workflows').preview.successful_inputs).toBe(2);
  expect(reused.usage.model_calls).toBe(0);
});
