"""HIVE CLI: all commands are local; no external action tools are exposed."""
from __future__ import annotations
import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

from .checkpoint_manager import Checkpoints
from .context_policy import ContextPolicy, DispatchBlocked
from .learning_policy import Policy
from .memory_store import MemoryStore
from .orchestrator import Executor, code_version, config_hash, inspect_evidence, load_config, worker_lock
from .storage import Store, _alive
from .task_packet import TaskPacketCompiler
from .task_spec import load_tasks
from .verifier import verify


def parser():
    p = argparse.ArgumentParser(prog="hive")
    p.add_argument("--store", default=".hive", help="Durable local state directory")
    sub = p.add_subparsers(dest="command", required=True)
    doctor = sub.add_parser("doctor"); doctor.add_argument("--config")
    doctor.add_argument("--offline", action="store_true", help="Do not contact endpoints or sandbox daemon")
    tasks = sub.add_parser("tasks"); tasks.add_argument("--seed", type=int, default=42)
    run = sub.add_parser("run")
    task_input = run.add_mutually_exclusive_group(required=True)
    task_input.add_argument("--task"); task_input.add_argument("--task-file")
    run.add_argument("--config")
    run.add_argument("--route", choices=["auto", "local_direct", "local_tool", "tool"], default="auto")
    run.add_argument("--enqueue-only", action="store_true")
    video = sub.add_parser("video", help="Run a bounded, resumable video subtitle and clip mission")
    video.add_argument("--mission", required=True); video.add_argument("--config")
    data = sub.add_parser("data", help="Run a pinned CSV/JSON structured-data mission")
    data.add_argument("--manifest", required=True)
    data.add_argument("--approval", help="Separate finite operator approval for local inference")
    learn = sub.add_parser("learn", help="Run a frozen, source-disjoint quarantined candidate comparison")
    learn.add_argument("--plan", required=True)
    learn.add_argument("--approval")
    console = sub.add_parser("console", help="Start the authenticated local operator console")
    console.add_argument("--allowed-root", help="required unless --canonical")
    console.add_argument("--port", type=int, default=8765)
    console.add_argument("--approval")
    console.add_argument("--canonical", action="store_true", help="canonical task bridge: read/enqueue/control per task only; no legacy allocation, recovery, STOP or execution")
    from . import task_cli
    task_cli.register(sub)
    from . import selection_pipeline
    selection_pipeline.register_cli(sub)
    from . import workflow_graph
    workflow_graph.register(sub)
    from . import pantheon_cli
    pantheon_cli.register(sub)
    op = sub.add_parser("operator", help="Operator Prototype: retained M2 capabilities on owner inputs (zero model calls)")
    op_cmd = op.add_subparsers(dest="op_command", required=True)
    op_launch = op_cmd.add_parser("launch", help="Import the accepted capabilities (idempotent) and open the console")
    op_launch.add_argument("--allowed-root", required=True); op_launch.add_argument("--port", type=int, default=8765)
    op_launch.add_argument("--no-browser", action="store_true")
    op_cmd.add_parser("import"); op_cmd.add_parser("status"); op_cmd.add_parser("readiness"); op_cmd.add_parser("export-bundle")
    op_run = op_cmd.add_parser("run"); op_run.add_argument("op", choices=["convert", "merge"]); op_run.add_argument("sources", nargs="+")
    op_run.add_argument("--allowed-root", required=True)
    op_goal = op_cmd.add_parser("goal", help="Submit a goal; a typed plan is built from registered capabilities and executed")
    op_goal.add_argument("text"); op_goal.add_argument("sources", nargs="+"); op_goal.add_argument("--allowed-root", required=True)
    op_goal.add_argument("--deliverable", choices=__import__("hive.goal_runner", fromlist=["types"]).types()["deliverables"])
    op_goal.add_argument("--allow-discovery", action="store_true", help="Let an unresolved typed gap open ONE bounded C3 discovery experiment")
    # --- P-A: stored plans (plan computes + persists, run-plan reloads and runs it with 0 model calls) ---
    op_plan = op_cmd.add_parser("plan", help="Compute and persist a validated plan for a goal without running it")
    op_plan.add_argument("text"); op_plan.add_argument("sources", nargs="+"); op_plan.add_argument("--allowed-root", required=True)
    op_plan.add_argument("--deliverable", choices=__import__("hive.goal_runner", fromlist=["types"]).types()["deliverables"])
    op_runplan = op_cmd.add_parser("run-plan", help="Re-validate and run the stored plan of a PLANNED goal (no replanning, 0 model calls)")
    op_runplan.add_argument("goal_id"); op_runplan.add_argument("--allowed-root", required=True)
    # --- end P-A ---
    op_disc = op_cmd.add_parser("discover", help="C3 capability-gap discovery experiments").add_subparsers(dest="disc_command", required=True)
    op_disc_run = op_disc.add_parser("run", help="Run or resume one frozen experiment to a terminal state")
    op_disc_run.add_argument("exp_id")
    op_disc_run.add_argument("--model", default=None, help="Explicit backend request (authoritative; a hosted backend also needs an experiment opened for it); default = the backend frozen in the experiment's model_choice, else gpt-oss")
    op_disc_run.add_argument("--input-file", action="append", default=[], help="A real input file: a hosted backend refuses any prompt that contains it (repeatable)")
    op_disc.add_parser("list")
    for name in ("rollback", "reselect", "revoke"):
        op_cmd.add_parser(name).add_argument("op", choices=["convert", "merge"])
    op_snap = op_cmd.add_parser("snapshot-dir", help="Preparation adapter inventory-snapshot-v1: folder -> id,group,bytes CSV")
    op_snap.add_argument("directory"); op_snap.add_argument("--out", required=True); op_snap.add_argument("--group-by", choices=["top", "ext"], default="top")
    op_snap.add_argument("--format", choices=["csv", "json"], default="csv")
    for name, h, extra in (("acquisitions", "Acquisition runs and discovery/improve experiments with their phase", None), ("overview", "Small status view: store, capability counts, last runs, ledger line", None),
                           ("receipt", "Show a goal receipt: plan, versions used, verdict, model calls, elapsed, artifacts", "goal_id")):
        q = op_cmd.add_parser(name, help=h); q.add_argument("--json", action="store_true")
        if extra:
            q.add_argument(extra)
    op_cap = op_cmd.add_parser("cap", help="Discovered/retained capabilities: list, show history, signed revoke/rollback, improve").add_subparsers(dest="cap_command", required=True)
    for name, h in (("list", "Every capability version with lifecycle, provenance, receipt id, admitted_at"), ("show", "Signed version history of one capability"),
                    ("revoke", "Signed revoke of one version (admission key)"), ("rollback", "Signed rollback to the previous admitted version (admission key)"),
                    ("author", "Operator-authored body for an existing contract: same gates as a proposed one, 0 model calls, signed route operator-authored"),
                    ("improve", "Explicit request for a new version of an admitted capability (bounded, evaluated, signed on success)")):
        q = op_cap.add_parser(name, help=h); q.add_argument("--json", action="store_true")
        if name != "list":
            q.add_argument("cap_id")
        if name == "author":
            q.add_argument("body", help="file defining def run(env) -> str"); q.add_argument("--author", required=True, help="author label recorded in the signed statement")
        if name in ("revoke", "rollback", "improve", "author"):
            q.add_argument("--key", help="admission private key (default %%USERPROFILE%%/.hive-admission/admission_ed25519)")
        if name == "revoke":
            q.add_argument("--reason", required=True); q.add_argument("--version", type=int, help="default: the active version")
        if name == "improve":
            g = q.add_mutually_exclusive_group(required=True)
            g.add_argument("--objective", help="failure_class:wrong_output | failure_class:run_error")
            g.add_argument("--upgrade", action="store_true", help="a new version under the repo's newer contract (same capability and output type, higher semver)")
    # --- WO-02: durable supervisor (all new) ---
    job = sub.add_parser("job", help="Supervisor job queue (new)")
    job_cmd = job.add_subparsers(dest="job_command", required=True)
    j_sub = job_cmd.add_parser("submit", help="Queue a goal for the supervisor")
    j_sub.add_argument("text"); j_sub.add_argument("sources", nargs="+"); j_sub.add_argument("--allowed-root", required=True)
    j_sub.add_argument("--deliverable", choices=__import__("hive.goal_runner", fromlist=["types"]).types()["deliverables"])
    j_sub.add_argument("--allow-discovery", action="store_true")
    j_st = job_cmd.add_parser("status"); j_st.add_argument("job", nargs="?"); j_st.add_argument("--json", action="store_true")
    j_res = job_cmd.add_parser("result"); j_res.add_argument("job"); j_res.add_argument("--json", action="store_true")
    job_cmd.add_parser("stop").add_argument("job")
    j_fb = job_cmd.add_parser("feedback", help="Report a verified-but-wrong result as a failure episode (never changes the job record)")
    j_fb.add_argument("job"); j_fb.add_argument("--capability", required=True); j_fb.add_argument("--verdict", required=True, choices=["wrong"])
    j_fb.add_argument("--evidence", required=True, help="a file path or the evidence text")
    j_pref = job_cmd.add_parser("prefs", help="Operator preferences: report_format, max_job_wall_s").add_subparsers(dest="prefs_command", required=True)
    j_pref.add_parser("get").add_argument("key", nargs="?")
    j_set = j_pref.add_parser("set"); j_set.add_argument("key"); j_set.add_argument("value")
    sup = sub.add_parser("supervisor", help="Durable supervisor loop (new)")
    sup_cmd = sup.add_subparsers(dest="sup_command", required=True)
    s_run = sup_cmd.add_parser("run"); s_run.add_argument("--once", action="store_true"); s_run.add_argument("--max-idle-s", type=float)
    for name in ("pause", "resume", "stop", "status"):
        sup_cmd.add_parser(name)
    # --- end WO-02 ---
    # --- B8: one documented operator workflow for useful work (docs/RUNTIME_RUNBOOK.md) ---
    wk = sub.add_parser("work", help="Useful-work workflow: start, submit, run, status, inspect, pause, resume, idle, rollback, resources")
    wk_cmd = wk.add_subparsers(dest="work_command", required=True)
    w = wk_cmd.add_parser("start", help="launch the durable supervisor loop (resumes the queue; refuses if another live supervisor owns the store)"); w.add_argument("--once", action="store_true"); w.add_argument("--max-idle-s", type=float)
    w = wk_cmd.add_parser("submit", help="queue a source contract or ordered tool work order"); w.add_argument("--contract", required=True); w.add_argument("--registry")
    w.add_argument("--binding", help="optional JSON campaign requirement/acceptance binding stored as additive job metadata (order and input identity unchanged)")
    w = wk_cmd.add_parser("launch", help="submit an ordered tool job and drain the existing supervisor queue"); w.add_argument("--contract", required=True); w.add_argument("--registry"); w.add_argument("--watch", action="store_true")
    wk_cmd.add_parser("workflows", help="list verified reusable work orders")
    wk_cmd.add_parser("recipes", help="composition versions and last retained update")
    wk_cmd.add_parser("adapter-plan", help="export qualified examples and record concrete training prerequisites")
    w = wk_cmd.add_parser("improve", help="queue one bounded recipe comparison from a verified episode"); w.add_argument("--job", required=True); w.add_argument("--input", required=True)
    w = wk_cmd.add_parser("recipe-rollback", help="restore a family's preceding recipe between jobs"); w.add_argument("family"); w.add_argument("--reason", required=True)
    w = wk_cmd.add_parser("reuse", help="queue a retained workflow on another input"); w.add_argument("name"); w.add_argument("input"); w.add_argument("--goal")
    w = wk_cmd.add_parser("run", help="drive one job now (or one supervisor step without --job)"); w.add_argument("--job")
    w.add_argument("--max-steps", type=int, help="checkpoint an ordered tool job after this many completed steps")
    wk_cmd.add_parser("status", help="jobs, current step, blocker, remaining resources").add_argument("job", nargs="?")
    wk_cmd.add_parser("inspect", help="patch, preview, evidence and episode locations").add_argument("job")
    w = wk_cmd.add_parser("pause", help="no job: global checkpoint at the next step boundary. With a job: held operator pause that survives restart")
    w.add_argument("job", nargs="?"); w.add_argument("--reason")
    w = wk_cmd.add_parser("resume", help="no job: clear the global pause. With a job: --intent must name its held pause intent")
    w.add_argument("job", nargs="?"); w.add_argument("--intent")
    w = wk_cmd.add_parser("cancel", help="request the job's current Body invocation to stop; request/ack/exit/resource facts are recorded separately")
    w.add_argument("job"); w.add_argument("--reason"); w.add_argument("--invocation", help="address a specific invocation; a stale one is recorded, not applied")
    w = wk_cmd.add_parser("amend", help="append an immutable requirement amendment (advances requirement_revision; older fences go stale)")
    w.add_argument("job"); w.add_argument("--note", required=True); w.add_argument("--by", required=True)
    wk_cmd.add_parser("body", help="persistent Body handles: runner/native PID + start token, liveness, cancel/exit/resource facts").add_argument("job")
    wk_cmd.add_parser("projection", help="rebuild the job record from typed history only and compare (read-only)").add_argument("job")
    w = wk_cmd.add_parser("body-fault", help="LABELLED controlled fault for ONE exact operation id (acceptance only): suppress the Body acknowledgement after its effect")
    w.add_argument("--operation", required=True); w.add_argument("--kind", default="suppress_ack_after_effect", choices=["suppress_ack_after_effect"]); w.add_argument("--label", required=True)
    wk_cmd.add_parser("idle", help="run one eligible maintenance/consolidation cycle now (yields to waiting jobs)")
    w = wk_cmd.add_parser("rollback", help="roll a delivered job back (verifies the reverse patch) and record why"); w.add_argument("job"); w.add_argument("--reason", required=True)
    w = wk_cmd.add_parser("retry", help="requeue a FAILED job after its cause was repaired (completed steps are kept)"); w.add_argument("job"); w.add_argument("--reason", required=True)
    w = wk_cmd.add_parser("approve", help="approve one class (DESTRUCTIVE, EXTERNAL_DEPLOY, SENSITIVE_DATA, OVERSPEND) for a parked work order; then retry"); w.add_argument("job"); w.add_argument("--class", dest="approval_class", required=True); w.add_argument("--by", required=True); w.add_argument("--why")
    w = wk_cmd.add_parser("redeliver", help="rebuild a DELIVERED job's patch/preview package from its task directory (no model or build re-run)"); w.add_argument("job"); w.add_argument("--reason", required=True)
    w = wk_cmd.add_parser("reconcile", help="resolve a NEEDS_RECONCILIATION step"); w.add_argument("job"); w.add_argument("--step", required=True)
    g = w.add_mutually_exclusive_group(required=True); g.add_argument("--accept", action="store_true"); g.add_argument("--redo", action="store_true")
    w.add_argument("--authority", help="harness propose steps only: who confirms the old native/result writers stopped"); w.add_argument("--evidence", help="harness propose steps only: what proves it (a dead Mind or bare claim is not enough; model/disk holds must also be settled)")
    w.add_argument("--native-proof", help="harness propose steps with an unresolved invocation: JSON file with the observed TERMINAL native state bound to the invocation (see the refusal text for the template)")
    wk_cmd.add_parser("harness-pending", help="T3-owned harness invocations awaiting a host callback (read-only; launches nothing)")
    wk_cmd.add_parser("harness-status", help="one harness invocation record and the model/disk holds it still owns (read-only)").add_argument("invocation")
    w = wk_cmd.add_parser("harness-supply", help="file the coordinator's T3 delegate/read/control receipts (JSON path) for a pending invocation; late/stale/conflicting ones are evidence only")
    w.add_argument("invocation"); w.add_argument("--receipts", required=True)
    w = wk_cmd.add_parser("harness-supersede", help="abandon an unresolved harness invocation with evidence; releases NO holds and stops nothing")
    w.add_argument("invocation"); w.add_argument("--authority", required=True); w.add_argument("--evidence", required=True)
    w.add_argument("--native-proof", help="JSON file: observed terminal native state bound to this invocation; REQUIRED for DISPATCHED/UNKNOWN/HOST_PENDING invocations whose native work is not provably stopped")
    w = wk_cmd.add_parser("harness-reconcile", help="record completion evidence for one UNKNOWN coding_harness model lease (existing reconcile_harness)")
    w.add_argument("reservation"); w.add_argument("--authority", required=True); w.add_argument("--evidence", required=True)
    w = wk_cmd.add_parser("visual", help="a job awaiting its contract-required visual result: print what the receipt must bind, or file the parent's emulator/device receipt"); w.add_argument("job"); w.add_argument("--receipt")
    w = wk_cmd.add_parser("reclassify", help="append-only correction: a job delivered without its REQUIRED visual result becomes AWAITING_CHECK (its skill is retired pending the visual)"); w.add_argument("job"); w.add_argument("--reason", required=True); w.add_argument("--by", required=True)
    w = wk_cmd.add_parser("skill-run", help="retrieve + select + INVOKE a retained skill (execute_skill) for a current contract; refused while a base job's visual gate is unresolved"); w.add_argument("--contract", required=True); w.add_argument("--skill")
    w = wk_cmd.add_parser("resources-migrate", help="one-time, idempotent: upgrade the canonical accounting store to amendment v2 and import scratch-store usage (actual vs stub split)"); w.add_argument("--import", dest="imports", action="append")
    wk_cmd.add_parser("resources", help="lease envelope: ceilings, usage, live leases, throughput, money boundary")
    w = wk_cmd.add_parser("disk-release", help="confirm an uncertain disk writer stopped; retains operator authority and evidence")
    w.add_argument("reservation"); w.add_argument("--authority", required=True); w.add_argument("--evidence", required=True)
    w = wk_cmd.add_parser("authorize-campaign", help="record explicit local campaign authority without aggregate caps; keeps accounting and safety gates")
    w.add_argument("--authorization-id", required=True); w.add_argument("--authority", required=True)
    w.add_argument("--planning-target-s", type=int, default=14400, help="advisory planning target, never an expiry")
    w = wk_cmd.add_parser("close-campaign", help="close local campaign authority after settling its operations; keeps all usage")
    w.add_argument("--authorization-id", required=True); w.add_argument("--reason", required=True)
    w = wk_cmd.add_parser("model-lifecycle", help="explicit measured local model operation under the existing exclusive resource lease")
    w.add_argument("operation", choices=("load", "unload", "cold-reload", "switch"))
    w.add_argument("--source"); w.add_argument("--target"); w.add_argument("--context", type=int); w.add_argument("--parallel", type=int)
    w.add_argument("--timeout-s", type=int, default=300); w.add_argument("--operation-key")
    w = wk_cmd.add_parser("model-reconcile", help="reconcile an uncertain lifecycle operation against exact idle inventory and exited processes")
    w.add_argument("operation_key"); w.add_argument("--expected-sessions", required=True, help="JSON file with the exact inspected model sessions")
    w = wk_cmd.add_parser("validation-window", help="record an explicitly authorized finite local window; preserves all usage")
    w.add_argument("--authorization-id", required=True); w.add_argument("--seconds", type=int, required=True)
    w.add_argument("--tokens", type=int, required=True); w.add_argument("--authority", required=True)
    w = wk_cmd.add_parser("close-validation-window", help="end the current finite window without resetting usage; refuses unsettled reservations")
    w.add_argument("--authorization-id", required=True); w.add_argument("--reason", required=True)
    w = wk_cmd.add_parser("grant", help="explicit, authorised raise of a ceiling (nothing renews itself)")
    w.add_argument("--active-s", type=float, default=0); w.add_argument("--in-tokens", type=int, default=0); w.add_argument("--out-tokens", type=int, default=0)
    w.add_argument("--authority", required=True); w.add_argument("--basis")
    # --- end B8 ---
    # --- WO-03: sleep cycle + sealed qualification registry (operator only) ---
    mt = sub.add_parser("maintenance", help="Sleep cycle: qualification registry, one manual cycle, status")
    mt_cmd = mt.add_subparsers(dest="maint_command", required=True)
    m_q = mt_cmd.add_parser("register-qualification", help="Register a sealed qualification set (verified against its sha; content is never stored)")
    m_q.add_argument("cap_id"); m_q.add_argument("--private-dir", required=True); m_q.add_argument("--set", required=True)
    m_d = mt_cmd.add_parser("register-devcases", help="Register public development cases; expected answers come from the contract's oracle")
    m_d.add_argument("cap_id"); m_d.add_argument("file")
    m_r = mt_cmd.add_parser("run-once", help="One manual maintenance cycle (same limits as the supervisor's)"); m_r.add_argument("--json", action="store_true")
    mt_cmd.add_parser("status")
    # --- end WO-03 ---
    loop = sub.add_parser("loop"); loop.add_argument("--config"); loop.add_argument("--limit", type=int)
    sub.add_parser("status"); sub.add_parser("stop"); sub.add_parser("resume")
    review = sub.add_parser("review", aliases=["inspect"]); review.add_argument("--run", required=True)
    compare = sub.add_parser("compare"); compare.add_argument("--a", required=True); compare.add_argument("--b", required=True)
    rollback = sub.add_parser("rollback")
    rollback_target = rollback.add_mutually_exclusive_group(required=True)
    rollback_target.add_argument("--checkpoint")
    rollback_target.add_argument("--experimental", metavar="ARTIFACT_REF")
    experiment = sub.add_parser("experiment"); experiment.add_argument("--config"); experiment.add_argument("--output")
    adaptive = sub.add_parser("adaptive", help="Execute bounded, persistent adaptive experiment rounds")
    adaptive.add_argument("--config"); adaptive.add_argument("--output")
    adaptive.add_argument("--rounds", type=int, default=3)
    adaptive.add_argument("--seed", type=int, default=20261121)
    integration = sub.add_parser("integration", help="Run the bounded governed integration mission")
    integration.add_argument("--manifest", required=True); integration.add_argument("--config"); integration.add_argument("--output")
    mission = sub.add_parser("mission", help="Run a governed video or isolated code mission")
    mission_commands = mission.add_subparsers(dest="mission_command", required=True)
    mission_run = mission_commands.add_parser("run")
    mission_run.add_argument("--manifest", required=True)
    mission_run.add_argument("--config")
    mission_run.add_argument("--approval")
    mission_run.add_argument("--allowed-root")
    pressure = sub.add_parser("pressure", help="H01-H11 engineering pressure fixtures and evidence")
    pressure_commands = pressure.add_subparsers(dest="pressure_command", required=True)
    pressure_commands.add_parser("list")
    pressure_validate = pressure_commands.add_parser("validate")
    pressure_validate.add_argument("--manifest", required=True)
    pressure_run = pressure_commands.add_parser("run")
    pressure_run.add_argument("--test", required=True)
    pressure_run.add_argument("--manifest")
    pressure_run.add_argument("--mode", choices=("fixture", "real"), default="fixture")
    pressure_run.add_argument("--output")
    pressure_compare = pressure_commands.add_parser("compare")
    pressure_compare.add_argument("--reports", nargs="+", required=True)
    pressure_compare.add_argument("--output")
    pressure_report = pressure_commands.add_parser("report")
    pressure_report.add_argument("--root")
    pressure_report.add_argument("--output")
    camp = sub.add_parser("campaign", help="Campaign limits (read-only)").add_subparsers(dest="campaign_command", required=True).add_parser("attempts", help="HIVE runtime attempts: total, per day, remaining")
    camp.add_argument("--json", action="store_true")
    camp.add_argument("--init", action="store_true", help="create the attempt ledger once (refuses if it exists)")
    camp.add_argument("--adopt", action="store_true", help="with --init: migrate an existing pre-genesis ledger, keeping its count")
    queue = sub.add_parser("queue", help="Inspect the durable authorized engineering backlog")
    queue_commands = queue.add_subparsers(dest="queue_command", required=True)
    queue_commands.add_parser("status")
    queue_init = queue_commands.add_parser("init")
    queue_init.add_argument("--manifest", required=True)
    ooda = sub.add_parser("ooda", help="Durable OODA experiment on a pinned allowlisted Git source (tool-only, zero model calls)")
    ooda_commands = ooda.add_subparsers(dest="ooda_command", required=True)
    ooda_run = ooda_commands.add_parser("run", help="Run or resume/replay one experiment from a frozen manifest")
    ooda_run.add_argument("--manifest", required=True)
    ooda_run.add_argument("--allowlist", help="Override the frozen source allowlist (default configs/experiment_sources.allowlist.json)")
    ooda_run.add_argument("--report-dir", help="Write receipt.json and REPORT.md here")
    ooda_verify = ooda_commands.add_parser("verify", help="Recompute every hash link of a finished experiment (no network)")
    ooda_verify.add_argument("--experiment-id", required=True)
    ooda_verify.add_argument("--manifest", help="Anchor the check: the operator's manifest file must equal the frozen manifest and the frozen allowlist must be the canonical one")
    ooda_cmp = ooda_commands.add_parser("compare", help="Slice E: preregistered P0/baseline/learning-off/candidate comparison (tool-only; writes <out>/receipt.json + REPORT.md)")
    ooda_cmp.add_argument("--plan", required=True)
    ooda_cmp.add_argument("--out", required=True)
    ooda_cmp.add_argument("--allowlist", help="Override the frozen source allowlist")
    reproduce = sub.add_parser("reproduce"); reproduce.add_argument("--index", required=True)
    context = sub.add_parser("context", help="Context governance report and controls")
    context_commands = context.add_subparsers(dest="context_command", required=True)
    context_report = context_commands.add_parser("report")
    context_stop = context_commands.add_parser("emergency-stop")
    context_stop.add_argument("--reason", default="operator emergency stop")
    context_clear = context_commands.add_parser("clear-emergency-stop")
    context_decide = context_commands.add_parser("decide", help="Deterministic governance decision (no model calls)")
    context_decide.add_argument("--kind", required=True)
    context_decide.add_argument("--json", dest="payload", default="{}", help="Decision payload as a JSON object")
    from . import build_path_cli
    build_path_cli.add_parsers(sub)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    store = None
    try:
        if args.command == "doctor":
            config = load_config(args.config)
            from .diagnostics import doctor
            output = doctor(config, args.store, offline=args.offline)
        elif args.command == "tasks":
            output = [{"id": t["id"], "category": t["category"]} for t in load_tasks("development", args.seed)]
        elif args.command == "video":
            from .video_mission import run_mission
            output = run_mission(args.store, args.mission, args.config)
        elif args.command == "data":
            from .structured_data import run_structured_mission
            from .prototype_approval import load_prototype_config
            manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8-sig"))
            config = load_prototype_config(args.approval, args.store, manifest["allowed_root"])
            output = run_structured_mission(manifest, args.store, executor_config=config)
        elif args.command == "campaign":
            from .m2_model import campaign_attempts, init_attempts
            output = init_attempts(args.adopt) if args.init else campaign_attempts()
        elif args.command == "work" and args.work_command == "approve":
            from . import work_orders as WO
            output = WO.approve(args.store, args.job, args.approval_class, args.by, args.why)
        elif args.command == "work":
            from . import source_workflow as SW
            output = SW.cli(args)
        elif args.command in ("ledger", "intervene", "footprint", "cache", "card", "graduate", "rehydrate"):
            from . import build_path_cli
            output = build_path_cli.dispatch(args)
        elif args.command in ("job", "supervisor"):
            from . import supervisor as SV
            output = SV.cli(args)
            if isinstance(output, str):  # markdown report
                print(output)
                return 0
        elif args.command == "maintenance":
            from . import maintenance as MT
            output = MT.cli(args)
            if isinstance(output, str):
                print(output)
                return 0
        elif args.command == "console":
            from .console import serve_console
            serve_console(args.store, allowed_root=args.allowed_root, port=args.port, approval_path=args.approval, canonical=args.canonical)
            return 0
        elif args.command == "selection":
            from . import selection_pipeline
            output = selection_pipeline.cli(args)
        elif args.command == "task":
            from . import task_cli
            output = task_cli.dispatch(args)
        elif args.command == "workflow":
            from . import workflow_graph
            output = workflow_graph.dispatch(args)
        elif args.command == "pantheon":
            from . import pantheon_cli
            output = pantheon_cli.dispatch(args)
        elif args.command == "operator":
            from . import operator_runtime as O
            c = args.op_command
            if c == "launch":
                from .console import serve_console
                s = Store(args.store); print(json.dumps({"import": O.import_bundle(s)})); s.close()
                serve_console(args.store, allowed_root=args.allowed_root, port=args.port, open_browser=not args.no_browser)
                return 0
            if c == "export-bundle":
                output = O.export_bundle()
            elif c in ("import", "rollback", "reselect", "revoke"):
                s = Store(args.store)
                try:
                    output = O.import_bundle(s) if c == "import" else {"event": getattr(O, c)(s, args.op)}
                finally:
                    s.close()
            elif c == "status":
                output = O.status(args.store)
            elif c == "readiness":
                output = O.readiness(args.store)
            elif c == "goal":
                from . import goal_runner as G
                contract, inputs = G.prepare(args.store, args.allowed_root, args.text, args.sources, args.deliverable, allow_discovery=args.allow_discovery)
                output = contract if contract.get("state") == "NEEDS_CLARIFICATION" else G.run_goal(args.store, contract, inputs)
            # --- P-A: plan / run-plan ---
            elif c == "plan":
                from . import goal_runner as G
                contract, inputs = G.prepare(args.store, args.allowed_root, args.text, args.sources, args.deliverable)
                output = contract if contract.get("state") == "NEEDS_CLARIFICATION" else G.plan_only(args.store, contract, args.sources)
                print(f"plan {output.get('goal_id', '-')}: {output.get('state', 'NEEDS_CLARIFICATION')}", file=sys.stderr)
            elif c == "run-plan":
                from . import goal_runner as G
                output = G.run_plan(args.store, args.goal_id, args.allowed_root)
                print(f"run-plan {output['goal_id']}: {output['state']} (model calls {output['stored_plan']['model_calls']}, fallbacks {len(output.get('fallbacks', []))})", file=sys.stderr)
            # --- end P-A ---
            elif c == "discover":
                from . import discovery as D
                if args.disc_command == "list":
                    s = Store(args.store); output = D.discoveries(s); s.close()
                else:
                    D.recover(args.store)
                    output = D.run_experiment(args.store, args.exp_id, requested_model=args.model or __import__("hive.model_choice", fromlist=["x"]).frozen_route(args.store, args.exp_id), private_blobs=[Path(f).read_bytes() for f in args.input_file])
            elif c in ("acquisitions", "overview", "receipt", "cap"):
                from . import cap_cli as K
                sub_c = getattr(args, "cap_command", None)
                kind = {"acquisitions": "acquisitions", "overview": "overview", "receipt": "receipt", "list": "list", "show": "show"}.get(sub_c or c, "event")
                if c == "acquisitions":
                    output = K.acquisitions(args.store)
                elif c == "overview":
                    output = K.overview(args.store)
                elif c == "receipt":
                    output = K.goal_receipt(args.store, args.goal_id)
                elif sub_c == "list":
                    output = K.capabilities(args.store)
                elif sub_c == "show":
                    output = K.history(args.store, args.cap_id)
                elif sub_c == "revoke":
                    output = K.revoke(args.store, args.cap_id, args.reason, args.version, args.key)
                elif sub_c == "rollback":
                    output = K.rollback(args.store, args.cap_id, args.key)
                elif sub_c == "author":
                    output = K.author(args.store, args.cap_id, args.body, args.author, args.key)
                else:
                    output = K.improve(args.store, args.cap_id, K.parse_objective(args.objective) if args.objective else None, args.key, **({"upgrade": True} if args.upgrade else {}))
                print(json.dumps(output, indent=2, allow_nan=False) if args.json else K.render(kind, output))
                return 0
            elif c == "snapshot-dir":
                data = O.snapshot_dir(args.directory, args.group_by, args.format)
                Path(args.out).write_bytes(data)
                output = {"adapter": O.ADAPTER, "out": args.out, "format": args.format, "sha256": O._sha(data)}
            else:
                from .console import _bounded_read, _under
                root = Path(args.allowed_root).resolve(strict=True)
                files = [(p.name, _bounded_read(p)) for p in (_under(root, x) for x in args.sources)]
                output = O.run_task(args.store, args.op, files)
        elif args.command == "learn":
            from .prototype_learning import prepare_prototype_learning, run_prototype_learning
            from .prototype_approval import load_prototype_config
            prepared = prepare_prototype_learning(args.plan)
            config = load_prototype_config(args.approval, args.store, prepared["plan"]["development"]["allowed_root"])
            output = run_prototype_learning(prepared["plan"], args.store, executor_config=config)
        elif args.command in ("run", "loop"):
            config = load_config(args.config)
            executor = Executor(args.store, config)
            try:
                if args.command == "run":
                    if args.task_file:
                        path = Path(args.task_file)
                        if path.stat().st_size > 65536:
                            raise ValueError("Task file exceeds 64 KiB")
                        task = json.loads(path.read_text(encoding="utf-8-sig"))
                        required = {"id", "category", "split", "prompt", "input", "expected", "critical", "evaluator", "allowed_tools", "tool_schemas"}
                        if not isinstance(task, dict) or not required <= task.keys() or task["split"] != "development":
                            raise ValueError("Task file must be a complete development task contract")
                        if not isinstance(task.get("success_criteria"), str) or not task["success_criteria"].strip():
                            raise ValueError("User task must declare success_criteria before execution")
                    else:
                        tasks = load_tasks("development", config["seed"])
                        task = next((t for t in tasks if t["id"] == args.task), None)
                    if task is None:
                        raise ValueError("Unknown development task; run 'hive tasks'. Holdout only runs in preregistered campaigns.")
                    policy = ContextPolicy(store_root=Path(args.store))
                    model_name = config.get("model", "local-tool")
                    if model_name not in policy.models:
                        resolved = policy.model_for_endpoint(config.get("endpoint", ""))
                        if resolved is not None:
                            model_name = resolved.name
                    model = policy.model(model_name)
                    prompt_text = task.get("prompt", "") or ""
                    if not isinstance(prompt_text, str):
                        prompt_text = json.dumps(prompt_text)
                    input_text = task.get("input", "") or ""
                    if not isinstance(input_text, str):
                        input_text = json.dumps(input_text)
                    requested_tokens = len((prompt_text + input_text).encode("utf-8")) // 4 + 1
                    gate = policy.preflight(
                        task_id=task["id"],
                        model_name=model_name,
                        nested_depth=0,
                        requested_tokens=requested_tokens,
                        dry_run=policy.dry_run,
                    )
                    if not gate["eligible"]:
                        raise DispatchBlocked(
                            f"preflight gate blocked dispatch for {task['id']}: "
                            + "; ".join(gate["reasons"])
                        )
                    job_id = executor.enqueue(task, None if args.route == "auto" else args.route)
                    output = {"queued": job_id, "preflight": gate} if args.enqueue_only else {"queued": job_id, "preflight": gate, "results": executor.loop(1)}
                else:
                    if args.limit is not None and args.limit <= 0:
                        raise ValueError("limit must be positive")
                    output = {"results": executor.loop(args.limit), "stop_reason": executor.store.get("stop_reason")}
            finally:
                executor.close()
        elif args.command == "experiment":
            from .lab import run_campaign
            output = run_campaign(args.store, load_config(args.config), args.output)
        elif args.command == "adaptive":
            from .adaptive import run_adaptive
            output = run_adaptive(args.store, load_config(args.config), rounds=args.rounds,
                                  seed=args.seed, output_path=args.output)
        elif args.command == "integration":
            from .integration import run_integration
            output = run_integration(args.store, args.manifest, args.config, args.output)
        elif args.command == "mission":
            from .mission import run_mission_manifest
            config = None
            if args.approval:
                if args.config or not args.allowed_root:
                    raise ValueError("--approval requires --allowed-root and cannot combine with --config")
                from .prototype_approval import load_prototype_config
                config = load_prototype_config(args.approval, args.store, args.allowed_root)
            output = run_mission_manifest(args.manifest, args.store, config_path=args.config, executor_config=config)
        elif args.command == "queue":
            from .work_queue import BuildQueue
            store = Store(args.store)
            queue = BuildQueue(store)
            output = (queue.initialize(json.loads(Path(args.manifest).read_text(encoding="utf-8-sig")))
                      if args.queue_command == "init" else queue.status())
        elif args.command == "ooda":
            from .experiment_driver import DEFAULT_ALLOWLIST, ExperimentDriver
            if args.ooda_command == "compare":
                from .experiment_compare import run_compare
                r = run_compare(args.plan, args.out, allowlist=getattr(args, "allowlist", None) or DEFAULT_ALLOWLIST, lineage_store=Store(args.store))
                print(json.dumps({"compare_id": r["compare_id"], "decisions": {c["candidate"]: c["decision"] for c in r["candidates"]},
                                  "strongest_baseline": r["strongest_baseline"], "requests": r["requests"], "result_sha256": r["result_sha256"]}, indent=2))
                return 0
            driver = ExperimentDriver(args.store, allowlist_path=getattr(args, "allowlist", None) or DEFAULT_ALLOWLIST)
            if args.ooda_command == "verify":
                output = driver.verify(args.experiment_id, manifest=args.manifest)
                print(json.dumps(output, indent=2, allow_nan=False))
                return 0 if output["ok"] else 1
            output = driver.run(args.manifest, report_dir=args.report_dir)
            print(json.dumps(output, indent=2, allow_nan=False))
            return {"ACCEPT": 0, "STOPPED": 3, "BLOCKED_PREFLIGHT": 3}.get(output["status"], 1)
        elif args.command == "pressure":
            from . import pressure
            if args.pressure_command == "list":
                output = pressure.list_tests()
            elif args.pressure_command == "validate":
                output = pressure.validate(json.loads(Path(args.manifest).read_text(encoding="utf-8-sig")))
            elif args.pressure_command == "run":
                manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8-sig")) if args.manifest else None
                output = pressure.run(args.test, manifest, root=args.store, mode=args.mode)
            elif args.pressure_command == "compare":
                output = pressure.compare([json.loads(Path(path).read_text(encoding="utf-8-sig")) for path in args.reports])
            else:
                output = pressure.report(args.root or args.store)
            if getattr(args, "output", None):
                from .integration import _write_report
                _write_report(args.output, output)
        else:
            store = Store(args.store)
            if args.command == "status":
                worker = store.get("worker")
                if worker and worker["status"] == "running" and not _alive(worker["pid"]):
                    worker = {**worker, "status": "abandoned"}
                output = {"jobs": dict(Counter(j["state"] for j in store.jobs())), "budget": store.get("budget"),
                          "worker": worker, "stop_reason": store.get("stop_reason"), "champion": store.get("current_checkpoint"),
                          "campaign": store.get("campaign"), "next_research": store.get("next_research"),
                          "adaptive": store.get("adaptive_campaign"),
                          "kill_switch": (Path(args.store) / "STOP").exists(), "policy_hash": config_hash(store.get("policy"))}
            elif args.command == "stop":
                (Path(args.store) / "STOP").write_text("Operator stop requested\n", encoding="utf-8")
                output = {"stopped": "No new dispatch; in-flight call completes within timeout"}
            elif args.command == "resume":
                with worker_lock(args.store):
                    (Path(args.store) / "STOP").unlink(missing_ok=True)
                    recovered = store.recover()
                    for job in store.jobs():
                        if job["state"] == "RETRY_READY":
                            store.transition(job["id"], "QUEUED", {"reason": "explicit resume"})
                output = {"recovered": recovered, "note": "Rerun the original loop/adaptive command with the same config; budgets persist"}
            elif args.command in ("review", "inspect"):
                output = inspect_evidence(store, args.run)
            elif args.command == "compare":
                a, b = inspect_evidence(store, args.a), inspect_evidence(store, args.b)
                if a.get("sealed") or b.get("sealed"):
                    raise ValueError("Holdout details are sealed")
                if a["task"] != b["task"]:
                    raise ValueError("Paired comparison requires the exact same task")
                output = {"quality_delta": a["verification"]["quality"] - b["verification"]["quality"],
                          "utility_delta": a["utility"] - b["utility"], "n": 1, "status": "descriptive only"}
            elif args.command == "rollback":
                with worker_lock(args.store):
                    if args.experimental:
                        from .integration import restore_experimental
                        output = restore_experimental(store, args.experimental)
                    else:
                        Checkpoints(store).rollback(args.checkpoint)
                        output = {"checkpoint": args.checkpoint, "rolled_back": True}
            elif args.command == "reproduce":
                index = store.read_artifact(args.index)
                for ref in index["refs"]:
                    ev = store.read_artifact(ref)
                    if verify(ev["task"], ev["result"]) != ev["verification"]:
                        raise ValueError("Deterministic verification does not reproduce")
                state = store.get("frozen_candidate")
                if config_hash(Policy(state=state).snapshot()) != index["candidate_hash"]:
                    raise ValueError("Restored policy differs")
                output = {"verified_artifacts": len(index["refs"]), "policy_restored": True}
            elif args.command == "context":
                policy = ContextPolicy(store_root=Path(args.store))
                if args.context_command == "report":
                    output = policy.snapshot()
                elif args.context_command == "emergency-stop":
                    policy.request_emergency_stop(args.reason)
                    output = {"emergency_stop": True, "reason": args.reason}
                elif args.context_command == "clear-emergency-stop":
                    policy.clear_emergency_stop()
                    output = {"emergency_stop": False, "cleared": True}
                elif args.context_command == "decide":
                    from .decision_gateway import decide
                    payload = json.loads(args.payload)
                    if not isinstance(payload, dict):
                        raise ValueError("--json must be a JSON object")
                    output = decide({**payload, "kind": args.kind}, policy).as_dict()
        print(json.dumps(output, indent=2, allow_nan=False))
        return 0
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 2
    finally:
        if store:
            store.close()
