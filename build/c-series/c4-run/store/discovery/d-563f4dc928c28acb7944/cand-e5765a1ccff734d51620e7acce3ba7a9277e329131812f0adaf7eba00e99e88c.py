import json

def run(env: dict) -> str:
    before_text = env["files"][0]["text"]
    after_text = env["files"][1]["text"]
    before = json.loads(before_text)
    after = json.loads(after_text)

    before_map = {item["id"]: item for item in before}
    after_map = {item["id"]: item for item in after}

    added = []
    removed = []
    changed = []
    unchanged_count = 0

    for id_, after_item in after_map.items():
        if id_ not in before_map:
            added.append(after_item)
        else:
            before_item = before_map[id_]
            if before_item["group"] != after_item["group"] or before_item["bytes"] != after_item["bytes"]:
                changed.append({
                    "id": id_,
                    "before": {"group": before_item["group"], "bytes": before_item["bytes"]},
                    "after": {"group": after_item["group"], "bytes": after_item["bytes"]}
                })
            else:
                unchanged_count += 1

    for id_, before_item in before_map.items():
        if id_ not in after_map:
            removed.append(before_item)

    added.sort(key=lambda x: x["id"])
    removed.sort(key=lambda x: x["id"])
    changed.sort(key=lambda x: x["id"])

    result = {
        "added": added,
        "changed": changed,
        "removed": removed,
        "unchanged": unchanged_count
    }
    return json.dumps(result, sort_keys=True, separators=(",", ":"))
