"""G2 staging runner (trusted kernel): turns one admissible repository card into a pinned, derived Docker image.

1 vendor   copy the importable package from the pinned revision (text only, size-capped, never built: no setup.py/backend runs)
2 download wheels-only dependency closure in a throwaway container (the ONLY step with network; no secrets, one writable mount)
3 scan     every wheel: no .pth, no traversal, licence from its METADATA in the allowlist, size caps; hash -> trusted lock
4 build    runner-generated Dockerfile, `docker build --network=none`, `pip install --no-index --no-deps --require-hashes`
5 record   image ID, `docker save` tar + sha256 (`ensure` reloads the exact ID from the tar, never rebuilds), offline non-root smoke
Every container and image the runner creates is named with this Stager's unique prefix, so cleanup and leak checks can be exact.
Nothing here names a task. Stdlib only; docker and pip are only ever run through argv lists."""
from __future__ import annotations

import hashlib
import io
import json
import re
import secrets
import shutil
import tempfile
import zipfile
from pathlib import Path

from .bounded import run_bounded
from .repo_intel import ContentCache, RepoIntelError, RepoTreeIndex, SelectiveFetcher

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SPEC = re.compile(r"^[<>=!~][A-Za-z0-9.*,<>=!~+]{0,40}$")
SITE = "/usr/local/lib/python3.11/site-packages"
LIC_MAP = {"mit license": "MIT", "mit": "MIT", "apache software license": "Apache-2.0", "apache-2.0": "Apache-2.0", "apache 2.0": "Apache-2.0",
           "isc license (iscl)": "ISC", "isc": "ISC", "bsd license": "BSD-3-Clause", "bsd-3-clause": "BSD-3-Clause", "bsd-2-clause": "BSD-2-Clause",
           "python software foundation license": "PSF-2.0", "psf-2.0": "PSF-2.0", "historical permission notice and disclaimer (hpnd)": "HPND",
           "hpnd": "HPND", "mit-cmu": "MIT-CMU"}
NO_BINARY = ("no matching distribution", "could not find a version", "no binary", "only-binary")


