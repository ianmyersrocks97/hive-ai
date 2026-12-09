"""Fixed, local-only grammar command recognition over one supplied WAV file.

``speech.transcribe`` runs the installed Windows System.Speech recognizer
``MS-1033-80-DESK`` (en-US) through the bundled ``windows_speech.ps1`` helper on
``input/speech.wav`` constrained to the phrases in ``input/grammar.json``. It
reads files only: no microphone or default audio device, no model swap, no
caller-chosen process. The receipt proves which bytes and which native result
were bound; it is not general ASR, speaker identification, or semantic truth
beyond "the engine chose one of these grammar phrases".
"""

from __future__ import annotations

import array
import datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import wave

CAPABILITIES = {
    "speech.transcribe": {
        "file": "speech-receipt.json",
        "transcript": "native-transcript.json",
        "expect": "Recognize the supplied WAV against its explicit grammar and verify the receipt by re-binding bytes and the native result.",
        "actions": {"transcribe": None},
    },
}

SCHEMA = "hive-speech-receipt-v1"
GRAMMAR_SCHEMA = "hive-speech-grammar-v1"
RECOGNIZER_ID = "MS-1033-80-DESK"
CULTURE = "en-US"
INPUT_NAMES = ("speech.wav", "grammar.json")
MAX_WAV_BYTES = 8 * 1024 * 1024
MAX_GRAMMAR_BYTES = 8 * 1024
MAX_PHRASES = 32
MAX_WORDS = 8
MAX_NATIVE_BYTES = 64 * 1024
MIN_SECONDS, MAX_SECONDS = 0.1, 20.0
MIN_RATE, MAX_RATE = 8000, 48000
DEFAULT_TIMEOUT_S = 15
CONFIDENCE_TOLERANCE = 0.02  # rerun drift allowed between two native recognitions of the same bytes
SCOPE = ("Grammar-constrained command recognition of one supplied PCM WAV by the fixed local "
         "Windows recognizer; timestamped file ingestion, not microphone capture; no free-text ASR "
         "or meaning beyond the listed phrases.")
HELPER = Path(__file__).with_name("windows_speech.ps1")
_PHRASE = re.compile(r"[a-z][a-z' ]*")
_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z")
_SHA = re.compile(r"[0-9a-f]{64}")
_TRANSIENT = frozenset({"times", "result", "transcript", "outcome", "reason"})


class SpeechToolError(ValueError):
    """Input, native result, or artifact violated the speech-tool contract."""


# ---------- path and file guards (same rules as site_tools) ----------

