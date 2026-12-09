"""CLI for the Build Path Phase 1+2 modules (ledger, footprint, cache cap, cards, graduate, rehydrate)."""
from __future__ import annotations

import json
from pathlib import Path

COMMANDS = ("ledger", "intervene", "footprint", "cache", "card", "graduate", "rehydrate")


def add_parsers(sub):
    led = sub.add_parser("ledger", help="Run ledger: one row per finished task (Build Path §10.1)").add_subparsers(dest="ledger_command", required=True)
    led.add_parser("show").add_argument("--limit", type=int, default=20)
    iv = sub.add_parser("intervene", help="Log a human touch (time, task, what, why)")
    iv.add_argument("what"); iv.add_argument("why"); iv.add_argument("--task")
    fp = sub.add_parser("footprint", help="Sizes per tier/project/cache/model, reserve check, optional delta")
    fp.add_argument("--budgets"); fp.add_argument("--delta", help="previous snapshot JSON"); fp.add_argument("--out", help="write this snapshot here")
    cc = sub.add_parser("cache", help="Cache caps").add_subparsers(dest="cache_command", required=True)
    cap = cc.add_parser("cap", help="LRU-trim DIR under a cap (dry run unless --apply)")
    cap.add_argument("dir"); cap.add_argument("--max-gib", type=float, required=True); cap.add_argument("--apply", action="store_true"); cap.add_argument("--quarantine", action="store_true")
    cd = sub.add_parser("card", help="Skill cards").add_subparsers(dest="card_command", required=True)
    cl = cd.add_parser("lint"); cl.add_argument("path"); cl.add_argument("--check-links", action="store_true")
    cs = cd.add_parser("search"); cs.add_argument("query"); cs.add_argument("--limit", type=int, default=3)
    gr = sub.add_parser("graduate", help="Archive a finished project, verify, evict (resumable; nothing deleted before verify)")
    gr.add_argument("project"); gr.add_argument("--archive-root", required=True); gr.add_argument("--receipt", required=True)
    gr.add_argument("--recipe", required=True, help="recipe JSON: smoke, rebuild, versions, commands")
    gr.add_argument("--pointers", help="JSON {rel_path: source}"); gr.add_argument("--hot-root", action="append", default=[])
    gr.add_argument("--family", default=""); gr.add_argument("--dry-run", action="store_true")
    rh = sub.add_parser("rehydrate", help="Restore a graduated project, verify hashes, run its smoke test")
    rh.add_argument("archive"); rh.add_argument("dest"); rh.add_argument("--no-smoke", action="store_true")


def _json(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def dispatch(args):
    from .storage import Store
    c = args.command
    if c == "ledger":
        from . import run_ledger
        return run_ledger.show(args.store, limit=args.limit)
    if c == "intervene":
        from . import run_ledger
        return run_ledger.intervene(args.store, args.what, args.why, args.task)
    if c == "footprint":
        from . import footprint as F
        snap = F.footprint(F.load_config(args.budgets) if args.budgets else F.load_config())
        if args.delta:
            snap["delta"] = F.delta(_json(args.delta), snap)
        if args.out:
            Path(args.out).write_text(json.dumps(snap, indent=2), encoding="utf-8")
        return snap
    if c == "cache":
        from . import footprint as F
        return F.enforce_cap(args.dir, int(args.max_gib * F.GIB), apply=args.apply, store=args.store, quarantine=args.quarantine)
    if c == "card":
        from . import skill_cards as SC
        if args.card_command == "lint":
            code, msg = SC.lint_file(args.path, check_links=args.check_links)
            if code:
                raise ValueError(msg)
            return {"ok": True, "message": msg}
        from .memory_store import MemoryStore
        return SC.search_cards(MemoryStore(Store(args.store)), args.query, limit=args.limit)
    if c == "graduate":
        from . import graduate as G, footprint as F, maintenance as MT, task_workspace as TW
        from .memory_store import MemoryStore
        hot = args.hot_root or list((F.load_config().get("tiers") or {}).get("HOT", {}).values())
        name = Path(args.project).name
        st = Store(args.store)
        busy = lambda: "; ".join(MT._active_work(st))
        return G.graduate(args.project, args.archive_root, str(Path(args.archive_root) / f"{name}.state.json"),
                          hot_roots=hot, protected=TW.load_roots(), receipt=args.receipt, recipe=_json(args.recipe),
                          pointers=_json(args.pointers) if args.pointers else None, family=args.family, name=name,
                          measure=F._walk_bytes, dry_run=args.dry_run, deindex=MemoryStore(st).deindex, busy=busy)
    if c == "rehydrate":
        from . import graduate as G
        return G.rehydrate(args.archive, args.dest, run_smoke=not args.no_smoke)
    raise ValueError(f"unknown command {c}")
