"""HIVE v4 slot registry, namespace validator, cosmetic packs, level/edition projection and
recipe admission (spec v4 sec. 2.2, 3.3-3.4, 4, 5.3; tests T51/T52/T55).

Slots are data (configs/slots.yaml). Code, logs and permissions use the canonical ID
(`slot:position:S01`); theme names live only in configs/theme-packs/*.yaml. A pack is display text:
it has no field that can change a lock, level, permission or recipe, and unknown fields are rejected.
No new authority store: everything here is read-only over the two config trees.

Config paths are relative to THIS file (repo root = parents[2]). The repo's pyproject packages only
`src/`, so a wheel install would not carry `configs/`; run from the source tree/editable install or
pass explicit paths (`load_registry(path)`, `load_pack(..., packs_dir=)`).
"""
from __future__ import annotations

import copy
import functools
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from .resources import config_path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REGISTRY = config_path("slots.yaml")
DEFAULT_PACKS = config_path("theme-packs")
MAX_BYTES = 256 * 1024
KINDS = ("position", "place", "domain")
LOCKS = ("locked", "split", "open")
TOPOLOGIES = ("RULES", "SOLO", "PANEL", "CHORUS", "RELAY", "NESTED")
FORBIDDEN_EMITS = frozenset({"verdict", "verdicts", "grant", "grants", "state_change", "state_changes", "ver"})
CONTROL_IDS = ("stop", "permissions", "activity", "memory", "data_export", "limits", "why_result")
REGIONS = ("above", "center", "edge", "below")
VOCAB_KEYS = ("remove", "restore")
_LOCAL = re.compile(r"[A-Z]{1,3}[0-9]{1,2}\Z")  # a bare short ID such as S01 / D6 / P13


class RegistryError(ValueError):
    pass


# ---------------------------------------------------------------- strict YAML
class _Strict(yaml.SafeLoader):
    pass


def _construct_map(loader, node, deep=False):
    seen = set()
    for k, _ in node.value:
        key = loader.construct_object(k, deep=True)
        try:
            dup = key in seen
        except TypeError:
            raise RegistryError(f"unhashable mapping key at line {k.start_mark.line + 1}")
        if dup:
            raise RegistryError(f"duplicate key {key!r} at line {k.start_mark.line + 1}")
        seen.add(key)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_Strict.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_map)


def _read_yaml(path: Path):
    path = Path(path)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise FileNotFoundError(f"{path} not found; default config is not packaged here - pass an explicit path or reinstall the package")
    if len(raw) > MAX_BYTES:
        raise RegistryError(f"{path.name}: file larger than {MAX_BYTES} bytes")
    try:
        data = yaml.load(raw.decode("utf-8-sig"), Loader=_Strict)
    except yaml.YAMLError as e:
        raise RegistryError(f"{path.name}: invalid YAML: {e}") from None
    if not isinstance(data, dict):
        raise RegistryError(f"{path.name}: top level must be a mapping")
    return data


def _keys(m, required, optional, where):
    if not isinstance(m, dict):
        raise RegistryError(f"{where}: must be a mapping")
    extra = set(m) - set(required) - set(optional)
    if extra:
        raise RegistryError(f"{where}: unknown field(s) {sorted(map(str, extra))}")
    missing = set(required) - set(m)
    if missing:
        raise RegistryError(f"{where}: missing field(s) {sorted(missing)}")


def _text(v, where, maxlen=160):
    if not isinstance(v, str) or not v.strip() or v != v.strip():
        raise RegistryError(f"{where}: must be non-empty text without edge whitespace")
    if len(v) > maxlen or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise RegistryError(f"{where}: too long or contains control characters")
    return v


def _strs(v, where, maxlen=200):
    if not isinstance(v, list):
        raise RegistryError(f"{where}: must be a list")
    return tuple(_text(x, f"{where}[{i}]", maxlen) for i, x in enumerate(v))


