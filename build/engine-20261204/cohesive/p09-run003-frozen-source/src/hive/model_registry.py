"""Loopback-only cached Ollama model discovery."""
from urllib.parse import urlparse
from urllib.request import Request,urlopen,HTTPRedirectHandler,build_opener
import json
MAX_BODY_BYTES=1_000_000


def _endpoint(value):
    u=urlparse(value)
    if u.scheme!="http" or u.hostname not in ("127.0.0.1","localhost","::1") or u.username or u.password: raise ValueError("model endpoint must be loopback HTTP")
    return value.rstrip("/")

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl): raise RuntimeError("Ollama redirect refused")

def discover(endpoint="http://127.0.0.1:11434",timeout_s=3.0):
    base=_endpoint(endpoint)
    try:
        req=Request(base+"/api/tags",headers={"Accept":"application/json"})
        with build_opener(_NoRedirect()).open(req,timeout=min(float(timeout_s),3.0)) as response: raw=response.read(MAX_BODY_BYTES+1)
        if len(raw)>MAX_BODY_BYTES: raise ValueError("model catalog response exceeded size cap")
        data=json.loads(raw)
        if not isinstance(data,dict): raise ValueError("model catalog must be an object")
        models=[]
        for m in data.get("models",[]):
            if not isinstance(m,dict): continue
            model_id=m.get("name") or m.get("model")
            if model_id: models.append({"id":model_id,"digest":m.get("digest"),"available":True})
        return {"endpoint":base,"available":True,"models":models,"error":None}
    except Exception as exc:
        return {"endpoint":base,"available":False,"models":[],"error":f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# P09 immutable base/adapter identity registry. Records are content-addressed JSON written once (O_EXCL); the event log is append-only.
# Identities, rejections and candidates ONLY: this module has no incumbent, activation or restore authority (that is selection_pipeline +
# checkpoint_manager). Nothing is ever rewritten or deleted: losing and rejected candidates stay recorded. No second Store, queue or daemon.
# ponytail: single writer process (the owner of the adapter operation); add a lock file if two writers ever share a registry root.
# ---------------------------------------------------------------------------
import hashlib, os, time
from pathlib import Path

REGISTRY_SCHEMA = "hive-model-adapter-registry-v1"
BINDING_KEYS = ("base_id", "base_sha256", "tokenizer_sha256", "template_sha256", "runtime_sha256", "adapter_id", "adapter_sha256")
TOKENIZER_FILES = ("tokenizer.json", "vocab.json", "merges.txt", "tokenizer_config.json", "generation_config.json", "special_tokens_map.json", "added_tokens.json")
_HEX = frozenset("0123456789abcdef")


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def is_sha256(value):
    return isinstance(value, str) and len(value) == 64 and set(value) <= _HEX


def sha256_file(path, chunk=1 << 24):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk): h.update(b)
    return h.hexdigest()


def safe_name(name):
    """A file entry is a plain file name inside its directory: no separators, drive, parent or empty segment (paths are locators, never authority)."""
    if (not isinstance(name, str) or not name or name in (".", "..") or "/" in name or "\\" in name or ":" in name or "\0" in name
            or name != name.strip() or name.endswith(".")):
        raise ValueError(f"unsafe file entry name {name!r}")
    return name


def file_entries(root, names):
    root = Path(root)
    return [{"name": n, "bytes": (root / n).stat().st_size, "sha256": sha256_file(root / n)} for n in sorted(safe_name(n) for n in names)]


def validate_binding(b):
    """The exact pin carried by a request: base record id + base/tokenizer/template/runtime identities + (adapter id+sha | both null for the base)."""
    if not isinstance(b, dict) or set(b) != set(BINDING_KEYS): raise ValueError("adapter binding must carry exactly " + ", ".join(BINDING_KEYS))
    if not all(is_sha256(b[k]) for k in ("base_id", "base_sha256", "tokenizer_sha256", "template_sha256", "runtime_sha256")):
        raise ValueError("binding base/tokenizer/template/runtime identities must be SHA256 values")
    if (b["adapter_id"] is None) != (b["adapter_sha256"] is None) or (b["adapter_id"] is not None and not (is_sha256(b["adapter_id"]) and is_sha256(b["adapter_sha256"]))):
        raise ValueError("binding adapter_id and adapter_sha256 are both SHA256 values (adapter) or both null (base)")
    return dict(b)


