"""Bounded, data-only Pantheon model-catalog import and read-only inventory.

This module ingests *supplied metadata* (CSV/TSV/SQLite seed exports) and reports
*observed file presence* on the machine. It never downloads, loads or executes a
model, never probes an arbitrary endpoint, and never treats a candidate listing or
an attached archive as proof that a model is installed, licensed or runtime-fit.

Every field that is not backed by evidence stays explicitly ``unknown`` and every
feasibility check fails closed.
"""
from __future__ import annotations

import csv
import hashlib
import io
import ipaddress
import json
import os
import re
import sqlite3
import stat
import tempfile
from urllib.parse import unquote, urlsplit
from pathlib import Path

SCHEMA = "hive-pantheon-model-catalog-v1"
INVENTORY_SCHEMA = "hive-installed-model-inventory-v1"
UNKNOWN = "unknown"
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,255}\Z")
MODEL_SUFFIXES = {".gguf", ".ggml", ".safetensors", ".bin", ".pt", ".pth", ".onnx"}
MAX_SCAN_LIMIT = 10000
SEED_EVIDENCE = {"V": "primary listing checked; weights not tested",
                 "C": "candidate; source/size needs recheck"}

CSV_REQUIRED = ("id", "publisher", "category", "parameters_est", "size_basis",
                "specialization", "strengths", "weaknesses", "evidence_status",
                "runtime_hint", "source_url", "license_hint", "catalog_date",
                "acquisition_status")

# Fields whose disagreement across sources is recorded instead of silently merged.
RECONCILED_FIELDS = ("category", "publisher", "specialization", "license_hint",
                     "runtime_hint", "parameters_est")
_METADATA_FIELDS = tuple(field for field in CSV_REQUIRED if field != "id")


class CatalogError(ValueError):
    """Raised on unsafe, malformed or unreadable catalog input."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _decode(data: bytes, label: str) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise CatalogError(f"{label}: not valid UTF-8/UTF-8-BOM") from exc


def _int_or_none(raw: object) -> int | None:
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        return None
    return value if value >= 0 else None


def _params_from_millions(raw: object) -> int | None:
    """The seed's ``params_m`` column is expressed in millions, not absolute count."""
    if raw is None:
        return None
    text = str(raw).strip().replace(",", "")
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return int(round(value * 1_000_000)) if value >= 0 else None