# ---------------------------------------------------------------- namespaces
@dataclass(frozen=True)
class Namespace:
    ns: str
    sep: str
    ranges: tuple  # ((prefix, lo, hi, width), ...)
    pattern: object  # compiled regex or None

    @property
    def head(self) -> str:
        return self.ns + self.sep

    def accepts(self, local: str) -> bool:
        if self.pattern is not None:
            return self.pattern.fullmatch(local) is not None
        for prefix, lo, hi, width in self.ranges:
            m = re.fullmatch(re.escape(prefix) + r"([0-9]+)", local)
            if m and lo <= int(m.group(1)) <= hi and m.group(1) == str(int(m.group(1))).zfill(width):
                return True
        return False

    def members(self):
        """Every ID of a pure range namespace (patterns are open and have none)."""
        return [f"{p}{str(n).zfill(w)}" for p, lo, hi, w in self.ranges for n in range(lo, hi + 1)]


def _build_namespaces(rows):
    if not isinstance(rows, list) or not rows:
        raise RegistryError("namespaces: must be a non-empty list")
    out, heads = {}, []
    for i, row in enumerate(rows):
        where = f"namespaces[{i}]"
        _keys(row, ("ns",), ("sep", "ranges", "pattern"), where)
        ns = _text(row["ns"], where + ".ns", 40)
        sep = row.get("sep", ":")
        if sep not in (":", ".", ""):
            raise RegistryError(f"{where}.sep: must be ':', '.' or ''")
        if ("ranges" in row) == ("pattern" in row):
            raise RegistryError(f"{where}: exactly one of ranges / pattern")
        if ns in out:
            raise RegistryError(f"{where}: duplicate namespace {ns!r}")
        ranges, pattern = (), None
        if "pattern" in row:
            try:
                pattern = re.compile(_text(row["pattern"], where + ".pattern", 200))
            except re.error as e:
                raise RegistryError(f"{where}.pattern: {e}") from None
        else:
            rs, seen = row["ranges"], set()
            if not isinstance(rs, list) or not rs:
                raise RegistryError(f"{where}.ranges: must be a non-empty list")
            for j, r in enumerate(rs):
                _keys(r, ("prefix", "lo", "hi", "width"), (), f"{where}.ranges[{j}]")
                p, lo, hi, w = r["prefix"], r["lo"], r["hi"], r["width"]
                if not (isinstance(p, str) and re.fullmatch(r"[A-Z]+", p)) or not all(type(x) is int for x in (lo, hi, w)):
                    raise RegistryError(f"{where}.ranges[{j}]: bad prefix or non-integer bound")
                if not (0 <= lo <= hi and w >= 1):
                    raise RegistryError(f"{where}.ranges[{j}]: invalid range")
                if p in seen:  # two ranges with one prefix can mint the same ID
                    raise RegistryError(f"{where}: range collision on prefix {p!r}")
                seen.add(p)
                ranges = ranges + ((p, lo, hi, w),)
        out[ns] = Namespace(ns, sep, ranges, pattern)
        heads.append(ns + sep)
    for a in heads:  # a namespace head may not extend another (ambiguous parse)
        for b in heads:
            if a != b and a.startswith(b):
                raise RegistryError(f"namespace collision: {a!r} extends {b!r}")
    return out


# ---------------------------------------------------------------- registry
@dataclass(frozen=True)
class Slot:
    id: str
    kind: str
    key: str
    plain_name: str
    job: str
    min_level: str
    traits: dict
    constraints: tuple
    cardinality: str
    lock: str | None = None  # positions only
    starts_as: str | None = None
    core: bool | None = None
    required: bool | None = None  # places only
    region: str | None = None
    tab_in: str | None = None
    menu: dict | None = None
    activities: tuple = ()

    @property
    def canonical(self) -> str:
        return f"slot:{self.kind}:{self.id}"