def base_identity(snapshot, model_id, template_kwargs=None, revision=None):
    """Read-only identity of an existing local HF snapshot: weights, FULL tokenizer files (incl. tokenizer_config.json and generation_config.json), chat template
    text + render kwargs, config. Never copies weights. The record id covers all of it, so one id is the physical base."""
    snap = Path(snapshot)
    weights = sorted(p.name for p in snap.glob("*.safetensors"))
    if not weights: raise ValueError("base snapshot has no safetensors weights")
    tok_files = [n for n in TOKENIZER_FILES if (snap / n).is_file()]
    if "tokenizer.json" not in tok_files or "tokenizer_config.json" not in tok_files: raise ValueError("base snapshot has no tokenizer.json/tokenizer_config.json")
    cfg = json.loads((snap / "tokenizer_config.json").read_text(encoding="utf-8"))
    template = cfg.get("chat_template")
    if not isinstance(template, str) or not template.strip():
        jinja = snap / "chat_template.jinja"
        template = jinja.read_text(encoding="utf-8") if jinja.is_file() else None
    if template is None: raise ValueError("base snapshot has no chat template")
    kwargs = dict(template_kwargs or {})
    w, t = file_entries(snap, weights), file_entries(snap, tok_files)
    rec = {"schema": REGISTRY_SCHEMA, "kind": "base", "model_id": model_id, "revision": revision or snap.name, "weights": w,
           "base_sha256": w[0]["sha256"] if len(w) == 1 else digest(w), "tokenizer_files": t, "tokenizer_sha256": digest(t),
           "template_kwargs": kwargs, "template_sha256": template_digest(template, kwargs),
           "config_sha256": sha256_file(snap / "config.json"), "architectures": json.loads((snap / "config.json").read_text(encoding="utf-8")).get("architectures")}
    return dict(rec, id=digest(rec))


def template_digest(template, kwargs):
    return hashlib.sha256(template.encode("utf-8") + b"\0" + canonical(dict(kwargs))).hexdigest()


def adapter_record(base, files, target_modules, rank, alpha, trainer, dataset, scope, runtime_sha256, parent=None, adapter_format="peft-lora", evidence=None):
    """Immutable adapter identity. scope is 'plumbing_fixture' or 'specialist'; a plumbing record can never carry a specialist claim."""
    if scope not in ("plumbing_fixture", "specialist"): raise ValueError("adapter scope must be plumbing_fixture or specialist")
    if not files or not all(is_sha256(f.get("sha256")) for f in files): raise ValueError("adapter record needs hashed artifact files")
    for f in files: safe_name(f.get("name"))
    rec = {"schema": REGISTRY_SCHEMA, "kind": "adapter", "adapter_format": adapter_format, "scope": scope, "useful_specialist_claim": False,
           "base_id": base["id"], "base_sha256": base["base_sha256"], "tokenizer_sha256": base["tokenizer_sha256"], "template_sha256": base["template_sha256"],
           "runtime_sha256": runtime_sha256, "target_modules": sorted(target_modules), "rank": rank, "alpha": alpha,
           "files": sorted(files, key=lambda f: f["name"]), "adapter_sha256": digest(sorted(files, key=lambda f: f["name"])),
           "trainer": trainer, "dataset": dataset, "parent": parent, "evidence": evidence or {}}
    return dict(rec, id=digest(rec))


def check_record(rec):
    """Content address check: schema, and id == digest of the rest."""
    if not isinstance(rec, dict): raise ValueError("registry record must be an object")
    body = {k: v for k, v in rec.items() if k != "id"}
    if rec.get("schema") != REGISTRY_SCHEMA or not is_sha256(rec.get("id")) or rec["id"] != digest(body):
        raise ValueError("registry record id is not the digest of its content")
    return rec


def verify_base(record, snapshot):
    """Recompute the PHYSICAL base identity from `snapshot` with the record's own model id, revision and template kwargs; it must equal the record exactly."""
    check_record(record)
    if record.get("kind") != "base": raise ValueError("not a base record")
    fresh = base_identity(snapshot, record["model_id"], record["template_kwargs"], record["revision"])
    if fresh != record: raise ValueError("physical base differs from its record: " + ",".join(sorted(k for k in fresh if fresh[k] != record.get(k))))
    return fresh


def verify_adapter_dir(record, adapter_dir):
    """The adapter directory holds EXACTLY the record's files (names, bytes, sha256) and nothing else."""
    check_record(record)
    if record.get("kind") != "adapter": raise ValueError("not an adapter record")
    d = Path(adapter_dir)
    names = [safe_name(f["name"]) for f in record["files"]]
    present = sorted(p.name for p in d.iterdir() if p.is_file()) if d.is_dir() else None
    if present != sorted(names): raise ValueError("adapter directory files differ from the record")
    if file_entries(d, names) != sorted(record["files"], key=lambda f: f["name"]): raise ValueError("adapter file bytes/hashes differ from the record")
    if digest(sorted(record["files"], key=lambda f: f["name"])) != record["adapter_sha256"]: raise ValueError("adapter_sha256 is not the digest of its files")
    return True


