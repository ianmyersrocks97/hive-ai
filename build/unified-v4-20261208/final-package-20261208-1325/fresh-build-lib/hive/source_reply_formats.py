"""Opt-in line-addressed edit reply format for small base-only models (contract `reply_format: "line_edit_v1"`).

Why: the first real Qwen3-0.6B source job (sj-2eb15f915929) answered all three attempts with an invalid JSON array whose find/replace strings carried unescaped quotes and a copied
`   34| ` line-number prefix. A small model should not have to escape JSON or copy an anchor. This format asks for a header naming the file and the displayed inclusive line range, then
the raw replacement lines:

    @@ <allowed file> <first shown line>-<last shown line>
    <replacement lines, written as the file should read, without line numbers>

Nothing here applies anything. `decode_reply` converts valid blocks into the EXISTING edit shape ({file, find, replace}); `source_workflow._plan_edits` then applies every guard it already has
(allowlist, traversal/symlink, exactly-once find, max edits, syntax, CRLF) unchanged. The decoder only adds the checks a line address needs: the file and the whole range must lie inside ONE
region the packet actually showed, the lines the model saw must still equal the current file (stale guard), ranges must not overlap, a copied number prefix is stripped only when every
line carries the next expected shown number. A reply in any other shape (the three recorded JSON replies included) is rejected, never reinterpreted. Default JSON replies are untouched:
only a contract that opts in, and only for an approved base-only backend, reaches this module.
"""
from __future__ import annotations

import re

FORMAT = "line_edit_v1"
SYSTEM = ("You edit source code. Reply with edit blocks and nothing else. Each block is one header line, then the new text for those lines:\n"
          "@@ <allowed file> <first line>-<last line>\n"
          "<replacement lines, written exactly as the file should read, without line numbers>\n"
          "The header names the file and the inclusive range of displayed line numbers that your lines replace. Use only line numbers that are shown in the source below, and keep a range "
          "inside one shown section. Write one block per change; ranges must not overlap. Keep replacements syntactically valid and preserve indentation. Edit only the allowed files. "
          "Make the smallest change that meets the objective.")
DIAG_KIND = "MODEL_REPLY_FORMAT"
_HEADER = re.compile(r"^@@ (\S+) (\d+)-(\d+)[ \t]*$")
_SHOWN = re.compile(r"^=== (.+?) \(lines (\d+)-(\d+) of (\d+);")
_NUM = re.compile(r"^\s*(\d+)\|\s?")   # the same prefix shape source_workflow._NUM strips


class ReplyFormatError(ValueError):
    """The reply is not a valid line-edit reply. `.code` is a stable slug; the message holds only integers and codes, never text taken from the reply."""
    def __init__(self, code, message): super().__init__(message); self.code = code


def active(c):
    return isinstance(c, dict) and c.get("reply_format") == FORMAT


def contract_problems(c, base_only):
    """Contract-level refusals (empty = fine or not opted in). `base_only` = the contract backend declares adapter_scope=base_only_baseline."""
    if not isinstance(c, dict) or c.get("reply_format") is None: return []
    bad = []
    if c["reply_format"] != FORMAT: bad.append(f"reply_format must be {FORMAT!r}")
    if not base_only: bad.append(f"reply_format {FORMAT} is bound to an approved base-only backend (set backend to a base_only_baseline backend)")
    if c.get("harness"): bad.append("reply_format is for the local model gateway, not a native harness")
    if c.get("resident_context"): bad.append("reply_format is not combined with resident_context")
    return bad


def system_prompt(): return SYSTEM


def restatement(diag):
    """The packet's diagnostic text after a format rejection: one neutral restatement of the layout, never the rejected reply."""
    return (f"REPLY FORMAT (attempt {diag.get('attempt')}): the last reply was not read as edit blocks ({diag.get('summary')}). "
            "Reply again with only edit blocks in this layout, one block per change:\n@@ <allowed file> <first shown line>-<last shown line>\n<replacement lines, without line numbers>\n")


def _shown(packet):
    """{file: [region]} parsed from the exact user message the model saw, keeping only sections the packet's own region list names. region = {start, end, n, lines{no: text}}."""
    user = next((m["content"] for m in reversed(packet["messages"]) if m.get("role") == "user"), "")
    want = {(r["file"], int(r["start"]), int(r["end"])) for r in packet.get("regions") or []}
    out, cur = {}, None
    for ln in user.split("\n"):
        m = _SHOWN.match(ln)
        if m:
            key = (m[1], int(m[2]), int(m[3]))
            cur = {"start": key[1], "end": key[2], "n": int(m[4]), "lines": {}} if key in want else None
            if cur is not None: out.setdefault(key[0], []).append(cur)
        elif cur is not None and len(ln) >= 7 and ln[:5].strip().isdigit() and ln[5:7] == "| ": cur["lines"][int(ln[:5])] = ln[7:]
    for regions in out.values():   # a section whose rows are not exactly its stated range was not shown reliably
        regions[:] = [r for r in regions if sorted(r["lines"]) == list(range(r["start"], r["end"] + 1))]
    return out