@dataclass(frozen=True)
class Registry:
    version: int
    slots: tuple
    namespaces: dict
    editions: dict
    levels: dict
    controls: tuple
    path: Path | None = None

    @property
    def by_canonical(self) -> dict:
        return {s.canonical: s for s in self.slots}

    def slot(self, value: str) -> Slot:
        s = self.by_canonical.get(value)
        if s is None:
            raise ValueError(f"unknown slot {value!r}")
        return s

    def of_kind(self, kind: str):
        return tuple(s for s in self.slots if s.kind == kind)

    def level_order(self, level: str) -> int:
        return self.levels[level]["order"]


def _slot_from(row, i, levels):
    where = f"slots[{i}]"
    if not isinstance(row, dict) or row.get("kind") not in KINDS:
        raise RegistryError(f"{where}: kind must be one of {KINDS}")
    kind = row["kind"]
    base = ("id", "kind", "key", "plain_name", "job", "min_level", "traits", "cardinality", "constraints")
    extra = {"position": ("lock", "starts_as", "core"), "place": ("menu", "region", "required", "tab_in"), "domain": ("covers", "activities")}[kind]
    opt = ("tab_in",) if kind == "place" else ()
    _keys(row, base + tuple(e for e in extra if e not in opt), opt, where)
    sid = _text(row["id"], where + ".id", 8)
    where = f"{where}({sid})"
    if row["min_level"] not in levels:
        raise RegistryError(f"{where}.min_level: unknown level")
    if row["cardinality"] not in ("one", "group_ok"):
        raise RegistryError(f"{where}.cardinality: one | group_ok")
    t = row["traits"]
    _keys(t, (), ("must", "should", "avoid"), where + ".traits")
    traits = {k: _strs(v, f"{where}.traits.{k}") for k, v in t.items()}
    kw = dict(id=sid, kind=kind, key=_text(row["key"], where + ".key", 24), plain_name=_text(row["plain_name"], where + ".plain_name", 40),
              job=_text(row["job"], where + ".job", 200), min_level=row["min_level"], traits=traits,
              constraints=_strs(row["constraints"], where + ".constraints"), cardinality=row["cardinality"])
    if kind == "position":
        if row["lock"] not in LOCKS:
            raise RegistryError(f"{where}.lock: one of {LOCKS}")
        if not isinstance(row["core"], bool):
            raise RegistryError(f"{where}.core: bool")
        kw.update(lock=row["lock"], starts_as=_text(row["starts_as"], where + ".starts_as", 80), core=row["core"])
    elif kind == "place":
        if row["region"] not in REGIONS or not isinstance(row["required"], bool):
            raise RegistryError(f"{where}: bad region/required")
        _keys(row["menu"], ("shows", "actions"), (), where + ".menu")
        kw.update(region=row["region"], required=row["required"], tab_in=row.get("tab_in"),
                  menu={k: _strs(v, f"{where}.menu.{k}") for k, v in row["menu"].items()})
    else:
        _text(row["covers"], where + ".covers", 200)
        acts = _strs(row["activities"], where + ".activities", 12)
        if acts != ("RESEARCH", "PRACTICE", "EXPERIMENT"):
            raise RegistryError(f"{where}.activities: must be RESEARCH, PRACTICE, EXPERIMENT")
        kw.update(activities=acts)
    return Slot(**kw)


def _reach(reg_slots, levels, place_id, level):
    """'direct' | 'tab:<parent>' | None for one place at one level."""
    p = reg_slots[place_id]
    if levels[p.min_level]["order"] <= levels[level]["order"]:
        return "direct"
    parent = p.tab_in
    while parent is not None:
        q = reg_slots[parent]
        if levels[q.min_level]["order"] <= levels[level]["order"]:
            return f"tab:{parent}"
        parent = q.tab_in
    return None


