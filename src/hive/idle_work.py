"""The self-improvement jobs that need no training. Each is one idle job (configs/idle_jobs.json); hive.idle_jobs decides when.

schemas     which reply-format faults keep coming back, with a stricter wording for each            draft
router      measured success per kind of file and model; a better local choice when the data shows it  draft
golden      exact-answer questions for the everyday model, only after the model or the prompts change
sweep       every test file, then random damage to the parsers of untrusted text
speed       this code against the last accepted code, in turns on the same PC
chaos       kill, damage and disconnect things in a throwaway store; the end state must match an undisturbed run
usefulness  drafts nobody uses make their job run less often

They only write reports and drafts to the staging folder and their own idle/ keys. Nothing here changes code, a prompt, a route or a model.
Real recorded evidence only: synthetic episodes are never counted."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import random
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from . import contained
from . import idle_jobs as IJ
from . import sleep_cycle as SC
from .bounded import run_bounded
from .operator_runtime import _sha
from .storage import Store, open_store

REPO = Path(__file__).resolve().parents[2]
PY = [sys.executable, "-B"]
FINDINGS = "Test_Findings.md"


class Later(Exception):
    """Not now: the job waits and is tried again."""


def _report(s, name, lines):
    SC.replace_file(SC._staging(s) / f"{name}_Report.md", "\n".join([f"# {name} report, {time.strftime('%d %B %Y %H:%M')}", "", *lines, ""]))


def _scratch(s, what):
    """An empty folder outside the store. A killed run leaves its own behind; the next run removes it."""
    p = Path(tempfile.gettempdir()) / f"hive-idle-{_sha(str(s.root.resolve()))[:10]}-{what}"
    shutil.rmtree(p, ignore_errors=True)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _git(*args, repo=None):
    return subprocess.run(["git", "-C", str(repo or REPO), *args], capture_output=True, check=True, timeout=60).stdout


def _episodes(s):
    """One row per real job outcome: what was edited, by which model, and how it ended."""
    for row in SC._rows(s, "source/episode/"):
        e = json.loads(row["value"])
        if (e.get("provenance") or {}).get("data_kind") == "real" and e.get("outcome") in ("VERIFIED", "FAILED"):
            yield e, str(e.get("diagnostics") or "")


# ---------------------------------------------------------------- 4: reply schemas
FAULTS = [   # (what the recorded diagnostic says, name, stricter wording). ponytail: known faults only; the report lists the ones no line here matches
    (r"does not occur exactly once", "The text to find is missing or repeated",
     "find: at least one complete line, copied exactly from the numbered source. If that line appears more than once, include the line above or below it."),
    (r"cut off at the output limit", "The reply is longer than the limit", "edits: at most 3 items; each find at most 8 lines. Return only changed lines, never a whole function or file."),
    (r"no JSON object with an edits list", "The reply holds no edits object", "The first character of the reply is { and the last is }. No other top-level key than edits."),
    (r"text_before_header", "Words come before the first edit header", "The first two characters of the reply are @@."),
    (r"edits produced no change", "The edit changes nothing", "replace must differ from find. If nothing needs to change, return an empty edits list."),
    (r"rejected by permission policy", "A tool or path that is not allowed was used", "Call only the listed tools, only with paths from the allowed files."),
    (r"EDIT_REJECTED: .*breaks previously valid Python", "The edit breaks the syntax", "replace keeps the indentation of find and is complete, valid code by itself."),
]
CONTENT_FAULT = re.compile(r"no verified change after \d+ attempts|behaviour evidence failed")   # the model answered and the answer was wrong; anything else is the machinery
NOT_THE_MODEL = re.compile(r"APIError|T3-owned|resource gate|disk admission")
RECURRING = 2


def schemas(s):
    seen, unknown = defaultdict(set), set()
    for e, why in _episodes(s):
        if e["outcome"] != "FAILED" or e.get("failure_class") == "TOOL":
            continue
        hit = next((name for pat, name, _ in FAULTS if re.search(pat, why)), None)
        if hit:
            seen[hit].add(e["job_id"].split("!")[0])   # one job that failed again after a retry is one job
        elif e.get("failure_class") == "WRONG_OUTPUT":
            unknown.add(SC._plain(why)[:160])
    new, lines = 0, []
    for _, name, wording in FAULTS:
        n = len(seen[name])
        if n:
            lines.append(f"- {name}: {n}")
        if n >= RECURRING:
            new += SC.draft(s, "hive.self_improve.schema_refine", "Pending_Schemas.md", "schema-" + _sha(name + wording)[:12], name, [
                f"Seen in {n} real jobs, for example {', '.join(sorted(seen[name])[-3:])}", f"Draft wording: {wording}", "Check: the golden questions must not get worse with it."])
    _report(s, "Schema", ["Reply-format faults in recorded jobs (last attempt of each):", *(lines or ["- None"]), "", "Not recognised:", *([f"- {u}" for u in sorted(unknown)] or ["- None"])])
    return {"faults": sum(map(len, seen.values())), "drafted": new, "unknown": len(unknown)}


# ---------------------------------------------------------------- 9: router
MIN_SAMPLES = 8


def _between(good, n, z=1.645):
    """Wilson range: the success rate the data supports, as (low, high)."""
    p, d = good / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** .5) / d
    return mid - half, mid + half


def router(s, local=None):
    from . import roster
    if local is None:
        local = set(roster.ids())
    tally, left_out = defaultdict(Counter), 0
    for e, why in _episodes(s):
        model = str(e["provenance"].get("model") or "").removesuffix(" (local)")
        kinds = {Path(f).suffix or "other" for f in e.get("allowed_files") or []}
        fault = e["outcome"] == "FAILED" and CONTENT_FAULT.search(why) and not NOT_THE_MODEL.search(why)
        if not model or " " in model or len(kinds) != 1 or not (e["outcome"] == "VERIFIED" or fault):
            left_out += 1   # no single known model, or the machinery failed: says nothing about a model
            continue
        tally[kinds.pop(), model][e["outcome"]] += 1
    rows, best = [], defaultdict(list)
    for (kind, model), c in sorted(tally.items()):
        good, n = c["VERIFIED"], sum(c.values())
        low, high = _between(good, n)
        rows.append(f"- {kind}, {model}{'' if model in local else ' (not local)'}: {good} of {n} verified{'' if n >= MIN_SAMPLES else ', too few to judge'}")
        if n >= MIN_SAMPLES and model in local:   # a paid model never wins a route here
            best[kind].append((low, high, model, f"{good} of {n}"))
    new = 0
    for kind, ms in best.items():
        top = max(ms)
        for m in ms:
            if top[0] > m[1]:   # the ranges do not overlap
                new += SC.draft(s, "hive.self_improve.router_refine", "Pending_Routes.md", "route-" + _sha(f"{kind}|{top[2]}|{m[2]}")[:12],
                                f"Send {kind} edits to {top[2]} before {m[2]}", [f"Verified: {top[3]} against {m[3]}", "Draft only: roster and dispatch settings are unchanged."])
    _report(s, "Router", ["Real source jobs by kind of file and model:", *(rows or ["- None"]), "", f"Left out (no single model on record, or the machinery failed): {left_out}",
                          "The recorded jobs were not dealt out at random, so a harder job counts the same as an easy one."])
    return {"jobs": sum(sum(c.values()) for c in tally.values()), "left_out": left_out, "drafted": new}


# ---------------------------------------------------------------- 7: golden questions
GOLDEN = REPO / "configs" / "golden_cases.json"


def _golden_model():
    """(settings that change answers, endpoint). Read-only: a model that is not loaded is never loaded for this."""
    from . import discovery as D
    from . import m2_model as M
    p = D.pol()
    base = p["model"]["endpoint"].rstrip("/").rsplit("/v1", 1)[0]
    try:
        import urllib.request
        info = json.loads(M._local_response(urllib.request.Request(f"{base}/api/v0/models/{p['model']['id']}"), 15))
    except Exception as e:
        raise Later(f"the model server does not answer ({type(e).__name__})") from None
    if info.get("state") != "loaded":
        raise Later(f"{p['model']['id']} is not loaded")
    return {k: info.get(k) for k in ("id", "arch", "quantization", "compatibility_type", "loaded_context_length")} | {"temperature": p["sampling"]["temperature"]}


def _golden_messages(c):
    from . import source_workflow as SW
    if c["kind"] == "exact":
        return [{"role": "system", "content": "Reasoning: low\nReply with the answer and nothing else."}, {"role": "user", "content": c["ask"]}]
    body = "\n".join(f"{i:>5}| {x}" for i, x in enumerate(c["text"].rstrip("\n").split("\n"), 1))
    return [{"role": "system", "content": SW.SYSTEM}, {"role": "user", "content": f"OBJECTIVE: {c['objective']}\nALLOWED FILES: {c['file']}\n=== {c['file']}\n{body}\n"}]


def _golden_right(c, reply):
    """Exact answer, or the edits applied by the engine's own code give exactly the wanted file."""
    from . import source_workflow as SW
    if c["kind"] == "exact":
        return isinstance(reply, str) and reply.strip() == c["want"]
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "work" / c["file"]
        f.parent.mkdir(parents=True)
        f.write_bytes(c["text"].encode("utf-8"))
        try:
            return SW._plan_edits({"allowed_files": [c["file"]]}, Path(tmp), SW._parse_edits(reply)).get(c["file"]) == c["want"]
        except ValueError:
            return False


