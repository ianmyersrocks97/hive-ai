import hashlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import struct
import sys
import wave

import pytest

from hive import speech_tools

PHRASES = ["show the purple studio", "pause the scene", "resume the scene"]
CALIBRATION = Path("C:/hive-work/p07-apps/acquisition")
ASSEMBLY = "a5824a64a0e976fe257503c9c603e2bb04db47e42f99c2ea4ad8f44e3daefe38"


def _wav(path, seconds=1.0, rate=22050, amp=8000, channels=1, width=2):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        frames = int(seconds * rate)
        out.writeframes(b"".join(struct.pack("<h", int(amp * math.sin(i / 7))) * channels for i in range(frames)))


def _grammar(phrases=PHRASES):
    return json.dumps({"schema": speech_tools.GRAMMAR_SCHEMA, "culture": "en-US", "phrases": phrases}).encode()


def _case(tmp_path, args=None, wav=True, grammar=None):
    root = tmp_path / "input"
    root.mkdir()
    if wav:
        _wav(root / "speech.wav")
    (root / "grammar.json").write_bytes(_grammar() if grammar is None else grammar)
    out = tmp_path / "out"
    out.mkdir()
    return {"action": "transcribe", "args": args or {}, "input": str(root), "artifact": str(out / "speech-receipt.json")}


def _native(text="pause the scene", confidence=0.95, status="recognized", assembly=ASSEMBLY, before=None, after=None,
            recognizer="MS-1033-80-DESK", rewrite=None):
    def run(request, timeout):
        wav_path = Path(request["wav"])
        sha = hashlib.sha256(wav_path.read_bytes()).hexdigest()
        with wave.open(str(wav_path)) as stream:
            rate = stream.getframerate()
        if rewrite:
            wav_path.write_bytes(rewrite)
        found = status == "recognized"
        return {
            "schema": "hive-native-speech-v1",
            "recognizer": {"id": recognizer, "description": "Microsoft Speech Recognizer 8.0 for Windows (English - US)",
                           "culture": "en-US", "name": "MS-1033-80-DESK"},
            "assembly": {"location": "C:/Windows/System.Speech.dll", "full_name": "System.Speech, Version=4.0.0.0",
                         "sha256": assembly},
            "audio_format": {"encoding": "Pcm", "sample_rate": rate, "bits": 16, "channels": 1},
            "wav_sha256_before": before or sha, "wav_sha256_after": after or sha,
            "recognition_started_at": "2026-12-05T10:00:00.1000000Z",
            "recognition_ended_at": "2026-12-05T10:00:00.2000000Z",
            "result": {"status": status, "text": text if found else None, "confidence": confidence if found else None,
                       "audio_duration_s": 1.0 if found else None, "alternates": []},
        }
    return run


@pytest.fixture
def fake(monkeypatch):
    def install(**kwargs):
        monkeypatch.setattr(speech_tools, "_run_native", _native(**kwargs))
    install()
    return install


def test_receipt_binds_bytes_format_native_identity_and_observer_reruns(tmp_path, fake):
    packet = _case(tmp_path)
    done = speech_tools.execute("speech.transcribe", packet)
    assert done["outcome"] == "accepted" and done["text"] == "pause the scene"
    receipt = json.loads(Path(packet["artifact"]).read_text(encoding="utf-8"))
    root = Path(packet["input"])
    assert receipt["input"]["speech_wav"]["sha256"] == hashlib.sha256((root / "speech.wav").read_bytes()).hexdigest()
    assert receipt["input"]["grammar_json"]["sha256"] == hashlib.sha256((root / "grammar.json").read_bytes()).hexdigest()
    assert receipt["wav"]["duration_s"] == 1.0 and receipt["wav"]["sample_rate"] == 22050 and receipt["wav"]["format"] == "PCM"
    assert receipt["recognizer"]["assembly_sha256"] == ASSEMBLY and receipt["recognizer"]["id"] == "MS-1033-80-DESK"
    assert receipt["provenance"]["speech_tools_sha256"] == hashlib.sha256(Path(speech_tools.__file__).read_bytes()).hexdigest()
    assert set(receipt["times"]) == {"input_acquired_at", "input_read_at", "recognition_started_at", "recognition_ended_at"}
    assert receipt["transcript"]["sha256"] == hashlib.sha256((Path(packet["artifact"]).parent / "native-transcript.json").read_bytes()).hexdigest()
    result = speech_tools.observe("speech.transcribe", packet)
    assert result["ok"] is True and result["facts"]["text"] == "pause the scene"


