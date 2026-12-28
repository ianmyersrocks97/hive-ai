"""P03 harness adapter: a bounded, honest boundary between HIVE's source _propose and an external coding harness.

HIVE keeps authority: it prepares the pinned candidate, validates allowed-file edits, runs checks and delivers forward/rollback. A harness only PROPOSES scoped edits. This module
adds no queue, database or supervisor and edits no shared file. Three routes, ONE native session owner each:

  opencode-local  HIVE-owned. ONE native OpenCode process tree per invocation under finite deadlines (bounded.run_bounded), isolated XDG/OPENCODE config+data+cache+tmp+home, no MCP /
                  plugin / snapshot / LSP / network startup, deny-by-default tools (read/glob/grep + edit on the allowed files + the declared check commands), explicit model
                  lmstudio/openai/gpt-oss-20b, and ONLY the harness_proxy loopback proxy as its provider endpoint (no direct :1234).
  t3-codex / t3-claude
                  T3-owned. This process never starts, steers or cancels these sessions: it builds the brief, then validates the request/receipt boundary. The parent supplies delegate/read/
                  control receipts from the supported T3 bridge (MCP delegate_task/task_status/task_cancel/t3_thread_read). Discovery: no HIVE-callable authenticated subagent endpoint exists
                  (the t3 CLI can only start TOP-LEVEL threads, which is out of scope) => `HostCallbackRequired`.

Identity: request binds task + requirement revision + stable operation + unique invocation + base/workspace/allowed files/packet + deadline + execution owner; a result echoes the
request digest. A result that no longer matches the CURRENT projection (revision, invocation, owner, generation) is LATE: evidence is recorded, nothing mutates.
Usage: the proxy ledger (gateway) is authoritative; harness-native token totals are reported beside it and never added. Unknown stays unknown."""
from __future__ import annotations

import difflib, hashlib, json, math, os, re, shutil, sys, time, uuid
from dataclasses import dataclass, asdict, field
from pathlib import Path

from . import bounded as B

MIB = 1 << 20
MODEL = "lmstudio/openai/gpt-oss-20b"        # OpenCode's provider/model id
MODEL_ID = "openai/gpt-oss-20b"              # the endpoint's id (the HIVE pin)
PROVIDER_LABEL = "lmstudio"                  # the HARNESS's own label; HIVE records the actual endpoint separately
ROUTES = {"opencode-local": "hive", "t3-codex": "t3", "t3-claude": "t3"}
T3_PROVIDER = {"t3-codex": "codex", "t3-claude": "claudeAgent"}
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SECRET_ENV = re.compile(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL|AUTH", re.I)
# the native child sees ONLY these (no USERPROFILE/APPDATA/HOME: it must not find the user's global config, db or credentials)
ENV_KEEP = ("PATH", "SystemRoot", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData", "OS", "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "USERNAME", "COMPUTERNAME")
OC_FLAGS = {"OPENCODE_DISABLE_AUTOUPDATE": "1", "OPENCODE_DISABLE_MODELS_FETCH": "1", "OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1",
            "OPENCODE_DISABLE_EXTERNAL_SKILLS": "1", "OPENCODE_DISABLE_DEFAULT_PLUGINS": "1", "OPENCODE_DISABLE_LSP_DOWNLOAD": "1", "OPENCODE_DISABLE_SHARE": "1",
            "OPENCODE_PURE": "1", "OPENCODE_DISABLE_PRUNE": "1"}


class HostCallbackRequired(RuntimeError):
    """A T3-owned route needs the parent's native bridge (delegate/read/control); this process cannot reach one."""


class RequestInvalid(ValueError): pass


class NativeCleanupUncertain(RuntimeError):
    """The native runner raised without returning its observed tree-exit receipt."""


def canon(o): return json.dumps(o, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
def sha(b): return hashlib.sha256(b if isinstance(b, bytes) else str(b).encode("utf-8")).hexdigest()
def _safe_rel(rel):
    r = str(rel).replace("\\", "/")
    return bool(r) and not r.startswith("/") and ":" not in r and not set(r.split("/")) & {"", ".", "..", ".git", ".hive"}


def new_invocation_id(operation_id): return f"{operation_id}#inv-{uuid.uuid4().hex[:10]}"   # a retry mints a new invocation, never a new operation


# ------------------------------------------------------------------ request / result identity
@dataclass(frozen=True)
class HarnessRequest:
    task_id: str
    requirement_revision: str
    operation_id: str            # stable semantic operation (task/revision/logical step)
    invocation_id: str           # unique per actual native call
    route: str
    base_hash: str               # files_hash of the allowed files at the pinned base
    source_tree_hash: str        # every staged source file, not only the editable subset
    workspace: str               # owned checkout the harness works in
    allowed_files: tuple
    packet_ref: str
    packet_digest: str
    deadline_ts: float
    owner: str                   # fence owner
    generation: int              # fence generation
    execution_owner: str = ""    # hive | t3 (derived from the route when empty)
    model: str = MODEL

    def body(self): return asdict(self)

    @property
    def digest(self): return sha(canon(self.body()))

    def validate(self, now=None):
        now = time.time() if now is None else now
        for k in ("task_id", "requirement_revision", "operation_id", "invocation_id", "packet_ref", "owner", "workspace"):
            if not isinstance(getattr(self, k), str) or not getattr(self, k).strip(): raise RequestInvalid(f"{k} must be a non-empty string")
        if self.route not in ROUTES: raise RequestInvalid(f"route must be one of {sorted(ROUTES)}")
        if self.execution_owner not in ("", ROUTES[self.route]): raise RequestInvalid(f"route {self.route} is executed by {ROUTES[self.route]}, not {self.execution_owner!r}")
        if self.operation_id == self.invocation_id: raise RequestInvalid("operation and invocation identities must differ")
        if type(self.generation) is not int or self.generation < 0: raise RequestInvalid("generation must be a non-negative int")
        for k in ("base_hash", "source_tree_hash", "packet_digest"):
            if not HEX64.match(str(getattr(self, k))): raise RequestInvalid(f"{k} must be a sha256 hex digest")
        if not self.allowed_files or len({os.path.normcase(str(f).replace('\\', '/')) for f in self.allowed_files}) != len(self.allowed_files) or not all(_safe_rel(f) for f in self.allowed_files):
            raise RequestInvalid("allowed_files must be unique, relative, in-tree paths")
        if not isinstance(self.deadline_ts, (int, float)) or not math.isfinite(self.deadline_ts) or self.deadline_ts <= now: raise RequestInvalid("deadline must be a finite future time")
        if self.route == "opencode-local" and self.model != MODEL: raise RequestInvalid(f"the local route is pinned to {MODEL}")
        return self


def _exec_owner(req): return req.execution_owner or ROUTES[req.route]


def current_of(req):
    """The projection a fresh result must still match."""
    return {"requirement_revision": req.requirement_revision, "operation_id": req.operation_id, "invocation_id": req.invocation_id, "owner": req.owner, "generation": req.generation}


def check_result(req, res, current, *, base_texts=None):
    """-> (verdict, reasons). CURRENT: may be applied by the existing source flow. LATE: valid for its request but the live projection moved on (record evidence, mutate nothing).
    INVALID: does not match its own request. base_texts {rel: text} lets the exact resulting hash be recomputed."""
    if not isinstance(res, dict): return "INVALID", ["result must be an object"]
    bad = []
    if res.get("status") not in {"OK", "NO_CHANGE", "FAILED", "VIOLATION", "TIMEOUT", "UNKNOWN"}: bad.append("unrecognized result status")
    if res.get("request_digest") != req.digest: bad.append("request digest mismatch")
    for k in ("task_id", "requirement_revision", "operation_id", "invocation_id", "route", "owner", "generation", "source_tree_hash"):
        if res.get(k) != getattr(req, k): bad.append(f"{k} differs from the request")
    if res.get("base_hash") != req.base_hash: bad.append("base hash differs from the request")
    if res.get("execution_owner") != _exec_owner(req): bad.append("execution owner differs from the request")
    if res.get("status") == "OK" and (base_texts is None or not res.get("edits")):
        bad.append("an OK result requires edits and the bound base texts for hash validation")
    for e in res.get("edits") or []:
        if not isinstance(e, dict) or e.get("file") not in req.allowed_files: bad.append(f"edit outside allowed files: {e.get('file') if isinstance(e, dict) else e!r}")
    if base_texts is not None and res.get("edits") and not bad:
        try: want = resulting_hash(apply_edits(base_texts, res["edits"]), req.allowed_files)
        except (RequestInvalid, KeyError, TypeError) as e: want = f"unappliable: {e}"
        if want != res.get("resulting_hash"): bad.append("resulting hash is not the hash of the base plus the returned edits")
    if bad: return "INVALID", bad
    late = [f"{k} moved to {current.get(k)!r} (request had {getattr(req, k)!r})" for k in ("requirement_revision", "operation_id", "invocation_id", "owner", "generation") if current.get(k) != getattr(req, k)]
    return ("LATE", late) if late else ("CURRENT", [])


def record_late(evidence_dir, req, res, verdict, reasons):
    """Append-only late/invalid receipt evidence (fsynced). Never touches a projection; returns a reference string."""
    os.makedirs(evidence_dir, exist_ok=True)
    p = Path(evidence_dir) / "late-results.jsonl"
    rec = {"at": time.time(), "verdict": verdict, "reasons": reasons, "request": req.body(), "request_digest": req.digest, "result": res, "result_digest": sha(canon(res))}
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True) + "\n"); f.flush(); os.fsync(f.fileno())
    return f"{p}#{rec['result_digest'][:16]}"


