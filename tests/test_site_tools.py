import json
import zipfile
from pathlib import Path

from hive import site_tools


def _packet(tmp_path, root, action, artifact_name):
    output = tmp_path / "attempt-output"
    output.mkdir(exist_ok=True)
    return {"goal": "inspect a public site", "input": str(root.resolve()), "args": {},
            "action": action, "expected": "verified local artifact", "artifact": str(output / artifact_name),
            "prior_artifacts": [], "last_observation": None, "previous_attempt": None,
            "attempt": 1, "remaining_attempts": 1}


def _site(tmp_path):
    root = tmp_path / "public"
    root.mkdir()
    return root


def test_styles_recovers_css_url_coverage_and_page_action_is_incomplete(tmp_path):
    root = _site(tmp_path)
    (root / "index.html").write_text('<link rel="stylesheet" href="css/site.css">', encoding="utf-8")
    (root / "css").mkdir()
    (root / "css/site.css").write_text(".hero { background: url(../img/hero.webp?v=4#top) }", encoding="utf-8")
    (root / "img").mkdir()
    (root / "img/hero.webp").write_bytes(b"img")

    page = _packet(tmp_path, root, "page", "audit.md")
    assert site_tools.execute("site.audit", page)
    page_result = site_tools.observe("site.audit", page)
    assert page_result["ok"] is False
    assert "CSS url() coverage" in page_result["discrepancy"]

    styles = _packet(tmp_path, root, "styles", "audit.md")
    assert site_tools.execute("site.audit", styles)
    result = site_tools.observe("site.audit", styles)
    assert result["ok"] is True
    assert result["facts"]["coverage"]["css_files_examined"] == ["css/site.css"]
    assert any(row["path"] == "img/hero.webp" and row["status"] == "present"
               for row in result["facts"]["references"])


def test_missing_asset_is_reported_and_accurately_accepted(tmp_path):
    root = _site(tmp_path)
    (root / "index.html").write_text('<script src="missing/app.js?x=1"></script>', encoding="utf-8")
    packet = _packet(tmp_path, root, "styles", "audit.md")
    assert site_tools.execute("site.audit", packet)
    result = site_tools.observe("site.audit", packet)
    assert result["ok"] is True
    assert result["facts"]["references"] == [
        {"reference": "missing/app.js?x=1", "source": "html", "path": "missing/app.js", "status": "missing"}
    ]


