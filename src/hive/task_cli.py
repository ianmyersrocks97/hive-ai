"""Canonical HIVE task surface: read projections, enqueue typed intents, serve hash-verified outputs.

Shared by `hive task ...` and the console's canonical bridge mode. This module only calls the task_control facade
(projection / intent / bind_surface / pending) and reads canonical Store manifests. It never runs a task, never calls a
model, never starts a thread or process, and imports no execution module (a test pins that)."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

KINDS = ("status", "ask", "steer", "enqueue", "new_task", "pause", "resume", "cancel", "promote")
NEEDS_TASK = {"status", "ask", "steer", "pause", "resume", "cancel", "promote"}  # enqueue/new_task: task_id optional
NEEDS_REVISION = {"steer", "pause", "resume", "cancel", "promote"}  # stale requests reject unchanged
# Kind-specific payload fields, flat on the request. One table: if the core facade names a field differently, change it here only.
PAYLOAD = {"status": set(), "ask": {"text", "context", "evidence", "mode"}, "steer": {"text", "evidence"}, "enqueue": {"text", "contract"},
           "new_task": {"contract"}, "pause": {"reason"}, "resume": {"reason", "pause_intent_id"}, "cancel": {"reason"},
           "promote": {"destination_task_id", "evidence", "reason", "mode", "reconcile"}}
ENVELOPE = {"kind", "task_id", "expected_revision", "intent_id"}
ADDRESS = {"invocation_id", "operation_id", "attempt", "turn"}
MAX_JSON = 64 * 1024
MAX_FIELD = 32 * 1024
MAX_ARTIFACT = 32 * 1024 * 1024
_ID = re.compile(r"[A-Za-z0-9_.-]{1,100}\Z")
_REF = re.compile(r"[A-Za-z0-9_.:/#-]{1,300}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")

NATIVE_SIDE_NOTICE = (
    "This bridge reads canonical HIVE task state and enqueues typed intents. It does not intercept or replace T3 native /side: "
    "native /side forks and starts a turn immediately with the composer-selected model and exposes no HIVE pre-reply hook "
    "(open A01 native integration gap). T3 owns native sessions; a bound host observation is provenance only and grants no "
    "execution or control authority.")
CANCEL_NOTE = (
    "Side cancel is boundary-emulated: HIVE records the request and discards the result at a supported boundary. It is not a "
    "native model abort; the underlying request may keep running until positive completion is observed.")


class SurfaceRefusal(ValueError):
    """A controlled, operator-readable refusal (safe to show across the local API boundary)."""


# ------------------------------------------------------------------ facade access
def _facade():
    try:
        from . import task_control as TC
    except ImportError as exc:
        raise SurfaceRefusal("the canonical task facade (hive.task_control) is not installed in this build") from exc
    for name in ("projection", "intent", "bind_surface", "pending"):
        if not callable(getattr(TC, name, None)):
            raise SurfaceRefusal("the canonical task facade lacks " + name + "()")
    return TC


def _call(fn, *args):
    try:
        return _json_safe(fn(*args))
    except SurfaceRefusal:
        raise
    except KeyError as exc:
        raise SurfaceRefusal("unknown task or field " + str(exc)[:80]) from exc
    except ValueError as exc:
        raise SurfaceRefusal("refused: " + str(exc)[:300]) from exc
    except OSError as exc:
        raise SurfaceRefusal("the local store could not be read") from exc


def _json_safe(value):
    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise SurfaceRefusal("the facade returned a value that is not plain JSON") from exc


_HIDDEN = re.compile(r"(evaluator.*|holdout.*|private.*|expected(_.*)?|secret.*|credential.*|api_?key|password|authorization|token|.*_token)\Z", re.I)
_PROCESS_IDENTITY = {"start_token", "process_start_token", "runner_start_token", "native_start_token"}


def scrub(value, depth=0):
    """Defence in depth: the facade already withholds evaluator/private inputs; never pass such keys through the surface either."""
    if depth > 12:
        return None
    if isinstance(value, dict):
        return {k: scrub(v, depth + 1) for k, v in list(value.items())[:500]
                if not (isinstance(k, str) and k not in _PROCESS_IDENTITY and _HIDDEN.match(k))}
    if isinstance(value, list):
        return [scrub(v, depth + 1) for v in value[:500]]
    if isinstance(value, str):
        return value[:4000]
    return value


# ------------------------------------------------------------------ request validation
def _ident(value, what):
    if not isinstance(value, str) or not _ID.match(value):
        raise SurfaceRefusal(what + " must be 1-100 letters, digits, dot, dash or underscore")
    return value


def _evidence(items):
    if not isinstance(items, list) or len(items) > 6:
        raise SurfaceRefusal("evidence must be a list of at most 6 ref/sha256 pairs")
    for item in items:
        if (not isinstance(item, dict) or set(item) - {"ref", "sha256"} or not isinstance(item.get("ref"), str) or not _REF.match(item["ref"])
                or ".." in item["ref"].split("/") or not _SHA.match(str(item.get("sha256")))):
            raise SurfaceRefusal("each evidence item needs a plain ref and its exact 64-hex sha256")


def check_request(req, *, require_intent=False):
    """Validate one intent request against the typed, scoped table. Returns the request unchanged; refuses anything else."""
    if not isinstance(req, dict):
        raise SurfaceRefusal("an intent request must be a JSON object")
    kind = req.get("kind")
    if kind not in KINDS:
        raise SurfaceRefusal("unknown intent kind; allowed: " + ", ".join(KINDS))
    extra = set(req) - ENVELOPE - PAYLOAD[kind] - (ADDRESS if kind in {"ask", "steer", "pause", "resume", "cancel"} else set())
    if extra:
        raise SurfaceRefusal("fields not in scope for " + kind + ": " + ", ".join(sorted(map(str, extra))))
    if kind in NEEDS_TASK or req.get("task_id") is not None:
        _ident(req.get("task_id"), "task_id")
    if kind in NEEDS_REVISION and req.get("expected_revision") is None:
        raise SurfaceRefusal(kind + " requires expected_revision (stale requests are rejected unchanged)")
    if req.get("expected_revision") is not None and (type(req["expected_revision"]) is not int or req["expected_revision"] < 1):
        raise SurfaceRefusal("expected_revision must be a positive integer")
    for key in ("turn", "attempt"):
        if req.get(key) is not None and (type(req[key]) is not int or req[key] < 0):
            raise SurfaceRefusal(key + " must be a non-negative integer")
    if req.get("invocation_id") is not None:
        _ident(req["invocation_id"], "invocation_id")
    if req.get("operation_id") is not None and not _REF.fullmatch(str(req["operation_id"])):
        raise SurfaceRefusal("operation_id must be a plain operation reference")
    if kind != "status":
        if req.get("intent_id") is None and require_intent:
            raise SurfaceRefusal("intent_id is required so a retry deduplicates instead of acting twice")
        if req.get("intent_id") is not None:
            _ident(req["intent_id"], "intent_id")
    if kind == "promote":
        _ident(req.get("destination_task_id"), "destination_task_id")
    if req.get("pause_intent_id") is not None:
        _ident(req["pause_intent_id"], "pause_intent_id")
    if "evidence" in req:
        _evidence(req["evidence"])
    for key in ("text", "reason", "context"):
        if key in req and (not isinstance(req[key], str) or not req[key].strip() or len(req[key]) > 8000):
            raise SurfaceRefusal(key + " must be non-empty text of at most 8000 characters")
    if "mode" in req and req["mode"] not in ({"status", "interpret"} if kind == "ask" else {"attach_evidence", "steer"}):
        raise SurfaceRefusal("mode is not valid for " + kind)
    if "reconcile" in req:
        rec = req["reconcile"]
        if (not isinstance(rec, dict) or set(rec) != {"against_revision", "note"} or type(rec["against_revision"]) is not int
                or rec["against_revision"] < 0 or not isinstance(rec["note"], str) or not 1 <= len(rec["note"].strip()) <= 2000):
            raise SurfaceRefusal("reconcile needs against_revision and a non-empty note")
    if "contract" in req and not isinstance(req["contract"], dict):
        raise SurfaceRefusal("contract must be a JSON object")
    if kind in {"ask", "steer"} and "text" not in req:
        raise SurfaceRefusal(kind + " requires text")
    if kind in {"new_task", "enqueue"} and "contract" not in req:
        raise SurfaceRefusal(kind + " requires a scoped contract")
    if len(json.dumps(req, allow_nan=False)) > MAX_FIELD:
        raise SurfaceRefusal("request exceeds 32 KiB")
    return req


def build_request(kind, task_id=None, *, expected_revision=None, intent_id=None, invocation_id=None, turn=None, **payload):
    req = {"kind": kind}
    for key, value in (("task_id", task_id), ("expected_revision", expected_revision), ("invocation_id", invocation_id),
                       ("turn", turn), ("intent_id", intent_id)):
        if value is not None:
            req[key] = value
    req.update({k: v for k, v in payload.items() if v is not None})
    if kind in KINDS and kind != "status" and "intent_id" not in req:
        req["intent_id"] = "i-" + uuid.uuid4().hex[:24]  # echoed back so a retry can reuse it
    return check_request(req)


def read_json_file(path):
    """Practical JSON intake: UTF-8 (BOM tolerated), one object, 64 KiB maximum; '-' reads standard input."""
    if path == "-":
        data = sys.stdin.buffer.read(MAX_JSON + 1)
    else:
        with open(path, "rb") as handle:
            data = handle.read(MAX_JSON + 1)
    if len(data) > MAX_JSON:
        raise SurfaceRefusal("JSON input exceeds 64 KiB")
    try:
        value = json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SurfaceRefusal("input is not valid UTF-8 JSON") from exc
    if not isinstance(value, dict):
        raise SurfaceRefusal("input must be one JSON object")
    return value


# ------------------------------------------------------------------ truthful labels
SUPPORT = {"native", "emulated", "unsupported"}


def _first(p, *names):
    for n in names:
        if isinstance(p, dict) and p.get(n) is not None:
            return p[n]
    return None


def controls_view(p):
    """Every typed control with native/emulated/unsupported, or 'unknown' when the projection does not say."""
    raw = p.get("controls") if isinstance(p, dict) else None
    items = raw.items() if isinstance(raw, dict) else [(r.get("kind"), r) for r in raw if isinstance(r, dict)] if isinstance(raw, list) else []
    rows = []
    for kind, value in items:
        support, note = (value, None) if isinstance(value, str) else (_first(value, "support", "label", "mode"), _first(value, "note")) if isinstance(value, dict) else (None, None)
        rows.append({"kind": str(kind), "support": support if support in SUPPORT else "unknown", "note": str(note)[:300] if note else None})
    have = {r["kind"] for r in rows}
    rows += [{"kind": k, "support": "unknown", "note": "not reported by the projection"} for k in KINDS if k != "status" and k not in have]
    side = isinstance(p, dict) and p.get("kind") == "side_question"
    for r in rows:
        if r["kind"] == "cancel" and side:
            r["note"] = CANCEL_NOTE + (" " + r["note"] if r["note"] else "")
    return rows


def usage_view(u):
    """Missing or unknown usage is shown as unknown, never as zero."""
    if not isinstance(u, dict):
        return {"coverage": "unknown", "note": "usage not reported; this is not zero"}
    out = {"coverage": str(u.get("coverage") or "unknown")[:40]}
    for key in ("calls", "in", "out", "cache_read", "unknown_calls"):
        v = u.get(key)
        out[key] = v if isinstance(v, (int, float)) and not isinstance(v, bool) else "unknown"
    return out


# ------------------------------------------------------------------ artifacts from canonical manifests
def _link(path):
    info = os.lstat(path)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _no_links(path):
    """Check raw ancestors before resolution, so a linked parent cannot disappear in resolve()."""
    absolute = Path(path).absolute()
    for part in [*reversed(absolute.parents), absolute]:
        if _link(part):
            raise SurfaceRefusal("linked directories and outputs are not served")


def _existing_store(root):
    root = Path(root)
    if not root.is_dir() or not (root / "hive.sqlite3").is_file() or not (root / "artifacts").is_dir():
        raise SurfaceRefusal("no existing HIVE store at that path")
    _no_links(root / "hive.sqlite3")
    _no_links(root / "artifacts")
    return root


def _roots(root, rec):
    cands = [root, os.environ.get("HIVE_SOURCE_ROOT"), *(os.environ.get("HIVE_DISK_ALT_ROOTS") or "").split(os.pathsep),
             (rec.get("placement") or {}).get("base") if isinstance(rec.get("placement"), dict) else None]
    out = []
    for c in cands:
        try:
            if c:
                _no_links(c)
                out.append(Path(c).resolve(strict=True))
        except (OSError, SurfaceRefusal):
            continue
    return out


def _manifests(s, root, task_id):
    """[(name, base, rel, sha256, roots)] from the work step output manifests and the source delivery manifest of one task."""
    found = []
    rec = s.get("workorder/job/" + task_id)
    if isinstance(rec, dict):
        roots = _roots(root, rec)
        result = rec.get("result") or {}
        ref, sha = result.get("answer_ref"), result.get("answer_sha256")
        if (rec.get("kind") == "side_question" and rec.get("state") == "ANSWERED" and isinstance(ref, str)
                and re.fullmatch(r"artifacts/[0-9a-f]{64}\.json", ref) and sha == ref[10:74]):
            answer = s.read_artifact(ref)
            if answer.get("kind") == "side_answer" and answer.get("side_id") == task_id:
                found.append(("answer.json", Path(root) / "artifacts", ref.split("/")[1], sha, roots))
        for i, st in enumerate(rec.get("steps") or []):
            if isinstance(st, dict) and st.get("accepted") and isinstance(st.get("output_manifest"), dict):
                base = Path(st["accepted"]).parent
                found += [(f"step{i}/{rel}", base, rel, sha, roots) for rel, sha in st["output_manifest"].items() if isinstance(sha, str)]
    rec = s.get("source/job/" + task_id)
    if isinstance(rec, dict):
        receipt = ((rec.get("steps") or {}).get("deliver") or {}).get("receipt") or {}
        if receipt.get("manifest_ref") and receipt.get("deliver_dir"):
            man = s.read_artifact(receipt["manifest_ref"])  # digest-verified by the Store
            if isinstance(man, dict) and isinstance(man.get("files"), dict) and str(man.get("dir")) == str(receipt["deliver_dir"]):
                roots = _roots(root, rec)
                found += [(rel, Path(receipt["deliver_dir"]), rel, sha, roots) for rel, sha in man["files"].items() if isinstance(sha, str)]
    return found


def _resolve(base, rel, roots):
    parts = rel.split("/") if isinstance(rel, str) else []
    if not parts or any(p in ("", ".", "..") or "\\" in p or ":" in p or "\x00" in p for p in parts):
        raise SurfaceRefusal("the manifest names an unsafe path")
    _no_links(base)
    b = Path(base).resolve(strict=True)
    if not any(b.is_relative_to(r) for r in roots):
        raise SurfaceRefusal("the output directory is outside the store and configured work roots")
    p = b
    for part in parts:
        p = p / part
        if _link(p):
            raise SurfaceRefusal("linked outputs are not served")
    if not p.is_file():
        raise SurfaceRefusal("the output file is missing")
    return p


def outputs(root, task_id, *, passphrase=None, recovery_code=None):
    """Allowlisted outputs of one task: name, exact sha256, size and whether this surface can serve it (never a raw path)."""
    _ident(task_id, "task_id")
    s = _store(root, passphrase=passphrase, recovery_code=recovery_code)
    try:
        rows = []
        for name, base, rel, sha, roots in _manifests(s, Path(root).resolve(), task_id)[:500]:
            row = {"name": name, "sha256": sha, "bytes": None, "servable": False, "reason": None}
            row["evidence_ref"] = "artifacts/" + rel if name == "answer.json" and Path(base) == Path(root) / "artifacts" else task_id + "/" + name
            try:
                p = _resolve(base, rel, roots)
                row["bytes"] = p.stat().st_size
                row["servable"] = row["bytes"] <= MAX_ARTIFACT
                row["reason"] = None if row["servable"] else "exceeds the 32 MiB surface limit"
            except (SurfaceRefusal, OSError) as exc:
                row["reason"] = str(exc) if isinstance(exc, SurfaceRefusal) else "the output file is unreadable"
            rows.append(row)
        return rows
    finally:
        s.close()


def artifact(root, task_id, name, sha256=None, *, passphrase=None, recovery_code=None):
    """Exact bytes of one manifest-listed output, after containment, no-link and exact-hash checks."""
    _ident(task_id, "task_id")
    if sha256 is not None and not _SHA.match(str(sha256)):
        raise SurfaceRefusal("sha256 must be 64 hex characters")
    s = _store(root, passphrase=passphrase, recovery_code=recovery_code)
    try:
        hit = next((m for m in _manifests(s, Path(root).resolve(), task_id) if m[0] == name), None)
    finally:
        s.close()
    if hit is None:
        raise SurfaceRefusal("that output is not in the task's result manifests")
    _, base, rel, sha, roots = hit
    if sha256 is not None and sha256 != sha:
        raise SurfaceRefusal("the requested hash is not the manifest hash")
    try:
        p = _resolve(base, rel, roots)
        if p.stat().st_size > MAX_ARTIFACT:
            raise SurfaceRefusal("output exceeds the 32 MiB surface limit")
        with p.open("rb") as handle:
            data = handle.read(MAX_ARTIFACT + 1)
    except OSError as exc:
        raise SurfaceRefusal("the output file is unreadable") from exc
    if len(data) > MAX_ARTIFACT or hashlib.sha256(data).hexdigest() != sha:
        raise SurfaceRefusal("output digest mismatch: the file changed after the manifest")
    return data, p.name


def _store(root, *, passphrase=None, recovery_code=None):
    from .storage import open_store
    return open_store(_existing_store(root), passphrase=passphrase, recovery_code=recovery_code)


# ------------------------------------------------------------------ the surface (read / enqueue / control only)
class Surface:
    def __init__(self, root, *, passphrase=None, recovery_code=None):
        self.root = _existing_store(root)
        self._vault = {"passphrase": passphrase, "recovery_code": recovery_code}

    @contextmanager
    def _canonical(self):
        """The `root` handed to the canonical facade (it accepts a path or an open Store). Explicit vault credentials need an
        unlocked Store; otherwise the path, unchanged (Store() itself applies the env fallback)."""
        if all(v is None for v in self._vault.values()) or not (self.root / "vault.meta.json").is_file():
            yield self.root
            return
        s = _store(self.root, **self._vault)
        try:
            yield s
        finally:
            s.close()

    def view(self, task_id, since=None):
        _ident(task_id, "task_id")
        with self._canonical() as root:
            p = scrub(_call(_facade().projection, root, task_id))
        cursor = _first(p, "cursor", "event_cursor")
        return {"task_id": task_id, "revision": _first(p, "revision", "requirement_revision"), "cursor": cursor,
                "changed_since": None if since is None else cursor != since, "controls": controls_view(p),
                "usage": usage_view(p.get("usage") if isinstance(p, dict) else None), "projection": p,
                "surface_model_calls": 0, "scope_notice": NATIVE_SIDE_NOTICE}

    def intent(self, req, *, require_intent=False):
        check_request(req, require_intent=require_intent)
        with self._canonical() as root:
            return {"request": req, "result": scrub(_call(_facade().intent, root, req)), "surface_model_calls": 0}

    def pending(self):
        with self._canonical() as root:
            return {"pending": scrub(_call(_facade().pending, root)), "surface_model_calls": 0}

    def bind(self, task_id, proof):
        _ident(task_id, "task_id")
        if not isinstance(proof, dict) or len(json.dumps(proof, allow_nan=False)) > MAX_FIELD:
            raise SurfaceRefusal("proof must be one JSON object of at most 32 KiB")
        with self._canonical() as root:
            return {"bound": scrub(_call(_facade().bind_surface, root, task_id, proof)),
                    "note": "provenance only: a host observation grants no execution or control authority"}

    def outputs(self, task_id):
        return {"task_id": task_id, "outputs": outputs(self.root, task_id, **self._vault)}

    def artifact(self, task_id, name, sha256=None):
        return artifact(self.root, task_id, name, sha256, **self._vault)

    # ---- P05: context, provenance and project references (metadata over canonical task records; zero inference)
    def _p05(self, name, *args, **kw):
        fn = getattr(_facade(), name, None)
        if not callable(fn):
            raise SurfaceRefusal("the canonical task facade lacks " + name + "()")
        with self._canonical() as root:
            return scrub(_call(lambda *a: fn(*a, **kw), root, *args))

    def context(self, task_id):
        _ident(task_id, "task_id")
        return dict(self._p05("context_view", task_id), surface_model_calls=0)

    def context_payload(self, task_id, seq, ref=None):
        _ident(task_id, "task_id")
        if ref is not None and not _REF.match(str(ref)):
            raise SurfaceRefusal("ref must be a Store artifact reference")
        if not str(seq).isdigit():
            raise SurfaceRefusal("seq must be a canonical event number")
        return dict(self._p05("context_payload", task_id, int(seq), ref), surface_model_calls=0)

    def provenance(self, task_id, artifact_ref=None):
        _ident(task_id, "task_id")
        if artifact_ref is not None and not _REF.match(str(artifact_ref)):
            raise SurfaceRefusal("artifact must be a Store artifact reference")
        return dict(self._p05("provenance", task_id, artifact_ref), surface_model_calls=0)

    def knowledge(self, *, family=None, source=None, text=None, ref=None):
        """P06: current claim/procedure versions (compact) or one exact ref; canonical Store only, zero inference."""
        from . import memory_store as MS
        if ref is not None and not _REF.match(str(ref)):
            raise SurfaceRefusal("ref must be a Store artifact reference")
        s = _store(self.root, **self._vault)
        try:
            out = {"ref": ref, "record": s.read_artifact(ref)} if ref else MS.retrieve(s, family=family, source=source, text=text)
        finally:
            s.close()
        return dict(scrub(out), surface_model_calls=0)

    def projects(self):
        return {"projects": self._p05("projects"), "surface_model_calls": 0,
                "note": "project views are reference metadata over canonical task bindings; detaching never deletes source or cancels work"}

    def project_reference(self, project_id, *, detached, label=None):
        _ident(project_id, "project_id")
        return self._p05("project_reference", project_id, detached=bool(detached), label=label)


# ------------------------------------------------------------------ CLI
def register(sub):
    t = sub.add_parser("task", help="Canonical task surface: status, typed intents, pending side questions (never runs tasks or inference)",
                       epilog=NATIVE_SIDE_NOTICE)
    c = t.add_subparsers(dest="task_command", required=True)

    def common(p, *, text=False, revision=False):
        p.add_argument("task")
        if text:
            p.add_argument("text")
        p.add_argument("--expected-revision", type=int, required=revision)
        p.add_argument("--intent-id", help="reuse on retry so the intent deduplicates")
        p.add_argument("--invocation"); p.add_argument("--turn", type=int)
        p.add_argument("--dry-run", action="store_true", help="validate and print the request only")
        return p

    s = c.add_parser("status", help="projection: state, revision, cursor, attempts, outputs, truthful control labels (zero inference)")
    s.add_argument("task"); s.add_argument("--since", type=int, help="last cursor seen; reports whether anything changed")
    p = common(c.add_parser("ask", help="enqueue a read-only side question (the supervisor answers it later)"), text=True)
    p.add_argument("--evidence", action="append", default=[], metavar="REF:SHA256")
    p = common(c.add_parser("steer", help="append an immutable amendment against the expected revision"), text=True, revision=True)
    p.add_argument("--evidence", action="append", default=[], metavar="REF:SHA256")
    for name, h in (("pause", "held pause that survives restart"), ("resume", "resume; name the held pause intent"), ("cancel", "request a stop; request/ack/exit are separate facts")):
        p = common(c.add_parser(name, help=h), revision=True)
        p.add_argument("--reason")
        if name == "resume":
            p.add_argument("--pause-intent")
    p = common(c.add_parser("promote", help="promote a side child's evidence into a destination task (one transaction)"), revision=True)
    p.add_argument("--into", required=True, help="destination task id"); p.add_argument("--evidence", action="append", default=[], metavar="REF:SHA256")
    p.add_argument("--reason")
    p = c.add_parser("enqueue", help="enqueue follow-up work text or a contract file"); p.add_argument("text", nargs="?"); p.add_argument("--file")
    p.add_argument("--task"); p.add_argument("--expected-revision", type=int); p.add_argument("--intent-id"); p.add_argument("--dry-run", action="store_true")
    p = c.add_parser("new", help="new_task from a contract JSON file"); p.add_argument("--file", required=True); p.add_argument("--intent-id"); p.add_argument("--dry-run", action="store_true")
    p = c.add_parser("intent", help="generic: one typed intent request JSON object from a file ('-' = stdin)"); p.add_argument("--file", required=True); p.add_argument("--dry-run", action="store_true")
    c.add_parser("pending", help="side children eligible or waiting (read-only)")
    p = c.add_parser("bind", help="record a host-provided T3 thread/run observation as provenance only"); p.add_argument("task"); p.add_argument("--proof", required=True, help="JSON file")
    c.add_parser("outputs", help="manifest-listed outputs with exact hashes").add_argument("task")
    p = c.add_parser("artifact", help="write one hash-verified output to a new file"); p.add_argument("task"); p.add_argument("name"); p.add_argument("--sha256"); p.add_argument("--out", required=True)
    # P05 context path (canonical record + typed events; never runs a task or model)
    p = c.add_parser("context", help="portable task context: show|events|payload|configure|route|compact-prepare|compact-install|merge")
    p.add_argument("action", choices=("show", "events", "payload", "configure", "route", "compact-prepare", "compact-install", "merge")); p.add_argument("task")
    p.add_argument("value", nargs="?", help="route name (route), candidate ref (compact-install) or event ref (payload)")
    p.add_argument("--seq", type=int, help="canonical event number (payload)")
    p.add_argument("--file", help="JSON: configure fields, or merge {branch_id, result, kind, supersedes}")
    p.add_argument("--expected-context-revision", type=int); p.add_argument("--expected-revision", type=int, help="requirement revision (merge)")
    p.add_argument("--intent-id"); p.add_argument("--after", type=int, default=0); p.add_argument("--through", type=int); p.add_argument("--summary-file")
    p = c.add_parser("provenance", help="dispatched instructions/evidence/route and exact producing inputs of an artifact (read-only)")
    p.add_argument("task"); p.add_argument("--artifact")
    p = c.add_parser("knowledge", help="compact current research claims/procedures with expandable refs (read-only; P06)")
    p.add_argument("--family"); p.add_argument("--source", help="logical research source (relative path or HTTPS URL)")
    p.add_argument("--text", help="words that must all appear in a claim assertion"); p.add_argument("--ref", help="expand one exact Store ref")
    c.add_parser("projects", help="project views over canonical task bindings (read-only)")
    p = c.add_parser("project", help="attach/label or detach (hide) a project reference; never deletes source or cancels work")
    p.add_argument("project_id"); g = p.add_mutually_exclusive_group(required=True); g.add_argument("--detach", action="store_true"); g.add_argument("--attach", action="store_true")
    p.add_argument("--label")
    return t


def _context_command(surface, args):
    fac, tid = _facade(), args.task
    _ident(tid, "task_id")
    need = lambda *names: [SurfaceRefusal(f"--{n.replace('_', '-')} is required") for n in names if getattr(args, n, None) is None]
    call = lambda name, *a, **kw: scrub(_call(lambda *x: getattr(fac, name)(*x, **kw), surface.root, tid, *a))
    if args.action == "show":
        return surface.context(tid)
    if args.action == "events":
        return {"task_id": tid, "after": args.after, "events": call("context_events", args.after)}
    if args.action == "payload":
        for e in need("seq"): raise e
        return surface.context_payload(tid, args.seq, args.value)
    iid = args.intent_id or "i-" + uuid.uuid4().hex[:24]
    if args.action == "configure":
        for e in need("file", "expected_context_revision"): raise e
        cfg = read_json_file(args.file)
        return call("configure_context", expected_context_revision=args.expected_context_revision, intent_id=iid, **cfg)
    if args.action == "route":
        for e in need("value", "expected_context_revision"): raise e
        return call("select_route", args.value, expected_context_revision=args.expected_context_revision, intent_id=iid)
    if args.action == "compact-prepare":
        summary = Path(args.summary_file).read_text(encoding="utf-8") if args.summary_file else None
        return call("prepare_compaction", summary_text=summary, through_seq=args.through)
    if args.action == "compact-install":
        for e in need("value"): raise e
        return call("install_compaction", args.value, intent_id=iid)
    for e in need("file", "expected_revision", "expected_context_revision"): raise e
    m = read_json_file(args.file)
    return call("merge_branch", branch_id=m.get("branch_id"), result=m.get("result"), kind=m.get("kind", "evidence"), supersedes=m.get("supersedes"),
                expected_requirement_revision=args.expected_revision, expected_context_revision=args.expected_context_revision, intent_id=iid)


def _evid(items):
    out = []
    for raw in items or []:
        ref, _, sha = raw.rpartition(":")
        out.append({"ref": ref, "sha256": sha})
    return out or None


def dispatch(args):
    """Run one `hive task` command. Returns a JSON-serializable object; raises SurfaceRefusal/ValueError on refusal."""
    surface = Surface(args.store)
    cmd = args.task_command
    if cmd == "status":
        return surface.view(args.task, args.since)
    if cmd == "pending":
        return surface.pending()
    if cmd == "outputs":
        return surface.outputs(args.task)
    if cmd == "context":
        return _context_command(surface, args)
    if cmd == "provenance":
        return surface.provenance(args.task, args.artifact)
    if cmd == "knowledge":
        return surface.knowledge(family=args.family, source=args.source, text=args.text, ref=args.ref)
    if cmd == "projects":
        return surface.projects()
    if cmd == "project":
        return surface.project_reference(args.project_id, detached=args.detach, label=args.label)
    if cmd == "bind":
        return surface.bind(args.task, read_json_file(args.proof))
    if cmd == "artifact":
        data, _ = surface.artifact(args.task, args.name, args.sha256)
        from . import disk_admission as D
        dest = Path(args.out).absolute()
        _no_links(dest.parent)
        if dest.exists() or dest.is_symlink():
            raise SurfaceRefusal("the artifact destination already exists")
        # Admission covers the explicit new destination. The only writer is this
        # synchronous process, so closing its file is positive completion evidence.
        lease = D.reserve(args.store, "task-export-" + uuid.uuid4().hex,
                          [{"path": str(dest), "bytes": max(1, len(data)), "kind": "output"}])
        outcome = "error"
        try:
            with dest.open("xb") as handle:
                handle.write(data)
            outcome = "ok"
        finally:
            D.release(args.store, lease["rid"], outcome)
        return {"task_id": args.task, "name": args.name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "out": str(dest), "disk_reservation": lease["rid"]}
    if cmd == "intent":
        req = read_json_file(args.file)
        if req.get("kind") in KINDS and req["kind"] != "status" and "intent_id" not in req:
            req["intent_id"] = "i-" + uuid.uuid4().hex[:24]
    elif cmd in {"ask", "steer", "pause", "resume", "cancel", "promote"}:
        extra = {"text": getattr(args, "text", None), "evidence": _evid(getattr(args, "evidence", None)), "reason": getattr(args, "reason", None)}
        if cmd == "promote":
            extra["destination_task_id"] = args.into
        if cmd == "resume":
            extra["pause_intent_id"] = args.pause_intent
        req = build_request(cmd, args.task, expected_revision=args.expected_revision, intent_id=args.intent_id,
                            invocation_id=args.invocation, turn=args.turn, **extra)
    elif cmd == "enqueue":
        contract = read_json_file(args.file) if args.file else None
        req = build_request("enqueue", args.task, expected_revision=args.expected_revision, intent_id=args.intent_id,
                            text=args.text, contract=contract)
    else:  # new
        req = build_request("new_task", intent_id=args.intent_id, contract=read_json_file(args.file))
    check_request(req)
    if args.dry_run:
        return {"request": req, "dry_run": True, "surface_model_calls": 0}
    return surface.intent(req)