# ------------------------------------------------------------------ workspace / edits (exact hashes)
def _skip(rel): return rel.startswith(".git/")


def tree_bytes(root):
    root = Path(root)
    return sum(f.stat().st_size for f in root.rglob("*") if f.is_file() and not _skip(f.relative_to(root).as_posix()))


def tree_hashes(root, max_files=20000):
    root, out = Path(root), {}
    for dp, dns, fns in os.walk(root):
        for d in dns:
            p = Path(dp) / d
            if p.is_symlink() or getattr(p.lstat(), "st_file_attributes", 0) & 0x400:
                raise RequestInvalid(f"linked directory in workspace refused: {p}")
        if Path(dp) == root: dns[:] = [d for d in dns if d != ".git"]
        for fn in fns:
            p = Path(dp) / fn; rel = p.relative_to(root).as_posix()
            if _skip(rel): continue
            if p.is_symlink(): raise RequestInvalid(f"symlink in workspace refused: {rel}")
            out[rel] = sha(p.read_bytes())
            if len(out) > max_files: raise RequestInvalid("workspace has too many files")
    return out


def resulting_hash(files, allowed):
    """Exact hash of the allowed files' final contents (text); a missing file hashes as MISSING."""
    return sha("".join(f"{r}\0{sha(files[r].encode('utf-8')) if r in files else 'MISSING'}\n" for r in sorted(allowed)))


def files_hash(root, allowed):
    return resulting_hash({r: (Path(root) / r).read_bytes().decode("utf-8") for r in allowed if (Path(root) / r).is_file()}, allowed)


def stage_workspace(src, dst, *, max_bytes):
    """Copy the pinned work tree (no .git, no symlinks) into the owned harness workspace; refuses over max_bytes. -> base tree hashes."""
    src, dst, total = Path(src), Path(dst), 0
    for dp, dns, fns in os.walk(src):
        for d in dns:
            p = Path(dp) / d
            if p.is_symlink() or getattr(p.lstat(), "st_file_attributes", 0) & 0x400:
                raise RequestInvalid(f"linked source directory refused: {p}")
        if Path(dp) == src: dns[:] = [d for d in dns if d != ".git"]
        for fn in fns:
            p = Path(dp) / fn
            if p.is_symlink(): raise RequestInvalid(f"symlink refused: {p}")
            total += p.stat().st_size
            if total > max_bytes: raise RequestInvalid(f"workspace is over its {max_bytes}-byte allowance")
            t = dst / p.relative_to(src); t.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(p, t)
    dst.mkdir(parents=True, exist_ok=True)
    return tree_hashes(dst)


