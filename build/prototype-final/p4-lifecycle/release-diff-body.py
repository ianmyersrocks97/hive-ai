import base64, json

def run(env: dict) -> str:
    try:
        files = env.get("files")
        if not isinstance(files, list) or len(files) != 2:
            return "ERROR"
        manifests = []
        for f in files:
            if not isinstance(f, dict):
                return "ERROR"
            data_b64 = f.get("data")
            if not isinstance(data_b64, str):
                return "ERROR"
            try:
                data = base64.b64decode(data_b64)
            except Exception:
                return "ERROR"
            try:
                obj = json.loads(data.decode("utf-8"))
            except Exception:
                return "ERROR"
            if obj.get("schema") != "site-manifest-v1":
                return "ERROR"
            commit = obj.get("commit")
            committed_at = obj.get("committed_at")
            if not isinstance(commit, str) or not isinstance(committed_at, str):
                return "ERROR"
            # validate committed_at format
            if len(committed_at) != 20 or committed_at[10] != 'T' or committed_at[19] != 'Z':
                return "ERROR"
            files_list = obj.get("files")
            if not isinstance(files_list, list):
                return "ERROR"
            path_map = {}
            for fi in files_list:
                if not isinstance(fi, dict):
                    return "ERROR"
                path = fi.get("path")
                bytes_ = fi.get("bytes")
                sha256 = fi.get("sha256")
                if not isinstance(path, str) or not isinstance(bytes_, int) or not isinstance(sha256, str):
                    return "ERROR"
                if path in path_map:
                    return "ERROR"
                path_map[path] = (bytes_, sha256)
            manifests.append({
                "commit": commit,
                "committed_at": committed_at,
                "files": path_map
            })
        # determine older/newer
        if manifests[0]["committed_at"] == manifests[1]["committed_at"]:
            return "ERROR"
        if manifests[0]["committed_at"] < manifests[1]["committed_at"]:
            older, newer = manifests[0], manifests[1]
        else:
            older, newer = manifests[1], manifests[0]
        old_paths = set(older["files"].keys())
        new_paths = set(newer["files"].keys())
        added = sorted(new_paths - old_paths)
        removed = sorted(old_paths - new_paths)
        modified = []
        unchanged_count = 0
        for p in old_paths & new_paths:
            if older["files"][p][1] != newer["files"][p][1]:
                modified.append(p)
            else:
                unchanged_count += 1
        modified.sort()
        # sections
        def section(p):
            return p.split("/", 1)[0] if "/" in p else "(root)"
        sec_stats = {}
        for p in added:
            s = section(p)
            sec_stats.setdefault(s, {"added":0,"removed":0,"modified":0,"bytes_delta":0})
            sec_stats[s]["added"] += 1
            sec_stats[s]["bytes_delta"] += newer["files"][p][0]
        for p in removed:
            s = section(p)
            sec_stats.setdefault(s, {"added":0,"removed":0,"modified":0,"bytes_delta":0})
            sec_stats[s]["removed"] += 1
            sec_stats[s]["bytes_delta"] -= older["files"][p][0]
        for p in modified:
            s = section(p)
            sec_stats.setdefault(s, {"added":0,"removed":0,"modified":0,"bytes_delta":0})
            sec_stats[s]["modified"] += 1
            sec_stats[s]["bytes_delta"] += newer["files"][p][0] - older["files"][p][0]
        sections = []
        for s in sorted(sec_stats):
            stats = sec_stats[s]
            if stats["added"] or stats["removed"] or stats["modified"]:
                sections.append({
                    "section": s,
                    "added": stats["added"],
                    "removed": stats["removed"],
                    "modified": stats["modified"],
                    "bytes_delta": stats["bytes_delta"]
                })
        totals = {
            "added": len(added),
            "removed": len(removed),
            "modified": len(modified),
            "unchanged": unchanged_count,
            "bytes_delta": sum(sec["bytes_delta"] for sec in sections)
        }
        result = {
            "schema": "release-changes-v1",
            "older": {"commit": older["commit"], "committed_at": older["committed_at"]},
            "newer": {"commit": newer["commit"], "committed_at": newer["committed_at"]},
            "added": added,
            "removed": removed,
            "modified": modified,
            "unchanged": unchanged_count,
            "sections": sections,
            "totals": totals
        }
        return json.dumps(result, sort_keys=True, separators=(",", ":"))
    except Exception:
        return "ERROR"
