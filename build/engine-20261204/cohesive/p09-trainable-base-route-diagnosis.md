# P09 trainable-base route diagnosis

P09 remains OPEN. Installed Qwen can serve base-only, but an ordinary queued source job cannot currently join its CPU service through the frozen interfaces. The next step is a small ownership integration plus one useful base-only job, not another fixture training run. No model, training, serving, GPU, supervisor call, shared edit or canonical write occurred here.

Verified target: C:/hive-work/cmp, branch build/prototype, HEAD 561aa33f0887cd6b1d135939e04327a4ba83fd87. Existing dirty aggregate preserved. m2_model SHA b7d0a441911de2cd02e136b7122ed18d30ef59d72dd3ee9de985da533c9c5861 and adapter_runtime SHA 643ee8162fd1b31cb39d75e707b6e24e7b6089d008a159366e0256ee1dd5df15 remain unchanged. Exact revised attachment lanes A/B/C and the requested residual/run003 reports were read. Diagnosis JSON records source/report hashes and canonical source/object ancestry.

## Exact blocker

Supervisor.run_source_job (638-648) calls source_workflow.run_job inline in its own process. There is no named source_callback hook in this inspected tree. _propose (1011-1024) forwards contract backend into source_call, unless an effective harness route supersedes local dispatch. source_call (967-1037) starts from discovery.pol, reserves default GPU demand before applying the requested backend on the ordinary path, and constructs Model without occupancy_parent. The run003 callback instead constructed nonstub Model directly while the same owning process held Operation and the server. That proves a controlled gated callback, not queued source dispatch.

resource_leases._occupancy_parent (776-789) requires the exact same live PID AND start token, RESERVED/unexpired CPU parent, until_completion, peft:<base id>, no parent and zero parent token counts. Joined inference is foreground local_inference with exactly zero incremental RAM/threads. Background maintenance cannot join. A shell-owned service cannot lend a lease to the supervisor. Keep every owner check intact.

The only Qwen backend and active approval are fixed port 27120, run003 fixture slot and plumbing_fixture scope. They do not authorize useful source jobs. Append a separate base-only backend, zero pricing and hash-bound approval; retain default gpt-oss and the fixture entry. Use a fresh unlabelled slot containing only the exact immutable base record and no active/current checkpoint. Add a base_only_baseline guard that refuses any checkpoint/adapter. Never relabel fixture evidence, remove the slot or use stub transport.

PeftEngine already supports adapters=[]. Reuse it. run_fixture trains first and is unsuitable; raw serve has no admitted parent lifecycle. A short-lived helper inside the existing supervisor should reuse Operation, ChildJob, YieldMonitor, worker_argv, child_env and owned_listener around one selected foreground run_job. No second daemon/governor. Keep adapter_runtime bytes unchanged so runtime 992c414a809ebcfb589e7725862f9172df16601a703367e55dfb8d03c81043fb remains valid. That digest includes engine bytes; any later engine change requires new pins and qualification.

Small shared changes, detailed in proposal JSON:

- m2_model.py:967,1000-1037: optional occupancy_parent, backend selection before reservation, joined CPU token lease, same parent forwarded into Model; reject incompatible modes.
- m2_model.py:548-559,1084: base-only/nonfixture/checkpoint refusal and returned verified binding/engine/service evidence.
- source_workflow.py:1011-1043 and recovery at 1049+: process-local context bound to exact job/backend/owner/generation/revision, preserved identity in source reply and recovered receipts.
- supervisor.py:638-648: own the finite CPU service context around the selected ordinary job. Prefer a small lifecycle helper so frozen engine stays untouched.

Current effective PEFT caps are 2048 actual tokenizer input and 512 output, even though backend context is 4096 and gateway roles are 4096/2048. Use a complete conservative assembled-input bound of 2048 and output 512; narrow regions if necessary. resident_context=false and collect_stats=false avoid LM Studio SDK capture/v0 stats on this CPU server. Do not silently clip, raise engine caps or pretend 28672-token resident output applies here.

Source workflow's initial advisory eligibility is still GPU-default (735-746). This first proposal is confined to root release with no active GPU leases; idle resident gpt-oss stays in place. Supporting simultaneous active GPU work later would need CPU/join-aware advisory readiness with identical owner validation, not blanket admission bypass.

## First useful ordinary job

Repair outcome_learning's false exclusion of receipt-bound ordinary reserved-vram check logs. This is a retained actual HIVE defect, freshly reproduced read-only: _Ctx.file returns not_opened_protected_path for three public canonical check receipts, while bounded direct reads match their recorded LF-normalized hashes. Exact paths/raw/normalized hashes are in diagnosis JSON. Current _Ctx.file already supports CRLF normalization; that earlier inventory item needs no new fix.

Proposed source_group: hive-outcome-check-log-protection. Only editable file: src/hive/outcome_learning.py. Narrow packet regions surround _Ctx.file and its check-receipt caller. Admission must require the actual canonical job receipt, resolved job placement, contained regular public log and protected-ancestor denial; a basename substring or arbitrary caller role cannot grant access. Preserve held evaluator/holdout/reserved-input protection. No fix or checker was authored in this diagnosis.

HEAD does not contain outcome_learning.py. Its current SHA is 82dda0abe0824c03ed0e1ff3af0d691cec042b40ab35d925542c5d435b310426. Freeze it as an admitted input asset and verify staged baseline/supporting imports. git archive HEAD alone omits it. Existing source_workflow assets support supplies the file; root must freeze/check exact asset bytes before submission. The proposed checker and input-asset paths are prospective, not created here.

