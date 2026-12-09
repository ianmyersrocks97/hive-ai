# HIVE v4 portable packaging

The v4 wheel carries trusted defaults for slots, Pantheon capabilities, Greek and
Starship theme packs, the example site mission, and the context policy needed by
the existing executor. `setup.py` copies these files from their canonical
`configs/` locations into `hive/_data/` during `build_py`; the package does not
maintain a second hand-edited copy. If present at build time, the Pantheon
verifier YAML, model catalog JSON, and fixture directory are copied the same way.

Default lookup uses `hive.resources.config_path()`. In a source checkout it
selects that checkout's `configs/` tree. In an installed wheel it selects only
the bundled `hive/_data/` tree; it never treats the current directory's
`configs/` as trusted defaults. APIs that accept an explicit configuration
path continue to use exactly that path and report missing or invalid files.

The `inv:cap` namespace pattern records the ranges in the supplied published
inventory, SHA-256
`3924cfff1f078aa4dac00575f54b21cce9ccfc89338d72f7e3dba28ce992c56b`:
A01–A08, B09–B16, C17–C24, D25–D32, E33–E40, and F41–F48. This provenance
was supplied for implementation; this packaging change did not independently
retrieve the inventory.

The normal `pip wheel --no-build-isolation` route is unavailable here because
the installed setuptools has no `bdist_wheel`, and no `wheel` package or cached
wheel exists locally. The repeatable local fallback uses setuptools' build step
and the included standard-library archive helper:

```powershell
python setup.py --quiet build_py --build-lib build/unified-v4-20261208/build-lib
python tools/build_portable_wheel.py --build-lib build/unified-v4-20261208/build-lib --wheel-dir build/unified-v4-20261208/wheel
python -m venv --system-site-packages build/unified-v4-20261208/tmpenv
build/unified-v4-20261208/tmpenv/Scripts/python.exe -m pip install --no-deps build/unified-v4-20261208/wheel/hive_local-0.4.0.dev1-py3-none-any.whl
```

Install that wheel into a disposable target and run from a directory outside
the checkout with `PYTHONPATH` unset. The installed smoke journey exercises
`hive pantheon registry`, `interface`, `validate`, then the example's
The local build environment has setuptools but no `wheel` package, `build`
module, cached wheel, or `bdist_wheel` command. I ran setuptools `build_py`,
then assembled a standard `py3-none-any` wheel archive with Python's standard
library and installed it into a disposable venv using `pip --no-deps`.

Installed command-line journey completed outside the checkout with `PYTHONPATH`
unset, a malicious cwd `configs/slots.yaml`, and `HIVE_RESOURCE_FIXTURE=1`:
`registry`, `interface`, `validate`, `submit`, `run`, and `inspect`. The malicious
cwd file did not replace the shipped registry. Job `wo-3e5c72f681cee4f4` reached
`VERIFIED`, produced `audit.md`, `audit.json`, and `preview.zip`, and recorded
zero model calls. The final receipt reports mechanical output acceptance; it
does not issue the withheld VER marker.

The isolated fixture resource ledger uses finite local defaults, reports zero
spend and no canonical campaign identity, and the existing resource layer
continues to refuse live model calls in fixture mode. This validates packaging
and the local site tools with scratch-only accounting; it does not validate
canonical live resource accounting. The private `resource_amendment.json`,
which points to the canonical campaign store, is deliberately not packaged.

The custom-assembled wheel SHA-256 was
`667e1153d7ac3b20c7dd728e2c77c601a19c532497200061e360348206efa45c`.
Installed output SHA-256 values were:

| Output | SHA-256 |
| --- | --- |
| `audit.md` | `868d4900d2a0cc5a2e6fa8c839da1ac06d415ca7b63c521b4b95791f28489a26` |
| `audit.json` | `04fe8c6a9a1f0dc942fb67761a62699ce4d63bf6c66051f11bf9d80e6adb8520` |
| `preview.zip` | `82302fef7cf8383992f7d788cef14030a9309b1d0e089c0a8aeaecdebc9a3ceb` |

The six installed command receipts are saved beside the outside-checkout test
workspace as `registry-final.json`, `interface-final.json`,
`validate-final.json`, `submit-final.json`, `run-final.json`, and
`inspect-final.json`. Their SHA-256 values, respectively, are
`da2d74555c7dce40e6b9e0af0f039810fc396bbcc3ed9e569933bc52e384d42f`,
`3f64af4ba631482bfa8dd8ea6eaabe75224358dcc3cc8ff23f8d0277c104fead`,
`422d6d75305aa6f78a7e47af8bbc7280e1abe5175232cc3d0fe6330fb487dc4c`,
`5374a53b5af787baa68405e17ebca7e0c738643bf8d7f19e0c5a31b5f64f3720`,
`4edbff8717a9af5072dbE43578e13a0c9829ae4798fec5c8e4e0d485827505d7`,
and
`bd9319936a83fddc8544ab4deb225c0faf4acacee244fe6fb8a46a6c9916b374`.

Setuptools `build_py` includes `windows_speech.ps1`, which the existing
work-order descriptor hashes even for the site-only example. It also includes
the context policy used by dispatch preflight. The private resource amendment
and out-of-package goal type catalog are not bundled.
