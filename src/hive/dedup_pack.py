# Copied from C:/Archive/dedup_pack.py (Ian's own tool, 25 Nov 2026; packed a 29 GB / 321k-file archive, sha256-verified).
# Changes from the original (8 Dec 2026, HIVE build path L9):
#   * `skip(rel)` predicate on walk/pack/verify so graduation can archive only the "archived" column.
#   * verify raises ValueError instead of `assert` (asserts vanish under python -O; this is a safety gate); blob check split into verify_blobs().
#   * restore writes LINKS.txt only when the index has links (it polluted restored trees).
# `pack` does NOT resume: it truncates pack.bin and writes index.json last. graduate.py packs into a .partial dir and renames.
"""Deduplicating folder archive: one pack file of zlib'd unique blobs + a JSON index.

  pack    SRC OUT_DIR   -> OUT_DIR/pack.bin + OUT_DIR/index.json
  verify  SRC OUT_DIR   -> every blob decompresses to its sha256; every SRC file matches the index
  restore OUT_DIR DEST [PREFIX]  -> recreate files (optionally only paths starting with PREFIX)
`.git` files/dirs are skipped (worktree pointers to a deleted repo); they are listed in the index.
"""
import hashlib, json, os, sys, time, zlib


def is_link(p):
    # Junctions/symlinks are recorded, never followed (Python 3.11 os.walk follows junctions).
    return bool(getattr(os.lstat(p), "st_file_attributes", 0) & 0x400) or os.path.islink(p)


def walk(src, skip=None):
    skip = skip or (lambda rel: False)
    for d, dirs, names in os.walk(src):
        dirs.sort(); names.sort()
        rel = lambda x: os.path.relpath(os.path.join(d, x), src).replace(os.sep, "/")
        dirs[:] = [x for x in dirs if not skip(rel(x))]
        names = [n for n in names if not skip(rel(n))]
        if not dirs and not names:
            yield "dir", os.path.relpath(d, src).replace(os.sep, "/"), None
        for x in list(dirs) + names:
            if is_link(os.path.join(d, x)):
                yield "link", rel(x), os.path.join(d, x)
        for n in names:
            p = os.path.join(d, n)
            if not is_link(p):
                yield ("gitptr" if n == ".git" else "file"), rel(n), p
        dirs[:] = [x for x in dirs if x != ".git" and not is_link(os.path.join(d, x))]


def pack(src, out, skip=None):
    os.makedirs(out, exist_ok=True)
    blobs, files, empty, ptrs, links, total = {}, [], [], [], [], 0
    with open(os.path.join(out, "pack.bin"), "wb") as pk:
        for kind, rel, p in walk(src, skip):
            if kind == "dir":
                empty.append(rel); continue
            if kind == "link":
                links.append([rel, os.readlink(p)]); continue
            with open(p, "rb") as f:
                data = f.read()
            if kind == "gitptr":
                ptrs.append([rel, data.decode("utf-8", "replace")]); continue
            sha = hashlib.sha256(data).hexdigest()
            if sha not in blobs:
                z = zlib.compress(data, 1)
                blobs[sha] = [pk.tell(), len(z), len(data)]
                pk.write(z)
            st = os.stat(p)
            files.append([rel, sha, len(data), st.st_mtime_ns])
            total += len(data)
            if len(files) % 20000 == 0:
                print(f"{len(files)} files {total/1e9:.1f} GB read, {len(blobs)} unique, pack {pk.tell()/1e9:.2f} GB", flush=True)
    idx = {"source": os.path.abspath(src), "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "files": files,
           "blobs": blobs, "emptyDirs": empty, "gitPointers": ptrs, "links": links, "bytes": total}
    with open(os.path.join(out, "index.json"), "w", encoding="utf-8") as f:
        json.dump(idx, f)
    print(f"PACKED {len(files)} files, {total/1e9:.2f} GB -> {len(blobs)} unique blobs, pack {os.path.getsize(os.path.join(out, 'pack.bin'))/1e9:.2f} GB")


def load(out):
    with open(os.path.join(out, "index.json"), encoding="utf-8") as f:
        return json.load(f)


def blob(pk, entry):
    pk.seek(entry[0])
    return zlib.decompress(pk.read(entry[1]))


def verify_blobs(out):
    idx = load(out)
    with open(os.path.join(out, "pack.bin"), "rb") as pk:
        for sha, e in idx["blobs"].items():
            d = blob(pk, e)
            if len(d) != e[2] or hashlib.sha256(d).hexdigest() != sha:
                raise ValueError(f"corrupt blob {sha}")
    return idx


def verify(src, out, skip=None):
    idx = verify_blobs(out)
    want = {rel: sha for rel, sha, _, _ in idx["files"]}
    seen = 0
    for kind, rel, p in walk(src, skip):
        if kind != "file":
            continue
        with open(p, "rb") as f:
            if want.get(rel) != hashlib.sha256(f.read()).hexdigest():
                raise ValueError(f"mismatch {rel}")
        seen += 1
    if seen != len(want):
        raise ValueError(f"source has {seen} files, index {len(want)}")
    print(f"VERIFIED {len(idx['blobs'])} blobs decompress to their hashes; all {seen} source files match")


def restore(out, dest, prefix=""):
    idx = load(out)
    n = 0
    with open(os.path.join(out, "pack.bin"), "rb") as pk:
        for rel, sha, size, mtime in idx["files"]:
            if rel.startswith(prefix):
                p = os.path.join(dest, rel)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(blob(pk, idx["blobs"][sha]))
                os.utime(p, ns=(mtime, mtime)); n += 1
    for rel in idx["emptyDirs"]:
        if rel.startswith(prefix):
            os.makedirs(os.path.join(dest, rel), exist_ok=True)
    # Junction targets are listed, not recreated: recreate with mklink /J if the target still exists.
    links = [f"{rel}\t{target}\n" for rel, target in idx.get("links", []) if rel.startswith(prefix)]
    if links:
        with open(os.path.join(dest, "LINKS.txt"), "w", encoding="utf-8") as f:
            f.writelines(links)
    print(f"RESTORED {n} files to {dest}")


if __name__ == "__main__":
    cmd, *a = sys.argv[1:]
    {"pack": pack, "verify": verify, "restore": restore}[cmd](*a)