def _validate_registry(data: dict, path) -> Registry:
    _keys(data, ("version", "namespaces", "editions", "levels", "controls", "slots"), (), "slots.yaml")
    if data["version"] != 1:
        raise RegistryError("slots.yaml: unsupported version")
    namespaces = _build_namespaces(data["namespaces"])
    # levels
    lv = data["levels"]
    if not isinstance(lv, dict) or set(lv) != {"simple", "guided", "advanced"}:
        raise RegistryError("levels: exactly simple, guided, advanced")
    levels = {}
    for name, row in lv.items():
        _keys(row, ("order", "domain_view", "character_sheet_adds"), (), f"levels.{name}")
        if row["domain_view"] not in ("unnamed", "summary", "full"):
            raise RegistryError(f"levels.{name}.domain_view")
        levels[name] = {"order": row["order"], "domain_view": row["domain_view"], "character_sheet_adds": _strs(row["character_sheet_adds"], f"levels.{name}.adds", 40)}
    if sorted(l["order"] for l in levels.values()) != [1, 2, 3] or levels["simple"]["order"] != 1 or levels["advanced"]["order"] != 3:
        raise RegistryError("levels: order must be simple=1, guided=2, advanced=3")
    # editions
    ed = data["editions"]
    if not isinstance(ed, dict) or set(ed) != {"edition.butler", "edition.genie", "edition.pantheon"}:
        raise RegistryError("editions: exactly butler, genie, pantheon")
    editions = {}
    for k, row in ed.items():
        _keys(row, ("ceiling",), (), f"editions.{k}")
        if row["ceiling"] not in levels:
            raise RegistryError(f"editions.{k}.ceiling: unknown level")
        editions[k] = row["ceiling"]
    if [editions[k] for k in ("edition.butler", "edition.genie", "edition.pantheon")] != ["simple", "guided", "advanced"]:
        raise RegistryError("editions: ceilings must be simple, guided, advanced (Butler, Genie, Pantheon)")
    # slots
    rows = data["slots"]
    if not isinstance(rows, list):
        raise RegistryError("slots: must be a list")
    slots = tuple(_slot_from(r, i, levels) for i, r in enumerate(rows))
    seen_id, seen_name = set(), {}
    for s in slots:
        if (s.kind, s.id) in seen_id:
            raise RegistryError(f"duplicate slot id {s.canonical}")
        seen_id.add((s.kind, s.id))
        for field in ("key", "plain_name", "job"):  # one job per slot; names unique inside a kind
            tag = (s.kind, field, getattr(s, field).casefold())
            if tag in seen_name:
                raise RegistryError(f"duplicate {field} {getattr(s, field)!r} in {s.kind} ({seen_name[tag]} vs {s.id})")
            seen_name[tag] = s.id
        sns = namespaces.get(f"slot:{s.kind}")
        if sns is None or not sns.accepts(s.id):
            raise RegistryError(f"{s.canonical}: id outside namespace range")
    for k in KINDS:  # the registry is exactly the namespace range, no gaps, no extras
        want = namespaces[f"slot:{k}"].members()
        have = [s.id for s in slots if s.kind == k]
        if sorted(have) != sorted(want):
            raise RegistryError(f"slot:{k}: ids must be exactly {want[0]}..{want[-1]} ({len(want)}); got {len(have)}")
    by_local = {s.id: s for s in slots}  # slot ids are globally unique letters+range across kinds
    places = {s.id: s for s in slots if s.kind == "place"}
    for s in slots:
        if s.kind == "place" and s.tab_in is not None:
            if s.tab_in not in places or s.tab_in == s.id:
                raise RegistryError(f"{s.id}.tab_in: must name another place")
            if s.required:
                raise RegistryError(f"{s.id}: a required place is not a tab")
    for s in places.values():  # no tab cycles
        n, cur = 0, s
        while cur.tab_in is not None:
            cur = places[cur.tab_in]
            n += 1
            if n > 14:
                raise RegistryError(f"{s.id}: tab_in cycle")
    by_id = dict(by_local)
    if by_id["S01"].min_level != "simple" or by_id["P01"].min_level != "simple":
        raise RegistryError("S01 and P01 must be visible at every level")
    # controls: exactly seven, each reachable (directly or as a tab) at EVERY level
    ctl = data["controls"]
    if not isinstance(ctl, list) or [c.get("id") if isinstance(c, dict) else None for c in ctl] != list(CONTROL_IDS):
        raise RegistryError(f"controls: exactly {list(CONTROL_IDS)} in order")
    controls = []
    for c in ctl:
        _keys(c, ("id", "name", "place"), (), f"controls.{c['id']}")
        if c["place"] not in places:
            raise RegistryError(f"controls.{c['id']}.place: unknown place")
        for level in levels:
            if _reach(places, levels, c["place"], level) is None:
                raise RegistryError(f"control {c['id']} unreachable at level {level}")
        controls.append({"id": c["id"], "name": _text(c["name"], "control name", 40), "place": f"slot:place:{c['place']}"})
    return Registry(1, slots, namespaces, editions, levels, tuple(controls), Path(path) if path is not None else None)


