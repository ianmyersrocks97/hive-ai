# C3 worker spec — capability-gap discovery (bounded experiment, independent evaluation)

Repo D:/Repos/hive-ai, branch build/working-prototype (C1+C2 just landed: src/hive/goal_runner.py,
configs/capability_types.json, tests/test_goal_runner.py). Do NOT commit; conductor commits. LF line endings.
Do not touch evaluator/m1, evaluator/m2, build/m2, configs/m2_*, configs/operator_policy.json, docs/M*_PROTOCOL.md.
Read only: src/hive/goal_runner.py, configs/capability_types.json, src/hive/operator_runtime.py (run_task, _txn,
_counters/_bump, independent_verify), src/hive/m2_model.py (Model client + approval gate; reuse it, do not fork it
unless its policy coupling forces a thin subclass), src/hive/experiment_compare.py (run_isolated / _run_container
contract), scripts/m2_stub_server.py (stub LLM for tests), and evaluator/m2/oracle.py (style only).

## Workload and the gap (real, from the suggested MOM Inc reconciliation workload)
Deliverable `inventory_diff`: compare a BEFORE and an AFTER inventory and report additions, removals and changes.
No registered capability produces it (C2 records it as a gap today).

### 1. Smallest missing step (planner change in goal_runner.py)
When no plan exists, compute the minimal missing typed step instead of a blanket gap: for each input, the most
normalised type reachable through eligible single-input capabilities (inventory_file -> canonical_rows via convert).
Gap signature = (that common type, arity = number of inputs, ordered=true, out = deliverable). For inventory_diff
that is `canonical_rows x2 (ordered: [before, after]) -> inventory_diff`, with partial plan
[convert(input:0), convert(input:1)]. Store `missing_step` and `partial_plan` on the gap (dedup key now includes the
missing-step signature). Keep everything else in the gap record.

### 2. Frozen experiment protocol (before any candidate is generated)
New module src/hive/discovery.py. `open_experiment(store, gap_key)` -> durable record `operator/discovery/<exp_id>`:
frozen = {gap signature, behaviour spec text, I/O envelope, output canonical form, dev fixture set sha256, acceptance
set sha256 (hash only), evaluator path+pin, baselines, budget, admission criteria}; exp_id/frozen_sha = sha of frozen.
Dedup: at most one non-terminal experiment per gap; at most 2 experiments per gap ever (retry depth bound);
discovery never opens gaps itself (no recursion). Persist before generation.
Behaviour spec (put it in configs/capability_types.json under types.inventory_diff and in the frozen protocol):
input env {"files":[{"format":"json","text":<canonical rows BEFORE>},{"format":"json","text":<AFTER>}]} where each
text is convert's canonical output (JSON array of {id,group,bytes}, ids unique). Output: one JSON text
{"added":[rows only in AFTER],"removed":[rows only in BEFORE],"changed":[{"id","before":{"group","bytes"},
"after":{"group","bytes"}}],"unchanged":<int>}, every list sorted by id, rows as {"bytes","group","id"},
serialised json.dumps(obj, sort_keys=True, separators=(",",":")).

### 3. Fixtures and the evaluation authority (independent of the proposer)
evaluator/c3/: oracle.py (independent reference implementation, stdlib only), gen_public.py (deterministic 6 dev
cases incl. empty-diff, all-added, all-removed, group-only change, bytes-only change, mixed), gen_private.py
(acceptance cases from a random seed written ONLY to .hive/c3-private/ (gitignored) with their answers; >= 20 cases
incl. edge cases: unicode ids, ids that sort differently as numbers vs text, 256-row files, identical files, empty
AFTER?? (not allowed: convert needs >= 1 row — use 1-row files)). evaluate.py = the independent evaluator, run as
a separate `python -I` process: loads the candidate body by hash, runs it in the container backend over the private
cases (batch them inside ONE container run via a small harness wrapper), compares to oracle answers, writes an
evaluation receipt {schema "hive-c3-evaluation-receipt-v1", exp_id, frozen_sha, candidate_sha256, evaluator pin,
n, pass_count, per-case result hashes (no answers), baselines, verdict PASS iff pass_count == n, at}. The proposer
side (discovery.py) never reads .hive/c3-private or the answers; enforce by construction + a test that the prompt
and the proposer's process inputs contain no private-case bytes.

