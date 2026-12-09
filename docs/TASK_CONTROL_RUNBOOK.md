# Task control surface runbook (Prompt 04 operator surface)

Requirement `hive-cohesive-20261204-r1`. Source `C:/hive-work/cmp`, branch `build/prototype`. This is the CLI and loopback-console surface over the canonical task facade (`task_control.py`, owned by the integration worker). It is local staging only.

## What this surface is, and is not

- It **reads** one task's canonical projection, **enqueues** typed intents (ask, steer, enqueue, new_task, promote) and **requests** per-task pause/resume/cancel. The facade validates, persists and dedupes; the registered supervisor does all execution.
- It **never** runs a task, calls a model, loads or swaps weights, starts a thread/process/scheduler, or opens a second queue. A test pins that `task_cli.py` imports no execution, model, threading, process or network module.
- `status`, `pending`, `outputs` and projection reads cost zero inference. Every response carries `surface_model_calls: 0`.
- A host (T3) observation recorded with `bind` is **provenance only**. It grants no execution or control authority. T3 owns its native sessions.

### Explicit A01 native integration gap

Installed T3 native `/side` forks the session and **immediately starts a turn** with the composer-selected model. No HIVE pre-reply hook is exposed. **This bridge does not intercept, replace or pre-route native `/side`.** What it provides is a CLI/HTTP path through which a host (or Ian) can enqueue a HIVE side question that the supervisor answers later from a persisted snapshot. Native `/side` projection, artifact access and reconnect evidence remain a separate, still-open A01 item and must not be claimed from this bridge's evidence. The scope text appears in `hive task --help`, in every `status` response (`scope_notice`) and on the console page.

## CLI

`hive --store <store> task <command>` (the store must already exist; a typo never creates one). Output is JSON; refusals exit 2 with `{"error": ...}` on stderr.

| Command | Intent kind | Notes |
|---|---|---|
| `status <task> [--since N]` | read | state, revision, cursor, controls, usage, projection. `--since` reports `changed_since`. |
| `ask <task> "text" [--evidence REF:SHA256 ...]` | ask | Enqueues a read-only side question; no inference here. `--expected-revision` optional. |
| `steer <task> "text" --expected-revision N` | steer | Immutable amendment against the revision you read. |
| `pause` / `resume` / `cancel <task> --expected-revision N [--reason R]` | pause, resume, cancel | `resume --pause-intent <id>` names the held pause. Address a call with `--invocation`/`--turn`. |
| `promote <child> --into <dest> --expected-revision N [--evidence ...]` | promote | Single facade transaction; a changed destination rejects unchanged. |
| `enqueue [text] [--file contract.json] [--task T]` / `new --file contract.json` | enqueue / new_task | Contract files are one JSON object, 64 KiB max (BOM tolerated). |
| `intent --file F` (`-` = stdin) | any | Generic typed request object. Same validation as the ergonomic commands. |
| `pending` | read | Side children eligible or waiting. |
| `bind <task> --proof proof.json` | provenance | Host thread/run/project/workspace observation. Authority: none. |
| `outputs <task>` / `artifact <task> <name> [--sha256 H] --out F` | read | Manifest-listed outputs; `artifact` admits the explicit output destination through P01, then writes a new file (never overwrites) after hash check. |

Every mutating command gets an `intent_id` (`i-<24 hex>`, echoed in `request`) unless you pass `--intent-id`. **Reuse the same id on retry**: the facade deduplicates by it, so a lost reply or reconnect cannot run the intent twice. `--dry-run` validates and prints the request without calling the facade.

### Request shape (flat; one table, `PAYLOAD` in `task_cli.py`)

`kind`, `task_id`, `expected_revision`, `invocation_id`, `turn`, `intent_id` plus kind-scoped fields: ask/steer `text, evidence`; enqueue `text, contract, evidence`; new_task `text, contract`; pause/cancel `reason`; resume `reason, pause_intent_id`; promote `destination_task_id, evidence, reason`. Evidence is a list of `{ref, sha256}` (exact 64-hex hash, at most 6). Unknown kinds and fields outside the kind's scope are refused before the facade. steer/pause/resume/cancel/promote require `expected_revision` (stale requests reject unchanged).

## Truthful labels