def load_registry(path=None) -> Registry:
    """Load and validate configs/slots.yaml (or `path`). Raises RegistryError (a ValueError)."""
    p = Path(path) if path is not None else DEFAULT_REGISTRY
    return _validate_registry(_read_yaml(p), p)


@functools.lru_cache(maxsize=1)
def _default_registry() -> Registry:
    return load_registry()


def _reg(registry):
    return registry if registry is not None else _default_registry()


# ---------------------------------------------------------------- references
def validate_reference(value, registry=None) -> str:
    """Return the canonical qualified reference or raise ValueError.

    Bare short IDs (S01, D6, P13, X12) are refused (T51). `v3:` is a read alias for `hive:`
    (V3's system areas `S01..S11` become `hive:sys:SYS01..SYS11`); canonical output is always `hive:`.
    """
    if not isinstance(value, str) or not value or value != value.strip() or any(c.isspace() or ord(c) < 32 for c in value):
        raise ValueError(f"reference must be a non-empty string without whitespace: {value!r}")
    reg = _reg(registry)
    ref, legacy_v3 = value, False
    if ref.startswith("v3:"):
        ref, legacy_v3 = "hive:" + ref[3:], True
    best = max((n for n in reg.namespaces.values() if ref.startswith(n.head)), key=lambda n: len(n.head), default=None)
    if best is None:
        if _LOCAL.match(ref):
            raise ValueError(f"bare ID {value!r} has no namespace (use e.g. slot:position:S01, hive:sys:SYS01)")
        raise ValueError(f"unknown namespace in {value!r}")
    local = ref[len(best.head):]
    if legacy_v3 and best.ns == "hive:sys":
        m = re.fullmatch(r"S([0-9]{2})", local)
        if m:
            local = "SYS" + m.group(1)
            ref = best.head + local
    if not best.accepts(local):
        raise ValueError(f"{value!r}: {local!r} is outside namespace {best.ns}")
    return ref


def resolve_slot(value, aliases=None, registry=None) -> str:
    """Canonical `slot:<kind>:<ID>` for a qualified slot reference or an explicit legacy alias.

    `aliases` is a caller-owned {stored_key: slot reference} table (see legacy_seat_aliases). The
    stored key is only looked up (exact, then casefold); nothing is rewritten. Bare IDs are refused.
    """
    reg = _reg(registry)
    if isinstance(value, str) and aliases and not value.startswith("slot:"):
        target = aliases.get(value)
        if target is None:
            hits = {t for k, t in aliases.items() if isinstance(k, str) and k.casefold() == value.casefold()}
            target = hits.pop() if len(hits) == 1 else None
        if target is not None:
            value = target
    ref = validate_reference(value, reg)
    if not ref.startswith("slot:"):
        raise ValueError(f"{value!r} is not a slot reference")
    reg.slot(ref)  # must exist in the registry, not just in range
    return ref


def legacy_seat_aliases(registry=None, packs_dir=None, pack="greek") -> dict:
    """Explicit legacy migration table {stored seat key -> canonical position}: each position's
    engine KEY and the old pack-owned seat name (read from the pack file, never hard-coded here)."""
    reg = _reg(registry)
    table = {s.key: s.canonical for s in reg.of_kind("position")}
    for slot_id, name in load_pack(pack, reg, packs_dir=packs_dir).names.items():
        if slot_id.startswith("slot:position:"):
            table[name.casefold()] = slot_id
    return table


