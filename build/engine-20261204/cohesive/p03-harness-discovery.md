# P03 installed-harness discovery (read-only)

Requirement `hive-cohesive-20261204-r1`, 2026-12-04/05. **Discovery only. No harness is qualified by this report.**
No model call, server, supervisor or daemon was started; nothing was mutated, downloaded or deleted. No credentials, account ids or emails are recorded here.

## Worker identity and evidence

- Checkout proven first: cwd `C:\hive-work\cmp`, git root `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87`. Parent T3 project is `D:/`; no rebind, worktree or provider change.
- Actual route (from live process flags, pid 33500, parent = T3 server pid 2532): provider instance `claudeAgent`, model `claude-sonnet-5-5`, `--effort=high`, `--output-format/--input-format stream-json`, `--permission-prompt-tool=stdio`, `--session-id 7d278712-…`. Claude CLI 2.1.332, subscription login (`claude auth status` loggedIn, `claude.ai` auth, no API key used).
- Tool evidence in this run: PowerShell, Read, Grep, Glob, Write, ToolSearch, `mcp__t3-code__orchestrator_capabilities`. No subagents used.
- Ruflo (coordinator-supplied): `hooks_route` no-match 0.3; `hooks_model_route` uncertain Opus 63%; coordinator chose cheaper Sonnet for bounded discovery. Cost/usage: **unknown** (not exposed to this worker).
- Inputs read: AGENTS.md, `P02_SHARED_CONTRACT.md`, `P01_BINDINGS.md`, `DISK_POLICY.md`, `source-plans.json`, Prompt 03 + common directive in `HIVE_Remaining_Build_Prompts_2026-12-04.md` (attachment `…f87a61de…-md.md`, lines 22–58, 123–142). Not touched: body_jobs/work_orders/engine_tools/source_workflow/supervisor/resource/disk files, evaluator private dir.

## Installed versions

| Item | Version / location |
|---|---|
| OpenCode | 1.18.33, `C:\Users\ianmy\AppData\Roaming\npm\opencode.cmd` (npm `opencode-ai` 1.18.33; SDK `@opencode-ai/sdk` 1.18.33 in `~/.config/opencode/node_modules`) |
| Codex CLI | codex-cli 0.159.2, npm `@openai/codex` (npm update 0.174.0 available — do not update) |
| Codex Desktop | `OpenAI.Codex_26.1120.5083.0` (WindowsApps; separate app-server pid 13460 + exec-server pid 20112) |
| Claude Code | 2.1.332, `C:\Users\ianmy\.local\bin\claude.exe` |
| T3 Code | server 0.1.10, `T3 Code (Beta).exe` pid 2532 listening `0.0.0.0:3773` (origin `127.0.0.1:3773`); CLI `C:\Users\ianmy\.t3\bin\t3.cmd` |
| LM Studio | `LM Studio.exe --run-as-service` pid 27284, `127.0.0.1:1234`; `lms` CLI commit dcefd5a |

## 1. OpenCode (local route)