def collect_changes(base_hashes, workspace, allowed):
    """Diff the harness workspace against the pinned base. -> {changed:{rel:text}, outside:[rel], binary:[rel]}. Anything changed/added/deleted outside `allowed` is a scope violation."""
    now, allowed = tree_hashes(workspace), set(allowed)
    delta = {r for r in set(base_hashes) | set(now) if base_hashes.get(r) != now.get(r)}
    changed, binary = {}, []
    for r in sorted(delta & allowed):
        p = Path(workspace) / r
        if not p.exists(): continue
        try: changed[r] = p.read_bytes().decode("utf-8")
        except UnicodeDecodeError: binary.append(r)
    return {"changed": changed, "outside": sorted(delta - allowed), "binary": binary, "deleted_allowed": sorted(r for r in delta & allowed if not (Path(workspace) / r).exists())}


def edits_from_changes(base_texts, changed):
    """Whole-file find/replace edits in the EXISTING source shape {file, find, replace} (find = the full original text, which occurs exactly once)."""
    if set(changed) - set(base_texts): raise RequestInvalid("source edits cannot create a file absent from the pinned base")
    return [{"file": r, "find": base_texts[r], "replace": t} for r, t in sorted(changed.items()) if base_texts.get(r) != t]


def apply_edits(base_texts, edits):
    out = dict(base_texts)
    for e in edits:
        if out.get(e["file"]) is None or e["find"] != out[e["file"]]: raise RequestInvalid(f"edit does not match the base of {e['file']}")
        out[e["file"]] = e["replace"]
    return out


def patch_text(base_texts, changed):
    if set(changed) - set(base_texts): raise RequestInvalid("source patches cannot create a file absent from the pinned base")
    return "".join("".join(difflib.unified_diff(base_texts[r].splitlines(True), t.splitlines(True), f"a/{r}", f"b/{r}")) for r, t in sorted(changed.items()) if base_texts.get(r) != t)


# ------------------------------------------------------------------ result construction
def build_result(req, *, status, native=None, edits=None, patch=None, resulting=None, usage=None, actual=None, output_refs=(), check_refs=(), cursor=0, diagnostics=None, started=None):
    r = {"request_digest": req.digest, "task_id": req.task_id, "requirement_revision": req.requirement_revision, "operation_id": req.operation_id, "invocation_id": req.invocation_id,
         "route": req.route, "execution_owner": _exec_owner(req), "base_hash": req.base_hash, "source_tree_hash": req.source_tree_hash, "generation": req.generation, "owner": req.owner, "status": status,
         "native": native or {"session_id": None, "turn": None}, "event_cursor": cursor, "edits": edits, "patch": patch, "patch_ref": None, "resulting_hash": resulting,
         "output_refs": list(output_refs), "check_refs": list(check_refs), "actual": actual or {}, "usage": usage or {"coverage": "unknown"}, "diagnostics": diagnostics or [],
         "started_at": started, "ended_at": time.time()}
    return r


# ------------------------------------------------------------------ OpenCode: isolation
def opencode_exe(override=None):
    if override:
        if Path(override).suffix.lower() in (".cmd", ".bat"): raise RequestInvalid("a native OpenCode executable is required; batch launchers are not supported")
        return str(override)
    npm = Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "opencode-ai" / "node_modules" / "opencode-windows-x64" / "bin" / "opencode.exe"
    if npm.is_file(): return str(npm)
    w = shutil.which("opencode")
    if not w: raise FileNotFoundError("opencode executable not found")
    if Path(w).suffix.lower() in (".cmd", ".bat"): raise RequestInvalid("only an OpenCode batch launcher was found; point to the installed native executable")
    return w


def opencode_config(*, base_url, token, allowed_files, check_commands, context_length=32768, max_out=4096, model_id=MODEL_ID):
    """The ONE config the native child sees. Permissions are last-match-wins and deny by default; '*' ask is auto-rejected by `opencode run` (and ends the run). Edit patterns also match the
    git-root-relative form (the workspace may sit inside a repository). The post-run diff validates changes inside the workspace.
    Allowed checks execute candidate code with user permissions; this is not an OS filesystem or network sandbox."""
    edit = {"*": "ask"}
    for f in allowed_files: edit[f.replace("\\", "/")] = "allow"
    return {"$schema": "https://opencode.ai/config.json", "snapshot": False, "autoupdate": False, "share": "disabled", "mcp": {}, "plugin": [], "lsp": False, "formatter": False,
            "enabled_providers": [PROVIDER_LABEL], "model": f"{PROVIDER_LABEL}/{model_id}", "default_agent": "hive-code",
            "provider": {PROVIDER_LABEL: {"npm": "@ai-sdk/openai-compatible", "name": "LM Studio (via HIVE loopback proxy)", "options": {"baseURL": base_url, "apiKey": token},
                                          "models": {model_id: {"name": "gpt-oss-20b", "tool_call": True, "limit": {"context": context_length, "output": max_out}}}}},
            "permission": {"*": "deny", "read": "allow", "glob": "allow", "grep": "allow", "edit": edit, "bash": {"*": "ask", **{c: "allow" for c in check_commands}}, "external_directory": "deny"},
            "agent": {"hive-code": {"mode": "primary", "description": "HIVE scoped read/edit/check"}}}


def isolation_env(inv_dir, config_path, base_env=None):
    inv = Path(inv_dir); base = os.environ if base_env is None else base_env
    env = {k: base[k] for k in ENV_KEEP if k in base}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(inv / "git-global-config"),
               XDG_CONFIG_HOME=str(inv / "xdg/config"), XDG_DATA_HOME=str(inv / "xdg/data"), XDG_STATE_HOME=str(inv / "xdg/state"), XDG_CACHE_HOME=str(inv / "xdg/cache"),
               TEMP=str(inv / "tmp"), TMP=str(inv / "tmp"), HOME=str(inv / "home"), USERPROFILE=str(inv / "home"),
               APPDATA=str(inv / "home/AppData/Roaming"), LOCALAPPDATA=str(inv / "home/AppData/Local"),
               PYTHONDONTWRITEBYTECODE="1", OPENCODE_TEST_HOME=str(inv / "home"), OPENCODE_CONFIG=str(config_path), **OC_FLAGS)
    if os.name == "nt":
        home = (inv / "home").resolve()
        env.update(HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):])
    return env


def make_dirs(inv_dir):
    for d in ("xdg/config", "xdg/data", "xdg/state", "xdg/cache", "tmp", "capture", "home/AppData/Roaming", "home/AppData/Local", "evidence"): (Path(inv_dir) / d).mkdir(parents=True, exist_ok=True)


