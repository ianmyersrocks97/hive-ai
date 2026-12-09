# Explicit offline tutorial acts

Target checked: `C:/hive-work/cmp`, `build/prototype`, HEAD
`561aa33f0887cd6b1d135939e04327a4ba83fd87`. Local staging only. Concurrent
dirty files were preserved. Owned changes: `src/hive/pantheon_guide.py`,
`tests/test_pantheon_tutorial_acts.py`, this report. No commits or publication.

Coordinator supplied a fresh bounded packet and selected native Codex Sol medium
after advisory router no-match coder 30% / generic Opus 61%. This records the
dispatch selection, not an independent provider-performance measurement.

## Sources and result

Read repository `AGENTS.md`, `README.md`, `docs/brief.md`, existing
`build/unified-v4-20261208/CLI_SURFACE.md`, `tests/test_pantheon_cli_surface.py`,
the registry projection and both pack data files. The v4 unified attachment
sections 4.5 and 7.2 control identity/order/reachability. The onboarding attachment
section “The tutorial, act by act” supplies teaching intent; v4 qualified IDs
and place mappings override its older themed names.

Added `tutorial` to the existing v1 guide JSON without replacing existing keys.
It contains exactly 12 ordered stable act IDs, qualified slot references,
registry/pack-derived labels with plain names retained, teaching text, honest
support states, supported command routes and a permanent Stop-control reference.
The existing seven controls retain their IDs, order and routes. The permissions
explanation now allows inspection of recorded narrow R0/R1 policy receipts and
does not make the stale categorical claim that no S08 ledger exists.

| Number | Stable ID | Qualified slots |
|---|---|---|
| 0 | intro | slot:place:P01 |
| 1 | operator | slot:position:S01 |
| 2 | permission_request | slot:place:P11 |
| 3 | resources | slot:position:S07, slot:place:P12 |
| 4 | continuation | slot:place:P02 |
| 5 | questions | slot:place:P03 |
| 6 | memory | slot:place:P05 |
| 7 | recently_removed | slot:place:P07 |
| 8 | background_learning | slot:place:P13 |
| 9 | first_quest | slot:position:S01, slot:position:S05, slot:place:P06 |
| 10 | permissions_review | slot:place:P10 |
| 11 | nightfall | slot:position:S12, slot:place:P13 |

Intro is anchored to the registry home place; first quest and nightfall use the
corresponding v4 roles/places rather than inventing slots for narrative phases.
All 14 places are listed with the projection's actual reach route, including
hidden places at Simple. The text renderer includes every act and every place.
There are no themed character/place strings in tutorial logic.

First quest references the existing real scratch-site walkthrough verbatim.
Restart instructions preserve exact `$S` / `$j`. No walkthrough was executed in
this task. Invoking the guide creates no Store, model call, artifact, queue,
setup choice or completion flag. All act completion remains `not-tracked`, even
when a bound job's separate evidence-derived progress reports completion.

## Checks

Commands used explicit workdir `C:/hive-work/cmp`; Python 3.11, no network or
models. Tests use fresh subprocesses only for read-only guide rendering.

```powershell
$env:PYTHONPATH='C:/hive-work/cmp/src'
$env:PYTHONDONTWRITEBYTECODE='1'
& 'C:/Users/ianmy/AppData/Local/Programs/Python/Python311/python.exe' -B -m pytest -q -p no:cacheprovider tests/test_pantheon_tutorial_acts.py tests/test_pantheon_cli_surface.py::test_guide_all_editions_levels_packs_have_real_or_honest_controls
```

Result: **5 passed in 16.24s** (4 new contract tests, 1 existing CLI guide test).
Coverage: all 18 valid edition/level/pack choices; fixed order/mappings/authority;
pack labels change; plain names retained; all hidden places remain readable;
all acts in text; unsupported actions have no executable setup commands; no
claimed act completion; separate actual-job progress preserved; missing Store
remains absent; existing Store sentinel bytes and mtimes unchanged.

The progress isolation test supplies explicit synthetic read-only evidence; it
does not claim a new runtime job. Existing runtime/verifier/work-order tests
were intentionally not rerun here because those sources are concurrently owned
and changing. Full runtime acceptance remains with the integrator.

SHA-256 at handoff:

Attachment source hashes: unified v4
`5370f1e2537554f2e5e797ba10c7dfad4523ff92b697dae896ceb5f9f0dfdcf8`;
supporting onboarding
`4b790fc0d0b152a55b07d294e15f9f9598e24d2622d0f2c87fe682e22dd7405f`.

| File | SHA-256 |
|---|---|
| src/hive/pantheon_guide.py | db0608c33d16e4445e2701e740f55ed5bdf0b68800f4b2db3734586f42abd136 |
| tests/test_pantheon_tutorial_acts.py | f22060f53be57b98fee6e3bcecc27d265353de8da6397ce0bdf81b53de82ec47 |
| src/hive/slot_registry.py | b540727bd8c4121f0f478ac4d814957c2fb15e3e9941e312ff2f76db17ec86fe |
| configs/slots.yaml | b77cfc4787360f38c9a6478fef4fe044d8c30faf5ac0fc5b020a759aafdd61c1 |
| configs/theme-packs/greek.yaml | b72f8c289f332c1d761c600047f64e64ea9cf409797e30fd508b862f927e8bbb |
| configs/theme-packs/starship.yaml | a455a44d712b61081a186a28f874ee707597087417764e35b793904a9dab85b8 |

## Remaining scope

This is a scripted guide, not completed product onboarding or a GUI. Unsupported
setup remains explicit: profile/style persistence, capability preferences,
explanation-depth setting, interactive grants/narrow/revoke and deny lists,
autonomy settings, protected-app/resource settings, side-question submission,
notifications, personal memory keep/fix/forget/search/reset, deletion/restore/
retention, night hours/network setup, scheduled learning, Long Night start and
dawn reporting. Reading or skipping acts saves no choices or safe defaults.
No canonical Store, private evaluator, holdout, memory, model, service or network
was accessed. File ownership is released to the coordinator at handoff.
