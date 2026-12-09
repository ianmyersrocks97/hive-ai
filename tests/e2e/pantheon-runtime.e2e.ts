// Real fresh-process CLI journey for the Pantheon operator runtime (source tree, tools-only target).
// Every expected answer below is hand-written from the operator's documented semantics: no producer, S05 verdict or helper
// computes an expectation. The only checks that touch producer output compare it with these literals.
// No Python monkeypatch, no network, no model, no git: every command is `python -B -m hive ...` in its own process, with the
// existing fixture accounting switch (HIVE_RESOURCE_FIXTURE=1) and the real disk headroom of the temp volume.
import { test, expect } from 'e2e';
import { execFileSync, spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { tmpdir } from 'node:os';
import { basename, join, relative, resolve } from 'node:path';

const python = process.env.HIVE_PYTHON || 'python';
const root = resolve('.');
const env = {
  ...process.env,
  PYTHONPATH: join(root, 'src'),
  PYTHONDONTWRITEBYTECODE: '1',
  PYTHONIOENCODING: 'utf-8',
  HIVE_RESOURCE_FIXTURE: '1',
  HIVE_RUNTIME_PROFILE: 'development',
};
const VERIFIER = 'verifier:operator-envelope-reference@v1';

function run(store: string | null, args: string[], expectCode = 0): any {
  const argv = ['-B', '-m', 'hive', ...(store ? ['--store', store] : []), ...args];
  const p = spawnSync(python, argv, { cwd: root, env, encoding: 'utf8', timeout: 90_000 });
  if (p.status !== expectCode) {
    throw new Error(`hive ${args.join(' ')} -> exit ${p.status} (wanted ${expectCode})\nSTDOUT ${p.stdout?.slice(-2500)}\nSTDERR ${p.stderr?.slice(-2500)}`);
  }
  if (expectCode !== 0) return p.stderr;
  return JSON.parse(p.stdout);
}
const pantheon = (store: string, ...args: (string | number)[]) => run(store, ['pantheon', ...args.map(String)]);

// Labelled equality so a tools-only failure names the exact observation (the runner reports no source line for this target).
function same(label: string, actual: any, expected: any) {
  if (JSON.stringify(actual) !== JSON.stringify(expected)) throw new Error(`${label}: got ${JSON.stringify(actual)} wanted ${JSON.stringify(expected)}`);
}
const sha = (b: Buffer) => createHash('sha256').update(b).digest('hex');
function removeFixture(directory: string, parent: string, prefix: string) {
  const target = realpathSync(directory);
  const child = relative(realpathSync(parent), target);
  if (!child || child !== basename(child) || !child.startsWith(prefix))
    throw new Error('Refusing cleanup outside the owned fixture directory');
  rmSync(target, { recursive: true, force: true });
}
function snapshot(dir: string): Record<string, string> {
  const out: Record<string, string> = {};
  const walk = (d: string) => {
    for (const e of readdirSync(d, { withFileTypes: true })) {
      const p = join(d, e.name);
      if (e.isDirectory()) walk(p);
      else if (e.isFile()) { const s = statSync(p); out[p.slice(dir.length + 1)] = `${s.size}:${s.mtimeMs}:${sha(readFileSync(p))}`; }
    }
  };
  walk(dir);
  return out;
}
// Row/event counts from a private COPY of the Store database, so counting can never touch the Store under test.
function counts(store: string, scratch: string) {
  const copy = mkdtempSync(join(scratch, 'db-'));
  for (const f of readdirSync(store)) if (f.startsWith('hive.sqlite3')) copyFileSync(join(store, f), join(copy, f));
  const db = new DatabaseSync(join(copy, 'hive.sqlite3'));
  try {
    const kv: Record<string, number> = {};
    for (const r of db.prepare('SELECT key FROM kv').all() as any[]) {
      const k = String(r.key).split('/').slice(0, 2).join('/');
      kv[k] = (kv[k] || 0) + 1;
    }
    const events: Record<string, number> = {};
    for (const r of db.prepare('SELECT state, COUNT(*) AS n FROM events GROUP BY state ORDER BY state').all() as any[]) events[r.state] = Number(r.n);
    return { kv, events };
  } finally { db.close(); removeFixture(copy, scratch, 'db-'); }
}
function wsub(expected: any, actual: any): boolean {   // recursive subset; lists equal length, element-wise (hand-written reference semantics)
  if (expected && typeof expected === 'object' && !Array.isArray(expected))
    return !!actual && typeof actual === 'object' && !Array.isArray(actual) && Object.keys(expected).every(k => k in actual && wsub(expected[k], actual[k]));
  if (Array.isArray(expected)) return Array.isArray(actual) && actual.length === expected.length && expected.every((e, i) => wsub(e, actual[i]));
  return Object.is(expected, actual);
}

// ---- six hand-written synthetic cases (payload, hand-derived reference, compare mode) ----
// arith: 7/8 + 3*(1/8) = 7/8 + 3/8 = 10/8 = 5/4 = 1.25
// pyast: line 3 class Box, line 4 method put (self,item), line 5 eval call, line 7 open_box; close_box is absent
// lexrank: p2 holds both query terms, p3 only the rarer-in-pool 'quarry', p1 none -> p2, p3, p1
// fields: CSV rows 1 and 2; qty 'x' is not an integer; price is a decimal string
// contradict: same entity/property, single-valued, 12 vs 14 -> contradiction
// docparse: heading, two ordered items, a 2x2 table on lines 6..8
const CASES: Record<string, { payload: any; reference: any; compare: 'exact' | 'subset' }> = {
  'pantheon.arith': {
    payload: { expression: '7/8 + 3*(1/8)' },
    reference: { status: 'ok', result: { canonical: '5/4', numerator: '5', denominator: '4', is_integer: false, decimal: '1.25' } },
    compare: 'exact',
  },
  'pantheon.pyast': {
    payload: { source: 'import os\n\nclass Box:\n    def put(self, item):\n        return eval(item)\n\ndef open_box():\n    return 1\n', required_functions: ['Box.put', 'open_box', 'close_box'] },
    reference: { status: 'ok', result: {
      syntax_valid: true, line_count: 8, imports: ['os'],
      classes: [{ qualname: 'Box', lineno: 3 }],
      functions: [{ qualname: 'Box.put', lineno: 4, args: 2 }, { qualname: 'open_box', lineno: 7, args: 0 }],
      flagged_calls: [{ name: 'eval', lineno: 5 }], missing_required: ['close_box'] } },
    compare: 'subset',
  },
  'pantheon.lexrank': {
    payload: { query: 'granite quarry', method: 'tokenized_bm25', candidates: [{ id: 'p1', text: 'harbor lights' }, { id: 'p2', text: 'granite quarry' }, { id: 'p3', text: 'quarry' }] },
    reference: { status: 'ok', result: { method: 'tokenized_bm25', total_candidates: 3, ranking: [{ id: 'p2', rank: 1 }, { id: 'p3', rank: 2 }, { id: 'p1', rank: 3 }] } },
    compare: 'subset',
  },
  'pantheon.fields': {
    payload: { format: 'csv', data: 'sku,qty,price\nA1,3,2.50\nB2,x,4\n', fields: [{ name: 'quantity', column: 'qty', type: 'integer', required: true }, { name: 'price', column: 'price', type: 'number' }] },
    reference: { status: 'ok', result: { format: 'csv', complete: true, missing_required: [], records: [
      { row: 1, fields: [{ name: 'quantity', found: true, type: 'integer', value: 3, error: null, provenance: { row: 1, line: 2, column: 'qty', column_index: 1 } },
                         { name: 'price', found: true, type: 'number', value: { decimal: '2.50' }, error: null }] },
      { row: 2, fields: [{ name: 'quantity', found: true, type: 'string', value: 'x', error: 'type_mismatch', provenance: { row: 2, line: 3, column: 'qty', column_index: 1 } },
                         { name: 'price', found: true, type: 'number', value: { decimal: '4' }, error: null }] }] } },
    compare: 'subset',
  },
  'pantheon.contradict': {
    payload: { single_valued: true, claims: [{ entity: 'Pier 9', property: 'berths', value: 12 }, { entity: 'Pier 9', property: 'berths', value: 14 }] },
    reference: { status: 'ok', result: { label: 'contradiction', reasons: ['different_values_for_single_valued_property'], context: { comparable: true } } },
    compare: 'subset',
  },
  'pantheon.docparse': {
    payload: { format: 'markdown', data: '# Dock Log\n\n1. moor\n2. refuel\n\n| a | b |\n|---|---|\n| 1 | 2 |\n' },
    reference: { status: 'ok', result: { format: 'markdown', block_count: 4, blocks: [
      { type: 'heading', level: 1, text: 'Dock Log', line: 1 },
      { type: 'list_item', level: 1, text: 'moor', line: 3, ordered: true },
      { type: 'list_item', level: 1, text: 'refuel', line: 4, ordered: true },
      { type: 'table', rows: [['a', 'b'], ['1', '2']], line: 6, line_end: 8 }] } },
    compare: 'subset',
  },
};
const TOOLS = Object.keys(CASES);

function prepare(base: string, tools: string[], opts: { wrongArith?: boolean } = {}) {
  const meta: Record<string, any> = {};
  const listing = execFileSync(python, ['-B', '-m', 'hive.pantheon_operators', '--list'], { cwd: root, env, encoding: 'utf8', timeout: 60_000 });
  for (const m of JSON.parse(listing).tools ?? JSON.parse(listing)) meta[m.tool_id] = m;
  const input = join(base, 'input'); mkdirSync(input, { recursive: true });
  const task: any = {
    task_id: `hive:task:e2e-${tools.length}-ops`, task_rev: 1,
    objective: 'Run pinned deterministic operators on hand-written synthetic inputs and check each result against a hand-written reference.',
    family: 'hive:family:deterministic-operators@v1', capability_ids: tools.map(t => meta[t].capability),
    mode: 'practice', activity: 'PRACTICE', constraints: {}, risk: 'R1',
    budget: { input_tokens: 0, output_tokens: 0, context_tokens: 0, wall_seconds: 600, spend: 0, attempts: 1 },
    acceptance: { required_outputs: ['envelope.json'], checks: [] },
  };
  const recipe: any = { template: 'hive:rcp:RCP01', nodes: [], edges: [], combine: 'sequential', run: 'sequential', verifier: VERIFIER, context_policy: {} };
  const order: any = { schema: 'hive-work-order-v1', goal: 'E2E deterministic operator journey', input, steps: [], wall_s: 300 };
  tools.forEach((tool, i) => {
    const n = i + 1; const c = CASES[tool]; const m = meta[tool];
    writeFileSync(join(input, `step-${n}.input.json`), JSON.stringify(c.payload), 'utf8');
    recipe.nodes.push({ id: `n${n}`, operator: m.operator, operator_kind: m.operator_kind, inputs: { input: m.operator_input_schema }, outputs: { result: m.operator_output_schema }, settings: { work_order_step: n } });
    order.steps.push({ capability: tool, attempts: 1, args: { input: `step-${n}.input.json` } });
    const reference = JSON.parse(JSON.stringify(c.reference));
    if (opts.wrongArith && tool === 'pantheon.arith') reference.result.canonical = '7/4';   // genuine wrong answer: 7/8 + 3/8 is not 7/4
    task.acceptance.checks.push({ step: n, output: 'envelope.json', verifier: VERIFIER,
      acceptance: { kind: 'operator-envelope-reference', tool_id: tool, compare: c.compare }, reference, reference_kind: 'synthetic_fixture' });
  });
  const files = { task: join(base, 'task.json'), recipe: join(base, 'recipe.json'), order: join(base, 'order.json') };
  writeFileSync(files.task, JSON.stringify(task)); writeFileSync(files.recipe, JSON.stringify(recipe)); writeFileSync(files.order, JSON.stringify(order));
  return { files, task, order };
}
const docArgs = (f: { task: string; recipe: string; order: string }) => ['--task', f.task, '--recipe', f.recipe, '--order', f.order];
const envelope = (store: string, step: any) => {
  const out = step.outputs.find((o: any) => o.name === 'envelope.json');
  const raw = readFileSync(join(store, out.store_path));
  expect(sha(raw)).toBe(out.sha256);                         // the reported hash is the real bytes on disk
  return { raw, json: JSON.parse(raw.toString('utf8')), out };
};

test('six deterministic operators: submit, checkpoint, halt/STOP, restart, explicit resume, complete, receipts, read-only, replay',
  { timeout: 360_000 }, async () => {
  const base = mkdtempSync(join(tmpdir(), 'pantheon-e2e-'));
  const store = join(base, 'state');
  const { files } = prepare(base, TOOLS);

  // 1. Validate in its own process, then submit once and prove the duplicate is the same job (once-only creation).
  const valid = run(null, ['pantheon', 'validate', ...docArgs(files)]);
  expect(valid.support.executable).toBe(true);
  expect(valid.support.blockers).toEqual([]);
  expect(valid.support.order_checked).toBe(true);
  const sub = pantheon(store, 'submit', ...docArgs(files), '--intent-id', 'e2e-six');
  expect(typeof sub.job_id).toBe('string');
  const jid: string = sub.job_id;
  const dup = pantheon(store, 'submit', ...docArgs(files), '--intent-id', 'e2e-six');
  expect(dup.job_id).toBe(jid);
  expect(dup.duplicate).toBe(true);

  // 2. Before any run: queued, nothing observed, no policy receipt, no acceptance, no output on disk.
  const pre = pantheon(store, 'inspect', jid);
  expect(pre.acceptance.met).toBe(false);
  expect(pre.markers.issued).toEqual([]);
  expect(pre.effects.every((e: any) => e.gate.ready === false)).toBe(true);
  expect(existsSync(join(store, 'output', 'workorders', jid))).toBe(false);

  // 3. Checkpoint after two steps.
  const first = pantheon(store, 'run', jid, '--max-steps', 2);
  same('first.canonical.cursor', first.canonical.cursor, 2);
  expect(first.canonical.state).not.toBe('VERIFIED');
  const pinned: Record<string, string> = {};
  for (const st of first.steps) for (const o of st.outputs) pinned[o.store_path] = snapshot(join(store, o.store_path, '..'))[o.name] ?? '';
  expect(Object.keys(pinned).length).toBeGreaterThanOrEqual(2);
  const ledgerAfterTwo = readFileSync(join(store, 'workorder-usage.jsonl'), 'utf8').trim().split('\n');
  same('ledgerAfterTwo.length', ledgerAfterTwo.length, 2);

  // 4. Halt with STOP (held pause + STOP file); a fresh process must refuse to run, the legacy entry too.
  pantheon(store, 'halt', jid, '--reason', 'e2e look first', '--intent-id', 'e2e-hold', '--stop');
  expect(existsSync(join(store, 'STOP'))).toBe(true);
  const status = pantheon(store, 'status', jid);
  expect(JSON.stringify(status)).toContain('e2e-hold');          // names the exact held pause that needs its explicit resume
  const blocked = pantheon(store, 'run', jid);
  expect(blocked.run.attempted).toBe(false);
  same('blocked.canonical.cursor', blocked.canonical.cursor, 2);
  run(store, ['work', 'run', '--job', jid]);                      // legacy entry cannot bypass it
  same("readFileSync(join(store, 'workorder-usage.jsonl'), 'utf8').trim().split('\\n').length", readFileSync(join(store, 'workorder-usage.jsonl'), 'utf8').trim().split('\n').length, 2);

  // 5. Restart inspection: new process sees the same checkpoint, read-only (byte snapshot unchanged).
  const beforeInspect = snapshot(store);
  const restarted = pantheon(store, 'inspect', jid, '--canonical');
  same('restarted.canonical.cursor', restarted.canonical.cursor, 2);
  expect(restarted.acceptance.met).toBe(false);
  expect(snapshot(store)).toEqual(beforeInspect);

  // 6. Releasing the held pause alone is not enough while STOP exists; then clear STOP explicitly; still no auto-run.
  pantheon(store, 'resume', jid, '--pause-intent', 'e2e-hold');
  const stillStopped = pantheon(store, 'run', jid);
  expect(stillStopped.run.attempted).toBe(false);
  same('stillStopped.canonical.cursor', stillStopped.canonical.cursor, 2);
  expect(existsSync(join(store, 'STOP'))).toBe(true);
  pantheon(store, 'resume', jid, '--clear-stop');
  expect(existsSync(join(store, 'STOP'))).toBe(false);
  same("pantheon(store, 'inspect', jid).canonical.cursor", pantheon(store, 'inspect', jid).canonical.cursor, 2);     // resume never runs anything

  // 7. Complete. Every step ACCEPTED, six S05 checks accepted, task acceptance met.
  const done = pantheon(store, 'run', jid);
  expect(done.canonical.state).toBe('VERIFIED');
  expect(done.problems).toEqual([]);
  same('done.steps.length', done.steps.length, 6);
  expect(done.acceptance.met).toBe(true);
  expect(done.acceptance.verified).toBe(true);
  expect(done.verification.checks.map((c: any) => c.outcome)).toEqual(Array(6).fill('accepted'));
  expect(done.markers.issued).toEqual(['OBS', 'VER']);
  expect(done.qualification.status).toBe('UNKNOWN');
  same('done.costs.model_calls', done.costs.model_calls, 0);
  same('done.costs.spend', done.costs.spend, 0);
  same('done.costs.attempts', done.costs.attempts, 6);
  for (const [path, stamp] of Object.entries(pinned)) {             // checkpointed outputs were preserved, not recomputed
    expect(snapshot(join(store, path, '..'))[path.split('/').pop()!]).toBe(stamp);
  }

  // 8. Independent literal check of every envelope on disk (does not use S05), plus S08 receipt and OBS per step.
  done.steps.forEach((st: any, i: number) => {
    const tool = TOOLS[i]; const { json } = envelope(store, st);
    expect(json.tool_id).toBe(tool);
    expect(wsub(CASES[tool].reference, { status: json.status, result: json.result })).toBe(true);
    expect(st.observation_ok).toBe(true);
    expect(st.verified_on_disk).toBe(true);
    expect(st.attempts[0].state).toBe('ACCEPTED');
    const gate = done.effects[i].gate;
    expect(gate.ready).toBe(true);
    expect(gate.policy_receipt).toMatch(/^hive:policy:[0-9a-f]{64}$/);
  });
  same('new Set(done.effects.map((e: any) => e.gate.policy_receipt)).size', new Set(done.effects.map((e: any) => e.gate.policy_receipt)).size, 6);
  const ledger = readFileSync(join(store, 'workorder-usage.jsonl'), 'utf8').trim().split('\n');
  same('ledger.length', ledger.length, 6);

  // 9. Read-only surfaces in fresh processes change no byte of the Store.
  const stable = snapshot(store);
  const inspected = pantheon(store, 'inspect', jid, '--canonical');
  expect(inspected.acceptance.met).toBe(true);
  expect(inspected.verification.checks).toEqual(done.verification.checks);
  const listed = pantheon(store, 'list');
  expect(JSON.stringify(listed)).toContain(jid);
  expect(JSON.stringify(pantheon(store, 'status', jid))).toContain('VERIFIED');
  const verifierStatus = pantheon(store, 'verifier', 'status');
  expect(JSON.stringify(verifierStatus)).toContain('accepted');
  const guide = pantheon(store, 'guide', '--job', jid);              // reconstructs progress from persisted evidence; never marks work complete itself
  expect(guide).toBeTruthy();
  expect(snapshot(store)).toEqual(stable);

  // 10. Replay: nothing new is produced or recorded.
  const before = counts(store, base);
  const outputsBefore = snapshot(join(store, 'output'));
  const replay = pantheon(store, 'run', jid);
  expect(replay.run.attempted).toBe(false);
  expect(replay.result.same).toBe(true);
  expect(readFileSync(join(store, 'workorder-usage.jsonl'), 'utf8').trim().split('\n')).toEqual(ledger);
  expect(snapshot(join(store, 'output'))).toEqual(outputsBefore);
  expect(counts(store, base)).toEqual(before);
  same("before.kv['pantheon/policy']", before.kv['pantheon/policy'], 6);
  same("before.kv['pantheon/verdict']", before.kv['pantheon/verdict'], 6);
  same('S05 issuance events', before.events['pantheon.verification.issued'], 6);
  same("before.kv['pantheon/result']", before.kv['pantheon/result'], 1);

  removeFixture(base, tmpdir(), 'pantheon-e2e-');
});

test('a genuinely wrong hand-written reference is refuted (REF), never task acceptance, across restart', { timeout: 150_000 }, async () => {
  const base = mkdtempSync(join(tmpdir(), 'pantheon-e2e-'));
  const store = join(base, 'state');
  const { files } = prepare(base, ['pantheon.arith'], { wrongArith: true });
  const jid = pantheon(store, 'submit', ...docArgs(files), '--intent-id', 'e2e-wrong').job_id;
  const done = pantheon(store, 'run', jid);
  expect(done.canonical.state).toBe('VERIFIED');                       // the operator ran and was observed fine
  const { json } = envelope(store, done.steps[0]);
  expect(json.result.canonical).toBe('5/4');                           // the producer is right; the reference is wrong
  expect(done.markers.issued).toEqual(['OBS', 'REF']);
  expect(done.verification.checks[0].outcome).toBe('refuted');
  expect(done.acceptance.met).toBe(false);
  expect(done.acceptance.verified).toBe(false);
  const again = pantheon(store, 'inspect', jid, '--canonical');        // fresh process
  expect(again.acceptance.met).toBe(false);
  expect(again.markers.issued).not.toContain('VER');
  expect(again.verification.checks[0].outcome).toBe('refuted');
  expect(pantheon(store, 'run', jid).acceptance.met).toBe(false);      // replay does not turn REF into acceptance
  removeFixture(base, tmpdir(), 'pantheon-e2e-');
});

// Requested S05 checks are documented as idempotent: one verdict per requested check. A bare checkpoint (no halt, no STOP) then a
// continuing run must retain the original step observation even after the whole-job snapshot changes.
test('a checkpoint then a continuing run leaves exactly one active S05 verdict per requested check', { timeout: 150_000 }, async () => {
  const base = mkdtempSync(join(tmpdir(), 'pantheon-e2e-'));
  const store = join(base, 'state');
  const { files } = prepare(base, ['pantheon.arith', 'pantheon.lexrank']);
  const jid = pantheon(store, 'submit', ...docArgs(files), '--intent-id', 'e2e-checkpoint').job_id;
  pantheon(store, 'run', jid, '--max-steps', 1);
  const afterCheckpoint = pantheon(store, 'verifier', 'status').verdicts.length;
  same('verdicts after checkpoint (1 step verified)', afterCheckpoint, 1);
  const done = pantheon(store, 'run', jid);
  expect(done.acceptance.met).toBe(true);
  const active = pantheon(store, 'verifier', 'status').verdicts.filter((v: any) => v.status === 'active');
  same('active verdicts for 2 requested checks', active.length, 2);
  same('distinct verdict receipts reported by inspect', new Set(done.verification.checks.map((c: any) => c.receipt_id)).size, 2);
  removeFixture(base, tmpdir(), 'pantheon-e2e-');
});