# The launcher exists only because bounded.run_bounded has no env parameter: it applies the ENTIRE child environment from a spec file, then runs the argv inside the same job object.
LAUNCH = ("import json,subprocess,sys;s=json.load(open(sys.argv[1],encoding='utf-8'));"
          "sys.exit(subprocess.run(s['argv'],env=s['env'],cwd=s['cwd'],stdin=subprocess.DEVNULL).returncode)")


def run_native(argv, env, cwd, inv_dir, timeout, max_out=16 * MIB):
    spec = Path(inv_dir) / "evidence" / f"launch-{uuid.uuid4().hex[:8]}.json"
    spec.write_text(json.dumps({"argv": argv, "env": env, "cwd": str(cwd)}), encoding="utf-8")
    try:
        return B.run_bounded([sys.executable, "-I", "-c", LAUNCH, str(spec)], timeout=timeout, cwd=str(cwd), max_out=max_out, temp_dir=str(Path(inv_dir) / "tmp"))
    except BaseException as exc:
        raise NativeCleanupUncertain(f"native runner did not return an observed exit: {type(exc).__name__}: {exc}") from exc
    finally:
        try: spec.unlink()   # launch specs are single-use
        except OSError: pass


def _under(p, root): return os.path.normcase(os.path.abspath(p)).startswith(os.path.normcase(os.path.abspath(root)) + os.sep) or os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(root))


def isolate_project(workspace, inv_dir, env, deadline_ts):
    """Make the owned staging copy its own project root, so ancestor repositories grant no tool access."""
    git = shutil.which("git")
    if not git: raise RequestInvalid("git is required to isolate OpenCode's project boundary")
    for args in (("init", "--quiet", "."), ("rev-parse", "--show-toplevel")):
        left = min(30, deadline_ts - time.time())
        if left <= 0: raise RequestInvalid("deadline expired before project isolation")
        rc, so, se, timed_out = run_native([git, *args], env, workspace, inv_dir, left)
        if rc or timed_out: raise RequestInvalid(f"project isolation failed: {se[:200]}")
    observed = Path(so.strip()).resolve()
    if observed != Path(workspace).resolve(): raise RequestInvalid(f"native project root escaped the workspace: {observed}")
    return str(observed)


def verify_isolation(inv_dir, env, exe, config_path, workspace, *, global_paths=(), timeout=60, deadline_ts=None):
    """Run the installed CLI's own `debug paths|config|agent` under the isolated environment and prove it from ITS output (no model, no server). -> evidence dict with ok + problems."""
    out, problems = {}, []
    stat = lambda ps: {p: ({"size": os.stat(p).st_size, "mtime_ns": os.stat(p).st_mtime_ns} if os.path.exists(p) else None) for p in ps}
    before = stat(global_paths)
    for name, args in (("paths", ["debug", "paths"]), ("config", ["debug", "config"]), ("agent", ["debug", "agent", "hive-code"])):
        left = timeout if deadline_ts is None else min(timeout, deadline_ts - time.time())
        if left <= 0: raise RequestInvalid("invocation deadline expired during isolation checks")
        rc, so, se, to = run_native([exe, *args], env, workspace, inv_dir, left)
        out[name] = {"rc": rc, "timed_out": to, "stderr": se[:300]}
        if rc != 0 or to: problems.append(f"debug {name} failed rc={rc} timeout={to}"); continue
        out[name]["raw"] = so
    paths = {}
    for ln in (out.get("paths", {}).get("raw") or "").splitlines():
        k, _, v = ln.partition(" ")
        if v.strip(): paths[k] = v.strip()
    for k, v in paths.items():
        if not _under(v, inv_dir): problems.append(f"path {k} is outside the isolated invocation dir: {v}")
    for need in ("data", "config", "cache", "state", "tmp", "home", "log"):
        if need not in paths: problems.append(f"debug paths did not report {need}")
    try: cfg = json.loads(out["config"]["raw"])
    except Exception: cfg = {}; problems.append("resolved config unreadable")
    if cfg:
        if cfg.get("mcp") not in ({}, None): problems.append("MCP servers present in the resolved config")
        if cfg.get("plugin") not in ([], None): problems.append("plugins present in the resolved config")
        if list((cfg.get("provider") or {})) != [PROVIDER_LABEL]: problems.append(f"providers are not only {PROVIDER_LABEL}: {list(cfg.get('provider') or {})}")
        if cfg.get("snapshot") is not False: problems.append("snapshot is not disabled")
        if cfg.get("share") != "disabled" or cfg.get("autoupdate") is not False: problems.append("share/autoupdate not disabled")
        if cfg.get("enabled_providers") != [PROVIDER_LABEL]: problems.append("enabled_providers is not only the pinned provider")
        if cfg.get("model") != MODEL: problems.append(f"model is not {MODEL}")
        base = ((cfg.get("provider") or {}).get(PROVIDER_LABEL) or {}).get("options", {}).get("baseURL", "")
        if not re.match(r"^http://127\.0\.0\.1:\d+/v1$", base) or base.endswith(":1234/v1"): problems.append(f"provider baseURL is not a per-run loopback proxy: {base!r}")
        ((cfg.get("provider") or {}).get(PROVIDER_LABEL) or {}).get("options", {}).pop("apiKey", None)   # redact the run token from the evidence copy
    try: agent = json.loads(out["agent"]["raw"])
    except Exception: agent = {}; problems.append("resolved agent unreadable")
    tools = sorted(k for k, v in (agent.get("tools") or {}).items() if v)
    if agent and set(tools) - {"read", "glob", "grep", "edit", "write", "bash"}: problems.append(f"agent exposes tools beyond read/edit/check: {tools}")
    ext = [r["action"] for r in agent.get("permission", []) if r.get("permission") == "external_directory" and r.get("pattern") == "*"]
    if agent and ext[-1:] != ["deny"]: problems.append(f"external_directory is not denied (last '*' rule: {ext[-1:]})")
    after = stat(global_paths)
    if before != after: problems.append(f"global OpenCode state changed during the probe: {before} -> {after}")
    for k in ("paths", "config", "agent"): out.get(k, {}).pop("raw", None)
    return {"ok": not problems, "problems": problems, "paths": paths, "tools": tools, "config_summary": {k: cfg.get(k) for k in ("mcp", "plugin", "snapshot", "share", "autoupdate", "enabled_providers", "model", "lsp", "formatter")},
            "provider_options_redacted": ((cfg.get("provider") or {}).get(PROVIDER_LABEL) or {}).get("options"), "commands": {k: {kk: vv for kk, vv in v.items() if kk != "raw"} for k, v in out.items()},
            "global_state_before_after": {"before": before, "after": after, "unchanged": before == after}, "env_keys": sorted(env), "secrets_in_env": sorted(k for k in env if SECRET_ENV.search(k))}


