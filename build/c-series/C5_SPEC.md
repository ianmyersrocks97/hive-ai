# C5 worker spec — active qualified-model dispatch (shadow -> canary -> active) for the discovery proposer

Repo D:/Repos/hive-ai @ 2286acf (C1–C4 committed). Do NOT commit. LF. No new deps. No paid/remote model calls.
Forbidden: evaluator/*, build/m2, build/c-series/c3-run, build/c-series/c4-run, configs/m2_*, configs/operator_policy.json.
Read only: src/hive/model_route.py (whole; it is short), the MODEL_ROUTE part of src/hive/decision_gateway.py,
src/hive/discovery.py (where the proposer Model client is built and called), src/hive/m2_model.py (Model.__init__,
call, list_models), tests/test_model_route_shadow.py (patterns), scripts/m2_stub_server.py.

## Verify first (record the finding in your report)
The prior review said routing records a recommendation but never changes the executed model, even in canary/active
(`switch_executed` always false). Confirm from the code.

## Build (smallest change that makes the decision real for ONE task class)
Task class `c3-proposal` (the discovery proposer). New config configs/model_dispatch.json: mode per task class
(shadow|canary|active; default shadow), canary_limit (e.g. 1 dispatch), qualified inventory = models with MEASURED
evidence only (openai/gpt-oss-20b: cite M2 report + C3 run receipts; anything unmeasured is ineligible), fallback
"P0" = no model: the experiment stops proposing and ends with a recorded MODEL_UNAVAILABLE / fallback reason, its
ledger intact, nothing promoted.
- shadow: log decision, execute the requested model (current behaviour).
- canary: execute the routed model for the first canary_limit dispatches of the class (persisted count, survives
  restart), then shadow.
- active: always execute the routed model.
Before dispatch validate identity/readiness: the routed model id is in the qualified inventory, `list_models()` on
the endpoint shows it loaded, context fits, the experiment budget has room. Record per dispatch (append-only JSONL
beside the experiment's model log, and on the experiment record): requested model, routed model, executed model,
the model id the endpoint REPORTED in its reply, mode, reason codes, call id, latency, tokens in/out, error, cost
usd 0.0 (local). `switch_executed` true only when executed != requested. A simulated routing event is not dispatch.
Failures: unavailable model, timeout, reply verification failure, STOP, budget exhaustion -> fallback P0 path,
no corruption of the experiment record, budget never exceeded, no retry storm (existing transport_retries only).

## Tests: tests/test_model_dispatch.py (stub server; no real model)
shadow executes requested; canary executes routed for N then shadow, count persists across reopen; active executes
routed; unqualified/unmeasured model never executed; endpoint not listing the model -> fallback P0, experiment
record consistent, ledger unchanged except the attempted call if one was made; timeout -> fallback; STOP -> no call;
budget exhausted -> no call; reported model id mismatch -> refused + recorded.

## Real evidence -> build/c-series/c5-run/summary.json (local model, $0)
Load gpt-oss-20b (`lms load openai/gpt-oss-20b --context-length 32768 --gpu max`; note VRAM before/peak/after).
Open a FRESH experiment on a COPY of the c4-run store (or a scratch store with a fresh inventory_diff gap and
allow_discovery) with the proposer REQUESTING an unqualified model id (e.g. "local/unmeasured-model") under mode
active: the router must route to openai/gpt-oss-20b, ONE real call executes, and the endpoint-reported model id
must equal the routed id (switch_executed true). Use a lowered budget (2 calls, 1 proposal, 4 container runs)
recorded in the frozen protocol. Then a controlled failure: route to a qualified-but-not-loaded condition (unload
the model first, or point the endpoint at a closed port) -> P0 fallback, experiment terminal state recorded, no
budget overrun. Unload the model at the end (`lms unload --all`).

## Report (<= 300 words): finding on the old behaviour, files changed, test command + counts, summary path,
requested/routed/executed/reported ids, call id, latency/tokens, fallback result, anything not done.
pytest --basetemp D:/tmp/c5 -p no:cacheprovider (test_model_dispatch, test_discovery, test_model_route_shadow).
