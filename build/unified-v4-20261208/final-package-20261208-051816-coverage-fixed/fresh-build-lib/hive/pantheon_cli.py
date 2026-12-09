"""`hive pantheon ...`: thin argparse surface over pantheon_runtime. JSON in files, JSON out; refusals exit 2 with the reason on stderr."""
from __future__ import annotations

import json
import hashlib
from pathlib import Path

from . import pantheon_runtime as R


def _json(path, limit=2 * 1024 * 1024):
    p = Path(path)
    if not p.is_file():
        raise R.Refused(f"not a file: {path}")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise R.Refused("duplicate JSON field")
            result[key] = value
        return result
    with p.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise R.Refused("JSON input exceeds bounded input limit")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=lambda _: (_ for _ in ()).throw(R.Refused("nonfinite JSON")))


def _existing(store):
    if not (Path(store) / "hive.sqlite3").is_file():
        raise R.Refused(f"no HIVE store at {store} (this command requires an existing Store; submit creates one)")
    return store


def register(sub):
    t = sub.add_parser("pantheon", help="HIVE v4 runtime bridge: registry/interface, validate, submit a contract+recipe against a work order, run via the existing executor, inspect, halt/resume")
    c = t.add_subparsers(dest="pantheon_command", required=True)
    from . import pantheon_trials
    pantheon_trials.register_cli(c)
    from . import pantheon_coverage
    pantheon_coverage.add_arguments(c.add_parser("coverage", help="read-only capability, catalog and explicit historical inventory reconciliation; no qualification"))
    p = c.add_parser("registry", help="slot registry rows (read-only)"); p.add_argument("--kind", choices=("position", "place", "domain")); p.add_argument("--path")
    p = c.add_parser("interface", help="edition/level/pack projection with the seven controls (read-only)")
    p.add_argument("--edition", default="edition.butler"); p.add_argument("--level"); p.add_argument("--pack", default="plain")
    c.add_parser("supported", help="the exact executable vs blocked matrix of this build")
    p = c.add_parser("verifier", help="narrow exact-property verifier inventory and authenticated receipt status")
    v = p.add_subparsers(dest="verifier_command", required=True)
    v.add_parser("list")
    v.add_parser("describe").add_argument("verifier_id")
    v.add_parser("status").add_argument("--receipt")
    p = c.add_parser("verify", help="check an already accepted bound JSON output; never runs the job")
    p.add_argument("job"); p.add_argument("--step", required=True, type=int)
    p.add_argument("--output-name", required=True); p.add_argument("--verifier", required=True)
    p.add_argument("--acceptance", required=True, help="explicit bounded acceptance JSON file")
    p.add_argument("--input-ref", action="append", default=[], help="existing immutable Store reference")
    p.add_argument("--reference", help="optional bounded exact-reference JSON file")
    p.add_argument("--reference-kind", choices=("synthetic_fixture", "owner_supplied_reference"))
    p = c.add_parser("projection", help="sanitized public projection; export only, never publish")
    v = p.add_subparsers(dest="projection_command", required=True)
    p = v.add_parser("export")
    p.add_argument("--output", required=True); p.add_argument("--public-evidence-root", required=True)
    p.add_argument("--as-of"); p.add_argument("--source-head")
    p = c.add_parser("catalog", help="supplied candidate metadata only; no installation, qualification or inference")
    v = p.add_subparsers(dest="catalog_command", required=True)
    for name in ("list", "query"):
        p = v.add_parser(name); p.add_argument("--path")
        if name == "query":
            p.add_argument("--category"); p.add_argument("--publisher"); p.add_argument("--max-params", type=int)
            p.add_argument("--license-hint"); p.add_argument("--require-license")
    p = c.add_parser("guide", aliases=["tutorial"], help="offline registry guide, seven real control routes and explicit scratch-store tutorial")
    p.add_argument("--edition", default="edition.butler"); p.add_argument("--level"); p.add_argument("--pack", default="plain")
    p.add_argument("--format", choices=("json", "text"), default="json")
    p.add_argument("--job", help="query tutorial progress from an existing bound job; never executes or marks steps complete")
    p = c.add_parser("validate", help="validate a task contract and/or recipe; with both (and --order) report executable or blocked + reasons")
    p.add_argument("--task"); p.add_argument("--recipe"); p.add_argument("--order")
    p = c.add_parser("submit", help="create the typed work order (once, via task_control) and bind the contract+recipe to it immutably")
    p.add_argument("--task", required=True); p.add_argument("--recipe", required=True); p.add_argument("--order", required=True)
    p.add_argument("--intent-id", help="reuse on retry: same intent + same documents = same job, no duplicate work")
    p = c.add_parser("run", help="drive the bound job through the existing executor"); p.add_argument("job"); p.add_argument("--max-steps", type=int)
    p = c.add_parser("inspect", help="canonical job + attached v4 provenance (read-only)"); p.add_argument("job"); p.add_argument("--canonical", action="store_true", help="include the full task_control projection")
    c.add_parser("list", help="Pantheon-bound jobs (read-only)")
    c.add_parser("status", help="state, controls and the next explicit action (read-only)").add_argument("job")
    p = c.add_parser("halt", help="explicit held pause via task_control (survives restart); --stop also writes the Store STOP file")
    p.add_argument("job"); p.add_argument("--reason"); p.add_argument("--intent-id"); p.add_argument("--expected-revision", type=int); p.add_argument("--stop", action="store_true")
    p = c.add_parser("resume", help="explicit release: name the held pause and/or clear STOP; does not run anything")
    p.add_argument("job"); p.add_argument("--pause-intent"); p.add_argument("--clear-stop", action="store_true"); p.add_argument("--reason"); p.add_argument("--expected-revision", type=int)
    return t