# ------------------------------------------------------------------ OpenCode: run + events
def _dict(x): return x if isinstance(x, dict) else {}   # the harness output is untrusted: a damaged part is an empty one


def parse_events(text):
    """Parse `opencode run --format json` lines (shapes observed from 1.18.33: step_start | tool_use{part.tool,state} | text | step_finish{tokens} | error)."""
    ev = {"session_id": None, "steps": 0, "tools": [], "rejected": [], "text": "", "native_tokens": {}, "native_coverage": {}, "native_steps": [], "errors": [], "cursor": 0}
    for ln in text.splitlines():
        try: j = json.loads(ln)
        except (ValueError, RecursionError): continue
        if not isinstance(j, dict): continue
        ev["cursor"] += 1; ev["session_id"] = j.get("sessionID") or ev["session_id"]; p = _dict(j.get("part"))
        t = j.get("type")
        if t == "step_finish":
            ev["steps"] += 1; ev["native_steps"].append(p.get("tokens"))   # raw per-step counters, verbatim
        elif t == "tool_use":
            st = _dict(p.get("state"))
            rec = {"tool": p.get("tool"), "status": st.get("status"), "input": st.get("input"), "error": st.get("error")}
            ev["tools"].append(rec)
            err = str(st.get("error", "")).lower()
            if st.get("status") == "error" and any(word in err for word in ("rejected permission", "rule which prevents", "external_directory")): ev["rejected"].append(rec)
        elif t == "text": ev["text"] += p["text"] if isinstance(p.get("text"), str) else ""
        elif t == "error": ev["errors"].append(j.get("error") or j)
    ev["native_tokens"], ev["native_coverage"] = native_totals(ev["native_steps"])
    return ev


NATIVE_PATHS = {"in": ("input",), "out": ("output",), "reasoning": ("reasoning",), "cache_read": ("cache", "read"), "cache_write": ("cache", "write")}


def native_totals(steps):
    """Per-field native totals over step_finish token objects. A field sums only when EVERY step reports a valid non-negative
    int (explicit zero included): coverage 'reported'. Absent in all steps (or no steps) -> None 'absent'; absent in some ->
    None 'partial' (other steps' totals never hide it); any invalid value -> an 'invalid:<raw>' marker, never coerced."""
    tot, cov = {}, {}
    for f, path in NATIVE_PATHS.items():
        vals = []
        for k in steps:
            v = k
            for part in path: v = v.get(part) if isinstance(v, dict) else None
            vals.append(v)
        bad = next((v for v in vals if v is not None and not (type(v) is int and v >= 0)), None)
        known = [v for v in vals if v is not None]
        if bad is not None: tot[f], cov[f] = "invalid:" + repr(bad)[:40], "invalid"
        elif not known: tot[f], cov[f] = None, "absent"
        elif len(known) < len(vals): tot[f], cov[f] = None, "partial"
        else: tot[f], cov[f] = sum(known), "reported"
    return tot, cov


def native_usage(ev, gw):
    """Gateway usage stays authoritative; native counters sit beside it (nullable, with per-field coverage), never added to it."""
    nat, num = ev["native_tokens"], lambda v: v if type(v) is int else None
    delta = lambda a, b, g: None if None in (num(a), num(b), num(g)) else a + b - g
    return dict(gw, authoritative="gateway", harness_native=dict(nat, coverage=dict(ev["native_coverage"]), semantics="sum_of_opencode_step_finish_tokens", added_to_gateway=False),
                native_vs_gateway={"in_delta": delta(nat["in"], nat["cache_read"], gw["in"]), "out_delta": delta(nat["out"], nat["reasoning"], gw["out"]),
                                   "note": "compare native in + cache_read and native out + reasoning; gateway totals remain authoritative; unknown stays None"}, double_counted=False)


def build_prompt(req, packet_text, *, workspace):
    body = (f"You are working in an isolated copy of a source tree. Modify ONLY these files: {', '.join(req.allowed_files)}. Use read/grep/glob to inspect, edit to change, and run only the declared "
            "check command. Use the exact workspace-relative file paths; never guess or abbreviate absolute paths. Do not create other files. Finish with a one-paragraph summary.\n\n" + packet_text)
    if len(body) <= 12000: return body
    d = Path(workspace) / ".hive"; d.mkdir(exist_ok=True); (d / "task.md").write_text(body, encoding="utf-8")
    return "Read .hive/task.md and carry out the task exactly as written."


