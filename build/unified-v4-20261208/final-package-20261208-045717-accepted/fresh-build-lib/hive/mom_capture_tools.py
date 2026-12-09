"""Fixed owned Tub Flight capture through the current operator work-order API.

The archived HIVE runtime is never imported. The frozen capture worker retains
sole ownership of game/editable-project generation. No OpenGame service claim.
"""
from __future__ import annotations
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import hashlib

PROVIDER = Path("C:/Users/ianmy/AppData/Local/MOM-Consolidation-20261203")

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

PINS = {'game/baseline/engine.mjs': 'a259a9a871c188e080b06e27295858ede2c38287dfbb429ae9ba932d89c99a4c', 'game/baseline/game.mjs': '594c165de36df89aa926a999768313f19583b2b062635788dd5f1610479bce3f', 'game/baseline/index.html': '8d3ef41bcb34d725f93c65cb00e278f4636739b72d83a7e47fed826e5efe0e38', 'game/baseline/style.css': 'c77dfe005b4672e239b6e08950ef571ec90bd5b8d56f65cc7f9eca864ff19198', 'game/candidate/engine.mjs': 'a259a9a871c188e080b06e27295858ede2c38287dfbb429ae9ba932d89c99a4c', 'game/candidate/game.mjs': '594c165de36df89aa926a999768313f19583b2b062635788dd5f1610479bce3f', 'game/candidate/index.html': '8d3ef41bcb34d725f93c65cb00e278f4636739b72d83a7e47fed826e5efe0e38', 'game/candidate/replay.mjs': '8b747d4ed6fae109799e41f658d9232affe31b1f51ac9a16776b328137b7ce5c', 'game/candidate/style.css': 'c77dfe005b4672e239b6e08950ef571ec90bd5b8d56f65cc7f9eca864ff19198', 'game/second-consumer/engine.mjs': 'a259a9a871c188e080b06e27295858ede2c38287dfbb429ae9ba932d89c99a4c', 'game/verify-replay.mjs': '7db425fa21dd18b683fdd6a8daca88d98010f5c698ecf9a5b649d63021a7a1ec', 'tools/capture.mjs': '7d675df81155858970752adfd4ba138f5fda3b3eaf83dc3c6d5969baf184b6a5', 'runtime.json': 'c85580d0108018fc647176b4920ccadb78b4ac6c7ba88ad0a3fe8eb823cdc0a3', 'verify_trace.mjs': 'c0acddb1ba92d1363a8abefdd9de72d9fe599c1bc5091fe2858a403a95970868', 'inputs/positive.json': '88c9c0393abcd7dcefaf8c6d4c3d19caf5b527448da1bb41f932bcf1cc4653fc', 'inputs/negative.json': '044a47b1d558bbd2ba240a98abf66fa0bba2edd9ff7c253cbbe90b2de889084a', 'inputs/baseline.json': '1f161ad7ae6459921b5a6532b4b04dce010d2ef404f22445b186ae64dcbaae80'}
DEPENDENCIES = {'C:\\Program Files\\nodejs\\node.EXE': '3602f2bb1a10f2cbab4c36886218a33c1ab3db87290e73b033c46c77147d0237', 'C:\\Users\\ianmy\\AppData\\Local\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\\ffmpeg-9.0-full_build\\bin\\ffmpeg.EXE': '05f4251bce9293c2ab492cb17ca7724a0ffd0d06c881ba2ee83b82a89c2fc740', 'C:\\Users\\ianmy\\AppData\\Local\\Microsoft\\WinGet\\Packages\\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\\ffmpeg-9.0-full_build\\bin\\ffprobe.EXE': '51e0780cd881f83749b029ed716cbb841c2eac6289f418050f2f2961b158896b', 'C:/Users/ianmy/AppData/Local/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-win64/chrome-headless-shell.exe': 'ce4635cd0e5dc0e21494542a701f347e91c1f1d821970578d97ed8df4ced50ef', 'C:/Users/ianmy/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core/index.mjs': '3d36e2132d3c8b62397d23f0bb4177336aaee503203ae2a2c90fbeb5bf3317dd'}
OUTPUTS = ("recipe.json", "replay.json", "project.html", "project.json", "Tub-Flight.mp4",
           "frame-0.png", "frame-112.png", "frame-113.png", "frame-149.png", "report.json")