def golden(s, stub_endpoint=None, model=None):
    from . import m2_model as M
    from . import resource_leases as RL
    from . import source_workflow as SW
    model = model or _golden_model()
    cases = json.loads(GOLDEN.read_text(encoding="utf-8"))["cases"]
    code = _sha(SC._canon([model, cases, SW.SYSTEM]))[:16]
    last = s.get("idle/golden/last") or {}
    if last.get("code") == code:
        return {"skipped": "same model, prompt and questions"}
    run = s.get("idle/golden/run") or {}
    if run.get("code") != code:
        run = {"code": code, "right": {}}
    out = SC._staging(s) / "golden-calls"
    for c in cases:
        for go in range(2):   # one slip is not a regression
            if c["id"] in run["right"]:
                break
            try:
                r = M.source_call(s, out / f"{c['id']}-{time.time_ns()}", _golden_messages(c), f"golden/{code}/{c['id']}/{go}/{time.time_ns()}", 7 + go, out_limit=1024, timeout_s=180,
                                  stub_endpoint=stub_endpoint, category="maintenance")
            except (RL.Refused, M.Refused, M.Invalidated, M.CapReached) as e:
                raise Later(f"no model call allowed now: {e}"[:300]) from None
            if r["status"] != "ok":
                raise Later(f"the model did not answer ({r['outcome']})")   # says nothing about the model's quality
            right = _golden_right(c, r["content"])
            if right or go:
                run["right"][c["id"]] = right
                s.set("idle/golden/run", run)
    right, was = run["right"], last.get("right") or {}
    worse = [i for i, ok in right.items() if not ok and was.get(i)]
    for i in worse:
        SC.draft(s, "hive.self_improve.golden_eval", FINDINGS, "golden-" + _sha(code + i)[:12], f"Golden question {i} was right before and is wrong now",
                 [f"Now: {SC._canon(model)}", f"Before: {SC._canon(last.get('model'))}"])
    _report(s, "Golden", [f"Model: {model['id']}, {model.get('quantization')}", f"Right: {sum(right.values())} of {len(right)}", "",
                          *[f"- {'right' if ok else 'WRONG'}: {i}{' (was right before)' if i in worse else ''}" for i, ok in right.items()]])
    s.set("idle/golden/last", {**run, "model": model, "at": time.time()})
    return {"right": sum(right.values()), "of": len(right), "worse": len(worse)}


