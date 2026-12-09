# P07 speech tool adapter worker report

Worker: Claude Sonnet 5.5 (implementation sub-agent; no nested delegates, no model calls, no canonical jobs/devices/apps). Source `C:/hive-work/cmp`, branch `build/prototype`, HEAD `561aa33f0887cd6b1d135939e04327a4ba83fd87` proven by first command (dirty tree untouched). Hold `dk-e0c585c87318` read from `p07-coordinator-admission.json` (RESERVED, owner pid 27980, token 134409873934074911); pid alive and `_start_token(27980)` returned the same token before writes.

## Files written (only these, all NEW)

| File | sha256 |
|---|---|
| `src/hive/speech_tools.py` | `7f9f4ff6e406491696c8dc819ad2accc6eb9834c885e7a3639922890dee2bc0e` |
| `src/hive/windows_speech.ps1` | `122d0a8b1dda59b1e9d3cb717f21505a64602e3e9b77cc0df406da61389e0e38` |
| `tests/test_speech_tools.py` | `39efbedaa98de980ff7ee3ffefda24333fd7557252ce8d21da1f300ea9422370` |
| `cohesive/p07-speech-worker.md` | this file (not self-hashed) |

No scratch dir was needed (`cohesive/p07-scratch/speech` not created). No file deleted. The wrapper left its own receipts `p07-speech-{8eda1e9a,885d8038,d47dda38}.json/.xml` in `cohesive/` (first run had my own test bug; second and third passed).

## Interface (same shape as `site_tools.py` / `mom_capture_tools.py`)

