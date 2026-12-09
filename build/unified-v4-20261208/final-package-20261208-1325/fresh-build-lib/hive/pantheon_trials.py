"""Thin standalone CLI; existing pantheon CLI may register this parser later."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import pantheon_selection_bridge as B


def _load(path):
    def pairs(items):
        result = {}
        for key, value in items:
            B._need(key not in result, "duplicate JSON field")
            result[key] = value
        return result
    with Path(path).open("rb") as stream:
        raw = stream.read(2 * 1024 * 1024 + 1)
    B._need(len(raw) <= 2 * 1024 * 1024, "JSON input exceeds 2 MiB")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=lambda _: B._need(False, "nonfinite JSON"))


def register_cli(subparsers):
    parser = subparsers.add_parser("trials", help="Fixture-only recipe comparisons (no production authority)")
    _commands(parser)


def _commands(parser):
    commands = parser.add_subparsers(dest="trial_command", required=True)
    p = commands.add_parser("init", help="Explicitly label a new empty disposable Store")
    p.add_argument("--label", required=True)
    p = commands.add_parser("validate", help="Pure plan validation; no Store")
    p.add_argument("--plan", required=True)
    p = commands.add_parser("freeze", help="Submit and freeze both arms before any effects")
    p.add_argument("--plan", required=True)
    for command in ("run", "inspect", "activate"):
        p = commands.add_parser(command)
        p.add_argument("comparison")
    p = commands.add_parser("reuse", help="Later disjoint public fixture reuse through retained/active recipe")
    p.add_argument("comparison")
    p.add_argument("--case", required=True)
    p = commands.add_parser("rollback", help="Existing compatible fixture checkpoint rollback")
    p.add_argument("--target", required=True)
    p.add_argument("--expected-current", required=True)


def cli(args):
    command = args.trial_command
    if command == "validate":
        plan = _load(args.plan)
        key = B.validate_plan(plan)
        # Validate actual canonical runtime support without touching a Store.
        for arm in plan["arms"]:
            for case in plan["cases"]:
                support = B.R.support(*B._package(plan, arm, case, Path("fixture-input")))
                B._need(support["executable"], "runtime refuses plan: " + str(support))
        return {"valid": True, "champion_key": key, "fixture_only": True, "qualification": "UNKNOWN"}
    if command == "init":
        return B.initialize(args.store, label=args.label)
    if command == "freeze":
        return B.freeze(args.store, _load(args.plan))
    if command == "reuse":
        return B.reuse(args.store, args.comparison, _load(args.case))
    if command == "rollback":
        return B.rollback(args.store, args.target, args.expected_current)
    return getattr(B, command)(args.store, args.comparison)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", required=True)
    _commands(parser)
    args = parser.parse_args(argv)
    try:
        result = cli(args)
    except (ValueError, KeyError, OSError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
