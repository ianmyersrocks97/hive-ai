"""Scripted offline help over registry IDs and existing command routes.

No tutorial completion flags, permission writes, new queue or model calls.
Optional progress is derived again from actual durable bound-job evidence.
"""
from __future__ import annotations

from . import pantheon_runtime as R
from .resources import config_path
from . import slot_registry as SR


# Order and slot identity are fixed by v4 section 7.2; skins supply display text only.
TUTORIAL_ACT_SLOTS = (
    ("intro", ("slot:place:P01",)),
    ("operator", ("slot:position:S01",)),
    ("permission_request", ("slot:place:P11",)),
    ("resources", ("slot:position:S07", "slot:place:P12")),
    ("continuation", ("slot:place:P02",)),
    ("questions", ("slot:place:P03",)),
    ("memory", ("slot:place:P05",)),
    ("recently_removed", ("slot:place:P07",)),
    ("background_learning", ("slot:place:P13",)),
    ("first_quest", ("slot:position:S01", "slot:position:S05", "slot:place:P06")),
    ("permissions_review", ("slot:place:P10",)),
    ("nightfall", ("slot:position:S12", "slot:place:P13")),
)


def _tutorial(view, routes, first_run):
    reg = SR.load_registry()
    pack = SR.load_pack(view["pack"], reg)
    places = {p["id"]: p for p in view["places"]}
    # Commands here are inspection routes, except the explicitly invoked scratch walkthrough.
    lessons = (
        ("Introduction", "Preview the selected world and plain function names. Edition, level and pack change presentation only; this guide saves no profile, style or preference.", [], "instruction-only"),
        ("Meet the operator", "The operator takes requests and delegates within fixed authority. Capability shortlist and explanation-depth configuration are not supported here.", [], "instruction-only"),
        ("Permission request", "Read the requested effects and gates before work. Inspect any recorded narrow R0/R1 policy receipts; interactive folder grants, deny lists and autonomy changes are unsupported.", routes["permissions"][0], "partial"),
        ("Resource limits", "Inspect budgets and recorded usage. App protection, hardware-gauge configuration and changing resource limits are unsupported in this guide.", routes["limits"][0], "partial"),
        ("Restart and continue", "Use the first-run walkthrough to stop after one step, record the exact Store and job, reopen PowerShell and restore those values before explicitly continuing. Reopening this guide never runs work.", routes["activity"][0], "partial"),
        ("Side questions", "Learn where questions belong. Concurrent side-question submission and notification preferences have no supported route in this CLI guide.", [], "instruction-only"),
        ("Memory", "Learn where evidence-backed memory belongs. Personal fact keep/fix/forget, memory search and reset are unsupported; do not enter a personal fact expecting it to be saved.", [], "instruction-only"),
        ("Recently removed", "Learn the difference between reversible removal and permanent erasure. Sample deletion, restore and retention configuration are unsupported; no file is removed by this act.", [], "instruction-only"),
        ("Background learning", "Learn where night-work plans and reports belong. Hours, network policy and background learning setup are unsupported. No default night hours or scheduled work are created.", [], "instruction-only"),
        ("First quest", "Explicitly run the shipped deterministic scratch-site walkthrough below, then inspect its actual outputs and scoped evidence. It uses no model; job progress is reported separately from tutorial acts.", list(first_run), "partial"),
        ("Review permissions", "Inspect the bound job's effects, gates and any recorded policy receipts. Interactive grant, narrow and revoke controls are unsupported; a pack label never grants authority.", routes["permissions"][0], "partial"),
        ("Nightfall", "Review what is known before leaving. Night estimates, starting a Long Night and dawn reports are unsupported. No work starts by reaching this act; Stop remains available.", routes["activity"][0], "partial"),
    )
    acts = []
    for number, ((act_id, refs), (plain_name, teaches, commands, support)) in enumerate(zip(TUTORIAL_ACT_SLOTS, lessons)):
        slots = []
        for ref in refs:
            slot = reg.slot(ref)
            name = pack.display_name(ref)
            label = f"{name} · {slot.plain_name}" if name else slot.plain_name
            row = {"id": ref, "plain_name": slot.plain_name, "label": label}
            if slot.kind == "place":
                row.update(reach=places[ref]["reach"], presentation=places[ref]["presentation"])
            slots.append(row)
        acts.append({"id": act_id, "number": number, "slot_ids": list(refs), "slots": slots,
                     "plain_name": plain_name, "name": plain_name + ": " + " / ".join(s["label"] for s in slots),
                     "teaches": teaches, "support": support, "commands": list(commands),
                     "completion": "not-tracked", "stop_control": "stop"})
    return {"acts": acts, "places": list(places.values()),
            "scope": "Scripted offline instructions, not a setup engine. All acts may be read or skipped in any session; no choices or act completion are saved. Commands run only when explicitly invoked."}