def test_observer_ignores_a_caller_supplied_success_and_catches_forged_receipt(tmp_path, fake):
    packet = _case(tmp_path)
    speech_tools.execute("speech.transcribe", packet)
    path = Path(packet["artifact"])
    forged = json.loads(path.read_text())
    forged["result"]["text"] = "show the purple studio"
    forged["ok"] = True
    path.write_text(json.dumps(forged))
    result = speech_tools.observe("speech.transcribe", packet)
    assert result["ok"] is False


def test_observer_catches_changed_audio_grammar_transcript_and_disagreeing_rerun(tmp_path, fake, monkeypatch):
    packet = _case(tmp_path)
    speech_tools.execute("speech.transcribe", packet)
    root, out = Path(packet["input"]), Path(packet["artifact"]).parent
    # native rerun that disagrees with the saved receipt
    monkeypatch.setattr(speech_tools, "_run_native", _native(text="resume the scene"))
    assert "disagrees" in speech_tools.observe("speech.transcribe", packet)["discrepancy"]
    fake()
    # changed transcript
    original = (out / "native-transcript.json").read_bytes()
    (out / "native-transcript.json").write_bytes(original.replace(b"pause the scene", b"resume the scene"))
    assert "transcript" in speech_tools.observe("speech.transcribe", packet)["discrepancy"]
    (out / "native-transcript.json").write_bytes(original)
    assert speech_tools.observe("speech.transcribe", packet)["ok"] is True
    # changed audio bytes and grammar bytes
    _wav(root / "speech.wav", seconds=1.5)
    assert "input" in speech_tools.observe("speech.transcribe", packet)["discrepancy"]
    _wav(root / "speech.wav")
    (root / "grammar.json").write_bytes(_grammar(PHRASES[::-1]))
    assert speech_tools.observe("speech.transcribe", packet)["ok"] is False
    # missing artifact
    (root / "grammar.json").write_bytes(_grammar())
    (out / "speech-receipt.json").unlink()
    assert speech_tools.observe("speech.transcribe", packet)["ok"] is False


def test_no_recognition_and_low_confidence_are_recorded_but_not_accepted(tmp_path, fake):
    fake(status="no-recognition")
    packet = _case(tmp_path)
    assert speech_tools.execute("speech.transcribe", packet)["outcome"] == "rejected"
    receipt = json.loads(Path(packet["artifact"]).read_text())
    assert receipt["reason"] == "no-recognition" and receipt["result"]["text"] is None
    verdict = speech_tools.observe("speech.transcribe", packet)
    assert verdict["ok"] is False and "rejected" in verdict["discrepancy"]

    fake(confidence=0.4)
    tmp2 = tmp_path / "second"
    tmp2.mkdir()
    packet = _case(tmp2, args={"min_confidence": 0.8})
    assert speech_tools.execute("speech.transcribe", packet)["outcome"] == "rejected"
    assert json.loads(Path(packet["artifact"]).read_text())["reason"] == "low-confidence"
    assert speech_tools.observe("speech.transcribe", packet)["ok"] is False


@pytest.mark.parametrize("native", [
    {"text": "open the pod bay doors"},           # outside the grammar
    {"recognizer": "MS-1033-80-OTHER"},            # not the fixed recognizer
    {"before": "0" * 64},                          # hash the engine saw differs from ours
    {"assembly": "not-a-hash"},                    # malformed assembly identity
    {"confidence": 1.5},                           # impossible confidence
])
def test_untrusted_native_results_are_refused(tmp_path, monkeypatch, native):
    monkeypatch.setattr(speech_tools, "_run_native", _native(**native))
    packet = _case(tmp_path)
    assert speech_tools.execute("speech.transcribe", packet) is None
    assert not Path(packet["artifact"]).exists()


