// Optional @lmstudio/sdk@2.1.0 bridge. No inference or getOrLoad calls.
import { createRequire } from 'node:module';
import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { pathToFileURL, fileURLToPath } from 'node:url';

export async function execute(request, client) {
  const { action, model, config } = request;
  if (!['capture', 'estimate', 'load', 'unload'].includes(action) || typeof model !== 'string' || !model)
    throw new Error('explicit action and model required');
  if (action === 'capture') {
    const handle = client.llm.createDynamicHandle(model);
    return { config: await handle.getLoadConfig() };
  }
  if (action === 'estimate') {
    if (!config || typeof config !== 'object' || Array.isArray(config)) throw new Error('load config required');
    return { config, estimate: await client.llm.estimateResourcesUsage(model, config, { deviceIdentifier: null }) };
  }
  // Mutation is only reached by HIVE's guarded child under its existing lease.
  if (request.allow_mutation !== true) throw new Error('explicit mutation handoff required');
  if (action === 'unload') {
    await client.llm.unload(model, { deviceIdentifier: null });
    return { unloaded: model };
  }
  if (!config || typeof config !== 'object' || Array.isArray(config)) throw new Error('load config required');
  if (!Number.isInteger(request.timeout_ms) || request.timeout_ms < 1) throw new Error('positive timeout_ms required');
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), Math.max(1, request.timeout_ms - 100));
  try {
    const loaded = await client.llm.load(model, { identifier: model, config,
      deviceIdentifier: null, verbose: false, signal: controller.signal });
    return { config: await loaded.getLoadConfig() };
  } finally {
    clearTimeout(timer);
  }
}

async function main() {
  const requestIndex = process.argv.indexOf('--request');
  if (requestIndex < 0 || !process.argv[requestIndex + 1]) throw new Error('--request JSON file required');
  const request = JSON.parse(readFileSync(process.argv[requestIndex + 1], 'utf8'));
  const sdkRoot = request.sdk_root || process.env.HIVE_LMSTUDIO_SDK_ROOT;
  const require = createRequire(resolve(sdkRoot || dirname(fileURLToPath(import.meta.url)), 'package.json'));
  const entry = require.resolve('@lmstudio/sdk');
  const pkg = JSON.parse(readFileSync(resolve(dirname(entry), '../package.json'), 'utf8'));
  if (pkg.version !== '2.1.0') throw new Error('lifecycle bridge requires pinned @lmstudio/sdk@2.1.0');
  const { LMStudioClient } = require('@lmstudio/sdk');
  const result = await execute(request, new LMStudioClient());
  process.stdout.write(JSON.stringify({ ok: true, sdk_version: pkg.version, action: request.action,
    model: request.model, ...result }) + '\n');
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  main().then(() => process.exit(0)).catch(error => {
    // A failed/disconnected SDK mutation is conservatively unknown to HIVE.
    process.stdout.write(JSON.stringify({ ok: false, error: String(error.message).slice(0, 500) }) + '\n');
    process.exit(1);
  });
}
