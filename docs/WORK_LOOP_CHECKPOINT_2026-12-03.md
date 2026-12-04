# Observed work-loop checkpoint - 3 December 2026

The attached prototype handoff is integrated into the existing HIVE checkout,
Store, operator and Windows scheduled supervisor. A single `work launch` command
submits an ordered job and starts a worker, or hands it to the existing owner.
See [the work-order runbook](WORK_ORDER_RUNBOOK.md) and
[the real acceptance evidence](work-loop-20261203/acceptance.json).

Two real, already-public MOM output folders completed the same three-step job:
audit references, produce a canonical file inventory through the existing
admitted M2 tool, and package the supported web files. The observers reopened
each result. A separate acceptance read compared the ZIP member names and bytes
to the source and checked every inventory row's path and size.

| Input | Audit route | Inventory | Preview | Worker PID |
| --- | --- | --- | --- | --- |
| coach-setup | page rejected; styles accepted | 11 rows | 10 files | 30772 |
| gala | remembered styles accepted first | 32 rows | 32 files | 30788 |

The scheduled process stopped and restarted between these jobs while keeping the
same Store. The `mom-site-preview` workflow now has two distinct successful input
manifests and provenance `repeated-verified-sequence`. Without an operator's
`save_as` name, a second successful distinct input automatically creates a
parameterized `workflow-<signature>` entry. Reuse still runs the observers.

The initial `compare` folder had no `index.html` and remains BLOCKED, with its
attempt trace. It did not stop the next job. That run exposed an unhelpful
generic missing-artifact error; the final code preserves the observer's actual
missing-entry-page finding. Both accepted jobs used zero model calls and zero
model tokens. The accepted-deliverables-per-10,000-tokens ratio is undefined for
these zero-token runs.

## Verification

- Existing supervisor, source workflow and goal-runner regressions together with
  the initial new checks: 85 passed. Later accounting/pause/budget fixes received
  focused checks below; this is not a full historical suite claim.
- Final work-order and site-tool tests: 20 passed, including fresh-process
  resume, automatic workflow naming, same-action adapter rework, changed input
  and artifact rejection, executable pins, bounded observer time, pause and
  interrupted adapter accounting. [JUnit](work-loop-20261203/checks.xml).
- Tester Army 0.21.1: two CLI journeys passed with zero model calls, using the
  existing configuration. [Report](work-loop-20261203/e2e-report.json).
- Real Windows scheduled process restart and second-site reuse passed. No host
  reboot, browser rendering, physical phone or live local model was exercised.

The existing resource envelope remains at 3,249 calibration tokens and 374.521
active inference seconds, with no live or unknown leases. No grant, budget reset,
new paid inference or model admission occurred. The six prior Android/source
jobs retain their previous outcomes and visual gates.

## Scope

Audits cover the entry page and one level of CSS URL references. They report
missing/out-of-scope assets; accurate reporting satisfies an audit. In particular,
Gala references shared assets outside its selected folder. A byte-faithful ZIP
is an inspectable folder export, not proof of standalone offline operation or
visual correctness.

The mind is rule based and retains successful routes. Registered trusted tools
support same-action revision using the prior artifact and observer discrepancy;
their programs are pinned and time/output bounded. Opaque usage is unknown,
including interrupted attempts. New code generation/admission, model-weight
improvement, general request-to-workflow synthesis and optional model-directed
action selection remain outside this checkpoint. Existing source jobs and
admission/rollback mechanisms continue through their established paths.

The public ZIP is a source checkpoint, not a replacement for the earlier
packaged runtime or accepted experimental baseline. Export identity and clean
tracked state are recorded in its `SNAPSHOT_MANIFEST.json`.