class StageRejected(RuntimeError):
    """A candidate that cannot be staged: `code` is the stable rejection reason recorded against the attempt."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}"[:300])
        self.code = code


def _sha(b): return hashlib.sha256(b if isinstance(b, bytes) else b.encode("utf-8")).hexdigest()


def _w(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


# ---------------------------------------------------------------- 1 vendor
def vendor_tree(repo_path, sha, package_dir, policy, cache_dir):
    """{relative path: bytes} of the package directory at the pinned revision plus the tree sha256 (over `path\\0sha256\\n` lines)."""
    L, pkg = policy["limits"], package_dir.strip("/")
    entries = [e for e in RepoTreeIndex(repo_path, sha).list(pkg + "/") if e.path.endswith(".py") or e.path.endswith((".txt", ".json", ".md", ".cfg"))]
    if not entries or sum(max(e.size, 0) for e in entries) > L["max_tree_bytes"]:
        raise StageRejected("VENDOR_TREE_SIZE", f"{len(entries)} files or over {L['max_tree_bytes']} bytes")
    f = SelectiveFetcher(repo_path, ContentCache(Path(cache_dir) / "blobs"), max_bytes=L["max_file_bytes"])
    name, files = pkg.split("/")[-1], {}
    for e in sorted(entries, key=lambda x: x.path):
        try:
            files[name + e.path[len(pkg):]] = f.fetch(sha, e.path)
        except RepoIntelError as ex:
            raise StageRejected("VENDOR_FILE_REFUSED", f"{e.path}: {ex}") from None
    return files, _sha("".join(f"{p}\0{_sha(b)}\n" for p, b in sorted(files.items())))


# ---------------------------------------------------------------- 2 requirements, download
def requirements(deps, policy):
    out = []
    if len(deps) > policy["limits"]["max_deps"]:
        raise StageRejected("TOO_MANY_DEPS", str(len(deps)))
    for d in deps:
        n, s = d.get("name"), (d.get("spec") or "").replace(" ", "")
        if not isinstance(n, str) or not NAME.match(n) or (s and not SPEC.match(s)):
            raise StageRejected("BAD_DEPENDENCY", str(n)[:40])
        out.append(n + s)
    return out


class Stager:
    def __init__(self, policy, run=None, prefix=None):
        self.pol, self.S = policy, policy["stage"]
        self.prefix = prefix or "hive-stage-" + secrets.token_hex(4)
        self._run = run or (lambda argv, timeout: run_bounded(argv, timeout=timeout, max_out=1 << 22)[:3])
        self.images, self.n = [], 0

    def docker(self, *args, timeout=60):
        rc, out, err = self._run(["docker", *args], timeout)
        return rc, (out.decode("utf-8", "replace") if isinstance(out, bytes) else out), (err.decode("utf-8", "replace") if isinstance(err, bytes) else err)

    def _name(self, what):
        self.n += 1
        return f"{self.prefix}-{what}{self.n}"

    def download_argv(self, reqs, out_dir, name):
        from .adapters.isolation import PINNED_IMAGE
        L = self.S["download_limits"]
        img = PINNED_IMAGE["reference"].split("@", 1)[0] + "@" + PINNED_IMAGE["digest"]
        return ["docker", "run", "--pull=never", "--rm", "--name", name, "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--user=1000:1000", f"--memory={L['memory_mb']}m", f"--pids-limit={L['pids']}", "--tmpfs=/tmp:rw,noexec,nosuid,size=64m", "-e", "HOME=/tmp",
                "--mount", f"type=bind,src={Path(out_dir).resolve()},dst=/out", img,
                "python", "-m", "pip", "download", "--disable-pip-version-check", "--no-cache-dir", "--only-binary=:all:",
                "--index-url", "https://pypi.org/simple/", "-d", "/out", *reqs]

    def download(self, reqs, out_dir):
        """Default downloader: network only inside this throwaway container. Test seam: stage(..., downloader=fn(reqs, out_dir))."""
        if not reqs:
            return
        name = self._name("dl")
        try:
            rc, _, err = self._run(self.download_argv(reqs, out_dir, name), self.S["download_timeout_s"])
            err = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
        finally:
            self._run(["docker", "rm", "--force", name], 30)
        if rc:
            low = err.lower()
            raise StageRejected("COMPILED_OR_SDIST_ONLY" if any(k in low for k in NO_BINARY) else "DOWNLOAD_FAILED", err[-160:])

    # ------------------------------------------------------------ 3 scan + lock
    def scan_wheel(self, path):
        """Facts about one wheel, or StageRejected. Pure local inspection: nothing is imported or executed."""
        p = Path(path)
        if p.suffix != ".whl":
            raise StageRejected("WHEEL_REFUSED", f"not a wheel: {p.name[:60]}")
        try:
            z = zipfile.ZipFile(p)
        except (zipfile.BadZipFile, OSError):
            raise StageRejected("WHEEL_REFUSED", f"unreadable: {p.name[:60]}") from None
        with z:
            names = z.namelist()
            for n in names:
                parts = n.split("/")
                if n.startswith("/") or "\\" in n or ".." in parts or ":" in parts[0]:
                    raise StageRejected("WHEEL_REFUSED", f"unsafe path in {p.name[:60]}")
                if n.endswith(".pth"):
                    raise StageRejected("WHEEL_REFUSED", f".pth startup file in {p.name[:60]}")
            if sum(i.file_size for i in z.infolist()) > 4 * self.S["max_wheelhouse_bytes"]:
                raise StageRejected("WHEEL_REFUSED", f"expands too large: {p.name[:60]}")
            meta = next((n for n in names if n.endswith(".dist-info/METADATA") and n.count("/") == 1), None)
            if meta is None:
                raise StageRejected("WHEEL_REFUSED", f"no METADATA in {p.name[:60]}")
            text = z.read(meta).decode("utf-8", "replace")
            tops = sorted({n.split("/")[0][:-3] if n.endswith(".py") and "/" not in n else n.split("/")[0] for n in names
                           if "/" in n or n.endswith(".py")} - {d for d in (n.split("/")[0] for n in names) if d.endswith((".dist-info", ".data"))})
        h = {}
        for line in text.split("\n\n", 1)[0].splitlines():
            k, _, v = line.partition(":")
            h.setdefault(k.strip().lower(), []).append(v.strip())
        cands = [h.get("license-expression", [""])[0]] + [c.split("::")[-1].strip() for c in h.get("classifier", []) if c.startswith("License ::")] + h.get("license", [])[:1]
        lic = next((LIC_MAP[c.lower()] for c in cands if c.lower() in LIC_MAP), None)
        if lic not in self.pol["licenses"]:
            raise StageRejected("LICENSE_NOT_ALLOWED", f"{h.get('name', ['?'])[0][:40]}: {(cands[0] or 'unknown')[:40]}")
        if not h.get("name") or not h.get("version"):
            raise StageRejected("WHEEL_REFUSED", "METADATA lacks name/version")
        return {"name": h["name"][0].lower().replace("_", "-"), "version": h["version"][0], "license": lic, "file": p.name,
                "sha256": _sha(p.read_bytes()), "bytes": p.stat().st_size, "top_level": tops}

    def scan_all(self, wheel_dir):
        ws = sorted(Path(wheel_dir).glob("*"))
        if len(ws) > self.S["max_wheels"]:
            raise StageRejected("TOO_MANY_WHEELS", str(len(ws)))
        if sum(w.stat().st_size for w in ws) > self.S["max_wheelhouse_bytes"]:
            raise StageRejected("WHEELHOUSE_TOO_LARGE", "")
        return [self.scan_wheel(w) for w in ws]

    @staticmethod
    def lock_text(wheels):
        return "".join(f"{w['name']}=={w['version']} --hash=sha256:{w['sha256']}\n" for w in sorted(wheels, key=lambda w: w["name"]))

    # ------------------------------------------------------------ 4 build
    @staticmethod
    def dockerfile(base, has_wheels):
        ref = base["reference"].split("@", 1)[0] + "@" + base["digest"]
        lines = [f"FROM {ref}"]
        if has_wheels:
            lines += ["COPY wheelhouse/ /wheelhouse/", "COPY lock.txt /lock.txt",
                      "RUN python -m pip install --no-index --no-deps --require-hashes --disable-pip-version-check --no-cache-dir "
                      "--find-links /wheelhouse -r /lock.txt && rm -rf /wheelhouse /lock.txt"]
        lines.append(f"COPY vendor/ {SITE}/")
        return "\n".join(lines) + "\n"

    def build(self, ctx, base, has_wheels):
        tag = f"{self.prefix}:{self._name('img').rsplit('-', 1)[-1]}"
        (Path(ctx) / "Dockerfile").write_bytes(self.dockerfile(base, has_wheels).encode("utf-8"))
        rc, _, err = self.docker("build", "--network=none", "--pull=false", "-q", "-t", tag, str(ctx), timeout=self.S["build_timeout_s"])
        if rc:
            raise StageRejected("BUILD_FAILED", err[-200:])
        self.images.append(tag)
        rc, out, _ = self.docker("image", "inspect", "--format", "{{.Id}}", tag)
        iid = out.strip()
        if rc or not re.fullmatch(r"sha256:[0-9a-f]{64}", iid):
            raise StageRejected("BUILD_FAILED", "image ID not readable")
        return tag, iid

    # ------------------------------------------------------------ 5 smoke, save, load
    def smoke(self, image_id, packages):
        """Import every staged top-level name offline, non-root, read-only: proves the image works before any model touches it."""
        name = self._name("smoke")
        mods = [m for m in packages if NAME.match(m)]
        try:
            rc, _, err = self.docker("run", "--pull=never", "--rm", "--name", name, "--network=none", "--read-only", "--cap-drop=ALL",
                                     "--security-opt=no-new-privileges", "--user=1000:1000", "--memory=256m", "--pids-limit=32", image_id,
                                     "python", "-I", "-c", "import " + ",".join(mods or ["sys"]), timeout=self.S["smoke_timeout_s"])
        finally:
            self.docker("rm", "--force", name, timeout=30)
        if rc:
            raise StageRejected("SMOKE_FAILED", err[-200:])

    def save(self, tag, tar_path):
        rc, _, err = self.docker("save", "-o", str(tar_path), tag, timeout=self.S["save_timeout_s"])
        if rc:
            raise StageRejected("SAVE_FAILED", err[-200:])
        h = hashlib.sha256()
        with open(tar_path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    def image_id(self, ref):
        rc, out, _ = self.docker("image", "inspect", "--format", "{{.Id}}", ref)
        return out.strip() if rc == 0 else None

    def ensure(self, env):
        """The admitted image, present locally with exactly its recorded ID: inspect, else verify the tar hash and `docker load` it.
        Never rebuilds (a rebuild changes the ID). Raises StageRejected otherwise."""
        want = env["id"]
        if self.image_id(want) == want:
            return want
        tar = Path(env["tar_path"])
        h = hashlib.sha256()
        try:
            with open(tar, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
        except OSError:
            raise StageRejected("IMAGE_MISSING", "image absent and its tar is unreadable") from None
        if h.hexdigest() != env["image_tar_sha256"]:
            raise StageRejected("IMAGE_TAR_MISMATCH", "tar differs from its recorded sha256")
        rc, _, err = self.docker("load", "-i", str(tar), timeout=self.S["save_timeout_s"])
        if rc or self.image_id(want) != want:
            raise StageRejected("IMAGE_ID_MISMATCH", err[-120:] if rc else "loaded image has a different ID")
        return want

    def cleanup(self, keep_ids=()):
        """Remove only images this Stager built (by tag, so a shared layer set is left to Docker's own refcount)."""
        for t in self.images:
            self.docker("rmi", "--force", t, timeout=60)
        self.images = []

    # ------------------------------------------------------------ orchestrator
    def stage(self, repo_path, card, store_dir, cache_dir, downloader=None):
        """Card (already admissible) -> environment record for the frozen run and the v3 statement. Raises StageRejected."""
        from .adapters.isolation import PINNED_IMAGE
        store_dir = Path(store_dir)
        store_dir.mkdir(parents=True, exist_ok=True)
        files, tree_sha = vendor_tree(repo_path, card["revision"], card["packages"][0], self.pol, cache_dir)
        reqs = requirements(card["deps"], self.pol)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            ctx = Path(t)
            (ctx / "wheelhouse").mkdir()
            (downloader or self.download)(reqs, ctx / "wheelhouse")
            wheels = self.scan_all(ctx / "wheelhouse")
            have = {w["name"] for w in wheels}
            if any(re.split(r"[<>=!~]", r)[0].lower().replace("_", "-") not in have for r in reqs):
                raise StageRejected("COMPILED_OR_SDIST_ONLY", "a declared dependency has no wheel")
            lock = self.lock_text(wheels)
            (ctx / "lock.txt").write_bytes(lock.encode("utf-8"))
            for p, b in files.items():
                _w(ctx / "vendor" / p, b)
            tag, iid = self.build(ctx, PINNED_IMAGE, bool(wheels))
        packages = sorted(m for m in ({f.split("/")[0] for f in files} | {m for w in wheels for m in w["top_level"]}) if m.isidentifier())
        self.smoke(iid, packages)
        tar = store_dir / (iid.split(":")[1][:16] + ".tar")
        tar_sha = self.save(tag, tar)
        wh = [{k: w[k] for k in ("name", "version", "license", "sha256", "bytes")} for w in wheels]
        return {"id": iid, "tag": tag, "base": dict(PINNED_IMAGE), "lock_sha256": _sha(lock), "wheelhouse_manifest_sha256": _sha(json.dumps(wh, sort_keys=True)),
                "wheelhouse": wh, "image_tar_sha256": tar_sha, "tar_path": str(tar), "packages": packages, "vendored_tree_sha256": tree_sha,
                "vendored_files": len(files)}
