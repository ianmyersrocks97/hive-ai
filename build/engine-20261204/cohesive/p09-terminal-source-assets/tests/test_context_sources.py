"""Prompt 05 source worker: pure instruction resolution and current-evidence retrieval.

Every fixture lives under tmp_path; nothing here touches a Store, a model or a network.
"""
import hashlib
import json
import os

import pytest

from hive import context_sources as CS


def w(path, text="", mode="w", **kw):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(text, bytes):
        path.write_bytes(text)
    else:
        with open(path, mode, encoding="utf-8", newline="") as f:  # newline="" keeps exact bytes
            f.write(text)
    return path


def link_dir(target, link):
    """Directory symlink, or a junction (reparse point, no privilege needed) on Windows."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("symlink not permitted here")
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def sha(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode("utf-8")).hexdigest()


def snapshot(root):
    out = {}
    for dirpath, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(dirpath, n)
            st = os.stat(p)
            out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
    return out


def origins(res):
    return [os.path.basename(os.path.dirname(e["origin"][5:])) + "/" + os.path.basename(e["origin"]) if e["origin"].startswith("file:") else e["origin"]
            for e in res["entries"]]


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    w(root / "AGENTS.md", "# root\r\nKeep  trailing spaces  \r\n\r\n")
    w(root / "src" / "a" / "AGENTS.md", "nested a\n")
    w(root / "src" / "a" / "deep" / "AGENTS.md", "deep a\n")
    w(root / "src" / "b" / "x.py", "print('b')\n")
    w(root / "src" / "a" / "deep" / "x.py", "print('a')\n")
    return root


# ------------------------------------------------------------------ instructions

def test_ordering_exact_text_and_sibling_isolation(repo, tmp_path):
    user = tmp_path / "user.md"
    w(user, "﻿user says  hi\r\n")
    res = CS.resolve_instructions(repo, repo, ["src/a/deep/x.py", "src/b/x.py"], user_refs=[str(user)])
    assert res["ok"] and res["status"] == "resolved" and res["errors"] == []
    kinds = [(e["kind"], e["scope"]) for e in res["entries"]]
    assert kinds == [("user", "explicit"), ("nested", "src/a/deep"), ("nested", "src/a"), ("root", ".")]
    assert [e["precedence"] for e in res["entries"]] == [0, 1, 2, 3]
    by_scope = {e["scope"]: e for e in res["entries"]}
    assert by_scope["explicit"]["content"] == "﻿user says  hi\r\n"  # BOM + CRLF + spaces preserved
    assert by_scope["."]["content"] == "# root\r\nKeep  trailing spaces  \r\n\r\n"
    assert by_scope["."]["sha256"] == sha("# root\r\nKeep  trailing spaces  \r\n\r\n")
    assert by_scope["src/a"]["applies_to"] == ["src/a/deep/x.py"]  # sibling b is not covered by a's rule
    assert by_scope["."]["applies_to"] == ["src/a/deep/x.py", "src/b/x.py"]
    assert res["applicability"]["src/b/x.py"] == [by_scope["."]["origin"], by_scope["explicit"]["origin"]] or \
        set(res["applicability"]["src/b/x.py"]) == {by_scope["."]["origin"], by_scope["explicit"]["origin"]}
    assert [o for o in res["applicability"]["src/a/deep/x.py"]][:1] == [by_scope["explicit"]["origin"]]
    json.dumps(res)  # plain data only


def test_fingerprint_invalidates_on_added_removed_changed_nested_and_stays_stable(repo):
    def fp(touched):
        r = CS.resolve_instructions(repo, repo, touched)
        assert r["ok"]
        return r["effective_fingerprint"]

    base = fp(["src/b/x.py"])
    assert base == fp(["src/b/x.py"])  # deterministic
    assert base == fp(["./src/b/x.py", "src/b/x.py"])  # duplicates/normalisation
    absent = [d for d in CS.resolve_instructions(repo, repo, ["src/b/x.py"])["discovery"] if d["directory"] == "src/b"]
    assert {d["state"] for d in absent} == {"absent"} and len(absent) == len(CS.INSTRUCTION_NAMES)
    # unrelated sibling rule on a directory that is not on the touched chain: no change
    w(repo / "src" / "a" / "other" / "AGENTS.md", "unrelated\n")
    assert fp(["src/b/x.py"]) == base
    # adding a previously absent nested file invalidates
    w(repo / "src" / "b" / "AGENTS.md", "b rule\n")
    added = fp(["src/b/x.py"])
    assert added != base
    w(repo / "src" / "b" / "AGENTS.md", "b rule changed\n")
    changed = fp(["src/b/x.py"])
    assert changed not in (base, added)
    (repo / "src" / "b" / "AGENTS.md").unlink()
    assert fp(["src/b/x.py"]) == base  # deleting restores the earlier state
    # a different second instruction name also counts
    w(repo / "src" / "b" / "CLAUDE.md", "claude rule\n")
    assert fp(["src/b/x.py"]) != base
    # touched set is part of the fingerprint
    assert fp(["src/b/x.py", "src/a/deep/x.py"]) != fp(["src/b/x.py"])


def test_new_directory_instruction_is_seen_when_the_target_directory_did_not_exist(repo):
    before = CS.resolve_instructions(repo, repo, ["src/new/pkg/mod.py"])
    states = {d["path"]: d["state"] for d in before["discovery"]}
    assert states["src/new/pkg/AGENTS.md"] == "absent" and states["src/new/AGENTS.md"] == "absent"
    w(repo / "src" / "new" / "AGENTS.md", "new dir\n")
    after = CS.resolve_instructions(repo, repo, ["src/new/pkg/mod.py"])
    assert after["effective_fingerprint"] != before["effective_fingerprint"]
    assert any(e["scope"] == "src/new" for e in after["entries"])


def test_two_roots_with_same_content_have_separate_fingerprints_and_never_read_each_other(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for r in (a, b):
        w(r / "AGENTS.md", "same\n")
        w(r / "pkg" / "AGENTS.md", "same pkg\n")
    ra = CS.resolve_instructions(a, a, ["pkg/f.py"])
    rb = CS.resolve_instructions(b, b, ["pkg/f.py"])
    assert ra["effective_fingerprint"] != rb["effective_fingerprint"]
    w(b / "pkg" / "AGENTS.md", "b only\n")
    assert CS.resolve_instructions(a, a, ["pkg/f.py"])["effective_fingerprint"] == ra["effective_fingerprint"]
    assert all(str(b).replace("\\", "/") not in e["origin"] for e in ra["entries"])


def test_unreadable_or_unusable_required_rules_refuse_instead_of_looking_absent(repo, tmp_path):
    # directory named like an instruction file
    (repo / "src" / "b" / "AGENTS.md").mkdir()
    r = CS.resolve_instructions(repo, repo, ["src/b/x.py"])
    assert r["status"] == "refused" and not r["ok"] and r["effective_fingerprint"] is None
    assert {e["kind"] for e in r["errors"]} == {"not_file"}
    (repo / "src" / "b" / "AGENTS.md").rmdir()
    # invalid UTF-8
    w(repo / "src" / "b" / "AGENTS.md", b"\xff\xfe\x00bad")
    r = CS.resolve_instructions(repo, repo, ["src/b/x.py"])
    assert r["status"] == "refused" and r["errors"][0]["kind"] == "undecodable"
    assert [d["state"] for d in r["discovery"] if d["path"] == "src/b/AGENTS.md"] == ["undecodable"]
    (repo / "src" / "b" / "AGENTS.md").unlink()
    # missing explicit user ref, unreadable explicit skill ref, bad shape
    r = CS.resolve_instructions(repo, repo, [], user_refs=[str(tmp_path / "nope.md")], skill_refs=[{"scope": "x"}])
    assert r["status"] == "refused" and {e["kind"] for e in r["errors"]} == {"missing", "invalid"}
    assert r["effective_fingerprint"] is None


def test_explicit_refs_outside_root_only_for_user_and_skill_project_ref_must_stay_inside(repo, tmp_path):
    foreign = tmp_path / "foreign"
    w(foreign / "user.md", "user rule\n")
    w(foreign / "skills" / "tidy" / "SKILL.md", "skill rule\n")
    w(foreign / "project.md", "foreign project rule\n")
    w(repo / "docs" / "policy.md", "policy\n")
    r = CS.resolve_instructions(repo, repo, ["src/b/x.py"], user_refs=[foreign / "user.md"],
                                skill_refs=[str(foreign / "skills" / "tidy")],
                                project_refs=["docs/policy.md"])
    assert r["ok"], r["errors"]
    assert [e["kind"] for e in r["entries"]] == ["user", "root", "project", "skill"]
    assert [e["content"] for e in r["entries"]] == ["user rule\n", "# root\r\nKeep  trailing spaces  \r\n\r\n", "policy\n", "skill rule\n"]
    bad = CS.resolve_instructions(repo, repo, [], project_refs=[str(foreign / "project.md")])
    assert bad["status"] == "refused" and bad["errors"][0]["kind"] == "outside_root"
    bad = CS.resolve_instructions(repo, repo, [], project_refs=["../foreign/project.md"])
    assert bad["errors"][0]["kind"] == "traversal"


def test_inline_content_ref_and_user_authority_and_dedupe_keep_aliases(repo, tmp_path):
    same = "# root\r\nKeep  trailing spaces  \r\n\r\n"
    copy = w(tmp_path / "copy.md", same)
    r = CS.resolve_instructions(repo, repo, ["src/b/x.py"],
                                user_refs=[{"content": "Answer in French.", "scope": "session"}, str(copy)],
                                project_refs=[{"path": "AGENTS.md"}])
    assert r["ok"]
    first = r["entries"][0]
    assert (first["kind"], first["source"], first["scope"], first["content"]) == ("user", "inline", "session", "Answer in French.")
    assert first["origin"].startswith("inline:")
    # identical bytes kept once at the highest authority (the user copy); the repo file and project ref are aliases
    dup = [e for e in r["entries"] if e["sha256"] == sha(same)]
    assert len(dup) == 1 and dup[0]["kind"] == "user" and dup[0]["precedence"] == 1
    alias_origins = {a["origin"] for a in dup[0]["aliases"]}
    assert any(o.endswith("/proj/AGENTS.md") for o in alias_origins) and len(dup[0]["aliases"]) == 2
    # alias origins are part of the fingerprint: dropping the project ref changes it
    r2 = CS.resolve_instructions(repo, repo, ["src/b/x.py"],
                                 user_refs=[{"content": "Answer in French.", "scope": "session"}, str(copy)])
    assert r2["effective_fingerprint"] != r["effective_fingerprint"]


def test_same_instruction_in_two_names_dedupes(repo):
    w(repo / "CLAUDE.md", (repo / "AGENTS.md").read_bytes())
    r = CS.resolve_instructions(repo, repo, ["src/b/x.py"])
    assert [e["scope"] for e in r["entries"]] == ["."]
    assert [a["origin"].endswith("CLAUDE.md") for a in r["entries"][0]["aliases"]] == [True]


def test_touched_paths_cannot_leave_the_worktree(repo, tmp_path):
    w(tmp_path / "other" / "AGENTS.md", "foreign\n")
    for bad in ("../other/f.py", str(tmp_path / "other" / "f.py")):
        r = CS.resolve_instructions(repo, repo, [bad])
        assert r["status"] == "refused" and r["errors"][0]["kind"] in ("traversal", "outside_root")
        assert r["effective_fingerprint"] is None
        assert all("foreign" not in (e["content"] or "") for e in r["entries"])


def test_link_out_of_the_root_is_refused_not_followed(repo, tmp_path):
    foreign = tmp_path / "foreign"
    w(foreign / "AGENTS.md", "foreign rule\n")
    w(foreign / "f.py", "x\n")
    link_dir(foreign, repo / "src" / "link")
    r = CS.resolve_instructions(repo, repo, ["src/link/f.py"])
    assert r["status"] == "refused" and r["errors"][0]["kind"] == "outside_root"
    assert all("foreign rule" not in (e["content"] or "") for e in r["entries"])


def test_instruction_file_linked_to_a_foreign_file_is_refused_as_unsafe(repo, tmp_path):
    w(tmp_path / "foreign" / "AGENTS.md", "foreign rule\n")
    try:
        os.symlink(tmp_path / "foreign" / "AGENTS.md", repo / "src" / "b" / "AGENTS.md")
    except (OSError, NotImplementedError):
        pytest.skip("file symlink not permitted here")
    r = CS.resolve_instructions(repo, repo, ["src/b/x.py"])
    assert r["status"] == "refused" and r["errors"][0]["kind"] == "unsafe"


def test_file_link_inside_the_root_is_allowed_and_dedupes(repo):
    try:
        os.symlink(repo / "AGENTS.md", repo / "CLAUDE.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlink not permitted here")
    r = CS.resolve_instructions(repo, repo, ["src/b/x.py"])
    assert r["ok"] and len(r["entries"]) == 1 and r["entries"][0]["origin"].endswith("/proj/AGENTS.md")
    assert [a["origin"].endswith("/proj/AGENTS.md") for a in r["entries"][0]["aliases"]] == [True]


def test_worktree_inside_project_inherits_ancestor_rules_and_roots_are_reported(tmp_path):
    proj = tmp_path / "mono"
    w(proj / "AGENTS.md", "mono root\n")
    w(proj / "pkg" / "AGENTS.md", "pkg rule\n")
    w(proj / "pkg" / "app" / "AGENTS.md", "app rule\n")
    w(proj / "pkg" / "app" / "m.py", "")
    w(proj / "pkg" / "sibling" / "AGENTS.md", "sibling rule\n")
    r = CS.resolve_instructions(proj, proj / "pkg" / "app", ["m.py"])
    assert r["ok"] and r["roots"]["worktree_in_project"] is True
    assert [(e["kind"], e["scope"]) for e in r["entries"]] == [("nested", "pkg/app"), ("nested", "pkg"), ("root", ".")]
    assert all(e["applies_to"] == ["m.py"] for e in r["entries"])
    assert "sibling" not in json.dumps(r["entries"])
    # a separate git-worktree style checkout outside the project root is its own anchor
    other = tmp_path / "wt"
    w(other / "AGENTS.md", "wt rule\n")
    r2 = CS.resolve_instructions(proj, other, ["f.py"])
    assert r2["roots"]["worktree_in_project"] is False and [e["content"] for e in r2["entries"]] == ["wt rule\n"]
    assert r2["roots"]["anchor"] == r2["roots"]["worktree_root"]["real"]


def test_no_touched_paths_still_reports_root_rules_and_bad_roots_raise(repo, tmp_path):
    r = CS.resolve_instructions(repo, repo, [])
    assert r["ok"] and r["entries"][0]["applies_to"] == ["."] and r["touched_paths"] == []
    with pytest.raises(CS.ContextSourceError):
        CS.resolve_instructions(tmp_path / "missing", repo, [])
    with pytest.raises(CS.ContextSourceError):
        CS.resolve_instructions(repo, repo / "AGENTS.md", [])


def test_nested_duplicate_of_root_text_does_not_lend_its_precedence_to_a_sibling(tmp_path):
    proj = tmp_path / "p"
    root_text = "root rule\n"
    w(proj / "AGENTS.md", root_text)
    w(proj / "a" / "AGENTS.md", root_text)  # same text as the root, nested under a only
    w(proj / "b" / "AGENTS.md", "b override\n")
    r = CS.resolve_instructions(proj, proj, ["a/x", "b/x"])
    assert r["ok"]
    by_origin = {e["origin"].rsplit("/", 2)[-2]: e for e in r["entries"]}
    assert set(by_origin) == {"a", "b", "p"}  # the root copy still wins b/x, so it stays an entry
    assert by_origin["a"]["applies_to"] == ["a/x"] and by_origin["b"]["applies_to"] == ["b/x"]
    assert by_origin["p"]["applies_to"] == ["b/x"]
    app = {t: [o.rsplit("/", 2)[-2] for o in v] for t, v in r["applicability"].items()}
    assert app == {"a/x": ["a"], "b/x": ["b", "p"]}  # b's override stays above the root rule, a's copy never reaches b
    assert [a["origin"].rsplit("/", 2)[-2] for a in by_origin["a"]["aliases"]] == ["p"]  # a/x's root copy is shadowed, not lost
    # a copy that wins no path at all is only an alias
    r = CS.resolve_instructions(proj, proj, ["a/x"])
    assert [e["scope"] for e in r["entries"]] == ["a"] and len(r["entries"][0]["aliases"]) == 1


def test_project_ref_is_worktree_relative_and_stays_inside_project_or_worktree(tmp_path):
    proj = tmp_path / "repo"
    w(proj / "hive" / "context_sources.md", "project-level (must NOT be picked)\n")
    w(proj / "src" / "hive" / "context_sources.md", "worktree-level\n")
    w(proj / "top.md", "top\n")
    wt = proj / "src"
    r = CS.resolve_instructions(proj, wt, [], project_refs=["hive/context_sources.md"])
    assert r["ok"] and [e["content"] for e in r["entries"]] == ["worktree-level\n"]
    # a relative ref cannot reach the project root above the worktree
    assert CS.resolve_instructions(proj, wt, [], project_refs=["top.md"])["errors"][0]["kind"] == "missing"
    # an absolute ref inside the project root is allowed; outside both roots is refused
    r = CS.resolve_instructions(proj, wt, [], project_refs=[str(proj / "top.md")])
    assert r["ok"] and r["entries"][0]["content"] == "top\n"
    w(tmp_path / "other" / "x.md", "foreign\n")
    bad = CS.resolve_instructions(proj, wt, [], project_refs=[str(tmp_path / "other" / "x.md")])
    assert bad["errors"][0]["kind"] == "outside_root" and bad["effective_fingerprint"] is None


# --------------------------------------------------------------------- retrieval

@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "work"
    w(root / "src" / "alpha.py", "def handler():\n    return 'Widget flow'\n")
    w(root / "src" / "beta.py", "# unrelated\n")
    w(root / "docs" / "notes.md", "widget flow notes\nsecond widget line\n")
    w(root / "secret" / "widget.txt", "widget flow secret\n")
    w(root / "empty.txt", "")
    w(root / "bin.dat", b"\x00\x01widget flow")
    w(root / ".git" / "HEAD", "widget flow ref\n")
    return root


def entry(res, ref):
    return next(e for e in res["entries"] if e["requested_ref"] == ref)


def test_exact_ref_current_with_matching_hint_and_content_exact(tree):
    data = (tree / "src" / "alpha.py").read_bytes()
    res = CS.retrieve_current(tree, exact_refs=[{"path": "src/alpha.py", "sha256": sha(data), "bytes": len(data)}])
    e = res["entries"][0]
    assert res["status"] == "ok" and res["ok"] and res["unresolved"] == []
    assert (e["status"], e["method"], e["revalidated"], e["hint_match"]) == ("current", "exact", True, True)
    assert e["sha256"] == sha(data) and e["bytes"] == len(data) and e["content"] == data.decode()
    assert e["origin_id"].startswith("file:") and e["resolved_path"].endswith("/work/src/alpha.py")
    assert res["stats"]["files_read"] == 1 and res["stats"]["bytes_read"] == len(data)
    json.dumps(res)


def test_changed_source_is_refreshed_from_current_bytes_with_no_false_current_claim(tree):
    old = sha("def handler():\n    return 'old'\n")
    res = CS.retrieve_current(tree, exact_refs=[{"path": "src/alpha.py", "sha256": old}])
    e = res["entries"][0]
    assert e["status"] == "refreshed" and e["hint_match"] is False and e["expected_sha256"] == old
    assert e["sha256"] == sha((tree / "src" / "alpha.py").read_bytes()) != old
    assert "Widget flow" in e["content"] and "old" not in e["content"]


def test_dirty_rename_found_by_hash_and_rename_plus_edit_is_explicitly_missing(tree):
    original = (tree / "src" / "beta.py").read_bytes()
    os.replace(tree / "src" / "beta.py", tree / "src" / "gamma.py")
    res = CS.retrieve_current(tree, indexed_candidates=[{"path": "src/beta.py", "sha256": sha(original)}])
    e = res["entries"][0]
    assert (e["status"], e["method"], e["moved_from"], e["rel_path"]) == ("renamed", "index", "src/beta.py", "src/gamma.py")
    assert e["sha256"] == sha(original) and e["content"] == original.decode()
    # renamed AND edited: the old hash is nowhere; say missing, offer same-name candidates only
    w(tree / "src" / "gamma.py", "# edited\n")
    os.replace(tree / "src" / "gamma.py", tree / "docs" / "beta.py")
    res = CS.retrieve_current(tree, indexed_candidates=[{"path": "src/beta.py", "sha256": sha(original)}])
    e = res["entries"][0]
    assert e["status"] == "missing" and e["sha256"] is None and e["content"] is None
    assert e["same_name_paths"] == ["docs/beta.py"] and e["same_content_paths"] == []
    assert res["status"] == "partial" and [u["status"] for u in res["unresolved"]] == ["missing"]


def test_two_identical_files_make_a_rename_ambiguous_not_guessed(tree):
    data = (tree / "src" / "beta.py").read_bytes()
    w(tree / "one" / "b.py", data)
    w(tree / "two" / "b.py", data)
    (tree / "src" / "beta.py").unlink()
    res = CS.retrieve_current(tree, exact_refs=[{"path": "src/beta.py", "sha256": sha(data)}])
    e = res["entries"][0]
    assert e["status"] == "missing" and e["same_content_paths"] == ["one/b.py", "two/b.py"] and e["content"] is None


def test_stale_index_falls_back_to_lexical_and_aliases_are_merged(tree):
    res = CS.retrieve_current(
        tree, exact_refs=["src/alpha.py"], query="widget flow",
        indexed_candidates=[{"path": "src/alpha.py", "sha256": sha("stale"), "origin_id": "memory:abc"},
                            {"path": "src/removed.py", "sha256": sha("gone")}],
        allowed_paths=["src", "docs", "empty.txt"])
    methods = [(e["rel_path"] or e["requested_ref"], e["method"], e["status"]) for e in res["entries"]]
    assert methods == [("src/alpha.py", "exact", "current"), ("src/removed.py", "index", "missing"),
                       ("docs/notes.md", "lexical", "current")]
    first = res["entries"][0]
    # the stale index hint and the lexical hit resolve to the same current file: one entry, aliases kept
    assert [(a["method"], a["origin_id"]) for a in first["aliases"]] == [("index", "memory:abc"), ("lexical", first["origin_id"])]
    assert first["origin_id"].startswith("file:")
    assert res["stats"]["duplicates_merged"] == 2 and res["stats"]["lexical_hits"] == 2
    lexical = entry(res, "docs/notes.md")
    assert lexical["match_lines"] == [1, 2] and lexical["query"] == "widget flow"


def test_lexical_respects_allowed_paths_binary_git_and_requires_every_term(tree):
    res = CS.retrieve_current(tree, query="widget flow")
    paths = [e["rel_path"] for e in res["entries"]]
    assert "secret/widget.txt" in paths and "docs/notes.md" in paths
    assert "bin.dat" not in paths and not any(p.startswith(".git") for p in paths)
    assert res["stats"]["skipped_binary"] == 1 and res["status"] == "ok"
    narrowed = CS.retrieve_current(tree, query="widget flow", allowed_paths=["src", "docs/*.md"])
    assert [e["rel_path"] for e in narrowed["entries"]] == ["src/alpha.py", "docs/notes.md"] or \
        sorted(e["rel_path"] for e in narrowed["entries"]) == ["docs/notes.md", "src/alpha.py"]
    assert not any("secret" in e["rel_path"] for e in narrowed["entries"])
    none = CS.retrieve_current(tree, query="widget zebra", allowed_paths=["src"])
    assert none["entries"] == [] and none["status"] == "ok" and none["ok"] and none["stats"]["lexical_hits"] == 0


def test_empty_result_empty_file_missing_error_and_refused_are_all_distinct(tree, tmp_path):
    w(tmp_path / "outside.txt", "x\n")
    res = CS.retrieve_current(tree, exact_refs=["empty.txt", "nope.txt", "src", "../outside.txt",
                                                str(tmp_path / "outside.txt"), "secret/widget.txt"],
                              allowed_paths=["empty.txt", "nope.txt", "src"])
    st = {e["requested_ref"]: (e["status"], e.get("error_kind")) for e in res["entries"]}
    assert st["empty.txt"] == ("current", None)
    assert entry(res, "empty.txt")["content"] == "" and entry(res, "empty.txt")["bytes"] == 0 and entry(res, "empty.txt")["sha256"] == sha(b"")
    assert st["nope.txt"][0] == "missing"
    assert st["src"][0] == "error"
    assert st["../outside.txt"] == ("refused", "traversal")
    assert st[str(tmp_path / "outside.txt")] == ("refused", "outside_root")
    assert st["secret/widget.txt"] == ("refused", "not_allowed")
    assert res["status"] == "partial" and not res["ok"]
    assert sorted(u["status"] for u in res["unresolved"]) == ["error", "missing", "refused", "refused", "refused"]
    empty = CS.retrieve_current(tree)
    assert empty["entries"] == [] and empty["unresolved"] == [] and empty["status"] == "ok"


def test_binary_exact_ref_returns_hash_without_text(tree):
    e = CS.retrieve_current(tree, exact_refs=["bin.dat"])["entries"][0]
    assert e["status"] == "current" and e["content"] is None and e["content_encoding"] == "binary"
    assert e["sha256"] == sha((tree / "bin.dat").read_bytes())


def test_links_cannot_reach_foreign_roots_and_are_not_walked(tree, tmp_path):
    foreign = tmp_path / "foreign"
    w(foreign / "stolen.md", "widget flow stolen\n")
    link_dir(foreign, tree / "docs" / "ext")
    res = CS.retrieve_current(tree, exact_refs=["docs/ext/stolen.md"], query="widget flow stolen")
    assert entry(res, "docs/ext/stolen.md")["status"] == "refused"
    assert not any("stolen" in (e["content"] or "") for e in res["entries"])
    assert res["stats"]["skipped_links"] >= 1


def test_invalid_arguments_refuse_without_searching_a_wider_tree(tree, tmp_path):
    res = CS.retrieve_current(tree, query="widget", allowed_paths=["../work", str(tmp_path)])
    assert res["status"] == "refused" and res["entries"] == [] and {e["kind"] for e in res["errors"]} == {"traversal", "outside_root"}
    bad = CS.retrieve_current(tree, exact_refs=[{"path": "src/alpha.py", "sha256": "zz"}, 7])
    assert [e["status"] for e in bad["entries"]] == ["refused", "refused"]
    with pytest.raises(CS.ContextSourceError):
        CS.retrieve_current(tree / "src" / "alpha.py")


def test_repeated_retrieval_is_measured_and_cached_within_one_call(tree):
    res = CS.retrieve_current(tree, exact_refs=["src/alpha.py", "src\\alpha.py"],
                              indexed_candidates=["src/alpha.py"])
    assert len(res["entries"]) == 1 and len(res["entries"][0]["aliases"]) == 2
    s = res["stats"]
    assert s["files_read"] == 1 and s["cache_hits"] == 2 and s["exact_refs"] == 2 and s["indexed_candidates"] == 1
    assert s["revalidated"] == 3 and s["duplicates_merged"] == 2


def test_apis_are_read_only_and_never_use_the_store(repo, tree):
    before_repo, before_tree = snapshot(repo), snapshot(tree)
    CS.resolve_instructions(repo, repo, ["src/b/x.py", "src/new/q.py"], user_refs=[{"content": "x"}])
    CS.retrieve_current(tree, exact_refs=["src/alpha.py", {"path": "gone", "sha256": sha("z")}], query="widget",
                        indexed_candidates=["docs/notes.md"])
    assert snapshot(repo) == before_repo and snapshot(tree) == before_tree
    assert not hasattr(CS, "Store") and "storage" not in vars(CS)