# Reopen delivered HTML bytes in a fresh browser, then scrub initial/event/final
# frames. The delivered recipe and final state must match the independent trace.
REOPEN_JS = r"""
const fs=require('node:fs');
const {pathToFileURL}=require('node:url');
(async()=>{
const [runtime,output]=process.argv.slice(1),cfg=JSON.parse(fs.readFileSync(runtime));
const {chromium}=await import(pathToFileURL(cfg.playwright).href);
const browser=await chromium.launch({headless:true,executablePath:cfg.browser,args:['--disable-background-networking','--disable-component-update','--disable-sync','--no-first-run']});
try {
const page=await browser.newPage({viewport:{width:320,height:540}}),errors=[];
page.on('pageerror',e=>errors.push(e.message));await page.route('**/*',r=>r.abort());
await page.setContent(fs.readFileSync(output+'/project.html','utf8'));
const recipe=JSON.parse(fs.readFileSync(output+'/recipe.json'));
const embedded=await page.locator('#recipe').textContent();
if(JSON.stringify(JSON.parse(embedded))!==JSON.stringify(recipe.replay))throw Error('Embedded recipe changed');
const initial=await page.evaluate(()=>seek(0));
const event=await page.evaluate(f=>seek(f),recipe.expected.frame);
const final=await page.evaluate(()=>seek(599));
const trace=JSON.parse(fs.readFileSync(output+'/replay.json'));
if(event.score!==recipe.expected.score||event.phase!==(recipe.expected.event==='crashed'?'crashed':'running'))throw Error('Editable event mismatch');
for(const k of ['score','powder','phase'])if(final[k]!==trace.final[k])throw Error('Editable final state mismatch');
for(const n of [0,112,113,149]){
await page.evaluate(f=>seek(f),Math.min(599,n*4+3));
const expected=await page.locator('canvas').screenshot({type:'png'});
if(!expected.equals(fs.readFileSync(output+'/frame-'+n+'.png')))throw Error('Editable rendered frame differs '+n);
}
if(errors.length)throw Error(errors.join(';'));
console.log(JSON.stringify({editable_reopened:true,initial,event,final}));
}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
"""


