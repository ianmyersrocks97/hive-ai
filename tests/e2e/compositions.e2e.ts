import { test, expect } from 'e2e';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const python = process.env.HIVE_PYTHON || 'python';
const env = { ...process.env, PYTHONPATH: resolve('src'), HIVE_RESOURCE_FIXTURE: '1' };
function hive(store: string, ...args: string[]) {
  return JSON.parse(execFileSync(python, ['-m', 'hive', '--store', store, ...args], { env, encoding: 'utf8', timeout: 30000 }));
}

test('composition comparison, later use and rollback survive separate CLI processes', async () => {
  const base = mkdtempSync(join(tmpdir(), 'hive-compositions-'));
  const store = join(base, 'state');
  const input = (name: string) => {
    const folder = join(base, name); mkdirSync(folder);
    writeFileSync(join(folder, 'index.html'), '<link rel="stylesheet" href="main.css">' + name);
    writeFileSync(join(folder, 'main.css'), 'body { background: url(image.svg) }');
    writeFileSync(join(folder, 'image.svg'), '<svg xmlns="http://www.w3.org/2000/svg"/>');
    return folder;
  };
  const order = (path: string, name: string) => {
    const file = join(base, name + '.json');
    writeFileSync(file, JSON.stringify({goal: 'Deliver a checked preview', input: path,
      composition: {mode: 'replay'}, steps: [{capability: 'site.audit'}, {capability: 'site.preview'}]}));
    return file;
  };
  const queued = hive(store, 'work', 'submit', '--contract', order(input('original'), 'original'));
  const checkpoint = hive(store, 'work', 'run', '--job', queued.job_id, '--max-steps', '1');
  expect(checkpoint.state).toBe('PAUSED');
  hive(store, 'work', 'start', '--once');
  const original = hive(store, 'work', 'inspect', queued.job_id);
  expect(original.state).toBe('VERIFIED');
  expect(original.steps[0]).toEqual(checkpoint.steps[0]);
  const cycle = hive(store, 'work', 'improve', '--job', original.job_id, '--input', input('fresh'));
  hive(store, 'work', 'start', '--once');
  hive(store, 'work', 'start', '--once');
  expect(hive(store, 'work', 'recipes').improvement_cycles[cycle.id].status).toBe('PROVISIONAL');
  const later = hive(store, 'work', 'launch', '--contract', order(input('later'), 'later'));
  expect(later.state).toBe('VERIFIED');
  expect(later.composition.recipe_ref).toBe(cycle.candidate);
  expect(later.steps[0].attempts.map((x: any) => x.action)).toEqual(['styles']);
  expect(later.usage.model_calls).toBe(0);
  const rolled = hive(store, 'work', 'recipe-rollback', cycle.family, '--reason', 'CLI recovery verification');
  expect(rolled.active_recipe).toBe(cycle.parent);
});