# ---------------------------------------------------------------- 10: tests and fuzz
def _code(repo):
    """The commit, plus a mark for changes that are not committed."""
    dirty = _git("status", "--porcelain", repo=repo)
    return _git("rev-parse", "HEAD", repo=repo).decode().strip() + ("+" + hashlib.sha256(dirty + _git("diff", "HEAD", repo=repo)).hexdigest()[:12] if dirty else "")


def _test_file(repo, rel, tmp, timeout=1800):
    """Names of what failed in one test file; the whole process tree ends with it."""
    code, out, err, late = run_bounded([*PY, "-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider", f"--basetemp={tmp / 'pytest'}", rel], timeout=timeout, cwd=repo)
    bad = sorted({m[1] for m in re.finditer(r"^(?:FAILED|ERROR) (\S.*?)(?: - .*)?$", out.replace("\r\n", "\n"), re.M)})
    if late or (code not in (0, 5) and not bad):   # 5 = no tests in this file
        bad = [f"{rel} (did not finish)"]
    return bad


def _fuzz_targets():
    """name -> (parser of untrusted text, errors it may raise, seeds)"""
    from . import harness_adapter, m2_model, source_reply_formats, source_workflow, video_mission
    shown = {"messages": [{"role": "user", "content": "=== a.py (lines 1-2 of 2; omitted: none)\n    1| x = 1\n    2| y = 2\n"}], "regions": [{"file": "a.py", "start": 1, "end": 2}]}
    return {
        "edit reply": (source_workflow._parse_edits, (), ['{"edits":[{"file":"a.py","find":"x = 1","replace":"x = 2"}]}', 'ok {"edits":[]} {']),
        "steps reply": (m2_model.parse_reply, (), ['{"steps":["identity"]}', 'text {"steps":["a","b"]}']),
        "line edit reply": (lambda t: source_reply_formats.decode_reply(t, shown, lambda f: "x = 1\ny = 2\n"), (), ["@@ a.py 1-1\nx = 3\n", "@@ a.py 1-1\nx = 3\n@@ a.py 2-2\ny = 4\n"]),
        "harness events": (harness_adapter.parse_events, (), ['{"type":"step_finish","part":{"tokens":{"input":1,"cache":{"read":0}}}}\n{"type":"text","part":{"text":"hi"}}',
                                                             '{"type":"tool_use","part":{"tool":"read","state":{"status":"error","error":"no"}}}']),
        "subtitles": (video_mission.parse_srt, (ValueError,), ["1\n00:00:01,000 --> 00:00:02,000\nhello\n\n2\n00:00:02,500 --> 00:00:03,000\nyou\n"]),
    }