- Controls show `native`, `emulated`, `unsupported`, or `unknown` (the projection did not say). Unreported controls are listed as `unknown`, never assumed supported.
- **Side cancel is boundary-emulated**, not a native model abort: the request is recorded and the result discarded at a supported boundary; the underlying request can keep running until positive completion is observed. The console and CLI add this note to a side child's cancel control.
- Missing or unknown usage is shown as `unknown` (coverage `unknown`), never `0`.
- The surface drops keys named evaluator/holdout/private/expected/secret/credential/token from projections as defence in depth (public process start tokens remain visible); the facade still must not supply them.

## Console canonical mode

`hive --store <store> console --canonical [--port N]` (no `--allowed-root`/`--approval`). Same authenticated loopback server: Host check, Origin and Sec-Fetch-Site checks, bearer token in the URL fragment, JSON bodies of at most 32 KiB.

- Skips legacy allocation binding, `operator_runtime.recover`, `discovery.recover` and approval/config loading, and starts no worker thread. The store must already exist.
- Legacy endpoints (`/api/status`, `/api/control` global STOP/pause/resume/rollback, `/api/submit`, `/api/operator/*`, `/api/health`) return 404. The global STOP file is **not** a canonical per-task control, and Ctrl-C does not write it in this mode. Legacy mode (`console --allowed-root ...`) is unchanged.
- Endpoints: `GET /api/canonical/projection?task=&cursor=`, `/pending`, `/outputs?task=`, `/artifact?task=&name=&sha256=`; `POST /api/canonical/intent` (requires `intent_id` on non-status kinds) and `/bind`.
- Page: task ID, projection and controls (with labels), a question/steer/promote composer whose request JSON is editable and sent exactly as shown, evidence tick-boxes from the output list, and the pending list. The page stores only the task ID, last cursor and any unconfirmed intent in `sessionStorage`. On reload it re-reads the projection for that task and cursor (read-only polling every 2 s). An intent whose reply was lost stays visible with **Resend same intent**, which reuses its `intent_id`, so reconnecting cannot duplicate execution.

## Outputs and artifacts

Only files listed in the task's own result manifests are served: work-order step `output_manifest` (relative to the step artifact's directory) the adopted `ANSWERED` side result (its own content-addressed `side_answer` only), and the source `deliver` receipt's `manifest_ref` artifact (its recorded directory must equal `deliver_dir`). A file is served only if its directory resolves inside the store root, `HIVE_SOURCE_ROOT`, `HIVE_DISK_ALT_ROOTS` or the job's recorded `placement.base`, no component is a link or reparse point, the name is a plain relative manifest name, it is at most 32 MiB, and its bytes hash exactly to the manifest value at read time (and to `sha256=` if given). Listings show name, hash, size and the reason when a file is not served; they never show raw paths. Contract-fixed work directories outside those roots are not served (fail closed).

## API assumptions to confirm with the facade owner

1. `projection(root, task_id)` returns a JSON dict with `revision` (or `requirement_revision`), `cursor` (or `event_cursor`), `state`, `kind` (`side_question` for children), `controls` (dict or list of `{kind, support|label|mode, note}`) and optional `usage` `{coverage, calls, in, out, cache_read, unknown_calls}`. Raises `KeyError` for an unknown task and `ValueError` for refusals.
2. `intent(root, request)` takes the flat request above; stale revision/turn raises `ValueError`; a repeated `intent_id` returns the original result without a second effect.
3. `root` is the Store root path. `bind_surface(root, task_id, proof)` takes the proof dict unchanged. `pending(root)` returns a list or `{pending: [...]}` of children with `task_id` (or `id`) and `state`.
4. `resume` names the held pause as `pause_intent_id`; promote's destination is `destination_task_id`; evidence refs are opaque strings (the console uses `<task>/<manifest name>`).

## Not yet done / limitations

- The facade did not exist when this surface was written; it is exercised only against a fake in `tests/test_task_cli.py` and `tests/test_task_surface.py`. **Those tests have not been run yet**, and no native, canonical-Store, or live-supervisor journey has been exercised. Parent admission is required before running them.
- The adopted side answer is exposed as `answer.json`; its evidence checkbox uses the exact Store ref needed by promotion. Cancelled and late answers are not served as current results.
- No native `/side` interception (A01 gap), no T3 session ownership, no HTTP inference cancel. Console artifact serving is capped at 32 MiB.

Coordinator integration: the initial surface/legacy check passed 42 tests with 2 platform symlink skips, under D: reservation dk-f5001da0fb81 (released). The core was changing during that run, so it is not final exact-source acceptance. Added existing-database and ancestor-link checks, explicit export admission, current side-answer access and facade fields for context/mode/reconciliation and addressed operations. Final integrated checks remain pending.