def verify_candidate(record, physical=True):
    """Structural + (default) physical verification of a `model_adapter` candidate record {base, adapter|None, binding, base_path, adapter_path}.
    The records are content-addressed; the paths are only locators. Raises ValueError; returns {base_id, adapter_id}. No activation authority."""
    if not isinstance(record, dict) or record.get("kind") != "model_adapter": raise ValueError("not a model_adapter candidate")
    base, adapter, binding = record.get("base"), record.get("adapter"), validate_binding(record.get("binding"))
    check_record(base)
    if base.get("kind") != "base": raise ValueError("candidate base is not a base record")
    if binding["base_id"] != base["id"] or binding["base_sha256"] != base["base_sha256"] or binding["tokenizer_sha256"] != base["tokenizer_sha256"] or binding["template_sha256"] != base["template_sha256"]:
        raise ValueError("binding does not name the candidate base record")
    if adapter is None:
        if binding["adapter_id"] is not None or record.get("adapter_path") is not None: raise ValueError("a base-only candidate carries no adapter")
    else:
        check_record(adapter)
        if adapter.get("kind") != "adapter" or adapter["base_id"] != base["id"]: raise ValueError("adapter record is not for the candidate base")
        if (binding["adapter_id"], binding["adapter_sha256"]) != (adapter["id"], adapter["adapter_sha256"]): raise ValueError("binding does not name the candidate adapter record")
        for f in adapter["files"]: safe_name(f["name"])
        if record.get("id") != adapter["id"]: raise ValueError("candidate id is not its adapter id")
    if physical:
        if not record.get("base_path"): raise ValueError("physical verification needs base_path")
        verify_base(base, record["base_path"])
        if adapter is not None:
            if not record.get("adapter_path"): raise ValueError("physical verification needs adapter_path")
            verify_adapter_dir(adapter, record["adapter_path"])
    return {"base_id": base["id"], "adapter_id": adapter["id"] if adapter else None}


class Registry:
    """Content-addressed immutable records + append-only registration/rejection log. Reads and writes identities; never decides what is active."""
    def __init__(self, root):
        self.root = Path(root)
        self.records = self.root / "records"
        self.log = self.root / "events.jsonl"

    def _check(self, rec): check_record(rec)

    def put(self, rec):
        """Write once. Re-putting identical content is a no-op; a different record can never take an existing id."""
        self._check(rec)
        self.records.mkdir(parents=True, exist_ok=True)
        path, data = self.records / (rec["kind"] + "-" + rec["id"] + ".json"), canonical(rec)
        try:
            with open(path, "xb") as f:
                f.write(data); f.flush(); os.fsync(f.fileno())
            self.event("register", rec["id"], kind=rec["kind"], scope=rec.get("scope"))
        except FileExistsError:
            if path.read_bytes() != data: raise ValueError("registry record exists with different content: immutable")
        return rec["id"]

    def get(self, rid, kind=None):
        hits = [p for p in self.records.glob("*-" + rid + ".json") if kind is None or p.name.startswith(kind + "-")]
        if len(hits) != 1: raise KeyError(f"no unique registry record {rid}")
        rec = json.loads(hits[0].read_text(encoding="ascii"))
        self._check(rec)
        return rec

    def event(self, name, subject, **fields):
        self.root.mkdir(parents=True, exist_ok=True)
        rows = self.events()
        row = {"seq": len(rows) + 1, "at": time.time(), "event": name, "subject": subject, **fields}
        with open(self.log, "ab") as f:
            f.write(canonical(row) + b"\n"); f.flush(); os.fsync(f.fileno())
        return row

    def events(self):
        return [json.loads(line) for line in self.log.read_text(encoding="ascii").splitlines() if line.strip()] if self.log.exists() else []

    def reject(self, adapter_id, reason, evidence):
        self.get(adapter_id, "adapter")
        return self.event("reject", adapter_id, reason=reason, evidence=evidence)

    def candidates(self):
        """Every registered adapter with its derived status (candidate | rejected); losing candidates are never dropped."""
        ev, out = self.events(), []
        for p in sorted(self.records.glob("adapter-*.json")):
            rid = p.stem[len("adapter-"):]
            rej = [e for e in ev if e["event"] == "reject" and e["subject"] == rid]
            out.append({"id": rid, "status": "rejected" if rej else "candidate", "rejection": rej[-1] if rej else None})
        return out