def _clean(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    return text or None


def _canonical_id(raw: object) -> str:
    text = str(raw or "").lstrip("\ufeff").strip()
    if not text:
        raise CatalogError("model id missing")
    if not MODEL_ID.match(text):
        raise CatalogError(f"model id not a safe identifier: {text[:48]!r}")
    return text


def _source_shell(source_id: str, fmt: str, data: bytes, entries: int,
                  notes: list[str]) -> dict:
    return {"source_id": source_id, "format": fmt, "sha256": _sha256(data),
            "bytes": len(data), "entries": entries, "notes": notes}


def parse_csv(data: bytes, source_id: str = "hive_models.csv") -> dict:
    """Parse the specialist CSV; the leading UTF-8 BOM is tolerated, dupes flagged."""
    text = _decode(data, source_id)
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise CatalogError(f"{source_id}: missing header")
    fields = [name.lstrip("\ufeff") for name in reader.fieldnames]
    missing = [name for name in CSV_REQUIRED if name not in fields]
    if missing:
        raise CatalogError(f"{source_id}: missing columns {missing}")
    notes = []
    if data.startswith(b"\xef\xbb\xbf"):
        notes.append("header carried UTF-8 BOM")
    records, seen = [], set()
    for row in reader:
        raw = {(k or "").lstrip("\ufeff"): v for k, v in row.items()}
        model_id = _canonical_id(raw.get("id"))
        records.append(_csv_record(model_id, raw, source_id, model_id in seen))
        seen.add(model_id)
    return {"source": _source_shell(source_id, "csv", data, len(records), notes),
            "records": records}


def _csv_record(model_id: str, raw: dict, source_id: str, duplicate: bool) -> dict:
    return {
        "id": model_id,
        "publisher": _clean(raw.get("publisher")),
        "category": _clean(raw.get("category")),
        "parameters_est": _int_or_none(raw.get("parameters_est")),
        "size_basis": _clean(raw.get("size_basis")),
        "specialization": _clean(raw.get("specialization")),
        "strengths": _clean(raw.get("strengths")),
        "weaknesses": _clean(raw.get("weaknesses")),
        "evidence_status": _clean(raw.get("evidence_status")),
        "runtime_hint": _clean(raw.get("runtime_hint")),
        "source_url": _clean(raw.get("source_url")),
        "license_hint": _clean(raw.get("license_hint")),
        "catalog_date": _clean(raw.get("catalog_date")),
        "acquisition_status": _clean(raw.get("acquisition_status")),
        "source_ids": [source_id],
        "duplicate_within_source": duplicate,
    }


def parse_tsv(data: bytes, source_id: str = "seed.tsv") -> dict:
    """Parse the pipe-delimited seed despite its ``.tsv`` name; ``#`` lines are comments."""
    text = _decode(data, source_id)
    header, records, seen = None, [], set()
    notes = ["pipe-delimited despite .tsv extension"]
    for line in text.splitlines():
        if not line.strip():
            continue
        if line.lstrip().startswith("#"):
            if header is None and "|" in line:
                header = [part.strip() for part in line.lstrip("#").strip().split("|")]
            continue
        if header is None:
            header = [part.strip() for part in line.split("|")]
            notes.append("header was not comment-prefixed")
            continue
        cells = line.split("|")
        raw = {}
        for name, value in zip(header, cells):
            raw[name.split(" (")[0].strip().lower()] = value
        model_id = _canonical_id(raw.get("id"))
        records.append({
            "id": model_id,
            "category": _clean(raw.get("category")),
            "publisher": None,
            "parameters_est": _params_from_millions(raw.get("params_m")),
            "specialization": _clean(raw.get("specialization")),
            "strengths": _clean(raw.get("strength")),
            "weaknesses": _clean(raw.get("weakness")),
            # These are documented metadata labels, never runtime verification.
            "evidence_status": SEED_EVIDENCE.get(_clean(raw.get("evidence")), _clean(raw.get("evidence"))),
            "runtime_hint": _clean(raw.get("runtime")),
            "source_url": _clean(raw.get("source")),
            "license_hint": _clean(raw.get("license")),
            "source_ids": [source_id],
            "duplicate_within_source": model_id in seen,
        })
        seen.add(model_id)
    if header is None:
        raise CatalogError(f"{source_id}: no header found")
    return {"source": _source_shell(source_id, "tsv-pipe", data, len(records), notes),
            "records": records}


def parse_sqlite(data: bytes, source_id: str = "hive_models.sqlite") -> dict:
    """Read the seed database through fixed SQL on a read-only, disposable copy."""
    notes = ["read-only temp copy; fixed projection; no user SQL executed"]
    handle, path = tempfile.mkstemp(suffix=".sqlite")
    os.close(handle)
    try:
        Path(path).write_bytes(data)
        conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro&immutable=1", uri=True)
        try:
            conn.row_factory = sqlite3.Row
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(specialists)")}
            if "id" not in cols:
                raise CatalogError(f"{source_id}: specialists table missing")
            rows = conn.execute(
                "SELECT id, publisher, category, parameters_est, specialization, "
                "evidence_status, runtime_hint, source_url, license_hint, catalog_date, "
                "acquisition_status FROM specialists ORDER BY id").fetchall()
            sources = conn.execute("SELECT name FROM sources ORDER BY name").fetchall()
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise CatalogError(f"{source_id}: unreadable sqlite ({exc})") from exc
    finally:
        Path(path).unlink(missing_ok=True)
    records, seen = [], set()
    for row in rows:
        model_id = _canonical_id(row["id"])
        records.append({
            "id": model_id,
            "publisher": _clean(row["publisher"]),
            "category": _clean(row["category"]),
            "parameters_est": _int_or_none(row["parameters_est"]),
            "size_basis": None,
            "specialization": _clean(row["specialization"]),
            "strengths": None,
            "weaknesses": None,
            "evidence_status": _clean(row["evidence_status"]),
            "runtime_hint": _clean(row["runtime_hint"]),
            "source_url": _clean(row["source_url"]),
            "license_hint": _clean(row["license_hint"]),
            "catalog_date": _clean(row["catalog_date"]),
            "acquisition_status": _clean(row["acquisition_status"]),
            "source_ids": [source_id],
            "duplicate_within_source": model_id in seen,
        })
        seen.add(model_id)
    notes.append(f"discovery sources: {len(sources)}")
    return {"source": _source_shell(source_id, "sqlite", data, len(records), notes),
            "records": records}


def build_catalog(*, csv_bytes: bytes | None = None, tsv_bytes: bytes | None = None,
                  sqlite_bytes: bytes | None = None,
                  generated_at: str | None = None) -> dict:
    """Import supplied metadata into a deterministic, evidence-labelled catalog."""
    if not any((csv_bytes, tsv_bytes, sqlite_bytes)):
        raise CatalogError("no catalog sources supplied")
    parsed, sources = [], []
    for data, parse in ((csv_bytes, parse_csv), (tsv_bytes, parse_tsv),
                        (sqlite_bytes, parse_sqlite)):
        if data is not None:
            item = parse(data)
            parsed.append(item)
            sources.append(item["source"])
    models, conflicts = _reconcile(parsed)
    catalog = {
        "schema": SCHEMA,
        "generated_at": generated_at or "not-recorded",
        "sources": sources,
        "counts": {
            "models": len(models),
            "conflicts": len(conflicts),
            "license_verified": sum(1 for m in models if m["license_verified"]),
            "runtime_verified": sum(1 for m in models if m["runtime_verified"]),
            "installed_observed": sum(1 for m in models if m["installation"] == "observed"),
            "evidence_status": _tally(m["evidence_status"] for m in models),
        },
        "conflicts": conflicts,
        "models": models,
    }
    return catalog


def _tally(values) -> dict:
    result: dict[str, int] = {}
    for value in values:
        key = value if value is not None else UNKNOWN
        result[key] = result.get(key, 0) + 1
    return dict(sorted(result.items()))


def _reconcile(parsed: list[dict]) -> tuple[list[dict], list[dict]]:
    groups: dict[str, list[dict]] = {}
    for item in parsed:
        for record in item["records"]:
            groups.setdefault(record["id"], []).append(record)
    models, conflicts = [], []
    for model_id in sorted(groups):
        rows = groups[model_id]
        by_source: dict[str, int] = {}
        for row in rows:
            source = row["source_ids"][0]
            by_source[source] = by_source.get(source, 0) + 1
        dupes = sorted(name for name, count in by_source.items() if count > 1)
        if dupes:
            conflicts.append({"kind": "duplicate_id_in_source", "model_id": model_id,
                              "sources": dupes})
        primary = dict(rows[0])
        row_conflicted = bool(dupes)
        assertions = {}
        for field in _METADATA_FIELDS:
            observations = {}
            for row in rows:
                value = row.get(field)
                if value not in (None, ""):
                    observations.setdefault(value, set()).update(row["source_ids"])
            if len(observations) > 1:
                provenance = [{"value": value, "source_ids": sorted(observations[value])}
                              for value in sorted(observations, key=str)]
                if field in RECONCILED_FIELDS:
                    row_conflicted = True
                    conflicts.append({"kind": "field_conflict", "model_id": model_id,
                                      "field": field, "values": sorted(map(str, observations)),
                                      "observations": provenance})
                else:
                    # Source-specific prose is an assertion, not a model gate.
                    assertions[field] = provenance
                # A disputed value cannot become a filter/selection input by source order.
                primary[field] = None
            elif observations:
                primary[field] = next(iter(observations))
        model = _seal_model(model_id, primary, rows, row_conflicted)
        if assertions:
            model["source_assertions"] = assertions
        models.append(model)
    conflicts.sort(key=lambda c: (c["model_id"], c["kind"], c.get("field", "")))
    return models, conflicts


def _seal_model(model_id: str, primary: dict, rows: list[dict], conflicted: bool) -> dict:
    return {
        "model_id": model_id,
        "publisher": primary.get("publisher"),
        "category": primary.get("category"),
        "parameters_est": primary.get("parameters_est"),
        "size_basis": primary.get("size_basis"),
        "specialization": primary.get("specialization"),
        "strengths": primary.get("strengths"),
        "weaknesses": primary.get("weaknesses"),
        "evidence_status": primary.get("evidence_status"),
        "source_url": primary.get("source_url"),
        "catalog_date": primary.get("catalog_date"),
        "acquisition_status": primary.get("acquisition_status"),
        "license_hint": primary.get("license_hint"),
        "runtime_hint": primary.get("runtime_hint"),
        "lineage": {"model": model_id, "base": None, "adapter": None, "revision": None},
        "source_ids": sorted({sid for row in rows for sid in row["source_ids"]}),
        "conflicted": conflicted,
        "candidate_metadata": True,
        "installation": "not_observed",
        "license_verified": False,
        "trust": UNKNOWN,
        "runtime_verified": False,
        "quantization": UNKNOWN,
        "profile_fit": UNKNOWN,
    }


def catalog_json(catalog: dict) -> str:
    """Deterministic, ASCII-safe serialization suitable for a config resource."""
    return json.dumps(catalog, indent=1, sort_keys=True, ensure_ascii=True) + "\n"


def evaluate_fit(record: dict) -> dict:
    """Describe missing metadata, never authenticate caller-supplied feasibility.

    This module has no authenticated policy/resource/runtime/constraint receipts.
    Actual admission belongs to the runtime selector, not this metadata API.
    """
    if not isinstance(record, dict):
        raise CatalogError("candidate must be an object")
    reasons = ["metadata_incomplete", "authenticated_feasibility_not_evaluated"]
    if record.get("installation") != "observed":
        reasons.append("installation_not_observed")
    if record.get("license_verified") is not True:
        reasons.append("license_unknown")
    if record.get("runtime_verified") is not True:
        reasons.append("runtime_unknown")
    quantization = record.get("quantization")
    if not isinstance(quantization, str) or not re.fullmatch(r"(?:Q[2-8](?:_[A-Z0-9]+)*|IQ[1-4](?:_[A-Z0-9]+)*|F(?:16|32)|BF16|FP(?:8|16|32)|INT[48])", quantization):
        reasons.append("quantization_unknown")
    if record.get("profile_fit") != "fit":
        reasons.append("profile_fit_unknown")
    if record.get("trust") != "verified":
        reasons.append("trust_unverified")
    if record.get("conflicted") is not False:
        reasons.append("conflict_unresolved")
    return {"model_id": record.get("model_id"), "eligible": False,
            "reasons": reasons}


_MODEL_TEXT = set(CSV_REQUIRED) - {"id", "parameters_est"}
_MODEL_FIELDS = _MODEL_TEXT | {"model_id", "parameters_est", "lineage", "source_ids", "source_assertions", "conflicted",
    "candidate_metadata", "installation", "license_verified", "trust", "runtime_verified", "quantization", "profile_fit"}
_CATALOG_FIELDS = {"schema", "generated_at", "models", "sources", "counts", "conflicts"}


def _need(condition, message):
    if not condition:
        raise CatalogError(message)


def _object(value, fields, label):
    _need(isinstance(value, dict) and set(value) <= set(fields), f"invalid {label} fields")


def _text(value, label, *, nullable=False):
    _need((nullable and value is None) or (isinstance(value, str) and len(value) <= 8192), f"invalid {label}")
    return value


def _number(value, label, *, nullable=False):
    _need((nullable and value is None) or (type(value) is int and value >= 0), f"invalid {label}")
    return value


def _strings(value, label):
    _need(isinstance(value, list) and len(value) <= 1000, f"invalid {label}")
    return [_text(item, label) for item in value]


def _observations(value):
    _need(isinstance(value, list) and len(value) <= 1000, "invalid observations")
    result = []
    for obs in value:
        _object(obs, {"value", "source_ids"}, "observation")
        val = obs.get("value")
        _need(isinstance(val, str) or type(val) is int, "invalid observation value")
        result.append({"value": _text(val, "observation") if isinstance(val, str) else _number(val, "observation"),
                       "source_ids": _strings(obs.get("source_ids"), "observation sources")})
    return result


def validate_catalog(catalog: dict) -> dict:
    """Closed candidate-metadata schema, detached and stripped of authority claims.

    Known evidence/status fields are normalized for *every* input source. There
    is deliberately no trusted-file bypass or verified-license import contract.
    """
    _object(catalog, _CATALOG_FIELDS, "catalog")
    _need(catalog.get("schema") == SCHEMA, "unsupported model catalog")
    _need(isinstance(catalog.get("models"), list) and len(catalog["models"]) <= 10000, "invalid model catalog rows")
    models, seen = [], set()
    for row in catalog["models"]:
        _object(row, _MODEL_FIELDS, "candidate")
        model_id = row.get("model_id")
        _need(isinstance(model_id, str) and MODEL_ID.fullmatch(model_id), "invalid catalog model identity")
        _need(model_id not in seen, "duplicate catalog model identity")
        seen.add(model_id)
        out = {key: _text(row[key], key, nullable=True) for key in _MODEL_TEXT if key in row}
        out["model_id"] = model_id
        out["parameters_est"] = _number(row.get("parameters_est"), "parameter estimate", nullable=True)
        out["source_ids"] = _strings(row.get("source_ids", []), "source ids")
        if "source_assertions" in row:
            assertions = row["source_assertions"]
            _object(assertions, _MODEL_TEXT - set(RECONCILED_FIELDS), "source assertions")
            out["source_assertions"] = {field: _observations(values) for field, values in assertions.items()}
            for field in assertions:
                out[field] = None
        _need(type(row.get("conflicted", False)) is bool, "invalid conflict flag")
        out["conflicted"] = row.get("conflicted", False)
        lineage = row.get("lineage", {"model": model_id, "base": None, "adapter": None, "revision": None})
        _object(lineage, {"model", "base", "adapter", "revision"}, "lineage")
        out["lineage"] = {key: _text(lineage.get(key), "lineage", nullable=True) for key in ("model", "base", "adapter", "revision")}
        _need(out["lineage"]["model"] == model_id, "lineage model identity mismatch")
        out.update(candidate_metadata=True, installation="not_observed", license_verified=False,
                   runtime_verified=False, trust=UNKNOWN, quantization=UNKNOWN, profile_fit=UNKNOWN)
        models.append(out)
    out = {"schema": SCHEMA, "models": models}
    if "generated_at" in catalog:
        out["generated_at"] = _text(catalog["generated_at"], "catalog date")
    if "sources" in catalog:
        _need(isinstance(catalog["sources"], list) and len(catalog["sources"]) <= 1000, "invalid sources")
        out["sources"] = []
        for source in catalog["sources"]:
            _object(source, {"source_id", "format", "sha256", "bytes", "entries", "notes"}, "source")
            item = {key: _text(source[key], key) for key in ("source_id", "format", "sha256") if key in source}
            if "sha256" in item:
                _need(re.fullmatch(r"[a-f0-9]{64}", item["sha256"]), "invalid source digest")
            item.update({key: _number(source[key], key) for key in ("bytes", "entries") if key in source})
            item["notes"] = _strings(source.get("notes", []), "source notes")
            out["sources"].append(item)
    conflicts = catalog.get("conflicts", [])
    _need(isinstance(conflicts, list) and len(conflicts) <= 100000, "invalid conflicts")
    out["conflicts"] = []
    conflicted_ids = set()
    disputed_fields = {}
    for conflict in conflicts:
        _object(conflict, {"kind", "model_id", "sources", "field", "values", "observations"}, "conflict")
        item = {key: _text(conflict[key], key) for key in ("kind", "model_id", "field") if key in conflict}
        _need(item.get("model_id") in seen and item.get("kind") in {"field_conflict", "duplicate_id_in_source"}, "invalid conflict identity")
        conflicted_ids.add(item["model_id"])
        if item["kind"] == "field_conflict":
            _need(item.get("field") in RECONCILED_FIELDS, "invalid conflict field")
            disputed_fields.setdefault(item["model_id"], set()).add(item["field"])
        for key in ("sources", "values"):
            if key in conflict:
                item[key] = _strings(conflict[key], key)
        if "observations" in conflict:
            item["observations"] = _observations(conflict["observations"])
        out["conflicts"].append(item)
    for row in models:
        if row["model_id"] in conflicted_ids:
            row["conflicted"] = True
        for field in disputed_fields.get(row["model_id"], ()):
            row[field] = None
    if "counts" in catalog:
        counts = catalog["counts"]
        _object(counts, {"models", "conflicts", "license_verified", "runtime_verified", "installed_observed", "evidence_status"}, "catalog counts")
        for key in set(counts) - {"evidence_status"}:
            _number(counts[key], key)
        status = counts.get("evidence_status", {})
        _need(isinstance(status, dict) and len(status) <= 10000, "invalid evidence status counts")
        for key, value in status.items():
            _text(key, "evidence status")
            _number(value, "evidence count")
        out["counts"] = {"models": len(models), "conflicts": len(conflicts), "license_verified": 0,
                         "runtime_verified": 0, "installed_observed": 0,
                         "evidence_status": _tally(row.get("evidence_status") for row in models)}
    return out


def query(catalog: dict, *, category: str | None = None, publisher: str | None = None,
          max_params: int | None = None, license_hint: str | None = None,
          require_license: str | None = None) -> list[dict]:
    """Filter candidates; unknown-budget and unverified-license filters fail closed."""
    for name, value in (("category", category), ("publisher", publisher), ("license_hint", license_hint), ("require_license", require_license)):
        if value is not None:
            _text(value, name)
            _need(bool(value.strip()), f"{name} must not be empty")
    if max_params is not None:
        _number(max_params, "max_params")
    catalog = validate_catalog(catalog)
    want_category = category.casefold() if category else None
    want_publisher = publisher.casefold() if publisher else None
    want_license = license_hint.casefold() if license_hint else None
    required_license = require_license.casefold() if require_license else None
    result = []
    for record in catalog.get("models", []):
        if want_category and (record.get("category") or "").casefold() != want_category:
            continue
        if want_publisher and (record.get("publisher") or "").casefold() != want_publisher:
            continue
        if max_params is not None:
            params = record.get("parameters_est")
            if params is None or params > max_params:
                continue
        if want_license and (record.get("license_hint") or "").casefold() != want_license:
            continue
        if required_license:
            if record.get("license_verified") is not True:
                continue
            if (record.get("license_hint") or "").casefold() != required_license:
                continue
        result.append(record)
    return result


def _memory_bytes() -> dict:
    """Total/available physical memory via ctypes; never inspects workloads."""
    try:
        import ctypes

        class _Status(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        status = _Status()
        status.dwLength = ctypes.sizeof(_Status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {"total_bytes": None, "available_bytes": None, "source": UNKNOWN}
        return {"total_bytes": int(status.ullTotalPhys),
                "available_bytes": int(status.ullAvailPhys), "source": "GlobalMemoryStatusEx"}
    except (OSError, AttributeError, ImportError):
        return {"total_bytes": None, "available_bytes": None, "source": UNKNOWN}


def _gpu_snapshot() -> dict:
    """One bounded nvidia-smi query; only numeric totals are retained."""
    import shutil
    import subprocess

    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"status": "unavailable", "devices": []}
    try:
        proc = subprocess.run(
            [exe, "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return {"status": "unavailable", "devices": []}
    if proc.returncode != 0:
        return {"status": "unavailable", "devices": []}
    devices = []
    for line in proc.stdout.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 3:
            continue
        try:
            total = int(float(parts[1]) * 1024 * 1024)
            free = int(float(parts[2]) * 1024 * 1024)
        except ValueError:
            continue
        devices.append({"name": parts[0][:80], "total_bytes": total, "free_bytes": free})
    return {"status": "observed" if devices else "no_devices", "devices": devices}


def _machine_snapshot(machine: dict | None, probe_gpu: bool = False) -> dict:
    if machine is not None:
        return machine
    return {
        "cpu_count": os.cpu_count(),
        "memory": _memory_bytes(),
        "gpu": _gpu_snapshot() if probe_gpu else {"status": "not_probed", "devices": []},
    }


def _linked(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _scan_root(root: Path, budget: dict) -> dict:
    """Lazy walk with shared traversal budgets, which also bound output; depth <= 4."""
    entries, files, bytes_total = [], 0, 0
    truncated, reasons = False, set()

    def walk(directory, depth, group=None):
        nonlocal files, bytes_total, truncated
        try:
            with os.scandir(directory) as children:
                for child in children:
                    if budget["visited_entries"] >= budget["limit"] or budget["files"] >= budget["limit"]:
                        truncated = True
                        reasons.add("global_budget")
                        return
                    budget["visited_entries"] += 1
                    path = Path(child.path)
                    try:
                        info = path.lstat()
                        if _linked(info):
                            continue
                        # Reject a changed ancestor/link and a resolved escape before use.
                        if not path.resolve().is_relative_to(root):
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            if depth >= 4:
                                truncated = True
                                reasons.add("depth_limit")
                            else:
                                walk(path, depth + 1, group or child.name)
                        elif stat.S_ISREG(info.st_mode) and path.suffix.lower() in MODEL_SUFFIXES:
                            budget["files"] += 1
                            files += 1
                            bytes_total += info.st_size
                            name = group or child.name
                            existing = next((e for e in entries if e["name"] == name and e["format"] == "directory"), None) if group else None
                            if existing is not None:
                                existing["files"] += 1
                                existing["bytes"] += info.st_size
                            else:
                                entries.append({"name": name, "format": "directory" if group else path.suffix.lower()[1:],
                                                "bytes": info.st_size, **({"files": 1} if group else {})})
                    except OSError:
                        truncated = True
                        reasons.add("unreadable")
        except OSError:
            truncated = True
            reasons.add("unreadable")

    walk(root, 0)
    entries.sort(key=lambda entry: (entry["name"], entry["format"]))
    return {"root_label": root.name, "entries": entries, "files": files,
            "bytes": bytes_total, "truncated": truncated,
            "traversal_truncated": truncated,
            "output_truncated": False, "truncation_reasons": sorted(reasons)}


def read_installed_inventory(search_paths=(), *, machine: dict | None = None,
                             max_listed: int = 500, probe_gpu: bool = False) -> dict:
    """Bounded file-presence observation; no model contents or admission authority.

    ``max_listed`` caps roots consumed, directory entries inspected, model files
    observed globally across the scan. Output entries cannot exceed observed
    model files, so the same traversal budget bounds output; no separate output
    truncation occurs (the compatibility flag remains false). One lookahead
    entry/root may be consumed to detect truncation, without inspecting metadata.
    A zero budget performs no filesystem observation. Depth is at most 4 below
    a root. Results are partial whenever traversal cannot finish.
    """
    _number(max_listed, "max_listed")
    _need(max_listed <= MAX_SCAN_LIMIT, "max_listed exceeds inventory hard limit")
    _need(type(probe_gpu) is bool, "probe_gpu must be boolean")
    if machine is not None:
        _need(isinstance(machine, dict), "machine must be an object")
    from .pantheon_projection import _root as checked_root, ProjectionError

    roots, skipped = [], []
    budget = {"limit": max_listed, "visited_entries": 0, "files": 0}
    traversal_truncated = max_listed == 0
    seen = set()
    paths = iter(search_paths)
    consumed = 0
    if max_listed:
        for raw in paths:
            if consumed >= max_listed or budget["visited_entries"] >= max_listed or budget["files"] >= max_listed:
                traversal_truncated = True
                break
            consumed += 1
            try:
                path = Path(raw)
            except TypeError as exc:
                raise CatalogError("invalid inventory search path") from exc
            try:
                path = checked_root(path).resolve()
            except ProjectionError as exc:
                reason = "linked_path" if "linked" in str(exc) else "missing_or_not_directory"
                skipped.append({"label": path.name, "reason": reason})
                continue
            if path in seen:
                skipped.append({"label": path.name, "reason": "duplicate_root"})
                continue
            seen.add(path)
            result = _scan_root(path, budget)
            roots.append(result)
            traversal_truncated |= result["truncated"]
    observed = sum(len(root["entries"]) for root in roots)
    return {
        "schema": INVENTORY_SCHEMA,
        "generated_at": "not-recorded",
        "machine": _machine_snapshot(machine, probe_gpu),
        "roots": roots,
        "skipped": skipped,
        "counts": {"roots_scanned": len(roots), "model_files_observed": budget["files"],
                   "model_entries_observed": observed,
                   "roots_truncated": sum(1 for root in roots if root["truncated"]),
                   "roots_considered": consumed, "visited_entries": budget["visited_entries"]},
        "traversal_truncated": traversal_truncated,
        "output_truncated": any(root["output_truncated"] for root in roots),
        "limits": {"roots": max_listed, "visited_entries": max_listed, "model_files": max_listed,
                   "listed_entries": max_listed, "depth": 4},
        "evidence": {"installation_observed": budget["files"] > 0, "usable": UNKNOWN,
                     "qualified": False, "weights_hashed": False, "runtime_admission": "not_evaluated"},
        "unknown_counts": {"usable": None, "license": None, "quantization": None, "free_capacity_grant": None},
    }


def _public_url(value):
    """Check URL syntax offline; a public-looking hostname is not DNS evidence."""
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if parsed.scheme not in {"https", "http"} or not host or parsed.username or parsed.password:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        # Reject local naming conventions and ambiguous numeric address forms;
        # do not resolve hostnames or claim that a syntactic domain is reachable.
        if ("." not in host or ":" in host or "%" in host
                or host.endswith((".localhost", ".local", ".localdomain", ".lan", ".internal", ".home", ".home.arpa"))
                or re.fullmatch(r"[0-9.]+", host)
                or re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host)):
            return False
    else:
        if not address.is_global or address.is_multicast or address.is_reserved:
            return False
    return True


def _public_text(value, *, label=False, url=False):
    """Sanitize allowed string values as well as keys; never return local paths."""
    if value is None:
        return None
    _text(value, "public text")
    decoded = value
    # unquote only shrinks percent-escape syntax; reach a fixed point so nested
    # encoding cannot conceal local paths or local URL authorities.
    while True:
        next_value = unquote(decoded)
        if next_value == decoded:
            break
        decoded = next_value
    if any(ord(c) < 32 or ord(c) == 127 for c in decoded):
        return UNKNOWN
    if re.search(r"\\|file:|(?<![A-Za-z0-9])[A-Za-z]:/|(?:^|[\s(\"'=])/(?!/)|(?:^|[?&=\s\"'])(?:~[^/\s]*/|\.{1,2}/|\$(?:HOME|\{HOME\})(?:/|\b))", decoded, re.IGNORECASE):
        return UNKNOWN
    # Also sanitize URL assertions embedded in ordinary catalog prose.
    url_pattern = r"https?://[^\s<>\"']+"
    for match in re.finditer(url_pattern, decoded, re.IGNORECASE):
        if not _public_url(match.group().rstrip(".,);")):
            return UNKNOWN
    # Public URL paths may contain slashes or dot segments. Check filesystem
    # syntax only outside those checked URLs, including punctuation boundaries.
    path_text = re.sub(url_pattern, "public-url", decoded, flags=re.IGNORECASE)
    if re.search(r"(?<![A-Za-z0-9_])(?:[A-Za-z]:/|/|~[^/\s]*/|\.{1,2}/|\$(?:HOME|\{HOME\})(?:/|\b))", path_text, re.IGNORECASE):
        return UNKNOWN
    if url:
        if not _public_url(decoded):
            return UNKNOWN
        return value
    if label and (not re.fullmatch(r"[A-Za-z0-9_. +@()-]{1,255}", value) or value in {".", ".."}):
        return UNKNOWN
    return value


def _public_catalog(catalog):
    clean = validate_catalog(catalog)
    def project(value, key=""):
        if isinstance(value, dict):
            return {_public_text(k): project(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [project(v, key) for v in value]
        if isinstance(value, str):
            return _public_text(value, url=key == "source_url")
        return value
    return project(clean)


def public_inventory(inventory: dict) -> dict:
    """Detached, closed, typed public projection; unknown keys never cross it."""
    _need(isinstance(inventory, dict), "inventory must be an object")
    def obj(value):
        _need(isinstance(value, dict), "invalid public inventory object")
        return value
    def arr(value):
        _need(isinstance(value, list) and len(value) <= 10000, "invalid public inventory array")
        return value
    def boolean(value):
        _need(type(value) is bool, "invalid public boolean")
        return value
    def nums(value, keys):
        value = obj(value)
        return {key: _number(value[key], key, nullable=True) for key in keys if key in value}
    machine = obj(inventory.get("machine", {}))
    memory = obj(machine.get("memory", {}))
    gpu = obj(machine.get("gpu", {}))
    public_machine = nums(machine, ("cpu_count",))
    public_machine["memory"] = nums(memory, ("total_bytes", "available_bytes"))
    if "source" in memory:
        public_machine["memory"]["source"] = _public_text(memory["source"], label=True)
    public_machine["gpu"] = {"status": _public_text(gpu.get("status", UNKNOWN), label=True), "devices": []}
    for device in arr(gpu.get("devices", [])):
        item = nums(device, ("total_bytes", "free_bytes"))
        item["name"] = _public_text(device.get("name", UNKNOWN), label=True)
        public_machine["gpu"]["devices"].append(item)
    roots = []
    for root in arr(inventory.get("roots", [])):
        obj(root)
        item = nums(root, ("files", "bytes"))
        item.update(root_label=_public_text(root.get("root_label", UNKNOWN), label=True),
                    truncated=boolean(root.get("truncated", False)), entries=[])
        for key in ("traversal_truncated", "output_truncated"):
            if key in root:
                item[key] = boolean(root[key])
        if "truncation_reasons" in root:
            item["truncation_reasons"] = [_public_text(v, label=True) for v in _strings(root["truncation_reasons"], "truncation reasons")]
        for entry in arr(root.get("entries", [])):
            obj(entry)
            e = nums(entry, ("files", "bytes"))
            e.update(name=_public_text(entry.get("name", UNKNOWN), label=True),
                     format=_public_text(entry.get("format", UNKNOWN), label=True))
            if "status" in entry:
                e["status"] = _public_text(entry["status"], label=True)
            item["entries"].append(e)
        roots.append(item)
    skipped = []
    for entry in arr(inventory.get("skipped", [])):
        obj(entry)
        skipped.append({"label": _public_text(entry.get("label", UNKNOWN), label=True),
                        "reason": _public_text(entry.get("reason", UNKNOWN), label=True)})
    evidence = obj(inventory.get("evidence", {}))
    public_evidence = {"installation_observed": boolean(evidence.get("installation_observed", False)),
                       "usable": UNKNOWN, "qualified": False, "weights_hashed": False,
                       "runtime_admission": "not_evaluated"}
    result = {"schema": INVENTORY_SCHEMA, "generated_at": _public_text(inventory.get("generated_at", "not-recorded")),
              "machine": public_machine, "roots": roots, "skipped": skipped,
              "counts": nums(inventory.get("counts", {}), ("roots_scanned", "model_files_observed", "model_entries_observed", "roots_truncated", "roots_considered", "visited_entries")),
              "evidence": public_evidence,
              "unknown_counts": {key: None for key in ("usable", "license", "quantization", "free_capacity_grant")}}
    for key in ("traversal_truncated", "output_truncated"):
        if key in inventory:
            result[key] = boolean(inventory[key])
    if "limits" in inventory:
        result["limits"] = nums(inventory["limits"], ("roots", "visited_entries", "model_files", "listed_entries", "depth"))
    return result


def write_public_export(catalog: dict, inventory: dict) -> str:
    """Deterministic closed candidate metadata and sanitized inventory export."""
    payload = {"catalog": _public_catalog(catalog), "inventory": public_inventory(inventory)}
    return json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=True, allow_nan=False) + "\n"