An independent owner must freeze a whole-result checker before candidate output. Require baseline failure, candidate behavior on the actual retained logs, correct hash evidence, missing/tampered/unprotected behavior, allowed-file-only patch apply, in-memory compile and byte-exact rollback. Controlled read sentinels must prove protection for held-name ancestors, spoofed roles/receipts, traversal and symlink/junction escape. Never open real held evaluator or TV inputs. Prove staged candidate is imported, not current parent. Keep canonical access read-only and explicitly closed. A checker pass alone is not a training label.

## Lineage and evidence limits

The GPU origin/residual pair sj-81174d119a2f / sj-bddbc30736d9 shares source e6c19f1a42b60c3a7423d91f0c09c69f838139cf and input f6bdaa08c3d5fd98a32f64d5d82b52e19b26d7eea7f7172a642ab230d13d0aac. Accepted scoped output cd76b6298b3c03ef023214cb9b6ad12f18f760f2e08484e815a15dc85335dea2 is development evidence. Origin actually used ornith-1.0-9b despite gpt-oss provenance.

Maintenance sj-8229c79e9709 / sj-fb0d146b1ce4 shares source ce512f7b753b9b71bde61d92e40cc2f56b198d8b and input 2458bcccf6943087690bc191eedfdbe127d5aa5791099266ec4077b76c4118b5. Output 3cbc00882bd6f4d0820398099167590f979845987bb8335ce5a0b42c5752ebdb passed frozen checker v1 but was rejected on whole-result review for exponential history nesting and missing documentation. Preserve v1. A checker v2 is another useful job, not the first baseline proposed here.

Readiness sj-0088a449f7a9 / sj-1d99fba7bbc6 shares source 7ec6064 and input 49c29469c5f4fc84eab672e52f099a57ab795f78ebf77f2e1d1d9bb388da5ebc; residual failed and work remains unchanged. Resolve full source commit before a rerun. Ordering/anchor/repair-packet changes remain cheaper interventions. Diagnosis JSON retains exact canonical contract object references and independent review output contracts.

These are correlated exposed development groups. The new collector task is useful but derives from their receipts; do not count it or their reruns as untouched holdout. Current task classification is UNKNOWN. Real canonical execution is not a natural-source certificate. Hash-backed origin/class evidence and an independent supported eligibility decision are needed; collector restrict-only annotations cannot upgrade natural. No Qwen natural source-task baseline, selected specialist, eligible training dataset or fixture-to-specialist transfer is established.

Retain every baseline outcome: contract/requirement revision, input and source hashes, packet/messages, full request/response digests, dispatch label plus base/tokenizer/template/runtime binding with adapter_id/sha None, owned service/listener identity, parent/call leases, measured usage and unknown dimensions, edits/final files/patch/rollback, failures/truncation and independent whole-result receipt. Source replies currently retain labels without full physical identity, so that seam must be repaired before using outputs for learning. Link retries/amendments/normalized copies to original ancestry; preserve run003 fixture separately.

After real base-only outputs, try deterministic/schema/prompt/procedure repairs first. Only recurring residual Qwen failures, independently checked corrected examples with source suitability, and untouched frozen holdout/retention permit defensible target selection. Target-specific admission then determines adequate evidence; no arbitrary sample counts or ranker threshold changes.

## Reservation and launch boundary

Before each report write, canonical ReadOnlyStore verified disk_admission.REC + dk-bb2e4055a3ec is RESERVED, PID 21792/token 134410452943140077, with storage._start_token matching. Reports use its existing 268435456-byte build output demand. Handles explicitly closed. No scratch or own DA mutation.

Observed supervisor PID 29664/token 134410521392958164 was live, pause=true, maintenance_hold=true. Canonical current_checkpoint=None; no live resource leases were observed. Root hold and terminal reviewer dk-7d78cb271e0d were active. These observations are samples, not future admission. Root must recheck them before release; this child cannot release root authority or resume the supervisor.

Under separate DA reservations freeze assets/checker/support imports and fresh slot. Existing CPU estimate is int(1503300328*2*1.75/1048576)=5017 MiB, with up to four threads bounded by actual idle cores; cpu_plan preserves RAM reserve/OBS exclusion. No GPU allocation or weights copy. Service Operation admits out/tmp/registry and metadata before any spec/log/ready/child write; source workflow separately sizes archive/extracted/orig/delivery plus its margin. Avoid overlapping observed path ownership. Per-call timeout fits remaining parent deadline and current source work lease. Prove confined descendants exited before joined settlement, final report, parent settle and disk release; unknown remains held.

proposal.json contains exact typed contract/config/approval templates, existing submit command, owned child argv, file/line changes and real-path acceptance checks. No current safe launch command supplies the missing lifecycle hook. Raw serve and foreign work run --job do not qualify. p09-runtime.py advance unchanged targets a different fixed job. After reviewed integration, root restarts/releases only the registered HIVE-supervisor-c5d for this selected job and restores pause. No adapter or production checkpoint activates; no gpt-oss move.

Actual worker: authorized Codex gpt-6.1-sol, medium, $0 extra provider spend. No-match .3 / Haiku .782 was a routing heuristic, not qualification. Next step: assign the bounded same-supervisor CPU integration and independent public-log checker, then run this base-only ordinary job at root release. P09 remains OPEN.
