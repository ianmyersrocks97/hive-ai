"""Context compiler and task-packet generator.

Compiles the only-needed context for a single task from durable verified
memory plus runtime inputs. Applies relevance filtering, deduplication,
tool-result spillover, and a hard token cap so dispatch never exceeds the
configured max_task_packet_tokens. Fail-closed: if the packet cannot be
compiled within the cap, dispatch is blocked rather than overloaded.
"""
from __future__ import annotations

import hashlib
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .context_policy import ContextPolicy


@dataclass
class PacketItem:
    """One addressable context entry with provenance and relevance."""
    id: str
    source: str  # memory | system-policy | tool-result | user-input | spillover
    content: str
    tokens: int
    relevance: float
    verified: bool
    timestamp: float
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class TaskPacket:
    """Compiled context packet plus spillover ledger and receipt."""
    task_id: str
    items: list[PacketItem] = field(default_factory=list)
    total_tokens: int = 0
    hard_cap_tokens: int = 0
    dropped_count: int = 0
    dropped_tokens: int = 0
    spillover_count: int = 0
    spillover_tokens: int = 0
    schema_version: str = "hive-task-packet-v1"
    compiled_at: float = field(default_factory=time.time)
    role: str | None = None  # P1-10: set when the cap came from configs/roles.yaml
    cap_source: str = "policy"  # policy | argument | role | role+argument (the smaller one won)

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "role": self.role,
            "cap_source": self.cap_source,
            "items": [
                {
                    "id": it.id,
                    "source": it.source,
                    "content": it.content,
                    "tokens": it.tokens,
                    "relevance": it.relevance,
                    "verified": it.verified,
                    "timestamp": it.timestamp,
                    "metadata": it.metadata,
                }
                for it in self.items
            ],
            "total_tokens": self.total_tokens,
            "hard_cap_tokens": self.hard_cap_tokens,
            "dropped_count": self.dropped_count,
            "dropped_tokens": self.dropped_tokens,
            "spillover_count": self.spillover_count,
            "spillover_tokens": self.spillover_tokens,
            "schema_version": self.schema_version,
            "compiled_at": self.compiled_at,
        }

    def content_text(self) -> str:
        return "\n\n".join(it.content for it in self.items)