def invert_aliases(aliases) -> dict:
    """{slot: sorted legacy keys} so the alias table round-trips (T51)."""
    out = {}
    for k, v in aliases.items():
        out.setdefault(validate_reference(v), []).append(k)
    return {k: sorted(v) for k, v in out.items()}


# ---------------------------------------------------------------- packs
@dataclass(frozen=True)
class Pack:
    name: str
    version: int
    member_noun: str
    names: dict  # canonical slot -> display name (filled slots only)
    lines: dict
    member_labels: dict  # canonical domain -> tuple of labels (display text only)
    vocabulary: dict
    unfilled: tuple  # canonical slots that show their plain name

    def display_name(self, canonical: str):
        return self.names.get(canonical)


_PACK_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}\Z")
_SECTIONS = {"places": "place", "positions": "position", "domains": "domain"}


def load_pack(name, registry=None, packs_dir=None) -> Pack:
    """Load a cosmetic pack. `plain` needs no file. Unknown fields, duplicate names, bad slot IDs and
    any attempt to carry authority fields are refused; unlisted slots fall back to plain names."""
    reg = _reg(registry)
    if not isinstance(name, str) or not _PACK_NAME.match(name):
        raise ValueError(f"invalid pack name {name!r}")
    if name == "plain":
        return Pack("plain", 1, "members", {}, {}, {}, {}, tuple(s.canonical for s in reg.slots))
    base = Path(packs_dir) if packs_dir is not None else (reg.path.parent / "theme-packs" if reg.path else DEFAULT_PACKS)
    data = _read_yaml(base / f"{name}.yaml")
    _keys(data, ("pack", "version", "member_noun"), ("places", "positions", "domains", "vocabulary", "unfilled"), f"pack {name}")
    if data["pack"] != name:
        raise RegistryError(f"pack file {name}.yaml declares pack {data['pack']!r}")
    if type(data["version"]) is not int or data["version"] < 1:
        raise RegistryError("pack version must be a positive integer")
    names, lines, labels = {}, {}, {}
    used = {}

    def claim(text, owner):
        k = text.casefold()
        if k in used:
            raise RegistryError(f"pack {name}: duplicate name {text!r} ({used[k]} and {owner})")
        used[k] = owner

    for section, kind in _SECTIONS.items():
        entries = data.get(section, {})
        if not isinstance(entries, dict):
            raise RegistryError(f"pack {name}.{section}: must be a mapping")
        for local, row in entries.items():
            canon = f"slot:{kind}:{local}"
            if not isinstance(local, str) or canon not in reg.by_canonical:
                raise RegistryError(f"pack {name}.{section}: unknown slot {local!r}")
            _keys(row, ("name",), ("line", "member_labels") if kind == "domain" else ("line",), f"pack {name}.{local}")
            text = _text(row["name"], f"pack {name}.{local}.name", 40)
            if _LOCAL.match(text) or ":" in text:
                raise RegistryError(f"pack {name}.{local}.name: must not look like an ID")
            claim(text, local)
            names[canon] = text
            if "line" in row:
                lines[canon] = _text(row["line"], f"pack {name}.{local}.line", 160)
            if "member_labels" in row:
                ls = _strs(row["member_labels"], f"pack {name}.{local}.member_labels", 40)
                for lab in ls:
                    claim(lab, f"{local} member")
                labels[canon] = ls
    voc = data.get("vocabulary", {})
    _keys(voc, (), VOCAB_KEYS, f"pack {name}.vocabulary")
    vocabulary = {k: _text(v, f"pack {name}.vocabulary.{k}", 40) for k, v in voc.items()}
    unf = data.get("unfilled", [])
    if not isinstance(unf, list):
        raise RegistryError(f"pack {name}.unfilled: must be a list")
    local_ids = {s.id: s.canonical for s in reg.slots}
    for u in unf:
        if u not in local_ids:
            raise RegistryError(f"pack {name}.unfilled: unknown slot {u!r}")
        if local_ids[u] in names:
            raise RegistryError(f"pack {name}: {u} is both filled and unfilled")
    if len(set(unf)) != len(unf):
        raise RegistryError(f"pack {name}.unfilled: duplicate entries")
    unfilled = tuple(s.canonical for s in reg.slots if s.canonical not in names)
    return Pack(name, data["version"], _text(data["member_noun"], f"pack {name}.member_noun", 40), names, lines, labels, vocabulary, unfilled)