### 4. Proposals (local model, bounded)
Proposer = local LM Studio openai/gpt-oss-20b through the existing Model client (approval gate + call log +
weight/identity checks). Use a NEW approval file build/c-series/c3_inference_approval.json with caps = the budget
below (write it; label authority: "HIVE build prompt 24 Nov 2026 §6 defaults, owner-approved build"). Prompt: the
frozen behaviour spec + the 6 dev cases (inputs+expected) + previous candidate's dev failures (truncated) — nothing
else. Ask for `def run(env: dict) -> str` only; system prompt includes "Reasoning: low". Parse the code block,
static-check it (ast parse, no imports outside json, no open/exec/eval/__import__/os/sys/subprocess/socket), wrap
it for the container executor, run on dev cases in ONE container run. Only a dev-perfect candidate goes to the
independent evaluator. Distinct candidates = distinct body sha256.
Budget (frozen, cumulative per experiment AND a global C3 ledger in the store that new experiments cannot reset):
6 model calls, 3 distinct proposals, 12 container runs (dev + evaluator + baseline runs all count), 36,000 input
tokens, 6,000 output tokens (use each reply's reported usage; if absent, count chars/4 and label it estimated),
15 minutes wall. Check BEFORE every call/run; exhaustion -> experiment BUDGET_EXHAUSTED, gap stays OPEN with
evidence, no candidate promoted. STOP file checked before every call/run; propagates; survives restart (recover()
turns RUNNING experiments into INTERRUPTED; resume continues with the same ledger, never a fresh allocation).
If max_tokens per call must be set, use 2000 (output cap still binds).

### 5. Baselines (reported, frozen up front)
- unchanged HIVE: no capability for the gap -> 0 / n (state it, it is measured by the planner refusing).
- scripted baseline: evaluator/c3/baseline_script.py, a straightforward hand-written diff (label it hand-written);
  evaluated by evaluate.py on the same private cases in the same way (counts against the container budget).
- matched-budget search over existing M2 views: state "not expressible: no view produces inventory_diff" (cite the
  view inventory), not run.
The report must say plainly if the candidate only ties the scripted baseline (expected): that is mechanism
evidence, NOT a learning advantage.

### 6. Goal integration (ordinary path)
run_goal: when the plan is UNRESOLVED with a missing_step whose gap has no non-terminal/accepted experiment and the
contract permissions allow discovery, open the experiment and set goal state DISCOVERY_QUEUED (goal contract's
permissions get `discovery: true` only when the submitter passes allow_discovery=True; console checkbox + CLI flag
--allow-discovery; default false -> plain UNRESOLVED). `hive operator discover run <exp_id>` and the console thread
run the experiment. Experiment terminal states: CANDIDATE_PASSED (awaiting admission — C4 does admission; do NOT
register or execute the candidate in goals yet), NO_QUALIFYING_CANDIDATE, BUDGET_EXHAUSTED, STOPPED. Goal record
links exp_id and shows the experiment state in /api/operator `goals` and a `discoveries` list.

## Tests: tests/test_discovery.py (stub LLM from scripts/m2_stub_server.py; no real model in tests)
gap minimal-step signature + dedup; frozen protocol persisted before the first call and unchanged after; stub
returns a correct candidate -> dev pass -> evaluator PASS receipt (real container test marked like existing docker
tests; one unit path may monkeypatch the container); stub returns wrong code -> NO_QUALIFYING / exhaustion with
budget never exceeded; global ledger not reset by a second experiment; STOP before call; restart mid-experiment ->
INTERRUPTED then resume with the same ledger; forbidden-code static check; proposer inputs contain no private bytes;
evaluator verdict cannot be produced by discovery.py (it only reads the receipt and re-checks its hashes).

## Real run (evidence; this is the point of C3)
Load the model: `lms load openai/gpt-oss-20b --context-length 32768 --gpu max` (check `nvidia-smi` first: if more
than ~4 GB VRAM is already used by something else, report and stop instead). Submit a real goal through the console
API (or CLI) with --allow-discovery: "Compare the before and after production inventories and report what was
added, removed or changed" on two snapshots made with `hive operator snapshot-dir` from a READ-ONLY COPY of a real
MOM Inc production folder (e.g. copy a subtree of D:/production or D:/MOM Rig into build/c-series/c3-inputs/before,
then make an AFTER copy with a few files added/removed/resized). Run the experiment to a terminal state. Record peak
VRAM (nvidia-smi before/after/peak), wall time, calls, tokens, container runs in build/c-series/c3-run/summary.json.
Then demonstrate the budget-exhaustion path for real with a deliberately lower budget on a second gap-free fixture
only if it can be done without spending the main budget; otherwise the stub test is the exhaustion evidence (say so).
Unload the model afterwards (`lms unload --all`).

## Report back (<= 400 words): files changed, test commands + counts, real-run summary path, experiment terminal
state, candidate sha, evaluator receipt sha + pass_count/n, baseline numbers, usage (calls/tokens/container runs/
wall/VRAM peak), and anything not done. Do not run the full suite. pytest with --basetemp D:/tmp/c3 -p no:cacheprovider.
