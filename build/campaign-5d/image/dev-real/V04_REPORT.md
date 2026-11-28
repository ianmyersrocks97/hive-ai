# V-04 report: frozen candidate vs real development labels
Candidate sha256 0a3cf6a4ade8f9220899d22f07b9eebda410f7107a98d5aee28a4f9908ead345 (verified before run, unmodified). Run: harness.wrap_dev + EC.run_isolated, backend=container, image sha256:c3b522d2…, contract limits, read-only inputs.

| set | files | result |
|---|---|---|
| FULL20 (o7) | 20 | exact manifest match (8 groups, 0 singletons) |
| A-icons-mixed | 6 | match |
| B-coach-gnome-family (incl. alarm decoy) | 5 | match |
| C-previews-transparent (2 byte pairs, pushup vs squat) | 4 | match |
| D-no-matches (7 different pictures) | 7 | match |
| E-lb-corgi-fuel | 7 | match |

Disagreements: none. 6/6 sets byte-exact; zero false merges, zero missed matches.
Caveats: only judgement call is g003/g004 (names differ, bytes identical; labelled as matches per spec's byte-copy rule). The set has no real crops/mirrors/recolours/JPEG, only size families, byte copies and one RGBA pair type, so it does not exercise those spec transforms.