def dispatch(args):
    cmd = args.pantheon_command
    if cmd == "coverage":
        from . import pantheon_coverage
        return pantheon_coverage.cli(args)
    if cmd == "trials":
        from . import pantheon_trials
        return pantheon_trials.cli(args)
    if cmd == "registry":
        return R.registry(args.kind, args.path)
    if cmd == "interface":
        return R.interface(args.edition, args.level, args.pack)
    if cmd == "supported":
        return R.supported()
    if cmd == "verifier":
        from . import pantheon_verification as V
        if args.verifier_command == "list":
            return V.list_verifiers()
        if args.verifier_command == "describe":
            return V.describe_verifier(args.verifier_id)
        return V.status(_existing(args.store), args.receipt)
    if cmd == "verify":
        return _verify(args)
    if cmd == "projection":
        from .pantheon_projection import export_projection
        return export_projection(args.output, args.public_evidence_root, as_of=args.as_of, source_head=args.source_head)
    if cmd == "catalog":
        from . import pantheon_catalog as C
        from .resources import config_path
        catalog = _json(args.path or config_path("pantheon-model-catalog.json"), 16 * 1024 * 1024)
        try:
            catalog = C.validate_catalog(catalog)
        except C.CatalogError as exc:
            raise R.Refused(str(exc)) from exc
        if cmd == "catalog" and args.catalog_command == "query":
            if args.max_params is not None and args.max_params < 0:
                raise R.Refused("--max-params must be nonnegative")
            models = C.query(catalog, category=args.category, publisher=args.publisher, max_params=args.max_params,
                             license_hint=args.license_hint, require_license=args.require_license)
        else:
            models = C.query(catalog)
        return {"schema": C.SCHEMA, "models": models, "count": len(models),
                "evidence_scope": "supplied metadata; installation, usability and qualification not established"}
    if cmd in ("guide", "tutorial"):
        from .pantheon_guide import build_guide, render_text
        guide = build_guide(args.edition, args.level, args.pack, store=args.store if args.job else None, job=args.job)
        if args.format == "text":
            print(render_text(guide))
            raise SystemExit(0)
        return guide
    if cmd == "validate":
        if not (args.task or args.recipe):
            raise R.Refused("give --task and/or --recipe")
        out = {}
        if args.task:
            out["task"] = R.validate_task(_json(args.task))
        if args.recipe:
            out["recipe"] = R.validate_recipe(_json(args.recipe))
        if args.task and args.recipe:
            out["support"] = R.support(_json(args.task), _json(args.recipe), _json(args.order) if args.order else None)
        return out
    if cmd == "submit":
        return R.submit(args.store, _json(args.task), _json(args.recipe), _json(args.order), intent_id=args.intent_id)
    store = _existing(args.store)
    if cmd == "run":
        return R.run(store, args.job, max_steps=args.max_steps)
    if cmd == "inspect":
        return R.inspect_bound(store, args.job, canonical=args.canonical)
    if cmd == "list":
        return R.list_bound(store)
    if cmd == "status":
        return R.status(store, args.job)
    if cmd == "halt":
        return R.halt(store, args.job, reason=args.reason, intent_id=args.intent_id, expected_revision=args.expected_revision, stop=args.stop)
    if cmd == "resume":
        return R.resume(store, args.job, pause_intent=args.pause_intent, clear_stop=args.clear_stop, reason=args.reason, expected_revision=args.expected_revision)
    raise R.Refused("unknown Pantheon command")