def _damage(rng, text):
    bits = ["{", "}", "[", "]", '"', "null", "-1", "1e999", "\x00", "\r\n", "\ud800", "@@ ", " --> ", "٣", "0" * 40, "[" * 300]
    for _ in range(rng.randint(1, 4)):
        i, j = sorted(rng.randint(0, len(text)) for _ in range(2))
        text = rng.choice([text[:i] + text[j:], text[:i] + rng.choice(bits) + text[i:], text[:i] + rng.choice(bits) + text[j:], text[:j] + text[i:j] + text[j:]])
    return text


def fuzz(seed, seconds=60, targets=None):
    """{(parser, error type, place): shortest text that did it}"""
    rng, targets, bad = random.Random(seed), targets or _fuzz_targets(), {}
    end = time.monotonic() + seconds
    n = 0
    while time.monotonic() < end:
        for name, (parse, allowed, seeds) in targets.items():
            text = _damage(rng, rng.choice(seeds))
            n += 1
            try:
                parse(text)
            except allowed:
                pass
            except Exception as e:
                tb = e.__traceback__
                while tb.tb_next:
                    tb = tb.tb_next
                key = name, type(e).__name__, tb.tb_frame.f_code.co_name
                if key not in bad or len(text) < len(bad[key]):
                    bad[key] = text
    return bad, n