@dataclass
class OpenCodeRoute:
    """Executes one OpenCode invocation. `admission` is the proxy admission owner (harness_proxy.ResourceAdmission or a test double); `disk` = (store_root, fixture) for P01 reservations."""
    state_root: str
    admission: object
    packet_text: str = ""
    check_commands: tuple = ()
    exe: str = None
    upstream: tuple = ("127.0.0.1", 1234)
    context_length: int = 32768
    max_out: int = 4096
    tolerate_denied_reads: bool = False   # opt-in: a denied read/glob/grep (a model that mistyped a long path) is logged, not fatal; any denied edit/bash still fails the run
    tolerate_context_full: bool = False   # opt-in: the proxy refusing a call because the 32k context is full ends the run early, keeping the scoped edits already on disk
    call_timeout_s: float = 180.0
    disk: tuple = None
    state_allowance: int = 64 * MIB
    global_paths: tuple = ()
    base_env: dict = None
    clock: object = time.time

    def __call__(self, req, *, source_dir, resume_session=None):
        from . import harness_proxy as HP
        req.validate(self.clock())
        if resume_session:
            raise RequestInvalid("OpenCode session recovery is unqualified: a fresh isolated data directory cannot resume an earlier native session")
        if self.disk is None: raise RequestInvalid("OpenCode requires an admitted disk owner")
        if sha(self.packet_text) != req.packet_digest: raise RequestInvalid("packet text differs from the bound request")
        if Path(source_dir).resolve() != Path(req.workspace).resolve(): raise RequestInvalid("source directory differs from the bound workspace")
        if sha(canon(tree_hashes(source_dir))) != req.source_tree_hash: raise RequestInvalid("source tree changed after request binding")
        inv = Path(self.state_root) / "inv" / re.sub(r"[^A-Za-z0-9._-]", "_", req.invocation_id)
        if inv.exists(): raise RequestInvalid(f"invocation dir already exists (an invocation id is never reused): {inv}")
        ws = inv / "workspace"; started = time.time(); diag = []
        rid, px, writers_exited, native_uncertain = None, None, True, False
        outcome_unknown = False
        source_bytes = tree_bytes(source_dir)
        try:
            rid = reserve_disk(self.disk[0], req.invocation_id, inv, workspace_bytes=source_bytes, allowance=self.state_allowance, fixture=self.disk[1], store_path=self.disk[0])["rid"]
            make_dirs(inv)
            if isinstance(self.admission, HP.ResourceAdmission):
                self.admission.capture_dir = str(inv / "capture")  # separate from native TEMP; included in this invocation's disk reservation
            base_hashes = stage_workspace(source_dir, ws, max_bytes=source_bytes)
            if sha(canon(base_hashes)) != req.source_tree_hash: raise RequestInvalid("source tree changed during staging")
            if files_hash(ws, req.allowed_files) != req.base_hash: raise RequestInvalid("staged workspace does not match the request's pinned base hash")
            base_texts = {r: (ws / r).read_bytes().decode("utf-8") for r in req.allowed_files if (ws / r).is_file()}
            ledger = inv / "proxy-ledger.jsonl"
            px = HP.HarnessProxy(invocation_id=req.invocation_id, request_digest=req.digest, model_id=MODEL_ID, admission=self.admission, ledger_path=ledger, deadline_ts=req.deadline_ts,
                                 upstream=self.upstream, context_length=self.context_length, max_out=self.max_out, call_timeout_s=self.call_timeout_s, clock=self.clock)
            writers_exited = False
            px.start()
            try:
                cfgp = inv / "opencode.json"
                cfgp.write_text(json.dumps(opencode_config(base_url=px.base_url, token=px.token, allowed_files=req.allowed_files, check_commands=self.check_commands, context_length=self.context_length, max_out=self.max_out)), encoding="utf-8")
                env = isolation_env(inv, cfgp, self.base_env); exe = opencode_exe(self.exe)
                project_root = isolate_project(ws, inv, env, req.deadline_ts)
                iso = verify_isolation(inv, env, exe, cfgp, ws, global_paths=self.global_paths, deadline_ts=req.deadline_ts)
                iso["project_root_observed"] = project_root
                rc_version, version, version_err, version_timeout = run_native([exe, "--version"], env, ws, inv, min(15, req.deadline_ts - self.clock()))
                if rc_version or version_timeout: raise RequestInvalid(f"cannot observe native OpenCode version: {version_err[:200]}")
                (inv / "evidence" / "isolation.json").write_text(json.dumps(iso, indent=1), encoding="utf-8")
                if not iso["ok"]: raise RequestInvalid("isolation proof failed: " + "; ".join(iso["problems"]))
                argv = [exe, "run", "--dir", str(ws), "-m", MODEL, "--agent", "hive-code", "--format", "json", "--title", f"hive {req.operation_id}"[:80]]
                argv.append(build_prompt(req, self.packet_text, workspace=ws))
                task_file = ws / ".hive/task.md"
                if task_file.is_file(): base_hashes[".hive/task.md"] = sha(task_file.read_bytes())
                left = req.deadline_ts - self.clock()
                outcome_unknown = True
                rc, so, se, timed_out = run_native(argv, env, ws, inv, timeout=left)
                (inv / "events.jsonl").write_text(so, encoding="utf-8"); (inv / "stderr.txt").write_text(se, encoding="utf-8")
                idle = px.wait_idle(30)   # a killed client may leave one drained upstream call settling
            finally:
                writers_exited = px.stop()
                try:   # the run token is single-use: do not leave it in the config at rest
                    c = json.loads(cfgp.read_text(encoding="utf-8")); c["provider"][PROVIDER_LABEL]["options"]["apiKey"] = "<redacted>"; cfgp.write_text(json.dumps(c), encoding="utf-8")
                except (OSError, ValueError, KeyError, NameError): pass
            ev = parse_events(so); summ = px.summary()
            try:
                ch = collect_changes(base_hashes, ws, req.allowed_files)
                ch["validation_error"] = "new allowed files are unsupported" if set(ch["changed"]) - set(base_texts) else None
            except (RequestInvalid, OSError, UnicodeError) as exc:
                ch = {"changed": {}, "outside": [], "binary": [], "deleted_allowed": [], "validation_error": str(exc)}
            ctx_full = self.tolerate_context_full and bool(ev["errors"]) and all("token context; nothing was sent" in json.dumps(e) for e in ev["errors"])
            recs = [r for r in px.records if r.get("state") not in (None, "DISPATCHED", "REFUSED", "NOT_SENT")]
            if summ["uncertain_ordinals"] or not idle or not writers_exited or (summ["frozen"] and not summ.get("model_mismatch_ordinals")): status = "UNKNOWN"; diag.append("a model call or evidence writer has an uncertain outcome; the invocation is frozen and nothing is replayed")
            elif summ.get("model_mismatch_ordinals"): status = "FAILED"; diag.append("response model identity differs from the pinned resident; measured usage is preserved and no edits are adopted")
            elif timed_out: status = "TIMEOUT"
            elif ch["outside"] or ch["binary"] or ch["deleted_allowed"] or ch["validation_error"]:
                status = "VIOLATION"; diag.append(f"scope violation: outside={ch['outside']} binary={ch['binary']} deleted={ch['deleted_allowed']} validation={ch['validation_error']}")
            elif (rc != 0 or ev["errors"]) and not ctx_full: status = "FAILED"; diag.append(f"native exit {rc}; errors={ev['errors'][:2]}")
            elif ev["rejected"] and not (self.tolerate_denied_reads and all(r["tool"] in ("read", "glob", "grep") for r in ev["rejected"])): status = "FAILED"; diag.append(f"a tool call was rejected by permission policy: {ev['rejected'][:2]}")
            elif not ch["changed"]: status = "NO_CHANGE"
            else: status = "OK"
            if ctx_full and status in ("OK", "NO_CHANGE"): diag.append("context window full: the run ended early, scoped edits on disk are kept")
            if ev["rejected"] and status in ("OK", "NO_CHANGE"): diag.append(f"{len(ev['rejected'])} denied read-only call(s) tolerated (external_directory still denies them)")
            edits = edits_from_changes(base_texts, ch["changed"]) if status == "OK" else None
            final = {**base_texts, **ch["changed"]} if status == "OK" else None
            usage = native_usage(ev, summ)
            actual = {"provider_label_original": PROVIDER_LABEL, "endpoint": f"http://{self.upstream[0]}:{self.upstream[1]}/v1 (pinned, via loopback proxy)", "requested_model": MODEL_ID,
                      "response_models": sorted({r["response_model"] for r in recs if r.get("response_model")}), "provider_request_ids": [r["response_id"] for r in recs if r.get("response_id")],
                      "lease_ids": list(dict.fromkeys(r["lease"] for r in px.records if r.get("lease"))), "proxy_calls": len(recs),
                      "native_version": version.strip(), "native_executable": str(exe), "native_executable_sha256": sha(Path(exe).read_bytes())}
            res = build_result(req, status=status, native={"session_id": ev["session_id"], "turn": ev["steps"], "exit": rc, "tools": [t["tool"] for t in ev["tools"]]}, edits=edits,
                               patch=patch_text(base_texts, ch["changed"]) if status == "OK" else None, resulting=resulting_hash(final, req.allowed_files) if final else None, usage=usage, actual=actual,
                               output_refs=[str(inv / "events.jsonl"), str(ledger)], check_refs=[t for t in ev["tools"] if t["tool"] == "bash"], cursor=ev["cursor"], diagnostics=diag, started=started)
            res["final_text"] = ev["text"][:2000]
            (inv / "result.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
            outcome_unknown = status == "UNKNOWN"
            return res
        except NativeCleanupUncertain:
            native_uncertain = True
            raise
        finally:
            if px and not writers_exited:
                writers_exited = px.stop(timeout=0)
            if rid:
                release_disk(self.disk[0], rid, uncertain=not writers_exited or native_uncertain or outcome_unknown, fixture=self.disk[1])


# ------------------------------------------------------------------ P01 disk reservations
def disk_demands(inv_dir, *, workspace_bytes, allowance=64 * MIB, store_root=None, store_bytes=8 * MIB):
    d = [{"path": str(inv_dir), "bytes": max(int(allowance), 32 * MIB) + 2 * int(workspace_bytes), "kind": "temp"}]   # db + cache + logs + tmp + workspace copy + evidence
    if store_root: d.append({"path": str(store_root), "bytes": int(store_bytes), "kind": "output", "observe_growth": False})
    return d


def reserve_disk(store_root, invocation_id, inv_dir, *, workspace_bytes, allowance=64 * MIB, fixture=None, store_path=None):
    from . import disk_admission as DA
    return DA.reserve(store_root, f"harness-disk:{invocation_id}", disk_demands(inv_dir, workspace_bytes=workspace_bytes, allowance=allowance, store_root=store_path), fixture=fixture)


def release_disk(store_root, rid, *, uncertain, fixture=None):
    from . import disk_admission as DA
    return DA.release(store_root, rid, "unknown" if uncertain else "ok")


# ------------------------------------------------------------------ T3-owned routes (boundary only)
def t3_endpoint_discovery():
    """Honest static report (4 Dec 2026, T3 server 0.1.10): there is NO HIVE-callable authenticated subagent endpoint. The t3 CLI offers thread list|start|send|show (start = a TOP-LEVEL
    thread: out of scope) and no delegate/cancel; delegate_task/task_status/task_cancel/t3_thread_read are MCP tools bound to the parent's own session. Credentials are never read."""
    return {"callable_subagent_endpoint": False, "host_callback_required": True, "cli": "t3 thread list|start|send|show (top-level threads only)",
            "parent_native_tools": ["delegate_task", "task_status", "task_cancel", "t3_thread_read", "t3_thread_send", "t3_thread_interrupt"],
            "owner_rule": "T3 owns every T3-launched Codex/Claude session; HIVE stores only {providerInstanceId, model, thread/task id, turn, cursor}"}


def build_t3_brief(req, packet_text=None):
    """What the parent passes to delegate_task (read-only checkout of the pinned base; the child returns FULL final contents, never a patch to apply here).
    packet_text (P05): the exact task packet whose sha256 is req.packet_digest; it is carried verbatim in the brief, so the host child receives the
    current objective, amendments, instructions and evidence, not only the digest. A text that does not match the digest is refused."""
    if req.route not in T3_PROVIDER: raise RequestInvalid("not a T3 route")
    if packet_text is not None and sha(packet_text) != req.packet_digest: raise RequestInvalid("packet text does not match the request's packet digest")
    schema = {"request_digest": req.digest, "files": {f: "<complete final text>" for f in req.allowed_files}, "summary": "<text>"}
    text = (f"HIVE invocation {req.invocation_id} (operation {req.operation_id}, requirement {req.requirement_revision}). Work ONLY on: {', '.join(req.allowed_files)} in your own checkout of the pinned base "
            f"(base hash {req.base_hash}). Reply with ONE JSON object: {json.dumps(schema)}. Echo request_digest exactly. Do not touch other files, start other sessions, or push anything.")
    if packet_text is not None:
        text += (f"\n\nThe task packet below is authoritative and digest-bound (sha256 {req.packet_digest}); follow its objective, every amendment and its current instructions. "
                 f"Its run/check wording describes HIVE's own checks: you return final file contents only.\n--- HIVE TASK PACKET sha256 {req.packet_digest} ---\n{packet_text}\n--- END HIVE TASK PACKET ---")
    return {"provider": T3_PROVIDER[req.route], "brief": text, "result_schema": schema, "deadline_ts": req.deadline_ts, "execution_owner": "t3", "request_digest": req.digest,
            **({"packet_sha256": req.packet_digest} if packet_text is not None else {})}


def result_from_t3(req, receipts, base_texts):
    """Validate parent-supplied receipts and fold them into the common result. receipts = {delegate:{task_id,child_thread_id,provider,model}, read:{child_thread_id,final_json|final_text,turn,event_cursor,
    usage|None,usage_semantics}, control:[{action,task_id,ack}]}. HIVE never drives the session: absent receipts fail closed."""
    prob = []
    if req.route not in T3_PROVIDER: raise RequestInvalid("not a T3 route")
    d, r = (receipts or {}).get("delegate") or {}, (receipts or {}).get("read") or {}
    if not d or not r: raise HostCallbackRequired("delegate and read receipts from the parent's native T3 bridge are required; this process cannot reach one")
    if d.get("provider") != T3_PROVIDER[req.route]: prob.append(f"provider {d.get('provider')!r} is not {T3_PROVIDER[req.route]!r} (a substitution is recorded, not accepted silently)")
    if not d.get("model"): prob.append("actual model missing from the delegate receipt")
    if d.get("child_thread_id") != r.get("child_thread_id") or not d.get("child_thread_id"): prob.append("delegate and read receipts name different (or no) child threads")
    fj = r.get("final_json")
    if fj is None:
        try: fj = json.loads(r.get("final_text") or "")
        except ValueError: fj = {}
    if not isinstance(fj, dict):
        prob.append("child final result must be a JSON object"); fj = {}
    if fj.get("request_digest") != req.digest: prob.append("child did not echo this request digest")
    files = fj.get("files") or {}
    if not isinstance(files, dict):
        prob.append("child files must be a JSON object"); files = {}
    outside = sorted(set(files) - set(req.allowed_files))
    if outside: prob.append(f"child returned files outside the allowed set: {outside}")
    changed = {k: v for k, v in files.items() if k in req.allowed_files and isinstance(v, str) and base_texts.get(k) != v}
    if set(changed) - set(base_texts): prob.append("child returned new files absent from the pinned base")
    u = r.get("usage")
    usage = {"coverage": "unknown", "semantics": r.get("usage_semantics") or "unreported", "in": None, "out": None, "authoritative": "t3_thread", "added_to_gateway": False, "raw": None}
    if isinstance(u, dict): usage.update(coverage="reported", raw=u, **{"in": u.get("input"), "out": u.get("output")})
    status = "FAILED" if prob else ("OK" if changed else "NO_CHANGE")
    final = {**base_texts, **changed}
    res = build_result(req, status=status, native={"session_id": d.get("child_thread_id"), "turn": r.get("turn"), "task_id": d.get("task_id"), "control": (receipts or {}).get("control") or []},
                       edits=edits_from_changes(base_texts, changed) if status == "OK" else None, patch=patch_text(base_texts, changed) if status == "OK" else None,
                       resulting=resulting_hash(final, req.allowed_files) if status == "OK" else None, usage=usage,
                       actual={"provider_label_original": d.get("provider"), "actual_model": d.get("model"), "requested_model": req.model, "provider_instance": d.get("provider")}, cursor=r.get("event_cursor") or 0, diagnostics=prob)
    return res


# ------------------------------------------------------------------ source _propose bridge
def to_propose_receipt(res):
    """The dict source_workflow._propose returns today, so apply/check/delivery/rollback stay authoritative. Missing usage stays None (the caller must not book zero)."""
    u = res["usage"]; ok = res["status"] == "OK"
    return {"reply_ref": None, "lease": (res.get("actual") or {}).get("lease_ids"), "usage": {"prompt_tokens": u.get("in"), "completion_tokens": u.get("out")}, "finish": "stop" if ok else res["status"].lower(),
            "active_s": round((res["ended_at"] or 0) - (res["started_at"] or 0), 3), "edits": res["edits"], "reply_head": (res.get("final_text") or "")[:600],
            "requested_model": (res.get("actual") or {}).get("requested_model"), "response_model": ", ".join((res.get("actual") or {}).get("response_models") or []) or None,
            "provider_request_id": ",".join((res.get("actual") or {}).get("provider_request_ids") or []) or None,
            "harness": {k: res[k] for k in ("route", "execution_owner", "native", "generation", "event_cursor", "resulting_hash", "output_refs", "check_refs", "usage", "actual", "status", "request_digest", "invocation_id", "operation_id")},
            **({} if ok else {"edits": None, "diagnostic": f"harness {res['status']}: " + "; ".join(map(str, res.get("diagnostics") or []))[:300]})}


def request_from_source(*, task_id, requirement_revision, operation_id, source_dir, allowed_files, packet_ref, packet_text, route, fence, deadline_ts, ordinal=None, invocation_id=None, model=None):
    """Build the request at the source _propose boundary. fence = {'owner','generation'} read from the job lease by the CALLER; base_hash/packet_digest are computed here from the pinned work tree."""
    return HarnessRequest(task_id=task_id, requirement_revision=requirement_revision, operation_id=operation_id, invocation_id=invocation_id or new_invocation_id(operation_id), route=route,
                          base_hash=files_hash(source_dir, allowed_files), source_tree_hash=sha(canon(tree_hashes(source_dir))), workspace=str(source_dir), allowed_files=tuple(allowed_files), packet_ref=packet_ref, packet_digest=sha(packet_text),
                          deadline_ts=deadline_ts, owner=fence["owner"], generation=int(fence["generation"]), model=model or MODEL).validate()


def execute(req, runner, *, current, evidence_dir, base_texts=None):
    """-> (verdict, result). `runner(req)` performs the native call. CURRENT results may feed to_propose_receipt; LATE/INVALID are recorded as evidence and must not mutate the job.
    `current()` re-reads the live projection AFTER the call (owner/generation/revision/invocation); a moved fence turns a good result into LATE."""
    res = runner(req)
    verdict, why = check_result(req, res, current(), base_texts=base_texts)
    if verdict != "CURRENT": res["evidence_ref"] = record_late(evidence_dir, req, res, verdict, why)
    return verdict, res


def propose(store, source_request):
    """Ordinary source caller's single bridge; the bridge preserves its invocation identity."""
    from . import harness_bridge
    return harness_bridge.propose(store, source_request)


def recover(store, source_identity):
    from . import harness_bridge
    return harness_bridge.recover(store, source_identity)


if __name__ == "__main__":   # python -I -m hive.harness_adapter discovery
    print(json.dumps(t3_endpoint_discovery(), indent=1))