def _blocks(content):
    text = (content or "").replace("\r\n", "\n").strip("\n")
    lines = text.split("\n") if text.strip() else []
    if lines and lines[0].lstrip().startswith("```"):   # one balanced fence pair is layout, not content; an unbalanced one is rejected
        if len(lines) < 3 or lines[-1].strip() != "```": raise ReplyFormatError("fence", "the code fence is not closed")
        lines = lines[1:-1]
    if not lines: raise ReplyFormatError("no_edit_blocks", "the reply held no edit blocks")
    blocks, cur = [], None
    for ln in lines:
        m = _HEADER.match(ln)
        if m:
            cur = {"file": m[1].replace("\\", "/"), "start": int(m[2]), "end": int(m[3]), "lines": []}; blocks.append(cur)
        elif ln.startswith("@@"): raise ReplyFormatError("bad_header", "a header line is not '@@ <file> <first>-<last>'")
        elif cur is None: raise ReplyFormatError("text_before_header", "the reply does not begin with an edit header")
        else: cur["lines"].append(ln)
    return blocks


def _replacement(b):
    """The block's raw lines; a copied `NN| ` prefix is stripped only when EVERY non-blank line carries it with the next displayed number counted from the block's first line."""
    rows = b["lines"]
    numbered = [bool(_NUM.match(x)) for x in rows]
    if not any(numbered): return list(rows)
    out = []
    for i, x in enumerate(rows):
        m = _NUM.match(x)
        if not m and x.strip(): raise ReplyFormatError("numbered_prefix", f"only some replacement lines of the block at {b['start']}-{b['end']} carry a line-number prefix")
        if m and int(m[1]) != b["start"] + i: raise ReplyFormatError("numbered_prefix", f"a copied line number in the block at {b['start']}-{b['end']} is not the next displayed number")
        out.append(_NUM.sub("", x, count=1) if m else x)
    return out


def _looks_numbered(text):
    ls = [x for x in text.split("\n") if x.strip()]
    return bool(ls) and all(_NUM.match(x) for x in ls)


def decode(content, packet, read_file, max_edits=8):
    """-> [{file, find, replace}] in the existing edit shape, or raises ReplyFormatError. `packet` is the stored source_packet artifact (messages + regions); `read_file(rel)` returns the
    CURRENT text of a region file (only files the packet showed are ever read)."""
    blocks = _blocks(content)
    if len(blocks) > max_edits: raise ReplyFormatError("too_many_edits", f"{len(blocks)} blocks exceed the {max_edits}-edit limit")
    shown, cache, spans, edits = _shown(packet), {}, {}, []
    for b in blocks:
        f, a, z = b["file"], b["start"], b["end"]
        if f not in shown: raise ReplyFormatError("unshown_file", "a header names a file the packet did not show")
        if not 1 <= a <= z: raise ReplyFormatError("bad_range", f"the range {a}-{z} is not a valid first-last pair")
        region = next((r for r in shown[f] if r["start"] <= a and z <= r["end"]), None)
        if region is None: raise ReplyFormatError("out_of_region", f"the range {a}-{z} is not inside one shown section")
        if any(not (z < s or a > e) for s, e in spans.get(f, [])): raise ReplyFormatError("overlap", f"the range {a}-{z} overlaps another block")
        spans.setdefault(f, []).append((a, z))
        if f not in cache:
            try: cache[f] = read_file(f).replace("\r\n", "\n").replace("\r", "\n").splitlines()
            except (OSError, UnicodeError): raise ReplyFormatError("stale", "a shown file can no longer be read") from None
        cur = cache[f]
        if len(cur) != region["n"] or any(cur[i - 1] != region["lines"][i] for i in range(a, z + 1)): raise ReplyFormatError("stale", f"the lines {a}-{z} no longer match what was shown")
        rep = _replacement(b)
        if not rep: raise ReplyFormatError("empty_replacement", f"the block at {a}-{z} has no replacement lines")
        find, replace = "\n".join(cur[a - 1:z]), "\n".join(rep)
        if _looks_numbered(find) or _looks_numbered(replace): raise ReplyFormatError("numbered_content", f"the block at {a}-{z} would be read as numbered text by the existing plan")
        edits.append({"file": f, "find": find, "replace": replace})
    return edits


def decode_reply(content, packet, read_file, max_edits=8, finish=None):
    """-> (edits, None) or (None, {"code", "summary"}). The summary is safe to put in the next packet (no reply text). A reply cut off at the output limit (finish == "length") is never
    decoded: a half-written last block must not become an edit."""
    try:
        if finish == "length": raise ReplyFormatError("cut_off", "the reply was cut off at the output limit")
        return decode(content, packet, read_file, max_edits), None
    except ReplyFormatError as e: return None, {"code": e.code, "summary": f"{e.code}: {e}"}