def test_audit_rejects_tampered_report_and_sidecar(tmp_path):
    root = _site(tmp_path)
    (root / "index.html").write_text("<img src='a.png'>", encoding="utf-8")
    (root / "a.png").write_bytes(b"a")
    packet = _packet(tmp_path, root, "styles", "audit.md")
    site_tools.execute("site.audit", packet)
    report = Path(packet["artifact"])
    report.write_text(report.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
    assert "changed" in site_tools.observe("site.audit", packet)["discrepancy"]
    report.write_text(site_tools._render_audit(site_tools._audit_facts(root, "styles")), encoding="utf-8")
    sidecar = report.with_name("audit.json")
    data = json.loads(sidecar.read_text(encoding="utf-8"))
    data["references"] = []
    sidecar.write_text(json.dumps(data), encoding="utf-8")
    assert "sidecar differs" in site_tools.observe("site.audit", packet)["discrepancy"]


def test_preview_exact_paths_bytes_extensions_and_hidden_exclusion(tmp_path):
    root = _site(tmp_path)
    (root / "index.html").write_bytes(b"index")
    (root / "main.mjs").write_bytes(b"module")
    (root / "data.xml").write_bytes(b"xml")
    (root / "private.cfg").write_bytes(b"not public")
    (root / ".hidden").mkdir()
    (root / ".hidden/secret.js").write_bytes(b"secret")
    packet = _packet(tmp_path, root, "package", "preview.zip")
    assert site_tools.execute("site.preview", packet)
    with zipfile.ZipFile(packet["artifact"]) as archive:
        assert set(archive.namelist()) == {"index.html", "main.mjs", "data.xml"}
    assert site_tools.observe("site.preview", packet)["ok"] is True


def test_preview_observer_rejects_changed_and_extra_entries(tmp_path):
    root = _site(tmp_path)
    (root / "index.html").write_bytes(b"index")
    packet = _packet(tmp_path, root, "package", "preview.zip")
    site_tools.execute("site.preview", packet)
    archive_path = Path(packet["artifact"])
    original = archive_path.read_bytes()
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("index.html", b"changed")
    assert "bytes differ" in site_tools.observe("site.preview", packet)["discrepancy"]
    with zipfile.ZipFile(archive_path, "w") as archive:
        archive.writestr("index.html", b"index")
        archive.writestr("extra.js", b"extra")
    assert "path set differs" in site_tools.observe("site.preview", packet)["discrepancy"]
    archive_path.write_bytes(original)
    assert site_tools.observe("site.preview", packet)["ok"] is True


def test_audit_marks_traversal_out_of_scope_without_reading_it(tmp_path):
    root = _site(tmp_path)
    outside = tmp_path / "outside.js"
    outside.write_text("secret", encoding="utf-8")
    (root / "index.html").write_text("<script src='../outside.js'></script>", encoding="utf-8")
    packet = _packet(tmp_path, root, "styles", "audit.md")
    assert site_tools.execute("site.audit", packet)
    result = site_tools.observe("site.audit", packet)
    assert result["ok"] is True
    assert result["facts"]["references"][0]["status"] == "escaping"
    assert result["facts"]["references"][0]["path"] == "out-of-scope"


def test_directory_navigation_resolves_to_local_index(tmp_path):
    root = _site(tmp_path)
    (root / "index.html").write_text('<a href="docs/">Docs</a>', encoding="utf-8")
    (root / "docs").mkdir()
    (root / "docs/index.html").write_text("<p>docs</p>", encoding="utf-8")
    packet = _packet(tmp_path, root, "styles", "audit.md")
    assert site_tools.execute("site.audit", packet)
    result = site_tools.observe("site.audit", packet)
    assert result["ok"] is True
    assert result["facts"]["references"][0]["path"] == "docs/index.html"
    assert result["facts"]["references"][0]["status"] == "present"


def test_symlink_escape_is_refused_when_supported(tmp_path):
    root = _site(tmp_path)
    outside = tmp_path / "outside.js"
    outside.write_text("secret", encoding="utf-8")
    (root / "index.html").write_text("<script src='escape.js'></script>", encoding="utf-8")
    try:
        (root / "escape.js").symlink_to(outside)
    except (OSError, NotImplementedError):
        return
    packet = _packet(tmp_path, root, "styles", "audit.md")
    assert site_tools.execute("site.audit", packet) is None
    assert site_tools.observe("site.audit", packet)["ok"] is False


def test_internal_file_and_root_symlinks_are_refused_when_supported(tmp_path):
    root = _site(tmp_path)
    (root / "index.html").write_text("<script src='alias.js'></script>", encoding="utf-8")
    (root / "real.js").write_text("ok", encoding="utf-8")
    try:
        (root / "alias.js").symlink_to(root / "real.js")
    except (OSError, NotImplementedError):
        return
    packet = _packet(tmp_path, root, "styles", "audit.md")
    assert site_tools.execute("site.audit", packet) is None

    alias_root = tmp_path / "public-alias"
    try:
        alias_root.symlink_to(root, target_is_directory=True)
    except (OSError, NotImplementedError):
        return
    packet["input"] = str(alias_root)
    assert site_tools.execute("site.audit", packet) is None


def test_capability_expectations_are_json_serializable_strings():
    import json

    encoded = json.dumps(site_tools.CAPABILITIES)
    assert '"expect": "' in encoded