# ---------------------------------------------------------------- level / edition projection
def _label(slot: Slot, pack: Pack, show_plain: bool):
    nm = pack.names.get(slot.canonical)
    if nm is None:
        return slot.plain_name
    return f"{nm} · {slot.plain_name}" if show_plain else nm


def project_interface(edition="edition.butler", level=None, pack="plain", *, registry=None, packs_dir=None, show_plain=True) -> dict:
    """What an edition/level shows (spec 4.5). Pure function of the registry and a cosmetic pack.

    `level` defaults to the edition ceiling (Butler=simple, Genie=guided, Pantheon=advanced); a lower
    level is allowed, a higher one raises ValueError. Every control is reachable at every level;
    hidden places stay reachable via parent tab or the P01 report card. Nothing here reads or writes records.
    """
    reg = _reg(registry)
    ed = validate_reference(edition, reg)
    if ed not in reg.editions:
        raise ValueError(f"unknown edition {edition!r}")
    ceiling = reg.editions[ed]
    level = ceiling if level is None else level
    if level not in reg.levels:
        raise ValueError(f"unknown level {level!r}")
    if reg.level_order(level) > reg.level_order(ceiling):
        raise ValueError(f"level {level!r} exceeds the {ed} ceiling {ceiling!r}")
    pk = pack if isinstance(pack, Pack) else load_pack(pack, reg, packs_dir=packs_dir)
    order = reg.level_order(level)
    places = {s.id: s for s in reg.of_kind("place")}
    out = {"edition": ed, "level": level, "ceiling": ceiling, "pack": pk.name, "pack_version": pk.version, "member_noun": pk.member_noun,
           "positions": [], "places": [], "domains": [], "controls": [], "vocabulary": dict(pk.vocabulary),
           "character_sheet": [f for l, row in reg.levels.items() if row["order"] <= order for f in row["character_sheet_adds"]],
           "authority": {s.canonical: s.lock for s in reg.of_kind("position")}}  # identical for every pack/edition/level
    for s in reg.of_kind("position"):
        shown = reg.level_order(s.min_level) <= order
        mode = "full" if shown else ("status" if s.core else "hidden")
        out["positions"].append({"id": s.canonical, "presentation": mode, "plain_name": s.plain_name, "lock": s.lock,
                                 "label": _label(s, pk, show_plain) if mode == "full" else (s.plain_name if mode == "status" else None),
                                 "filled": s.canonical in pk.names and mode == "full"})
    for s in reg.of_kind("place"):
        reach = _reach(places, reg.levels, s.id, level)
        if reach is None and "P01" in places:  # report card on P01 always exists
            reach = "report-card:P01"
        out["places"].append({"id": s.canonical, "presentation": "full" if reach == "direct" else "hidden", "reach": reach, "plain_name": s.plain_name,
                              "label": _label(s, pk, show_plain), "filled": s.canonical in pk.names})
    view = reg.levels[level]["domain_view"]
    for s in reg.of_kind("domain"):
        row = {"id": s.canonical, "presentation": view, "plain_name": s.plain_name, "activities": list(s.activities),
               "label": None if view == "unnamed" else _label(s, pk, show_plain), "filled": view != "unnamed" and s.canonical in pk.names}
        if view == "full":
            row["member_labels"] = list(pk.member_labels.get(s.canonical, ()))
        out["domains"].append(row)
    for c in reg.controls:
        pid = c["place"].rsplit(":", 1)[1]
        reach = _reach(places, reg.levels, pid, level)
        if reach is None:
            raise RegistryError(f"control {c['id']} unreachable at {level}")
        out["controls"].append({"id": c["id"], "name": c["name"], "place": c["place"], "reach": reach})
    return out