def sweep(s, repo=None, fuzz_s=60):
    repo, tmp = Path(repo or REPO), _scratch(s, "sweep")
    try:
        code = _code(repo)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("the test sweep needs HIVE's own git checkout") from None
    last, run = s.get("idle/sweep/last") or {}, s.get("idle/sweep/run") or {}
    files = sorted(p.relative_to(repo).as_posix() for p in (repo / "tests").glob("test_*.py"))
    fresh = []
    if last.get("code") != code:
        if run.get("code") != code:
            run = {"code": code, "files": {}}
        known = set(last.get("failed", []))
        for f in files:
            if f in run["files"]:
                continue
            bad = _test_file(repo, f, tmp)
            if last and set(bad) - known:   # only what fails twice is new
                bad = sorted(set(bad) & (known | set(_test_file(repo, f, tmp))))
            run["files"][f] = bad
            s.set("idle/sweep/run", run)   # a yield loses one file at most
        failed = sorted(x for bad in run["files"].values() for x in bad)
        fresh = [x for x in failed if last and x not in known]
        for x in fresh:
            SC.draft(s, "hive.self_improve.test_sweep", FINDINGS, "test-" + _sha(code + x)[:12], f"Fails now and did not before: {x}", [f"Code: {code[:12]}, before: {last['code'][:12]}"])
        last = {"code": code, "failed": failed, "files": len(files), "at": time.time()}
        s.set("idle/sweep/last", last)
    seed = random.SystemRandom().randrange(1 << 32)
    crashes, tried = fuzz(seed, fuzz_s)
    for (name, err, where), text in crashes.items():
        SC.draft(s, "hive.self_improve.test_sweep", FINDINGS, "fuzz-" + _sha(f"{name}|{err}|{where}")[:12], f"Damaged {name} crashes the parser: {err} in {where}", [f"Shortest text found: {text[:200]!r}"])
    shutil.rmtree(tmp, ignore_errors=True)
    _report(s, "Test", [f"Code: {last['code'][:12]}", f"Test files: {last['files']}, failing tests: {len(last['failed'])}, new: {len(fresh)}", *[f"- {x}" for x in last["failed"]], "",
                        f"Random damage: {tried} texts (seed {seed}), {len(crashes)} kinds of crash", *[f"- {n}: {e} in {w}" for n, e, w in crashes]])
    return {"files": last["files"], "failed": len(last["failed"]), "new": len(fresh), "fuzzed": tried, "crashes": len(crashes)}


# ---------------------------------------------------------------- 11: speed
BENCH = r"""
import json, sys, tempfile, time
out, t = {}, time.perf_counter()
from hive import supervisor
out["start"] = time.perf_counter() - t
from hive.storage import Store
from hive.memory_store import MemoryStore
def best(f, n=5):
    took = []
    for i in range(n):
        t = time.perf_counter(); f(i); took.append(time.perf_counter() - t)
    return min(took)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
    s = Store(d)
    m = MemoryStore(s)
    out["store write"] = best(lambda i: [s.set(f"k/{i}/{j}", {"n": j}) for j in range(100)])
    out["store read"] = best(lambda i: [s.get(f"k/0/{j}") for j in range(100)])
    out["remember"] = best(lambda i: [m.store_verified(key=f"n/{i}/{j}", value={"n": j}, source="bench") for j in range(20)])
    out["search"] = best(lambda i: m.search("bench"))
    out["queue"] = best(lambda i: [s.claim("w", s.enqueue({"n": j})) for j in range(20)])
    s.close()
print(json.dumps(out))
"""
ROUNDS, SLOWER = 7, 1.2


def _bench(src):
    env = f"import sys; sys.path.insert(0, {str(src)!r})\n"
    code, out, err, late = run_bounded([*PY, "-c", env + BENCH], timeout=120)
    if code or late:
        raise RuntimeError(f"benchmark failed: {'too slow' if late else err[-300:]}")
    return json.loads(out)


