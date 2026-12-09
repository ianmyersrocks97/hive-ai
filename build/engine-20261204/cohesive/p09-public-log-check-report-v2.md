# Public-log checker v2: scoped symlink-spy alternative

**Baseline discriminates: three target failures, all 17 scoped retention checks pass.** The original three public reserved-vram logs still fail on the unfixed staged baseline. Labels/runtime attribution and existing status behavior remain unchanged. Three canonical ReadOnlyStore handles explicitly closed; no audit violation.

V2 retains the **actual NTFS junction escape** test. New deterministic file-symlink and resolve-escape spies use only artificial scratch aliases/protected targets. Path.is_symlink, Path.resolve and os.path.realpath observations are installed and calibrated; an independent audit barrier watches alias and target. Both cases recorded **zero protected read attempts**. Baseline rejects the protected names before filesystem observations beyond calibration; this does not claim a particular candidate helper API was exercised.

**Actual file-symlink execution on this host is UNKNOWN, not PASS.** V2 creates no OS file symlink, changes no permissions and accesses no real private inputs. Scoped candidate acceptance cannot establish that host capability. Actual junction behavior remains a required real-path case.

All five v1 files remain byte-identical. Strict v1 result and WinError 1314 (required privilege not held) remain at C:\hive-work\p09-checks\public-log-independent-v1\baseline-check-001\result.json. V2 is separately authorized and frozen at 2026-12-06T19:11:01Z before any candidate output was used.

Pins:

- V2 checker: 9f51fe871f039c3883acc06085b0688ea6b6e557377396a043e76b67a79a9c7b
- V2 acceptance: 892a7b7085f190f8c7df622ab4721dd3d0d486706ba702efd15250f31846bae6
- V2 baseline result: 78df22f93caad28c7485222912fad8a8ff1de6bbb4bbbd895f63c3bfd0b611dc
- Unchanged v1 checker: 12e18a5e9d495b6ed4ee45239c6c8708b9711b4395ecd100716de373020cb2d3
- Unchanged v1 acceptance: 701cecb11a939573003603d5fc7540c9daa5392738280ff92e7493af56aac4f7

The v2 contract preserves allowed file, source group, Qwen base-only backend, frozen source asset, 1508-token initial input measurement, 2048/512 limits and default repair behavior. Root still freezes final shared overlay, remeasures actual packets and owns CPU-window dispatch. Checker/acceptance/case outputs remain outside candidate context.

Scratch was admitted by dk-2067221dd7dc before fixture writes and read back RELEASED/ok. Root hold dk-bb2e4055a3ec reverified RESERVED with PID 21792/token 134410452943140077 and matching live token before new report writes. No shared edit, candidate patch, model/torch/GPU/supervisor action, nested agent, cleanup, private input or OS permission change.