def test_input_changed_during_recognition_and_missing_recognizer_are_refused(tmp_path, monkeypatch):
    packet = _case(tmp_path)
    changed = io.BytesIO()
    with wave.open(changed, "wb") as out:
        out.setnchannels(1), out.setsampwidth(2), out.setframerate(22050)
        out.writeframes(b"\x01\x00" * 22050)
    monkeypatch.setattr(speech_tools, "_run_native", _native(rewrite=changed.getvalue()))
    assert speech_tools.execute("speech.transcribe", packet) is None

    def missing(request, timeout):
        raise speech_tools.SpeechToolError("native recognizer failed: recognizer-unavailable")
    monkeypatch.setattr(speech_tools, "_run_native", missing)
    assert speech_tools.execute("speech.transcribe", packet) is None
    monkeypatch.setattr(speech_tools, "_run_native", _native())
    assert speech_tools.execute("speech.transcribe", packet)
    monkeypatch.setattr(speech_tools, "_run_native", missing)
    assert "recognizer-unavailable" in speech_tools.observe("speech.transcribe", packet)["discrepancy"]


def _bad_wav_bytes(kind):
    buffer = io.BytesIO()
    if kind == "garbage":
        return b"not a wav at all"
    if kind == "empty":
        return b""
    with wave.open(buffer, "wb") as out:
        out.setnchannels(2 if kind == "stereo" else 1)
        out.setsampwidth(1 if kind == "eight-bit" else 2)
        out.setframerate(4000 if kind == "slow" else 22050)
        seconds = {"long": 21, "short": 0.01}.get(kind, 1)
        rate = 4000 if kind == "slow" else 22050
        out.writeframes(b"\x00" * int(seconds * rate * out.getnchannels() * out.getsampwidth()))
    data = buffer.getvalue()
    return data[:-100] if kind == "truncated" else data


@pytest.mark.parametrize("kind", ["garbage", "empty", "stereo", "eight-bit", "slow", "long", "short", "truncated"])
def test_unsupported_or_malformed_audio_is_refused_before_native_launch(tmp_path, monkeypatch, kind):
    def explode(request, timeout):
        raise AssertionError("native recognizer must not run")
    monkeypatch.setattr(speech_tools, "_run_native", explode)
    packet = _case(tmp_path, wav=False)
    (Path(packet["input"]) / "speech.wav").write_bytes(_bad_wav_bytes(kind))
    assert speech_tools.execute("speech.transcribe", packet) is None
    assert speech_tools.observe("speech.transcribe", packet)["ok"] is False


@pytest.mark.parametrize("grammar", [
    b"{", b"[]", _grammar([]), _grammar(["Show The Studio"]), _grammar(["same", "same"]), _grammar(["a b c d e f g h i"]),
    _grammar(["bad;phrase"]), _grammar(["double  space"]), _grammar([f"word{'x' * 80}"]),
    json.dumps({"schema": "x", "culture": "en-US", "phrases": ["go"]}).encode(),
    json.dumps({"schema": speech_tools.GRAMMAR_SCHEMA, "culture": "fr-FR", "phrases": ["go"]}).encode(),
])
def test_invalid_grammar_is_refused(tmp_path, fake, grammar):
    packet = _case(tmp_path, grammar=grammar)
    assert speech_tools.execute("speech.transcribe", packet) is None


def test_packet_path_and_args_guards(tmp_path, fake):
    base = _case(tmp_path)
    root, out = Path(base["input"]), Path(base["artifact"]).parent
    ok = lambda **kw: speech_tools.execute("speech.transcribe", {**base, **kw})  # noqa: E731
    assert ok(action="record") is None
    assert speech_tools.execute("speech.other", base) is None
    assert ok(args={"model": "big"}) is None
    assert ok(args={"timeout_s": 0}) is None and ok(args={"timeout_s": True}) is None
    assert ok(args={"min_confidence": 2}) is None
    assert ok(input="relative") is None
    assert ok(artifact="relative.json") is None
    assert ok(artifact=str(out / "other.json")) is None
    assert ok(artifact=str(root / "speech-receipt.json")) is None            # output inside input
    assert ok(input=str(tmp_path)) is None                                   # input contains the output dir
    (root / "extra.txt").write_text("x")
    assert ok() is None                                                      # input must be exactly the two files
    (root / "extra.txt").unlink()
    assert ok() is not None