def _slower(old_src, new_src, rounds=ROUNDS):
    """{measure: (old ms, new ms)} that are slower by the median and in all pairs but one. Old and new take turns, so a busy PC slows both."""
    pairs = []
    for i in range(rounds):
        a, b = (old_src, new_src) if i % 2 else (new_src, old_src)
        x, y = _bench(a), _bench(b)
        pairs.append((x, y) if i % 2 else (y, x))
    all_ = {k: (statistics.median(o[k] for o, _ in pairs) * 1000, statistics.median(n[k] for _, n in pairs) * 1000) for k in pairs[0][0]}
    slow = {k for k, (o, n) in all_.items() if n > o * SLOWER and sum(b[k] > a[k] for a, b in pairs) >= rounds - 1}
    return all_, slow


def speed(s, repo=None, rounds=ROUNDS):
    repo = Path(repo or REPO)
    head, base = _git("rev-parse", "HEAD", repo=repo).decode().strip(), (s.get("idle/speed/base") or {}).get("commit")
    if base == head or (s.get("idle/speed/last") or {}).get("commit") == head:
        return {"skipped": "same code"}
    try:
        old = _git("archive", "--format=zip", base, "src", "configs", "pyproject.toml", repo=repo) if base else None
    except subprocess.CalledProcessError:
        old = None   # the old commit is gone
    if old is None:
        s.set("idle/speed/base", {"commit": head, "at": time.time()})
        return {"base": head[:12]}
    tmp = _scratch(s, "speed")
    for name, data in (("old", old), ("new", _git("archive", "--format=zip", "HEAD", "src", "configs", "pyproject.toml", repo=repo))):
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp / name)
    all_, slow = _slower(tmp / "old" / "src", tmp / "new" / "src", rounds)
    if slow:
        all_, again = _slower(tmp / "old" / "src", tmp / "new" / "src", rounds)
        slow &= again
    shutil.rmtree(tmp, ignore_errors=True)
    for k in sorted(slow):
        SC.draft(s, "hive.self_improve.perf_bench", FINDINGS, "speed-" + _sha(head + k)[:12], f"Slower: {k}", [f"{all_[k][0]:.1f} ms before, {all_[k][1]:.1f} ms now, measured twice in turns", f"Code: {head[:12]}, before: {base[:12]}"])
    if slow:   # reported once; from here on the new speed is the measure. Otherwise the old base stays, so many small steps still add up to a finding
        s.set("idle/speed/base", {"commit": head, "at": time.time()})
    s.set("idle/speed/last", {"commit": head, "at": time.time(), "ms": all_})
    _report(s, "Speed", [f"Code {head[:12]} against {base[:12]}, middle of {rounds} turns:", *[f"- {k}: {o:.1f} ms before, {n:.1f} ms now{' SLOWER' if k in slow else ''}" for k, (o, n) in all_.items()], "",
                         "Not measured: frame rate, model speed and anything on the graphics card."])
    return {"measures": len(all_), "slower": sorted(slow)}


# ---------------------------------------------------------------- 12: breaking things on purpose
def _sandbox(root):
    """A small store with things to tidy and things to learn."""
    from .memory_store import MemoryStore
    s = Store(root)
    m = MemoryStore(s)
    for i in range(40):
        m.store_unverified_scratch(key=f"obs/{i}", value="tool timed out", source="chaos", ttl_seconds=86400)
    for i in range(12):
        sig = f"WRONG_OUTPUT:cap.{'abcdefghijkl'[i]}:bad"
        m.store_verified(key=f"episode:j-{i}", source="supervisor", verified=False, metadata={"kind": "failure_history"},
                         value={"job_id": f"j-{i}", "outcome": "FAILED", "failed_step": {"capability": "cap", "failure_class": "WRONG_OUTPUT", "signature": sig}})
    s.close()