def _run(argv, timeout=45):
    proc = subprocess.run(argv, check=True, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    if len(proc.stdout) > 65536 or len(proc.stderr) > 65536:
        raise ValueError("Capture response exceeds 64 KiB")
    return proc.stdout


def contract(packet):
    if packet.get("action") != "capture" or packet.get("args", {}):
        raise ValueError("Only capture with empty args is admitted")
    root = PROVIDER
    for name, sha in {**PINS, **DEPENDENCIES}.items():
        p = root / name
        if p.is_symlink() or digest(p) != sha:
            raise ValueError("Frozen capture dependency changed: " + name)
    source = Path(packet["input"])
    recipe_path = source / "recipe.json"
    if source.is_symlink() or recipe_path.is_symlink() or recipe_path.stat().st_size > 4096:
        raise ValueError("Unsafe recipe")
    recipe = json.loads(recipe_path.read_text(encoding="utf-8"))
    if not any(recipe == json.loads((root / name).read_text()) for name in ("inputs/positive.json", "inputs/negative.json", "inputs/baseline.json")):
        raise ValueError("Recipe is not a frozen Tub Flight contract")
    artifact = Path(packet["artifact"])
    if artifact.name != "capture-receipt.json" or artifact.is_symlink():
        raise ValueError("Expected capture-receipt.json")
    artifact.parent.mkdir(parents=True, exist_ok=True)
    return root, json.loads((root / "runtime.json").read_text()), recipe, artifact


def execute(packet):
    root, cfg, recipe, artifact = contract(packet)
    with tempfile.TemporaryDirectory(prefix="workorder-capture-", dir=root) as scratch:
        out = Path(scratch)
        (out / "recipe.json").write_text(json.dumps(recipe))
        _run([cfg["node"], str(root / "tools/capture.mjs"), str(out / "recipe.json"), str(out)], timeout=150)
        for name in OUTPUTS:
            target = artifact.parent / name
            if target.is_symlink():
                raise ValueError("Linked output refused")
            shutil.copyfile(out / name, target)
    artifact.write_text(json.dumps({"schema": "mom-work-capture-v1", "recipe": recipe,
        "outputs": {name: digest(artifact.parent / name) for name in OUTPUTS}}, sort_keys=True))
    return {"produced": str(artifact), "worker": "owned-staged-capture"}


def observe(packet):
    root, cfg, recipe, artifact = contract(packet)
    saved = json.loads(artifact.read_text())
    if saved.get("schema") != "mom-work-capture-v1" or saved.get("recipe") != recipe:
        raise ValueError("Capture receipt contract mismatch")
    hashes = {}
    for name in OUTPUTS:
        path = artifact.parent / name
        if path.is_symlink() or not 0 < path.stat().st_size <= 32 * 1024 * 1024:
            raise ValueError("Unsafe capture output")
        hashes[name] = digest(path)
    if saved.get("outputs") != hashes or json.loads((artifact.parent / "recipe.json").read_text()) != recipe:
        raise ValueError("Delivered capture artifact changed")
    project = json.loads((artifact.parent / "project.json").read_text())
    if project.get("schema") != "mom-editable-replay-v1" or project.get("entry") != "project.html" or project.get("recipe") != recipe:
        raise ValueError("Editable project contract mismatch")
    video = artifact.parent / "Tub-Flight.mp4"
    probe = json.loads(_run([cfg["ffprobe"], "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)]))
    streams = probe["streams"]
    if len(streams) != 1:
        raise ValueError("Expected one silent video stream")
    stream = streams[0]
    if (stream.get("codec_type"), stream.get("codec_name"), stream.get("width"), stream.get("height"), stream.get("avg_frame_rate"), int(stream.get("nb_frames", 0))) != ("video", "h264", 320, 420, "30/1", 150) or abs(float(probe["format"]["duration"])-5) > .01:
        raise ValueError("Video dimensions, frames or duration mismatch")
    _run([cfg["ffmpeg"], "-v", "error", "-xerror", "-i", str(video), "-f", "null", "-"])
    # Decode four fixed delivered MP4 frames and compare their RGB pixels to
    # the corresponding reopened editable-project canvas screenshots. H.264 is
    # lossy, so record the mean error rather than claiming byte equality.
    decoded = subprocess.run([cfg["ffmpeg"], "-v", "error", "-i", str(video),
        "-vf", "select=eq(n\\,0)+eq(n\\,112)+eq(n\\,113)+eq(n\\,149)", "-fps_mode", "passthrough",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"], check=True, capture_output=True, timeout=45).stdout
    from PIL import Image, ImageChops, ImageStat
    frame_bytes = 320 * 420 * 3
    if len(decoded) != frame_bytes * 4:
        raise ValueError("Decoded sample frame count mismatch")
    errors = []
    for i, n in enumerate((0, 112, 113, 149)):
        actual = Image.frombytes("RGB", (320, 420), decoded[i*frame_bytes:(i+1)*frame_bytes])
        with Image.open(artifact.parent / ("frame-" + str(n) + ".png")) as image:
            expected = image.convert("RGB")
        if expected.size != actual.size:
            raise ValueError("Canvas dimensions mismatch")
        error = sum(ImageStat.Stat(ImageChops.difference(actual, expected)).mean) / 3
        if error > 8:
            raise ValueError("MP4 sample does not match editable canvas")
        errors.append(round(error, 6))
    oracle = json.loads(_run([cfg["node"], str(root / "verify_trace.mjs"), str(artifact.parent / "recipe.json"), str(artifact.parent / "replay.json")]))
    if oracle.get("pass") is not True:
        raise ValueError("Independent engine oracle failed")
    reopened = json.loads(_run([cfg["node"], "-e", REOPEN_JS, str(root / "runtime.json"), str(artifact.parent)]))
    report = json.loads((artifact.parent / "report.json").read_text())
    if report.get("event") != recipe["expected"] or report.get("editableReopen") is not True:
        raise ValueError("Capture report mismatch")
    return {"ok": True, "discrepancy": "", "facts": {"video": {"frames":150,"duration":5,"dimensions":[320,420],"full_decode":True,"sample_mean_rgb_errors":errors}, "oracles": oracle["oracles"], "editable": reopened, "opengame": "not connected"}}


def main():
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in {"execute", "observe"}:
            raise ValueError("Expected execute or observe")
        raw = sys.stdin.buffer.read(8193)
        if len(raw) > 8192:
            raise ValueError("Packet exceeds 8192 bytes")
        print(json.dumps((execute if sys.argv[1] == "execute" else observe)(json.loads(raw))))
    except Exception as exc:
        print(json.dumps({"ok":False,"discrepancy":str(exc),"facts":{}}))
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