**Config** (`C:\Users\ianmy\.config\opencode\opencode.json`, global; `D:\opencode.json` only sets `"snapshot": false` and applies only when cwd is under `D:\`):
- provider `lmstudio`, `@ai-sdk/openai-compatible`, baseURL `http://127.0.0.1:1234/v1`, no key.
- Model id for the resident GPT: **`lmstudio/openai/gpt-oss-20b`** (declared with no `limit`/`tool_call` metadata → OpenCode does not know the 32k context). Other local ids declared: devstral-small-2-2512, qwen3.5-9b, qwen3.6-35b-a3b, qwen3.8-27b, muse-glimmer. `opencode models` additionally lists qwen3-coder-30b/qwen3-30b-a3b-2507 (LM Studio catalog), ollama and hosted entries.
- Providers needing secrets (nvidia, ollama-cloud) use env-var placeholders; `opencode providers list` shows 0 stored credentials, 2 env keys present (names only). **Not used here ($0, local).**
- Agents `local-code` (devstral), `local-review` (gpt-oss, edit/bash denied), `local-writer`; default `build`/`plan` agents have `*` allow, `external_directory` ask. No default `model` is set → every run must pass `-m`.
- MCP servers in global config: ruflo (`npx -y ruflo@latest`) and studio-brain would be started by every OpenCode run → **side effects and network npx; qualification must disable them** (project config override or `--pure` does NOT remove MCP; use a dedicated `OPENCODE_CONFIG` file).

**Native-owner CLI** (from `opencode --help`, `run --help`, `session --help`, `debug --help`):
- Start/observe: `opencode run --dir <worktree> -m lmstudio/openai/gpt-oss-20b --agent build --format json [--variant low|medium|high] [--title t] "<prompt>"` (JSON event stream on stdout). `--auto` auto-approves non-denied permissions (dangerous; avoid, use agent permission config).
- Recover/control: `-s <sessionID>` / `-c` (+ `--fork`), `opencode session list|delete`, `opencode export <sessionID>` (JSON incl. messages), `opencode stats`, `opencode debug paths|config|agent <name>`.
- Server mode: `opencode serve --port N` / `run --attach http://127.0.0.1:N`. Installed SDK types (`@opencode-ai/sdk/dist/gen/sdk.gen.js`) give the real HTTP surface: `POST /session`, `GET /session/status`, `POST /session/{id}/message` (sync), `POST /session/{id}/prompt_async`, **`POST /session/{id}/abort`**, `GET /session/{id}/message`, `GET /session/{id}/diff`, `POST /session/{id}/permissions/{permissionID}`, `GET /event` (SSE), `GET /global/event`. Assistant message records carry `tokens{input,output,reasoning,cache{read,write}}` and `cost` → actual usage is exposed natively.
- Paths: data `C:\Users\ianmy\.local\share\opencode` (**`opencode.db` = 1,305,284,608 B**, plus `snapshot/`, `repos/`, `log/`), state `~/.local/state/opencode`, cache `~/.cache/opencode`, tmp `%TEMP%\opencode`. All on **C:**.

**T3 bridge**: T3's `opencode` provider instance is `ready`, authenticated type `opencode`, 85 models cached incl. all 8 LM Studio ones (`C:\Users\ianmy\.t3\caches\opencode.json`). `orchestrator_capabilities` shows model `lmstudio/openai/gpt-oss-20b` with options `variant low|medium|high`, `agent build|plan`; `canRunChildTask`/cancellation/asyncPolling true. So T3 can start/cancel an OpenCode session on the resident GPT. T3 owns that session; HIVE then must not also spawn `opencode run` for the same task.

## 2. Local model endpoint and resident GPT

- `GET http://127.0.0.1:1234/v1/models` (read-only) lists: `openai/gpt-oss-20b`, `qwen35-9b-antidoom`, `ornith-1.0-9b`, `qwen/qwen3.8-27b`, `text-embedding-nomic-embed-text-v1.5`.
- `lms ps`: **`openai/gpt-oss-20b`, IDLE, 12.11 GB, context 32768, parallel 4**, only loaded model. HIVE pin: `configs/m2_campaign_policy.json` model.id `openai/gpt-oss-20b`, endpoint `http://localhost:1234/v1`, context 32768, sha256 `65d06d31…cde53ab`. Memory note (not verified now): OpenCode/StarNet tool prompts are ~19k tokens and needed a 64k×1 slot for gpt-oss — reloading with other settings would change the protected resident configuration and is **not** done/allowed.
- LM Studio's endpoint is unauthenticated loopback; any process can call it without HIVE accounting.

## 3. Can OpenCode reuse resident GPT with tool access under shared admission? — **Not as-is.**

HIVE's only admission-controlled path is `m2_model.source_call` → `resource_leases.reserve/settle` (canonical store `C:/hive-work/demo/c5d`):
- `resource_leases.py:27-29` `LOCAL`/`ROLE_IN=4096`, `ROLE_OUT=2048`; `reserve()` at `:869` refuses any `local_inference` lease above those caps (`:881`); `m2_model.py:534-539` enforces the same on the assembled messages. An agentic coding loop needs far more than 4096 in/turn.
- `gpu_concurrency = 1` (`configs/resource_amendment.json`; refusal at `resource_leases.py:914-915`): one live local lease; maintenance yields to source jobs.
- Resident two-model sharing exists only through `enable_resident_trial` (`:375`, needs active campaign authority, exactly 2 distinct models, settled queue, captured config hash; `_resident_admission` `:437`, `i+o <= context_length`). It does not describe an external multi-turn harness.
- Usage is booked per HIVE-initiated call. A direct `opencode run`/T3 OpenCode child hitting `:1234` **bypasses the lease** (no token/active-second booking, no GPU exclusivity, no UNKNOWN-on-crash). Other approved backends (ornith/qwen35) are 4096-context.
- Disk admission (P01, `DISK_POLICY.md`) covers source jobs/tools/trainer only; harness output/db/snapshots are not covered.

## 4. Codex

- Auth: `codex login status` → "Logged in using ChatGPT" (subscription; no API key). Model in `~/.codex/config.toml`: `gpt-6.1-sol`, effort high, provider openai; sandbox backend `elevated`. Not used for billable calls here.
- Supported native interfaces (installed `--help`): `codex exec [--json] [--output-schema f] [-o last.md] [-C dir] [-s read-only|workspace-write] [--ephemeral] [--ignore-user-config]`, `codex exec resume <id>|--last`, `codex exec fork`, `codex resume/fork`, **`codex queue --thread <uuid|name> --message`**, `codex agents` (browse sessions on shared app-server daemon), `codex app-server [--listen stdio://|unix://|ws://IP:PORT] [--ws-auth capability-token|signed-bearer-token]` with `generate-ts` / `generate-json-schema` (protocol schema), `codex app-server daemon start|stop|restart|version`, `codex remote-control`, `codex apply`.
- Actually running: T3 spawns its own `codex.exe app-server -c thread_unload_delay_secs=0` (pid 6356, parent T3 2532, **stdio**, with `code-mode-host`, `node_repl`), plus Codex Desktop's separate app-server/exec-server. **Standalone daemon is not running** (`codex app-server daemon version` → control socket `…\app-server-control.sock` unreachable; `codex doctor`: "not running (ephemeral mode)"). T3 `codex` provider: ready, authenticated.
- Session owner rule: for T3-launched Codex threads, T3's stdio app-server is the single native controller (start/observe/steer/interrupt via T3: `delegate_task`, `t3_thread_*`, `task_cancel`). A second controller (CLI `queue`/`resume` or a new daemon) against the same thread would violate "one owner". Recovery of a T3-owned thread = T3 thread read/resume, not HIVE reimplementation.
- `codex doctor` blockers found: **CODEX_HOME free 1.3 GiB (expects ≥5 GiB)**, "elevated Windows sandbox provisioning recorded a structured failure" (workspace-write sandbox unproven), thread-state rows pointing at missing rollouts (3 issues), Defender exclusions unverified. `~/.codex/queue_1.sqlite` exists (queue store; not read).

## 5. Claude route

- `claude -p --output-format stream-json --input-format stream-json --session-id/--resume/--fork-session --permission-mode --allowedTools/--disallowedTools --max-budget-usd --json-schema --no-session-persistence --bare/--restricted --model` (installed 2.1.332 help). Subscription auth works; `--bare` would require `ANTHROPIC_API_KEY` (not available → do not use).
- T3 route: provider `claudeAgent` ready, models claude-opus-5-5 (default), claude-sonnet-5-5, others; effort/fast/ultracode options (`~/.t3/caches/claudeAgent.json`). The same T3 process tree is what runs this worker, so "separate checker" = a distinct `delegate_task` child (fresh thread, different model, read-only brief), not a nested Claude spawn.
- Usage coverage: Claude stream-json `result` carries tokens/cost for a headless CLI run; for T3 children usage is in T3 thread activity (not read here). Treat as unknown until a qualification run captures it.

## 6. Existing T3 bridge (summary)

`t3 thread list|start|send|show`, `t3 project add|remove|rename`, `t3 environment link|list`; MCP `delegate_task`/`task_status`/`task_cancel`/`t3_thread_read|send|interrupt`. Authorization to the running server (`127.0.0.1:3773`) is by T3's own pairing/token; HIVE must obtain it through T3 (`t3`/MCP), never from files. Server `runtimeMode` for children: `full-access` (inherited) — scope must be narrowed per child (worktree via T3 `isolation`/`workspaceStrategy`; read-only agent for checker).

## 7. Gaps

1. No HIVE harness adapter exists (`git grep opencode` hits only reports/docs; `src/hive` has none). A02 "no exercised Codex App Server bridge" still true.
2. No admission path for a multi-turn harness on resident GPT: role caps 4096/2048, `gpu_concurrency=1`, no lease around direct `:1234`; OpenCode's declared model lacks context limit; prompt size vs 32k×4 unverified (possible context failure or silent truncation).
3. **Disk is tight: C: 1.28 GiB and D: 1.31 GiB free** (reserve 512 MiB). `opencode.db` already 1.3 GB on C:; Codex wants 5 GiB. Any OpenCode/Codex qualification run will write to C: data dirs outside P01 admission.
4. OpenCode global MCP (ruflo npx, studio-brain) and `snapshot` default (false only under `D:\`) → unscoped side effects/disk growth.
5. Codex: elevated sandbox provisioning failed; no standalone owner/daemon; T3 and Desktop both run separate app-servers — owner ambiguity unless every Codex task is T3-owned.
6. Usage/cost: OpenCode exposes tokens natively; Codex/Claude via T3 unproven → "unknown" until captured. No double counting of gateway vs harness (direct `:1234` calls are invisible to HIVE ledger).
7. `/session/status` and abort verified only from installed SDK types, not exercised.
8. Source repair contract (frozen `ce512f7…` cohort) requires route evidence that runtime HIVE proposed the patch; nothing has run.

## 8. Minimal adapter proposal (for P03 worker; not implemented)

One thin module `src/hive/harness_adapter.py` (new; not shared source) with a common record `{task, revision, operation_key, invocation_id, route, native_session_id, turn, owner, cursor, output_refs, check_refs, usage{in,out,cache_r,cache_w,coverage}}` and three drivers:
- **opencode**: launch via existing `bounded.run_bounded` (tree-safe) as `opencode run --format json --dir <owned worktree> -m lmstudio/openai/gpt-oss-20b --agent build` with a dedicated `OPENCODE_CONFIG` (no MCP, `snapshot:false`, model `limit.context` set, explicit `permission` deny-by-default except edit/bash in worktree) and `XDG_DATA_HOME`/`OPENCODE_*` data on D:; parse JSON events + `opencode export <id>`; cancel = `serve`+`/session/{id}/abort` or process-tree stop; recover = `-s <id>`.
- **t3 (codex, claude)**: thin client over T3 (`t3 thread …` / MCP `delegate_task`, `task_status`, `task_cancel`); T3 stays sole owner; HIVE stores only `{providerInstanceId, model, thread/task id, cursor}`.
- **admission**: wrap every harness run in one `resource_leases.reserve(category="local_inference")`-style hold that blocks other local work (`gpu_concurrency=1`) — requires an **integrator-owned** change to allow a harness-sized declared envelope (current 4096/2048 cap) or a new `harness` category; plus `disk_admission` demand for worktree + data dir. Until then, run harness qualification only while no HIVE lease is live and label usage "harness-direct, outside lease". Parent integrates after P01/P02 release; this worker touches none of the shared files.

## 9. Proposed qualification commands (not run; each needs coordinator go, disk check first)

```powershell
# 0 pre: free space, no live lease, no active Modly/GPU work (modly-coordination.ndjson)
Get-PSDrive C,D; lms ps
# 1 OpenCode read/edit/check, isolated config+data on D:, local gpt-oss only
$env:OPENCODE_CONFIG='D:/hive-work-p03/opencode.p03.json'      # no mcp, snapshot:false, gpt-oss limit.context=32768
$env:XDG_DATA_HOME='D:/hive-work-p03/oc-data'                  # verify with: opencode debug paths
opencode debug config        # must show only lmstudio provider, no mcp
opencode run --dir <owned-worktree> -m lmstudio/openai/gpt-oss-20b --agent build --format json "<read file, apply scoped patch, run checker>" > run.jsonl
opencode export <sessionID> > session.json
# 2 recovery: kill only that PID tree (never by image name), then
opencode run -s <sessionID> --dir <worktree> -m lmstudio/openai/gpt-oss-20b --format json "continue"
# 3 Codex via T3 (one owner): delegate_task provider=codex (read-only brief), observe with task_status, cancel with task_cancel; capture thread id
# 4 Claude via T3: delegate_task provider=claudeAgent model=claude-opus-5-5 (separate checker, read-only) on the produced change.patch
# 5 independent behaviour check (existing): python build/engine-20261204/autonomous/check_maintenance_history_source.py <candidate>
```
Output/storage requirements: per run `run.jsonl` + `session.json` + patches ≈ well under 10 MB; OpenCode data dir must be redirected off C:; worktree and logs on a volume with ≥ (demand + 512 MiB reserve) after P01 admission; expect `opencode.db`/Codex rollout growth if not redirected. Record actual provider/model, versions, tokens (OpenCode export; T3 thread usage if exposed), and keep results labeled "real local" vs "T3-delegated".

## Not claimed

No qualification, no read/edit/check evidence, no Codex start/observe/control/recovery exercised, no Claude separate-check run, no shared admission integration, no usage totals. Findings are installed-interface discovery plus read-only status queries.