# ---------------------------------------------------------------- recipe admission (T52)
def _norm_emit(v):
    if not isinstance(v, str):
        raise ValueError(f"emits entries must be strings: {v!r}")
    s = v.strip().casefold().replace("-", "_").replace(" ", "_")
    return s[len("hive:marker:"):] if s.startswith("hive:marker:") else s


def _emits(obj, where):
    e = obj.get("emits")
    if e is None:
        return []
    if not isinstance(e, (list, tuple)):
        raise ValueError(f"{where}.emits must be a list")
    return [_norm_emit(x) for x in e]


def admit_recipe(slot_id, recipe, *, authority_part=True, registry=None) -> dict:
    """Admission helper for the contracts worker: `validate_recipe(..., slot_admitter=admit_recipe)`.

    Takes only a slot reference and a recipe mapping (no theme names). Returns a deep copy with
    `topology_class` set, or raises ValueError. Declared emissions are gated; what a model actually
    emits at run time is enforced by S05/S02 outside this module.

    * open position / domain: any topology.
    * locked position: RULES only (no model node, no non-RULES topology, no model_ref/base).
    * split position: `authority_part=True` (verdicts, grants, state changes) must be RULES;
      `authority_part=False` is the assistive model part: any topology, but it may not declare
      verdict / grant / state_change / VER (in `emits`, or as truthy keys) on the recipe or any node.
    * places take no recipes.
    """
    reg = _reg(registry)
    ref = resolve_slot(slot_id, registry=reg)
    slot = reg.slot(ref)
    if slot.kind == "place":
        raise ValueError(f"{ref}: places take no recipes")
    if not isinstance(recipe, dict):
        raise ValueError("recipe must be a mapping")
    out = copy.deepcopy(recipe)
    nodes = out.get("nodes", [])
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        raise ValueError("recipe.nodes must be a list of mappings")
    model_nodes = []
    from .pantheon_contracts import LEARNED_KINDS, OPERATOR_KINDS
    for n in nodes:
        cfg = n.get("member_config")
        kind = n.get("operator_kind", "rules")
        if kind not in OPERATOR_KINDS:
            raise ValueError(f"unknown operator_kind {kind!r}")
        if kind in LEARNED_KINDS or n.get("model_ref") is not None or (isinstance(cfg, dict) and cfg.get("base") is not None):
            model_nodes.append(n)
    declared = out.get("topology_class")
    if declared is None:
        if model_nodes:
            raise ValueError("topology_class is required when a node uses a model")
        declared = "RULES"
    if declared not in TOPOLOGIES:
        raise ValueError(f"unknown topology_class {declared!r}")
    if declared == "RULES" and model_nodes:
        raise ValueError("topology_class RULES but a node uses a model")
    out["topology_class"] = declared
    is_model = declared != "RULES"
    if slot.kind == "position" and slot.lock == "locked" and is_model:
        raise ValueError(f"{ref} is locked: only a RULES recipe is admitted")
    if slot.kind == "position" and slot.lock == "split":
        if authority_part and is_model:
            raise ValueError(f"{ref} is split: its authority part must be RULES")
        if not authority_part:
            for where, obj in [("recipe", out)] + [(f"node[{i}]", n) for i, n in enumerate(nodes)]:
                bad = [e for e in _emits(obj, where) if e in FORBIDDEN_EMITS]
                bad += [k for k in ("verdict", "grant", "state_change") if obj.get(k)]
                if bad:
                    raise ValueError(f"{ref}: the model part may not emit {sorted(set(bad))} ({where})")
    return out
