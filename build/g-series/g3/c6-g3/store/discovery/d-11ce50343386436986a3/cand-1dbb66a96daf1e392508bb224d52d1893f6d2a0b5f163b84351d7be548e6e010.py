import json

def run(env: dict) -> str:
    before_text = env["files"][0]["text"]
    after_text = env["files"][1]["text"]
    before = json.loads(before_text)
    after = json.loads(after_text)

    before_map = {row["id"]: row for row in before}
    after_map = {row["id"]: row for row in after}

    added = []
    removed = []
    changed = []
    unchanged_count = 0

    for id_, after_row in after_map.items():
        if id_ not in before_map:
            added.append(after_row)
        else:
            before_row = before_map[id_]
            if before_row["group"] != after_row["group"] or before_row["bytes"] != after_row["bytes"]:
                changed.append({
                    "id": id_,
                    "before": {"group": before_row["group"], "bytes": before_row["bytes"]},
                    "after": {"group": after_row["group"], "bytes": after_row["bytes"]}
                })
            else:
                unchanged_count += 1

    for id_, before_row in before_map.items():
        if id_ not in after_map:
            removed.append(before_row)

    added.sort(key=lambda r: r["id"])
    removed.sort(key=lambda r: r["id"])
    changed.sort(key=lambda r: r["id"])

    result = {
        "added": added,
        "changed": changed,
        "removed": removed,
        "unchanged": unchanged_count
    }
    return json.dumps(result, sort_keys=True, separators=(",", ":"))