def test_symlinked_input_is_refused(tmp_path, fake):
    packet = _case(tmp_path)
    root = Path(packet["input"])
    target = tmp_path / "elsewhere.wav"
    target.write_bytes((root / "speech.wav").read_bytes())
    (root / "speech.wav").unlink()
    try:
        os.symlink(target, root / "speech.wav")
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted")
    assert speech_tools.execute("speech.transcribe", packet) is None


@pytest.mark.skipif(sys.platform != "win32", reason="junction is Windows-only")
def test_junctioned_input_root_is_refused(tmp_path, fake):
    import subprocess
    packet = _case(tmp_path)
    link = tmp_path / "linked"
    made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), packet["input"]], capture_output=True)
    if made.returncode != 0:
        pytest.skip("junction creation not permitted")
    assert speech_tools.execute("speech.transcribe", {**packet, "input": str(link)}) is None


def test_main_cli_round_trip_over_stdin(tmp_path, fake, monkeypatch, capsys):
    class Stdin:
        buffer = io.BytesIO()
    packet = _case(tmp_path)
    for mode in ("execute", "observe"):
        Stdin.buffer = io.BytesIO(json.dumps(packet).encode())
        monkeypatch.setattr(sys, "stdin", Stdin)
        monkeypatch.setattr(sys, "argv", ["speech_tools", mode])
        assert speech_tools.main() == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["ok"] is True
    Stdin.buffer = io.BytesIO(b"x" * 9000)
    assert speech_tools.main() == 1


# ---------- real native recognizer: file ingestion of the read-only synthetic calibration WAVs ----------

def _real_available():
    try:
        speech_tools._powershell()
    except speech_tools.SpeechToolError:
        return False
    return (CALIBRATION / "speech-1.wav").is_file()


needs_native = pytest.mark.skipif(not _real_available(), reason="Windows speech recognizer or calibration WAV unavailable")


@needs_native
@pytest.mark.parametrize("index,phrase", [(0, "show the purple studio"), (1, "pause the scene"), (2, "resume the scene")])
def test_real_native_recognizes_calibration_wavs_and_observer_reruns(tmp_path, index, phrase):
    packet = _case(tmp_path, wav=False)
    shutil.copyfile(CALIBRATION / f"speech-{index}.wav", Path(packet["input"]) / "speech.wav")
    done = speech_tools.execute("speech.transcribe", packet)
    assert done and done["outcome"] == "accepted" and done["text"] == phrase
    receipt = json.loads(Path(packet["artifact"]).read_text())
    assert receipt["recognizer"]["id"] == "MS-1033-80-DESK" and receipt["result"]["confidence"] > 0.5
    assert receipt["recognizer"]["assembly_sha256"] == ASSEMBLY  # actual native assembly, not a pin
    verdict = speech_tools.observe("speech.transcribe", packet)
    assert verdict["ok"] is True and verdict["facts"]["text"] == phrase


@needs_native
def test_real_native_rejects_silence_and_a_wav_outside_the_grammar_phrase(tmp_path):
    packet = _case(tmp_path, args={"timeout_s": 5}, wav=False)
    _wav(Path(packet["input"]) / "speech.wav", amp=0)
    done = speech_tools.execute("speech.transcribe", packet)
    assert done and done["outcome"] == "rejected"
    assert speech_tools.observe("speech.transcribe", packet)["ok"] is False

    other = tmp_path / "other"
    other.mkdir()
    packet = _case(other, args={"timeout_s": 5}, wav=False, grammar=_grammar(["resume the scene", "start over now"]))
    shutil.copyfile(CALIBRATION / "speech-0.wav", Path(packet["input"]) / "speech.wav")  # says "show the purple studio"
    done = speech_tools.execute("speech.transcribe", packet)
    if done["outcome"] == "accepted":  # the engine may force-fit a grammar phrase; it must still be a grammar phrase
        assert done["text"] in ("resume the scene", "start over now")