- `CAPABILITIES = {"speech.transcribe": {"file": "speech-receipt.json", "transcript": "native-transcript.json", "expect": ..., "actions": {"transcribe": None}}}`
- `execute(capability, packet) -> dict | None` ; `observe(capability, packet) -> {"ok","discrepancy","facts"}` ; `main()` CLI `python -m hive.speech_tools execute|observe` with JSON packet on stdin (8192-byte cap, fixed capability).
- Packet: `action="transcribe"`, `input` = absolute directory holding EXACTLY `speech.wav` + `grammar.json`, `artifact` = absolute `<private outdir>/speech-receipt.json` (outdir must not overlap input; links/junctions refused). `args` is `{}` or only `timeout_s` (int 1-30, default 15) and `min_confidence` (0-1, default 0). Anything else refuses.
- `grammar.json`: `{"schema":"hive-speech-grammar-v1","culture":"en-US","phrases":[...]}`, 1-32 unique phrases, lowercase letters/apostrophes/single spaces, <=8 words.
- `speech.wav`: uncompressed mono 16-bit PCM, 8-48 kHz, 0.1-20 s, <=8 MiB, not truncated.
- Outputs next to the artifact: `speech-receipt.json` (schema `hive-speech-receipt-v1`) and `native-transcript.json` (the helper's raw native JSON, canonical-dumped; receipt holds its sha256). `execute` returns `{artifact, files, outcome, text}`; invalid input / native failure / missing recognizer returns `None` (site style, nothing written). A genuine native no-recognition or below-`min_confidence` result IS written, as `outcome: "rejected"` with `reason` `no-recognition` | `low-confidence`.

Receipt retains: exact wav + grammar sha256/bytes and the grammar; WAV format, frames, duration, peak, rms; actual native recognizer id/description/culture, System.Speech assembly path, full name and sha256, native-reported audio format; times (`input_acquired_at` = file mtime, `input_read_at`, `recognition_started_at/ended_at` from the helper); result status/text/confidence/in_grammar/alternates; outcome/reason; provenance (sha256 of `speech_tools.py`, `windows_speech.ps1`, `powershell.exe`, fixed helper argv); scope statement.

Guards: native answer must match the fixed recognizer id, en-US, requested grammar (text in phrases), WAV sha256 before and after recognition equal to the bytes Python hashed, native audio format equal to the WAV header, sane confidence/timestamps, <=64 KiB; inputs re-read after recognition and must be byte-identical. Process target is fixed: `%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File <bundled windows_speech.ps1>`, request as ASCII JSON on stdin only, trimmed env, `subprocess.run` timeout (kills only that child; no image-name kill). No mic/default audio, network, model swap or daemon.

`observe` ignores any flag in the receipt: it re-reads and re-hashes current input bytes, re-validates WAV/grammar, REruns the native recognizer, rebuilds the whole receipt, and requires equality of every non-transient field (input hashes, wav, args, recognizer/assembly identity, provenance, scope), the native transcript hash and its agreement with the receipt result, same status/text/outcome/reason, and confidence within 0.02 of the rerun. `ok` is true only for outcome `accepted`; a rejected result returns `ok:false` "speech was rejected: <reason>" with facts.

## Registry snippet for the integrator (existing source is yours; nothing applied)

```python
# work_orders.py (where site_tools.CAPABILITIES is merged, ~L136/171/181)
from .speech_tools import CAPABILITIES as SPEECH
specs = {**site_specs, **SPEECH}
# _BUILTIN_IMPL (~L176): pin both files for the descriptor/source_pins identity
_BUILTIN_IMPL["speech.transcribe"] = ("speech_tools.py", "windows_speech.ps1")
# dispatch (~L563)
from . import site_tools, speech_tools
mod = speech_tools if name.startswith("speech.") else site_tools
return (mod.observe if verify else mod.execute)(name, packet)
# compositions.py ~L549: builtin_tools_sha256 should also cover speech_tools.py + windows_speech.ps1
```

## Tests

`PYTHONPATH=C:/hive-work/cmp/src PYTHONDONTWRITEBYTECODE=1 python -X utf8 -B build/engine-20261204/cohesive/p07-check.py speech --mib 24 -- tests/test_speech_tools.py -rs` -> **36 passed, 1 skipped**, exit 0, `same_source: true`, measured 2,775,317 bytes of 24 MiB declared. Final receipt `build/engine-20261204/cohesive/p07-speech-d47dda38.json` (+ `.xml`); disk lease `dk-9e14157e910f` RELEASED. The skip is the file-symlink test (symlink creation not permitted for this user); the Windows junction-input test ran and passed.

Coverage: forged receipt with caller `ok:true`; changed audio, grammar, transcript, missing receipt; disagreeing native rerun; no-recognition and low-confidence rejection; out-of-grammar/other-recognizer/wrong-hash/bad-assembly/bad-confidence native results refused; input mutated during recognition; missing recognizer; 8 malformed/unsupported WAV kinds refused BEFORE native launch; 11 invalid grammars; path/args/overlap/extra-file guards; CLI over stdin. Real native tests (not mocked) copied the read-only calibration `speech-0/1/2.wav` into test temp and recognized "show the purple studio" / "pause the scene" / "resume the scene" with assembly sha256 equal to `a5824a64...efdaefe38`, observer rerun ok; a generated silence WAV was rejected as `no-recognition`.

## Limits

- Timestamped file ingestion of synthetic David-voice calibration WAVs, not live microphone qualification, not general ASR, and success means only "engine selected a grammar phrase above `min_confidence`"; no speaker/semantic claim. This worker did not regenerate any source WAV and did not judge audible quality.
- Mono 16-bit PCM only (stereo/8-bit/compressed refused); `ponytail:` comment marks where to widen.
- Confidence reruns assumed within 0.02; observed identical-bytes reruns pass, but a future engine/OS update changing the assembly hash makes old receipts fail the rerun comparison (by design: identity is actual, not pinned).
- Observe costs one native recognition (~1 s) per call. `-ExecutionPolicy Bypass` applies only to the one fixed bundled `-File`.
- Not tested: file symlink (permission), non-en-US recognizers (refused by design), concurrent recognizers.
- Actual usage: Sonnet 5.5, token/cache/subscription usage unknown. No provider/model other than that; failed calls: none beyond one self-inflicted test assertion bug (first wrapper run, fixed).

## Release

All four owned files and the speech scratch path are released back to the coordinator; the shared Opus integrator owns the registry/descriptor wiring above. No further edits will be made by this worker.
