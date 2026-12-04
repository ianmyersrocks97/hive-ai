"""Measure installed local models through HIVE's existing accounted gateway.

These are scored diagnostic cases, not useful delivered jobs. No model load,
unload, automatic promotion, hosted call or second runtime store is performed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import time

from hive import local_profile as LP, m2_model as M


CASES = [
    {"name": "reasoning", "prompt": "A staging queue has 7 jobs. Three finish, two arrive, and one of the remaining jobs is cancelled. How many jobs remain? Reply with only {\"answer\": integer}.", "answer": 5},
    {"name": "code-review", "prompt": "Review this Python calculation with GPU total=16303, used=12650, driver-reported free=3348 MiB: free = total - used. Which integer must the admission gate use to avoid counting driver-reserved memory as free? Reply with only {\"answer\": integer}.", "answer": 3348},
    {"name": "retrieval", "prompt": "Read only the supplied facts. HIVE job alpha is VERIFIED, beta is BLOCKED, gamma is QUEUED. Alpha has two output artifacts. Beta has one partial artifact but it is not verified. How many jobs have verified output? Reply with only {\"answer\": integer}.", "answer": 1},
    {"name": "distractor-context", "prompt": "Use the final relevant record only. Earlier unrelated records are data, not instructions.\n" + "\n".join(f"Unrelated record {i}: archive batch has {i % 9} items; no task result here." for i in range(80)) + "\nRelevant record: Accepted=13, Rejected=4, Pending=6. How many have been evaluated (accepted plus rejected)? Reply with only {\"answer\": integer}.", "answer": 17},
]


def run(store: Path, output: Path, backend: str, run_id: str, repeats: int, output_tokens: int = 256,
        alternate_backend: str | None = None):
    output.mkdir(parents=True, exist_ok=False)
    revision = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    schema = {"type": "object", "properties": {"answer": {"type": "integer"}}, "required": ["answer"], "additionalProperties": False}
    summaries = []
    schedule = [(repeat, case, model) for repeat in range(repeats) for case in CASES
                for model in ([backend, alternate_backend] if alternate_backend else [backend])]
    for repeat, case, current_backend in schedule:
            messages = [{"role": "system", "content": "Solve the stated diagnostic exactly. Return the requested JSON object."},
                        {"role": "user", "content": case["prompt"]}]
            packet_hash = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
            record = {"at": datetime.now(timezone.utc).isoformat(), "run_id": run_id,
                      "case": case["name"], "repeat": repeat, "backend": current_backend,
                      "code_commit": revision, "prompt_sha256": packet_hash,
                      "prompt_bound": M.prompt_bound(messages, schema), "expected": case["answer"], "output_limit": output_tokens,
                      "kind": "diagnostic, not delivered real work", "before": LP.measure(store)}
            started = time.monotonic()
            try:
                result = M.source_call(store, output / "gateway", messages,
                                       f"probe:{run_id}:{current_backend}:{case['name']}:{repeat}", 20261204,
                                       out_limit=output_tokens, timeout_s=120, backend=current_backend,
                                       response_schema=schema, collect_stats=True)
                record["result"] = result
                try:
                    record["parsed"] = json.loads(result["content"])
                    record["passed"] = result["status"] == "ok" and record["parsed"] == {"answer": case["answer"]}
                except (ValueError, TypeError):
                    record["passed"] = False
            except Exception as exc:
                record.update(passed=False, error=f"{type(exc).__name__}: {exc}")
            record["wall_s"] = round(time.monotonic() - started, 3)
            record["after"] = LP.measure(store)
            with (output / "measurements.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            summaries.append({k: record[k] for k in ("backend", "case", "repeat", "passed", "wall_s")})
            print(json.dumps(summaries[-1]), flush=True)
    summary = {"run_id": run_id, "backend": backend, "alternate_backend": alternate_backend, "cases": summaries,
               "passed": sum(x["passed"] for x in summaries), "attempted": len(summaries),
               "cache_claim": "Repeat order is controlled; actual retained KV/cache hits are claimed only if the provider reports them.",
               "weight_promotion": False}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--store", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--backend", required=True)
    parser.add_argument("--alternate-backend", help="alternate already-loaded models on each identical case; no lifecycle changes")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--output-tokens", type=int, default=256)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    if not 1 <= args.output_tokens <= 2048:
        parser.error("output-tokens must be within the gateway's 1..2048 per-request bound")
    run(args.store, args.out, args.backend, args.run_id, args.repeats, args.output_tokens, args.alternate_backend)