def build_guide(edition="edition.butler", level=None, pack="plain", *, store=None, job=None):
    view = R.interface(edition, level, pack)
    prefix = 'python -m hive --store "$S"'
    inspect = f'{prefix} pantheon inspect "$j" --canonical'
    routes = {
        "stop": ([f'{prefix} pantheon halt "$j" --reason "operator pause" --intent-id tutorial-pause --stop',
                  f'{prefix} pantheon resume "$j" --pause-intent tutorial-pause --clear-stop'],
                 "Held pause and Store STOP; explicit resume does not run work. This is cooperative control, not a process kill."),
        "permissions": ([inspect], "Inspect effects, required gates and any recorded narrow R0/R1 policy receipts. Interactive grant/revoke is unsupported; this bridge runs only its bounded local tools."),
        "activity": ([f'{prefix} pantheon list', f'{prefix} pantheon status "$j"'], "Actual persisted job state and next explicit action."),
        "memory": ([], "Unsupported: this CLI has no personal memory keep/fix/forget or reset surface. No memory is created by the guide."),
        "data_export": ([inspect, 'python -m hive pantheon projection export --output "$OUT" --public-evidence-root "$PUBLIC"'],
                        "Inspect local evidence or explicitly export sanitized public JSON. Personal-data export/reset is unsupported. PUBLIC must be a trusted published snapshot; OUT must be outside it. Export does not publish."),
        "limits": ([inspect, f'{prefix} context report'], "Inspect task budgets, recorded usage and context policy. A new scratch Store is a tutorial fixture, not an allowance refill."),
        "why_result": ([inspect, 'python -m hive pantheon verifier list', f'{prefix} pantheon verifier status'],
                       "Inspect inputs, recipe, attempts and evidence. OBS is an observation; explicit verification can issue VER/REF only for its exact canonical JSON property. Qualification stays UNKNOWN."),
    }
    controls = []
    places = {p["id"]: p["label"] for p in view["places"]}
    for row in view["controls"]:
        commands, explanation = routes[row["id"]]
        controls.append(dict(row, place_label=places[row["place"]], commands=commands,
                             support="supported" if row["id"] in ("stop", "activity", "limits", "why_result") else "partial" if commands else "unsupported",
                             explanation=explanation))
    example = str(config_path("pantheon-example")).replace("'", "''")
    commands = [
        '$S = Join-Path $env:TEMP ("hive-pantheon-tutorial-" + [guid]::NewGuid()); New-Item -ItemType Directory -Path $S | Out-Null',
        '$env:HIVE_RESOURCE_FIXTURE = "1"  # finite scratch accounting; model calls refused',
        f"$E = '{example}'",
        '$order = Get-Content "$E/order.json" -Raw | ConvertFrom-Json; $order.input = "$E/site"; $order | ConvertTo-Json -Depth 20 | Set-Content "$S/order.json" -Encoding utf8',
        'python -m hive pantheon validate --task "$E/task.json" --recipe "$E/recipe.json" --order "$S/order.json"',
        f'$j = ({prefix} pantheon submit --task "$E/task.json" --recipe "$E/recipe.json" --order "$S/order.json" --intent-id tutorial-1 | ConvertFrom-Json).job_id',
        'Write-Output "Resume Store=$S Job=$j"  # record these exact values before restarting',
        f'{prefix} pantheon run "$j" --max-steps 1',
        f'{prefix} pantheon status "$j"',
        '# After restarting PowerShell, restore the exact $S and $j printed/saved by you; never create a replacement Store to resume.',
        f'{prefix} pantheon run "$j"',
        inspect,
        f'{prefix} pantheon guide --job "$j"',
    ]
    progress = {"source": "existing canonical bound-job evidence only", "job": job,
                "submitted": False, "accepted_steps": [], "completed": False, "reason": "No --job selected; these instructions have not run."}
    if job:
        observed = R.inspect_bound(store, job)
        if not observed.get("bound"):
            raise R.Refused("tutorial progress requires a Pantheon-bound job")
        accepted = [s["step"] for s in observed.get("steps", []) if s.get("verified_on_disk") is True and s.get("observation_ok") is True]
        progress.update(submitted=True, accepted_steps=accepted,
                        completed=observed["canonical"]["state"] == "VERIFIED" and not observed.get("problems") and len(accepted) == len(observed.get("steps", [])),
                        reason="Rechecked persisted execution evidence; no tutorial flags were written.")
    return {"schema": "hive-pantheon-offline-guide-v1", "edition": view["edition"], "level": view["level"], "pack": view["pack"],
            "authority": view["authority"], "controls": controls, "first_run": {"shell": "PowerShell", "commands": commands,
            "scope": "Two local deterministic site tools on the shipped synthetic example; zero inference. Run explicitly in a disposable Store. Record $S and $j for restart."},
            "tutorial": _tutorial(view, routes, commands),
            "progress": progress, "limitations": ["A pack or edition changes presentation only; authority and stored evidence are unchanged.",
            "No GUI, service, personal-memory onboarding, model download, automatic execution, grant, qualification or publication."]}


def render_text(guide):
    lines = [f'HIVE offline guide: {guide["edition"]} / {guide["level"]} / {guide["pack"]}']
    for c in guide["controls"]:
        lines.extend([f'\n{c["name"]} ({c["place"]}; {c["support"]})', c["explanation"], *c["commands"]])
    tutorial = guide.get("tutorial")
    if tutorial:
        lines.extend(["\nTwelve tutorial acts (0–11):", tutorial["scope"]])
        for act in tutorial["acts"]:
            lines.extend([f'\nAct {act["number"]} [{act["id"]}]: {act["name"]} ({act["support"]}; completion: {act["completion"]})',
                          "Slots: " + ", ".join(act["slot_ids"]), act["teaches"],
                          "Stop: use the Stop control above at every act.", *act["commands"]])
        lines.append("\nAll places (including places hidden at this level):")
        for place in tutorial["places"]:
            lines.append(f'{place["id"]}: {place["label"]} — {place["reach"]}')
    lines.extend(["\nFirst run (PowerShell, explicit disposable Store):", *guide["first_run"]["commands"],
                  "\nProgress: " + str(guide["progress"]), *guide["limitations"]])
    return "\n".join(lines)