def _verify(args):
    from . import pantheon_verification as V, pantheon_contracts as PC
    from .storage import Store
    if V.describe_verifier(args.verifier)["status"] != "active":
        raise R.Refused("verifier revoked")
    acceptance = _json(args.acceptance)
    refs = args.input_ref
    reference = None
    if not isinstance(acceptance, dict):
        raise R.Refused("acceptance must be an object")
    if args.reference:
        if not args.reference_kind or refs:
            raise R.Refused("--reference needs explicit --reference-kind and no --input-ref")
        if set(acceptance) != {"kind", "reference_kind"} or acceptance != {"kind": "exact-json-reference", "reference_kind": args.reference_kind}:
            raise R.Refused("reference-file acceptance must contain exactly kind and matching reference_kind")
        reference = _json(args.reference)
        ref = "artifacts/" + hashlib.sha256(PC.canonical_json(reference).encode("utf-8")).hexdigest() + ".json"
        acceptance = dict(acceptance, reference_ref=ref)
        refs = [ref]
    elif args.reference_kind:
        raise R.Refused("--reference-kind requires --reference")
    # Run the exact bounded acceptance validator before any avoidable Store write.
    # This does not decide the real output's verdict; the registered checker below does.
    inputs = [{"ref": ref, "value": reference} for ref in refs]
    V._check(args.verifier, {}, inputs, acceptance)
    root = _existing(args.store)
    view = R.inspect_bound(root, args.job)
    if not view.get("bound") or view.get("stale"):
        raise R.Refused("verification requires a current Pantheon-bound job")
    steps = view.get("steps", [])
    if not 1 <= args.step <= len(steps) or steps[args.step - 1].get("verified_on_disk") is not True or steps[args.step - 1].get("observation_ok") is not True:
        raise R.Refused("verification requires an accepted unchanged executor step")
    output = next((o for o in steps[args.step - 1]["outputs"] if o.get("name") == args.output_name), None)
    if output is None:
        raise R.Refused("unknown output name")
    # Check JSON shape/size before persisting acceptance/reference artifacts.
    output_path = Path(root) / output["store_path"]
    if not output_path.resolve().is_relative_to(Path(root).resolve()):
        raise R.Refused("output outside Store")
    PC.canonical_json(_json(output_path))
    if len(PC.canonical_json(acceptance).encode("utf-8")) > V.MAX_BYTES:
        raise R.Refused("acceptance exceeds bounded checker input")
    from .selection_pipeline import open_readonly
    query = open_readonly(root)
    try:
        if reference is None:
            for ref in refs:
                value = query.read_artifact(ref)
                if len(PC.canonical_json(value).encode("utf-8")) > V.MAX_BYTES:
                    raise R.Refused("reference exceeds bounded checker input")
    finally:
        query.close()
    store = Store(root)
    try:
        if reference is not None:
            if store.put_artifact(reference) != refs[0]:
                raise R.Refused("reference canonicalization mismatch")
        result = V.verify_bound_step(store, args.job, args.step, args.output_name, verifier_id=args.verifier,
                                     acceptance_ref=store.put_artifact(acceptance), input_refs=refs)
        V.validate_stored_claim(store, result["claim"])
        return result
    finally:
        store.close()