def _resolved(path: Path) -> Path:
    try:
        return path.resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise SpeechToolError(f"cannot safely resolve path: {path}") from exc


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _is_link_or_junction(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        attributes = getattr(path.lstat(), "st_file_attributes", 0)
        return bool(attributes & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise SpeechToolError(f"cannot inspect path safely: {path}") from exc


def _input_root(packet: dict) -> Path:
    raw = packet.get("input")
    if not isinstance(raw, str) or not Path(raw).is_absolute():
        raise SpeechToolError("input must be an absolute directory")
    if _is_link_or_junction(Path(raw)):
        raise SpeechToolError("input root cannot be a symlink or junction")
    root = _resolved(Path(raw))
    if not root.is_dir():
        raise SpeechToolError("input directory is unavailable")
    if {entry.name for entry in root.iterdir()} != set(INPUT_NAMES):
        raise SpeechToolError("input must contain exactly speech.wav and grammar.json")
    return root


def _artifact(packet: dict, name: str, root: Path) -> Path:
    raw = packet.get("artifact")
    if not isinstance(raw, str) or not Path(raw).is_absolute():
        raise SpeechToolError("artifact must be an absolute path")
    artifact = Path(os.path.abspath(raw))
    outdir = _resolved(artifact.parent)
    if _inside(outdir, root) or _inside(root, outdir):
        raise SpeechToolError("artifact output directory must not overlap input")
    if _is_link_or_junction(artifact.parent) or _is_link_or_junction(artifact) or _resolved(artifact).parent != outdir:
        raise SpeechToolError("artifact must be a regular file in its private output directory")
    if artifact.name != name:
        raise SpeechToolError(f"artifact must be named {name}")
    return artifact


def _read_input(root: Path, name: str, limit: int) -> tuple[bytes, float]:
    path = root / name
    if _is_link_or_junction(path) or not path.is_file():
        raise SpeechToolError(f"{name} must be a regular file")
    try:
        info = path.stat()
        if info.st_size > limit:
            raise SpeechToolError(f"{name} exceeds byte limit")
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
    except OSError as exc:
        raise SpeechToolError(f"cannot read {name}") from exc
    if len(data) > limit or not data:
        raise SpeechToolError(f"{name} is empty or exceeds byte limit")
    return data, info.st_mtime


def _utc(seconds: float | None = None) -> str:
    moment = datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc) if seconds is not None \
        else datetime.datetime.now(datetime.timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------- request validation ----------

def _args(packet: dict) -> dict:
    raw = packet.get("args", {})
    if raw is None:
        raw = {}
    if not isinstance(raw, dict) or set(raw) - {"timeout_s", "min_confidence"}:
        raise SpeechToolError("args may only contain timeout_s and min_confidence")
    timeout = raw.get("timeout_s", DEFAULT_TIMEOUT_S)
    confidence = raw.get("min_confidence", 0.0)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 30:
        raise SpeechToolError("timeout_s must be an integer from 1 to 30")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise SpeechToolError("min_confidence must be a number from 0 to 1")
    return {"timeout_s": timeout, "min_confidence": float(confidence)}


def _grammar(data: bytes) -> dict:
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SpeechToolError("grammar.json must be UTF-8 JSON") from exc
    if not isinstance(raw, dict) or set(raw) != {"schema", "culture", "phrases"} \
            or raw["schema"] != GRAMMAR_SCHEMA or raw["culture"] != CULTURE:
        raise SpeechToolError(f"grammar.json must be {{schema: {GRAMMAR_SCHEMA}, culture: {CULTURE}, phrases: [...]}}")
    phrases = raw["phrases"]
    if not isinstance(phrases, list) or not 1 <= len(phrases) <= MAX_PHRASES:
        raise SpeechToolError(f"grammar needs 1 to {MAX_PHRASES} phrases")
    for phrase in phrases:
        if not isinstance(phrase, str) or not _PHRASE.fullmatch(phrase) or phrase != phrase.strip() \
                or "  " in phrase or len(phrase.split()) > MAX_WORDS or len(phrase) > 80:
            raise SpeechToolError("grammar phrases must be lowercase letters/apostrophes, single spaces, at most 8 words")
    if len(set(phrases)) != len(phrases):
        raise SpeechToolError("grammar phrases must be unique")
    return {"culture": CULTURE, "phrases": list(phrases)}


def _wav(data: bytes) -> dict:
    # ponytail: mono 16-bit PCM only; the proven path is 22.05 kHz mono. Widen when a real source needs it.
    try:
        with wave.open(io.BytesIO(data), "rb") as stream:
            channels, width, rate = stream.getnchannels(), stream.getsampwidth(), stream.getframerate()
            frames, kind = stream.getnframes(), stream.getcomptype()
            pcm = stream.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise SpeechToolError(f"speech.wav is not readable PCM WAV: {exc}") from exc
    if kind != "NONE" or width != 2 or channels != 1 or not MIN_RATE <= rate <= MAX_RATE:
        raise SpeechToolError("speech.wav must be uncompressed mono 16-bit PCM from 8 to 48 kHz")
    if frames <= 0 or len(pcm) != frames * 2:
        raise SpeechToolError("speech.wav data is empty or truncated")
    seconds = frames / rate
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise SpeechToolError("speech.wav duration must be from 0.1 to 20 seconds")
    samples = array.array("h")
    samples.frombytes(pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    peak = max(abs(s) for s in samples)
    rms = math.sqrt(sum(s * s for s in samples) / len(samples))
    return {"format": "PCM", "channels": channels, "bits": 16, "sample_rate": rate, "frames": frames,
            "duration_s": round(seconds, 6), "peak": peak, "rms": round(rms, 3)}


# ---------- native seam ----------

def _powershell() -> Path:
    root = os.environ.get("SystemRoot")
    exe = Path(root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe") if root else None
    if sys.platform != "win32" or exe is None or not exe.is_file() or _is_link_or_junction(exe):
        raise SpeechToolError("Windows PowerShell is unavailable; native speech recognition cannot run")
    return exe


def _run_native(request: dict, timeout: int) -> dict:
    """Run the one fixed helper; ``request`` travels as ASCII JSON on stdin only."""
    exe = _powershell()
    env = {k: os.environ[k] for k in ("SystemRoot", "windir", "TEMP", "TMP") if k in os.environ}
    env["PATH"] = str(exe.parent)
    argv = [str(exe), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(HELPER)]
    try:
        proc = subprocess.run(argv, input=json.dumps(request).encode("ascii"), capture_output=True,
                              timeout=timeout + 30, env=env, cwd=os.environ.get("SystemRoot"), check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SpeechToolError(f"native recognizer did not complete: {exc}") from exc
    if len(proc.stdout) > MAX_NATIVE_BYTES:
        raise SpeechToolError("native recognizer output exceeds 64 KiB")
    try:
        native = json.loads(proc.stdout.decode("utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise SpeechToolError("native recognizer returned no JSON") from exc
    if proc.returncode != 0 or not isinstance(native, dict) or "error" in native:
        raise SpeechToolError(f"native recognizer failed: {native.get('error')} {native.get('detail', '')}".strip()
                              if isinstance(native, dict) else "native recognizer failed")
    return native


def _check_native(native: dict, request: dict, wav: dict, wav_sha: str) -> dict:
    """Refuse any native answer that does not match what we asked and the bytes we hold."""
    try:
        recognizer, assembly = native["recognizer"], native["assembly"]
        audio, result = native["audio_format"], native["result"]
        if native["schema"] != "hive-native-speech-v1" or recognizer["id"] != RECOGNIZER_ID \
                or recognizer["culture"] != CULTURE:
            raise SpeechToolError("native recognizer identity differs from the fixed recognizer")
        if native["wav_sha256_before"] != wav_sha or native["wav_sha256_after"] != wav_sha:
            raise SpeechToolError("speech.wav changed while it was being recognized")
        if not _SHA.fullmatch(assembly["sha256"]):
            raise SpeechToolError("native assembly identity is malformed")
        if (audio["sample_rate"], audio["bits"], audio["channels"]) != (wav["sample_rate"], wav["bits"], wav["channels"]):
            raise SpeechToolError("native audio format differs from the WAV header")
        for key in ("recognition_started_at", "recognition_ended_at"):
            if not isinstance(native[key], str) or not _STAMP.fullmatch(native[key]):
                raise SpeechToolError("native recognition time is malformed")
        status = result["status"]
        if status == "recognized":
            confidence = result["confidence"]
            if result["text"] not in request["phrases"] or isinstance(confidence, bool) \
                    or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise SpeechToolError("native result is outside the grammar or has bad confidence")
        elif status != "no-recognition" or result["text"] is not None:
            raise SpeechToolError("native result status is not recognized or no-recognition")
    except (KeyError, TypeError) as exc:
        raise SpeechToolError(f"native result is malformed: {exc!r}") from exc
    return native


# ---------- recognition ----------

def _recognize(root: Path, args: dict) -> tuple[dict, bytes]:
    """Bind actual input bytes, run the native recognizer, return (receipt, transcript bytes)."""
    wav_bytes, mtime = _read_input(root, "speech.wav", MAX_WAV_BYTES)
    grammar_bytes, _ = _read_input(root, "grammar.json", MAX_GRAMMAR_BYTES)
    read_at = _utc()
    wav, grammar = _wav(wav_bytes), _grammar(grammar_bytes)
    wav_sha, grammar_sha = _sha(wav_bytes), _sha(grammar_bytes)
    request = {"wav": str(root / "speech.wav"), "phrases": grammar["phrases"], "culture": CULTURE,
               "recognizer_id": RECOGNIZER_ID, "timeout_s": args["timeout_s"]}
    native = _check_native(_run_native(request, args["timeout_s"]), request, wav, wav_sha)
    # Files must still be the exact bytes we hashed after the native engine finished.
    if _read_input(root, "speech.wav", MAX_WAV_BYTES)[0] != wav_bytes \
            or _read_input(root, "grammar.json", MAX_GRAMMAR_BYTES)[0] != grammar_bytes:
        raise SpeechToolError("input changed during recognition")

    result = native["result"]
    status, text, confidence = result["status"], result["text"], result["confidence"]
    if status != "recognized":
        outcome, reason = "rejected", "no-recognition"
    elif confidence < args["min_confidence"]:
        outcome, reason = "rejected", "low-confidence"
    else:
        outcome, reason = "accepted", ""
    transcript = (json.dumps(native, sort_keys=True, indent=2) + "\n").encode("utf-8")
    exe = _powershell()
    receipt = {
        "schema": SCHEMA, "capability": "speech.transcribe", "action": "transcribe", "args": args,
        "input": {"dir": str(root), "speech_wav": {"name": "speech.wav", "sha256": wav_sha, "bytes": len(wav_bytes)},
                  "grammar_json": {"name": "grammar.json", "sha256": grammar_sha, "bytes": len(grammar_bytes)},
                  "grammar": grammar},
        "wav": wav,
        "recognizer": {**{k: native["recognizer"][k] for k in ("id", "description", "culture", "name")},
                       "assembly_location": native["assembly"]["location"],
                       "assembly_full_name": native["assembly"]["full_name"],
                       "assembly_sha256": native["assembly"]["sha256"],
                       "native_audio_format": native["audio_format"]},
        "provenance": {"speech_tools_sha256": _sha(Path(__file__).read_bytes()),
                       "windows_speech_sha256": _sha(HELPER.read_bytes()),
                       "powershell_exe": str(exe), "powershell_sha256": _sha(exe.read_bytes()),
                       "helper_argv": ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", HELPER.name]},
        "scope": SCOPE,
        "times": {"input_acquired_at": _utc(mtime), "input_read_at": read_at,
                  "recognition_started_at": native["recognition_started_at"],
                  "recognition_ended_at": native["recognition_ended_at"]},
        "result": {"status": status, "text": text, "confidence": confidence,
                   "in_grammar": text in grammar["phrases"] if text is not None else None,
                   "audio_duration_s": result.get("audio_duration_s"), "alternates": result.get("alternates", [])},
        "outcome": outcome, "reason": reason,
        "transcript": {"file": CAPABILITIES["speech.transcribe"]["transcript"], "sha256": _sha(transcript)},
    }
    return receipt, transcript


def execute(capability, packet) -> dict | None:
    """Write speech-receipt.json + native-transcript.json; invalid input or native failure returns ``None``."""
    try:
        if capability not in CAPABILITIES or not isinstance(packet, dict) or packet.get("action") != "transcribe":
            return None
        args = _args(packet)
        root = _input_root(packet)
        spec = CAPABILITIES[capability]
        artifact = _artifact(packet, spec["file"], root)
        transcript_path = artifact.with_name(spec["transcript"])
        if _is_link_or_junction(transcript_path):
            raise SpeechToolError("transcript path cannot be a link")
        receipt, transcript = _recognize(root, args)
        artifact.parent.mkdir(parents=True, exist_ok=True)
        transcript_path.write_bytes(transcript)
        artifact.write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="utf-8", newline="\n")
        return {"artifact": str(artifact), "files": [str(artifact), str(transcript_path)],
                "outcome": receipt["outcome"], "text": receipt["result"]["text"]}
    except (OSError, SpeechToolError, ValueError):
        return None


def _fail(message: str, facts: dict | None = None) -> dict:
    return {"ok": False, "discrepancy": message, "facts": facts or {}}


def observe(capability, packet) -> dict:
    """Independently re-bind current bytes and rerun the native recognizer; trust no flag in the receipt."""
    if capability not in CAPABILITIES or not isinstance(packet, dict):
        return _fail("unknown capability or invalid packet")
    if packet.get("action") != "transcribe":
        return _fail("unsupported action")
    try:
        args = _args(packet)
        root = _input_root(packet)
        spec = CAPABILITIES[capability]
        artifact = _artifact(packet, spec["file"], root)
        transcript_path = artifact.with_name(spec["transcript"])
        if _is_link_or_junction(artifact) or _is_link_or_junction(transcript_path):
            return _fail("receipt or transcript is a link")
        try:
            saved = json.loads(artifact.read_text(encoding="utf-8"))
            transcript_bytes = transcript_path.read_bytes()
            native_saved = json.loads(transcript_bytes.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            return _fail(f"speech evidence unavailable or invalid: {exc}")
        fresh, _ = _recognize(root, args)
        if not isinstance(saved, dict) or set(saved) != set(fresh):
            return _fail("receipt fields differ from an independently recomputed receipt")
        stable = sorted(k for k in fresh if k not in _TRANSIENT)
        changed = [k for k in stable if saved[k] != fresh[k]]
        if changed:
            where = "input bytes or grammar" if "input" in changed else ", ".join(changed)
            return _fail(f"receipt differs from current input/native identity: {where}", {"changed": changed})
        recorded = saved["transcript"]
        if not isinstance(recorded, dict) or _sha(transcript_bytes) != recorded.get("sha256"):
            return _fail("native transcript was changed after the receipt")
        got, want = saved["result"], native_saved.get("result") if isinstance(native_saved, dict) else None
        if not isinstance(got, dict) or not isinstance(want, dict) \
                or any(got.get(k) != want.get(k) for k in ("status", "text", "confidence")):
            return _fail("receipt result does not match its native transcript")
        now = fresh["result"]
        facts = {"text": now["text"], "confidence": now["confidence"], "status": now["status"],
                 "saved_text": got["text"], "saved_confidence": got["confidence"], "outcome": fresh["outcome"],
                 "wav_sha256": fresh["input"]["speech_wav"]["sha256"],
                 "grammar_sha256": fresh["input"]["grammar_json"]["sha256"],
                 "recognizer": fresh["recognizer"]["id"], "assembly_sha256": fresh["recognizer"]["assembly_sha256"],
                 "scope": SCOPE}
        old, new = got["confidence"], now["confidence"]
        drift = abs(old - new) if old is not None and new is not None else (0 if old == new else 1)
        if got["status"] != now["status"] or got["text"] != now["text"] or drift > CONFIDENCE_TOLERANCE \
                or saved["outcome"] != fresh["outcome"] or saved["reason"] != fresh["reason"]:
            return _fail("independent native rerun disagrees with the saved receipt", facts)
        if fresh["outcome"] != "accepted":
            return _fail(f"speech was rejected: {fresh['reason']}", facts)
        return {"ok": True, "discrepancy": "", "facts": facts}
    except (OSError, SpeechToolError, ValueError) as exc:
        return _fail(f"invalid speech input: {exc}")


def main():
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in {"execute", "observe"}:
            raise ValueError("Expected execute or observe")
        raw = sys.stdin.buffer.read(8193)
        if len(raw) > 8192:
            raise ValueError("Packet exceeds 8192 bytes")
        packet = json.loads(raw)
        result = (execute if sys.argv[1] == "execute" else observe)("speech.transcribe", packet)
        print(json.dumps(result if result is not None else {"ok": False, "discrepancy": "speech.transcribe refused or failed", "facts": {}}))
        return 0 if result is not None else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "discrepancy": str(exc), "facts": {}}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