def _count_tokens(text: str) -> int:
    """Deterministic token approximation (4 chars/token). Keep dependency-free."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4.0))


def _item_id(source: str, content: str) -> str:
    return hashlib.sha256(f"{source}:{content}".encode("utf-8")).hexdigest()[:16]


def _clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


class TaskPacketCompiler:
    """Builds a minimal, relevant, deduplicated context packet for a task."""

    def __init__(self, policy: ContextPolicy, memory_store=None, roles_path: Path | str | None = None):
        self.policy = policy
        self.memory_store = memory_store
        self.cfg = policy.context_cfg
        self.roles_path = Path(roles_path) if roles_path else Path(__file__).resolve().parents[2] / "configs" / "roles.yaml"
        self._roles = None

    def role_cap(self, role: str) -> int:
        """Hard input-token cap of `role` from configs/roles.yaml (existing RoleRegistry loader). Unknown role fails closed."""
        if self._roles is None:
            from .roles import RoleRegistry
            self._roles = RoleRegistry.load(self.roles_path)
        if role not in self._roles.roles:
            raise ValueError(f"unknown role {role!r}: no max_input_tokens to enforce")
        return self._roles.roles[role].max_input_tokens

    def compile(self, *, task_id: str, user_input: str,
                system_policy_text: str | None = None,
                relevant_memory: list[PacketItem] | None = None,
                tool_results: list[PacketItem] | None = None,
                previous_output: str | None = None,
                max_tokens: int | None = None,
                relevance_threshold: float | None = None,
                protect_system_policy: bool | None = None,
                role: str | None = None,
                ledger_store=None) -> TaskPacket:
        """Compile the only-needed packet for `task_id`.

        Order: system policy (protected) -> verified memory (ranked by
        relevance) -> user input -> tool results -> previous output reserve.
        Tool results beyond the reserve are spilled over to durable memory
        with a reference pointer rather than inlined.

        With `role`, the cap is that role's `max_input_tokens` (roles.yaml); an explicit
        `max_tokens` may only lower it. The applied cap is on `packet.hard_cap_tokens` and,
        when `ledger_store` is given, is noted for the task's run-ledger row (extra.context_cap_tokens).
        """
        source = "policy" if max_tokens is None else "argument"
        cap = int(max_tokens if max_tokens is not None else
                  self.cfg.get("max_task_packet_tokens", 6000))
        if role is not None:
            rc = self.role_cap(role)
            source = "role+argument" if max_tokens is not None else "role"
            cap = min(rc, cap) if max_tokens is not None else rc
        threshold = float(relevance_threshold if relevance_threshold is not None else
                          self.cfg.get("min_relevance_threshold", 0.30))
        protect = self.cfg.get("protect_system_policy_from_compaction", True)
        if protect_system_policy is not None:
            protect = protect_system_policy

        reserve = int(self.cfg.get("max_uncompressed_tool_result_tokens", 2000))

        packet = TaskPacket(task_id=task_id, hard_cap_tokens=cap, role=role, cap_source=source)
        if ledger_store is not None:
            from .run_ledger import note_context_cap
            note_context_cap(ledger_store, task_id, cap, role)
        used = 0

        def _add(item: PacketItem) -> bool:
            nonlocal used
            if used + item.tokens > cap:
                return False
            packet.items.append(item)
            used += item.tokens
            packet.total_tokens = used
            return True

        # 1. System policy is protected and compiled first (never compacted away).
        if system_policy_text:
            clean = _clean_text(system_policy_text)
            if clean:
                policy_item = PacketItem(
                    id=_item_id("system-policy", clean),
                    source="system-policy",
                    content=clean,
                    tokens=_count_tokens(clean),
                    relevance=1.0,
                    verified=True,
                    timestamp=time.time(),
                )
                _add(policy_item)

        # 2. Verified memory, ranked by relevance descending.
        memory_items = list(relevant_memory or [])
        memory_items.sort(key=lambda it: it.relevance, reverse=True)
        for item in memory_items:
            if item.relevance < threshold:
                packet.dropped_count += 1
                packet.dropped_tokens += item.tokens
                continue
            if not _add(item):
                packet.dropped_count += 1
                packet.dropped_tokens += item.tokens

        # 3. User input (required context).
        clean_input = _clean_text(user_input)
        if clean_input:
            input_item = PacketItem(
                id=_item_id("user-input", clean_input),
                source="user-input",
                content=clean_input,
                tokens=_count_tokens(clean_input),
                relevance=1.0,
                verified=True,
                timestamp=time.time(),
            )
            if not _add(input_item):
                # Cannot fit required user input: fail-closed.
                packet.dropped_count += 1
                packet.dropped_tokens += input_item.tokens
                raise RuntimeError(
                    f"task packet cannot fit required user input "
                    f"({input_item.tokens} tokens) within cap {cap}")

        # 4. Tool results: inline up to reserve, spill the rest to durable memory.
        tool_results = list(tool_results or [])
        tool_inline_budget = reserve
        tool_inline_used = 0
        for item in tool_results:
            clean = _clean_text(item.content)
            if not clean:
                continue
            tokens = _count_tokens(clean)
            if tool_inline_used + tokens <= tool_inline_budget:
                spill_item = PacketItem(
                    id=item.id or _item_id("tool-result", clean),
                    source="tool-result",
                    content=clean,
                    tokens=tokens,
                    relevance=item.relevance,
                    verified=item.verified,
                    timestamp=item.timestamp,
                    metadata=dict(item.metadata),
                )
                if _add(spill_item):
                    tool_inline_used += tokens
                else:
                    packet.spillover_count += 1
                    packet.spillover_tokens += tokens
                    self._spill_to_memory(item)
            else:
                packet.spillover_count += 1
                packet.spillover_tokens += tokens
                self._spill_to_memory(item)

        # 5. Previous output reserve (always attempt; protected remainder).
        if previous_output:
            clean = _clean_text(previous_output)
            if clean:
                tokens = _count_tokens(clean)
                if used + tokens <= cap:
                    _add(PacketItem(
                        id=_item_id("previous-output", clean),
                        source="previous-output",
                        content=clean,
                        tokens=tokens,
                        relevance=0.9,
                        verified=True,
                        timestamp=time.time(),
                    ))
                else:
                    packet.dropped_count += 1
                    packet.dropped_tokens += tokens

        # 6. Final relevance filter pass: drop lowest-relevance items over cap.
        packet.items.sort(key=lambda it: it.relevance)
        while packet.total_tokens > cap and packet.items:
            removed = packet.items.pop(0)
            packet.total_tokens -= removed.tokens
            packet.dropped_count += 1
            packet.dropped_tokens += removed.tokens
        packet.items.sort(key=lambda it: (-it.relevance, it.timestamp))

        return packet

    def _spill_to_memory(self, item: PacketItem) -> None:
        """Persist an oversized tool result to durable verified memory by reference."""
        if self.memory_store is None:
            return
        try:
            self.memory_store.store_verified(
                key=f"spillover:{item.id}",
                value=item.content,
                source=item.source,
                verified=item.verified,
                metadata={"spillover_tokens": item.tokens, **item.metadata},
            )
        except Exception:
            # Spillover failure must not block packet compilation.
            pass

    @staticmethod
    def rank_memory(query: str, candidates: list[PacketItem], top_k: int = 6) -> list[PacketItem]:
        """Simple lexical relevance ranking over candidate memory entries."""
        query_terms = set(re.findall(r"\w+", query.lower()))
        scored = []
        for item in candidates:
            terms = set(re.findall(r"\w+", item.content.lower()))
            if not terms:
                continue
            overlap = len(query_terms & terms) / max(1, len(query_terms | terms))
            scored.append((overlap, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:top_k]]


# ---------------------------------------------------------------- P05 portable task context (versioned dictionary)
# Built by task_context from the canonical task record + typed events/artifacts. Unlike TaskPacketCompiler this path
# applies NO token cap of its own (no legacy 6000-token default) and never whitespace-flattens required text: the
# actual endpoint window and per-operation deadline are enforced by the dispatching caller.
PORTABLE_SCHEMA = "hive-portable-context-v1"
PORTABLE_REQUIRED = ("schema", "task_id", "branch", "project", "requirement_revision", "context_revision", "objective", "scope",
                     "acceptance", "committed_cursor", "event_head", "amendments", "instructions", "evidence", "partial_results",
                     "effects", "next_action", "retrieval", "route", "native_lineage", "cache")


def portable_problems(d: dict) -> list[str]:
    if not isinstance(d, dict): return ["portable context must be a dictionary"]
    bad = [f"missing {k}" for k in PORTABLE_REQUIRED if k not in d]
    if d.get("schema") != PORTABLE_SCHEMA: bad.append(f"schema must be {PORTABLE_SCHEMA}")
    return bad


def _block(title: str, body: str) -> str:
    return f"## {title}\n{body.rstrip()}\n" if body and body.strip() else ""


def render_portable_text(d: dict) -> str:
    """Deterministic text of a portable context. Instruction and amendment text is copied verbatim (whitespace kept)."""
    bad = portable_problems(d)
    if bad: raise ValueError("invalid portable context: " + "; ".join(bad))
    p, sc, ac, rt = d["project"], d["scope"], d["acceptance"], d["route"]
    out = [f"# HIVE portable task context ({d['schema']})",
           f"task {d['task_id']} branch {d['branch']} | requirement r{d['requirement_revision']} | context c{d['context_revision']} | "
           f"committed cursor {d['committed_cursor']} | event head {d['event_head']}",
           f"project {p.get('project_id')} root {p.get('project_root')} | current worktree {p.get('worktree_root')}",
           f"pinned edit/check baseline {sc.get('pinned_base')} (current worktree evidence below is NOT a baseline replacement)", ""]
    out.append(_block("Objective", d["objective"]))
    out.append(_block("Scope", "".join(f"- editable: {f}\n" for f in sc.get("allowed_files") or []) + "".join(f"- constraint: {c}\n" for c in sc.get("constraints") or [])))
    out.append(_block("Acceptance", "".join(f"- check {c.get('name')}: {' '.join(map(str, c.get('argv') or []))}\n" for c in ac.get("checks") or [])
                      + "".join(f"- behavior: {b}\n" for b in ac.get("behavior") or [])))
    am = d["amendments"]
    out.append(_block("Authoritative amendments (current; later revisions win; never summarized)",
                      "".join(f"[r{a['revision']}] by {a.get('by')}:\n{a['note']}\n" for a in am.get("requirement") or [])
                      + "".join(f"[c{a['context_revision']}] {a['kind']} by {a.get('by')}: {a.get('detail')}\n" for a in am.get("context") or [])))
    ins = d["instructions"]
    out.append(_block(f"Current instructions (fingerprint {ins.get('effective_fingerprint')})",
                      "Order is authority, highest first (precedence 0): user, nested (deepest first), root, project, skill. Each rule applies ONLY to the touched paths it lists; "
                      "the same text can apply at different scopes and is listed under each.\n"
                      + "".join(f"- {t}: {' > '.join(o)}\n" for t, o in sorted((ins.get("applicability") or {}).items()))
                      + "".join(f"=== [{e.get('precedence')}] {e.get('kind')} {e.get('origin')} scope {e.get('scope')} applies to {', '.join(e.get('applies_to') or []) or '-'} sha256 {e.get('sha256')}\n"
                                f"{e.get('content') if e.get('content') is not None else '(by reference: ' + str(e.get('ref')) + ')'}\n"
                                for e in ins.get("entries") or [])
                      + "".join(f"!! {x}\n" for x in ins.get("problems") or [])))
    out.append(_block("Current evidence (revalidated against current bytes)",
                      "".join(f"=== {e.get('requested_ref')} -> {e.get('resolved_path')} [{e.get('status')}, {e.get('method')}] sha256 {e.get('sha256')}\n"
                              + (f"{e['content']}\n" if isinstance(e.get("content"), str) else "") for e in d["evidence"])))
    cp = d.get("compaction")
    if cp:
        out.append(_block(f"Summary of immutable prefix through event {cp['through_seq']} (lossy; amendments and instructions above are authoritative)", cp.get("summary_text") or ""))
        out.append(_block("Events after the summary (each exactly once; payloads by digest-bound ref via `hive task context payload TASK --seq N [REF]`)",
                          "".join(f"{e['seq']} {e['event_type']} {e.get('event_id') or ''}{' evidence-only' if e.get('evidence_only') else ''}"
                                  + "".join(f" {k[:-4]} {(e.get('refs') or {})[k]}" for k in ("evidence_ref", "after_ref") if (e.get("refs") or {}).get(k)) + "\n" for e in cp.get("suffix") or [])))
    out.append(_block("Verified partial results", "".join(f"- {r['step']}: {r['summary']}\n" for r in d["partial_results"])))
    out.append(_block("Effects and lineage (original identities)", "".join(
        f"- {e['step']} [{e['state']}] operation {e['operation_id']} invocations {', '.join(e.get('invocations') or []) or '-'}\n" for e in d["effects"].get("steps") or [])
        + "".join(f"- UNRESOLVED {u}\n" for u in d["effects"].get("unresolved") or [])
        + "".join(f"- Body {b.get('invocation_id')} state {b.get('state')} outcome {b.get('outcome')} health {b.get('health')}\n" for b in d["effects"].get("body_handles") or [])
        + "".join(f"- native session {x.get('session_id')} turn {x.get('turn')} ({x.get('provider')}, health {x.get('health')}; not a HIVE Body)\n" for x in d["effects"].get("native_sessions") or [])))
    out.append(_block("Merged branch results", "".join(f"- {m['branch_id']} {m['kind']} {m['result_ref']}{' supersedes ' + m['supersedes'] if m.get('supersedes') else ''}\n" for m in d.get("merges") or [])))
    out.append(_block("Route", f"requested {rt.get('requested')} | selected {rt.get('selected')} | observed {rt.get('observed')}\n"))
    out.append(_block("Native lineage (not portable; continuation does not depend on it)", "".join(f"- {n}\n" for n in d["native_lineage"]) + f"cache: {d['cache']}\n"))
    out.append(_block("Next action", d["next_action"]))
    out.append(_block("Further retrieval", "".join(f"- {x}\n" for x in d["retrieval"])))
    return "\n".join(x for x in out if x is not None)