def _here(): return dict(os.environ, PYTHONPATH=str(REPO / "src"))
def _sleep_child(root, what): return contained.start([*PY, "-m", "hive.sleep_cycle", what, "--store", str(root)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_here())


def _sleep_fully(root):
    for what in ("light", "deep"):
        p, end = _sleep_child(root, what)
        try:
            code = p.wait(120)
        finally:
            end()
        if code:
            raise RuntimeError(f"{what} sleep failed in the sandbox")


def _end_state(root):
    from .learning_memory import DeltaMemory
    s = Store(root)
    try:
        d = DeltaMemory(s)
        return {"learned": sorted((r["key"], SC._canon(r["value"]), r["statement"]) for r in d.records()), "memory ok": d.verify()["ok"],
                "scratch notes left": len(SC._rows(s, "memory:obs/")), "failures read": len(SC._rows(s, SC.DONE)),
                "database": s.db.execute("PRAGMA integrity_check").fetchone()[0]}
    finally:
        s.close()


def _halfway(root):
    s = Store(root)
    try:
        return 1 < len(SC._rows(s, "memory:obs/")) < 40 or 0 < len(SC._rows(s, SC.DONE)) < 12
    finally:
        s.close()


def _chaos_kill(tmp, rng, trials):
    _sandbox(tmp / "start")
    shutil.copytree(tmp / "start", tmp / "calm")
    t = time.monotonic()
    _sleep_fully(tmp / "calm")
    whole, want = (time.monotonic() - t) / 2, _end_state(tmp / "calm")
    kills = halfway = 0
    for n in range(trials):
        root = tmp / f"kill-{n}"
        shutil.copytree(tmp / "start", root)
        for what in ("light", "deep", "deep"):
            p, end = _sleep_child(root, what)
            try:
                p.wait(rng.uniform(.3, 1) * whole)
            except subprocess.TimeoutExpired:
                end()
                kills += 1
                halfway += _halfway(root)
            else:
                whole *= .7   # it finished before the kill (this PC got faster since the calm run): aim earlier, or a round can test nothing
            finally:
                end()
        _sleep_fully(root)
        got = _end_state(root)
        if got != want:
            return (kills, halfway), "differs in " + ", ".join(k for k in want if got[k] != want[k])
        shutil.rmtree(root, ignore_errors=True)
    return (kills, halfway), None


def _chaos_worker(tmp):
    s = Store(tmp / "worker")
    try:
        job = s.enqueue({"n": 1})
        code = f"import time\nfrom hive.storage import Store\ns = Store({str(s.root)!r}); s.claim('w'); print('claimed', flush=True); time.sleep(60)"
        p, end = contained.start([*PY, "-c", code], stdout=subprocess.PIPE, text=True, env=_here())
        try:
            if p.stdout.readline().strip() != "claimed":
                return "the worker could not claim the job"
            if s.recover():
                return "a job was taken from a living worker"
        finally:
            end()
            p.stdout.close()
        if s.recover() != [job] or s.get_job(job)["state"] != "QUEUED":
            return "a dead worker's job was not returned to the queue"
        mine = s.claim("next")
        try:
            s.finish(job, "BLOCKED", {}, "w", mine["generation"] - 2)
            return "a dead worker could still finish the job"
        except PermissionError:
            return None
    finally:
        s.close()


def _chaos_damage(tmp):
    _sandbox(tmp / "damaged")
    s = Store(tmp / "damaged")
    path = Path(s._artifact_path(s.get("memory:episode:j-3")["ref"]))
    path.write_bytes(path.read_bytes()[:20])
    s.close()
    _sleep_fully(tmp / "damaged")
    got = _end_state(tmp / "damaged")
    return None if len(got["learned"]) == 11 and got["memory ok"] else f"one damaged record changed the rest: {len(got['learned'])} of 11 learned"


def _chaos_no_model(tmp):
    from . import m2_model as M
    s = Store(tmp / "model")
    try:
        try:
            r = M.source_call(s, tmp / "calls", [{"role": "user", "content": "hi"}], "chaos/1", 1, out_limit=16, timeout_s=5, stub_endpoint="http://127.0.0.1:9/v1")
            if r["status"] == "ok":
                return "a missing model server gave an answer"
        except Exception:   # refusing is right; what matters is what stays behind
            pass
        left = [r["key"] for r in SC._rows(s, "resources/lease/") if json.loads(r["value"]).get("state") != "SETTLED"]
        return f"a failed call kept its reservation: {left}" if left else None
    finally:
        s.close()


def chaos(s, trials=6):
    seed, tmp = random.SystemRandom().randrange(1 << 32), _scratch(s, "chaos")
    why = {}
    try:
        (kills, halfway), why["Killed at random moments while sleeping"] = _chaos_kill(tmp, random.Random(seed), trials)
        why["Worker killed while it holds a job"] = _chaos_worker(tmp)
        why["Damaged record"] = _chaos_damage(tmp)
        why["Model server gone"] = _chaos_no_model(tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bad = {k: v for k, v in why.items() if v}
    for k, v in bad.items():
        SC.draft(s, "hive.self_improve.chaos_test", FINDINGS, "chaos-" + _sha(f"{k}|{v}")[:12], f"{k}: {v}", [f"Seed {seed}"])
    _report(s, "Chaos", [f"Seed {seed}, {kills} kills in {trials} rounds, {halfway} of them with the work half done, all in a throwaway store.", *[f"- {k}: {v or 'recovered'}" for k, v in why.items()], "",
                         "Not tried: graphics card loss, a full disk, power loss."])
    return {"faults": len(why), "kills": kills, "halfway": halfway, "broken": len(bad)}


# ---------------------------------------------------------------- 18: usefulness
PROPOSERS = ("hive.self_improve.failure_to_rule", "hive.self_improve.schema_refine", "hive.self_improve.router_refine")   # tests are never slowed for being ignored
OLD_DAYS, MIN_DECIDED, LOOK_BACK = 14, 5, 20


def usefulness(s, now=None):
    now, out, lines, slowed = time.time() if now is None else now, SC._staging(s), [], []
    drafts, texts = defaultdict(list), {}
    for row in SC._rows(s, SC.DRAFT):
        d = json.loads(row["value"])
        drafts[d["job"]].append((d["at"], row["key"][len(SC.DRAFT):], d["file"]))
    for job in PROPOSERS:
        fate = []
        for at, i, file in sorted(drafts[job]):
            if file not in texts:
                p = out / file
                texts[file] = p.read_text(encoding="utf-8") if p.exists() else None
            if texts[file] is None:
                continue   # the whole file was moved: that says nothing about one draft
            line = next((x for x in texts[file].splitlines() if f"({i}," in x), "")
            fate.append("deleted" if not line else "used" if re.match(r"\s*- \[[xX]\]", line) else "ignored" if now - at > OLD_DAYS * 86400 else None)
        c = Counter([f for f in fate if f][-LOOK_BACK:])
        n = sum(c.values())
        times = 1 if n < MIN_DECIDED else 4 if c["used"] < n * .1 else 2 if c["used"] < n * .25 else 1
        s.set(IJ.PACE + job, {"times": times, "used": c["used"], "decided": n, "at": now})   # worked out afresh each time: using drafts again brings the pace back
        slowed += [job] if times > 1 else []
        lines.append(f"- {job}: {c['used']} used, {c['deleted']} deleted, {c['ignored']} left for {OLD_DAYS} days, {len(fate) - sum(map(bool, fate))} new. " + (f"Runs {times} times less often." if times > 1 else "Normal pace."))
    _report(s, "Usefulness", ["What happened to the last drafts of each job:", *lines, "", "A job is slowed, never stopped. Tests are not scored."])
    return {"slowed": slowed}


JOBS = {"schemas": schemas, "router": router, "golden": golden, "sweep": sweep, "speed": speed, "chaos": chaos, "usefulness": usefulness}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m hive.idle_work")
    ap.add_argument("what", choices=JOBS)
    ap.add_argument("--store", required=True)
    a = ap.parse_args(argv)
    if not (Path(a.store) / "hive.sqlite3").is_file():
        ap.error("no HIVE store there")
    s = open_store(a.store)
    try:
        out = JOBS[a.what](s)
        s.set(SC.LAST + a.what, {"at": time.time(), **out})
        print(json.dumps(out))
    except Later as e:
        print(e)
        return IJ.DEFERRED
    finally:
        s.close()


if __name__ == "__main__":
    sys.exit(main())
