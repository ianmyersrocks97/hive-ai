#!/usr/bin/env python3
"""HIVE WINDOW - read-only live monitor for HIVE runs. stdlib only."""
import argparse, ctypes, http.client, json, mimetypes, os, re, sys, tempfile, threading, time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hive import run_record as RR  # noqa: E402  one parser for the reconciliation report and the layers

ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,120}$")
mimetypes.add_type("text/javascript", ".js")
_models = [0.0, []]


def pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name == "nt":  # never os.kill on Windows: signal 0 terminates the process
        k = ctypes.windll.kernel32
        k.OpenProcess.restype = ctypes.c_void_p
        h = k.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code))
        k.CloseHandle(ctypes.c_void_p(h))
        return bool(ok) and code.value == 259
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def models():
    if time.time() - _models[0] > 10:
        try:
            with urllib.request.urlopen("http://127.0.0.1:1234/api/v0/models", timeout=1) as r:
                d = json.load(r).get("data", [])
            m = [{"id": x.get("id"), "ctx": x.get("loaded_context_length") or x.get("max_context_length")}
                 for x in d if x.get("state") == "loaded"]
        except Exception:
            m = []
        _models[:] = [time.time(), m]
    return _models[1]


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None


def max_mtime(d):
    try:
        return max((f.stat().st_mtime for f in Path(d).rglob("*") if f.is_file()), default=0)
    except OSError:
        return 0


def run_dir(root, rid):
    if not ID_RE.match(rid):
        return None
    p = (root / rid).resolve()
    return p if p.parent == root.resolve() and (p / "state.json").is_file() else None


def ntests(s):
    m = [k for k in (s.get("manifest") or {}) if k.startswith("t")]
    if m:
        return len(m)
    b = s.get("best_verifier") or {}
    return len(set(b.get("passed", [])) | set(b.get("failed", [])))


def runs(root):
    out = []
    for d in Path(root).iterdir() if Path(root).is_dir() else []:
        s = load(d / "state.json") if d.is_dir() else None
        if isinstance(s, dict):
            out.append({"id": d.name, "project": s.get("project"), "run_type": s.get("run_type"),
                        "state": s.get("state"), "best_passed": len(s.get("best_passed") or []),
                        "total": ntests(s), "iterations": s.get("invocations"),
                        "driver_alive": pid_alive(s.get("driver_pid")),
                        "_t": s.get("started_at") or (d / "state.json").stat().st_mtime})
    out.sort(key=lambda r: r["_t"], reverse=True)
    for r in out:
        r.pop("_t")
    return out


def run_info(d):
    s = load(d / "state.json") or {}
    try:
        lines = (d / "run.log").read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
    except OSError:
        lines = []
    shots = d / "workspace" / "screenshots"
    s.update(log_tail=lines, driver_alive=pid_alive(s.get("driver_pid")),
             screenshots=sorted(f.name for f in shots.glob("*.png")) if shots.is_dir() else [],
             best_mtime=max_mtime(d / "best" / "build"), live_mtime=max_mtime(d / "workspace" / "build"),
             model=models())
    return s


LAYERS = ("communication", "work", "tools", "code", "tokens")
PAGE_SIZE = 25


def paged(items, q, key="items"):
    try:
        pg = max(1, int((q.get("page") or ["1"])[0]))
    except ValueError:
        pg = 1
    pages = max(1, -(-len(items) // PAGE_SIZE))
    pg = min(pg, pages)
    return {"page": pg, "pages": pages, "total": len(items), key: items[(pg - 1) * PAGE_SIZE: pg * PAGE_SIZE]}


def layer(d, name, q):
    """JSON for one activity layer of run dir d. Read-only; bounded by paging."""
    its = RR.iter_numbers(d)
    try:
        n = int((q.get("iter") or [""])[0])
    except ValueError:
        n = None
    if n is None:  # default: newest iteration that has harness evidence
        n = next((k for k in reversed(its) if (RR.invocation_dir(d, k) or Path()).joinpath("result.json").is_file()), its[-1] if its else None)
    base = {"layer": name, "iterations": its, "iter": n}
    if name == "communication":
        return {**base, **paged(list(reversed(RR.communication(d))), q)}
    if name == "work":
        return {**base, **RR.work(d)}
    if name in ("tools", "tokens") and n is not None:
        o = (RR.tools_layer if name == "tools" else RR.tokens_layer)(d, n)
        if not o:
            return {**base, "note": "no harness evidence for iteration %s" % n, "calls": [], "page": 1, "pages": 1, "total": 0}
        calls = o.pop("calls")
        return {**base, **o, **paged(calls, q, "calls")}
    if name == "code":
        o = RR.code_layer(d, n)
        its_rows = o.pop("iterations")
        return {**base, **o, **paged(list(reversed(its_rows)), q, "rows")}
    return {**base, "note": "nothing to show"}


PAGE = r"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>HIVE WINDOW</title><style>
*{box-sizing:border-box}body{margin:0;background:#070b14;color:#cfe3ff;font:14px/1.4 system-ui,sans-serif;padding:12px;max-width:1100px;margin:auto;overflow-x:hidden}
h1{font-size:18px;letter-spacing:4px;margin:0;color:#6cf}h2{font-size:12px;letter-spacing:2px;color:#7f9ac0;margin:18px 0 6px}
header,.row{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:center}select,button{background:#101a2e;color:#cfe3ff;border:1px solid #2a4066;border-radius:6px;padding:5px 8px;max-width:100%}
.pill{padding:3px 10px;border-radius:99px;background:#444;font-weight:700;font-size:12px}.ok{background:#0a7a3d;animation:p 1.4s infinite}.bad{background:#b3202c}
@keyframes p{50%{opacity:.5}}.meta{color:#8aa4cc;font-size:12px}.err{color:#f66;min-height:1em}
.bar{height:22px;background:#12203a;border-radius:6px;overflow:hidden;position:relative}.bar i{display:block;height:100%;background:#16c060}.bar b{position:absolute;inset:0;text-align:center;line-height:22px}
.tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:6px;margin-top:8px}.t{padding:8px;border-radius:6px;background:#3a1218;border:2px solid #7a2430;font-size:12px}
.t.g{background:#0d3a22;border-color:#16c060}.t.o{border-color:#e6b422}
.tl{display:flex;gap:6px;overflow-x:auto;align-items:flex-end;padding-bottom:4px}.col{flex:0 0 74px;text-align:center;font-size:10px;color:#8aa4cc}
.col div{height:90px;display:flex;align-items:flex-end}.col i{display:block;width:100%;min-height:3px;border-radius:3px 3px 0 0;background:#16c060}
.col.n i{background:#667}.col.f i{background:#b3202c}.col.gh i{background:#2a4066;height:40%!important;animation:p 1.4s infinite}
.panes{display:grid;grid-template-columns:auto 1fr;gap:14px}.panes>div{min-width:0}@media(max-width:820px){.panes{grid-template-columns:1fr}}
#fw{width:100%;max-width:390px;overflow:hidden;position:relative}#fr{width:390px;height:640px;border:1px solid #2a4066;background:#fff;transform-origin:0 0}
.gal{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:6px}.gal img{width:100%;border:1px solid #2a4066;border-radius:4px;cursor:zoom-in}
#ov{display:none;position:fixed;inset:0;background:#000d;z-index:9;align-items:center;justify-content:center}#ov img{max-width:96vw;max-height:96vh}
.tabs{display:flex;flex-wrap:wrap;gap:6px}.tabs button.on{background:#1d3a6a;border-color:#6cf}.li{padding:5px 0;border-bottom:1px solid #1a2a48;word-break:break-word;font-size:12px}
.li b{color:#9fd}.li .d{color:#f77}.li .u{color:#e6b422}.pg{display:flex;gap:8px;align-items:center;margin:6px 0}#lyp{min-width:0;overflow-wrap:anywhere}
pre{white-space:pre-wrap;word-break:break-word;background:#0c1424;padding:8px;border-radius:6px;font-size:12px;max-height:300px;overflow:auto}
</style></head><body>
<header><h1>HIVE WINDOW</h1><select id=sel></select><span id=pill class=pill>-</span></header>
<div class=row meta id=m1 style="margin-top:6px"></div><div class=meta id=up></div><div class=err id=err></div>
<h2>TESTS</h2><div class=bar><i id=pb></i><b id=pt></b></div><div class=tiles id=tiles></div>
<h2>ITERATIONS</h2><div class=tl id=tl></div>
<div class=panes><div><h2 id=bt>BEST BUILD - playable</h2><button id=tg>switch to LIVE workspace</button>
<div id=fw><iframe id=fr></iframe></div></div><div><h2>TARGET</h2><div class=gal id=gal></div></div></div>
<h2>BUILDER SAID</h2><div id=claim></div>
<details><summary>verifier tail</summary><pre id=tail></pre></details><details><summary>run.log</summary><pre id=log></pre></details>
<h2>ACTIVITY LAYERS</h2><div class=tabs id=tabs></div><div class=pg id=pg></div><div id=lyp></div>
<div id=ov onclick="this.style.display='none'"><img id=ovi></div>
<script>
const $=id=>document.getElementById(id);let rid=null,live=false,seen={best:-1,live:-1},shotKey="";
function el(t,c,x){const e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}
const get=async u=>{const r=await fetch(u,{cache:"no-store"});if(!r.ok)throw new Error(u+" "+r.status);return r.json()};
const fmt=s=>{s=Math.max(0,s|0);return Math.floor(s/3600)+"h "+String(Math.floor(s%3600/60)).padStart(2,"0")+"m "+String(s%60).padStart(2,"0")+"s"};
let S=null;
function scale(){const k=Math.min(1,$("fw").clientWidth/390);$("fr").style.transform="scale("+k+")";$("fw").style.height=640*k+"px"}
function frame(force){const k=live?"live":"best",m=S[k+"_mtime"];
 if(force||seen[k]!==m){seen[k]=m;$("fr").src="/files/"+encodeURIComponent(rid)+"/"+k+"/index.html?v="+m}}
async function runs(){try{const L=await get("/api/runs"),s=$("sel"),cur=rid;s.replaceChildren();
 L.forEach(r=>{const o=el("option",0,r.id+" ("+r.state+", "+r.best_passed+"/"+r.total+")");o.value=r.id;s.append(o)});
 const pick=cur||(L.find(r=>r.state=="running")||L[0]||{}).id;if(pick){s.value=pick;if(pick!==rid){rid=pick;seen={best:-1,live:-1};await poll()}}}catch(e){$("err").textContent="runs: "+e.message}}
async function poll(){if(!rid)return;try{const n=await get("/api/run/"+encodeURIComponent(rid));if(!n.state&&S)return;S=n;draw();$("err").textContent=""}catch(e){$("err").textContent="poll: "+e.message}}
function draw(){const s=S,run=s.state=="running",bv=s.best_verifier||{},lv=s.last_verifier||{};
 const p=$("pill");p.className="pill"+(run&&s.driver_alive?" ok":run?" bad":"");p.textContent=run?(s.driver_alive?"RUNNING":"DRIVER DOWN"):String(s.state||"?");
 const mo=(s.model||[]).map(m=>m.id+" ctx "+m.ctx).join(", ")||"no model";
 $("m1").replaceChildren(...[mo,"iter "+(s.invocations??"-"),"stall "+(s.stall??"-"),"tokens "+Math.round((s.tokens_in||0)/1000)+"k in / "+Math.round((s.tokens_out||0)/1000)+"k out"].map(x=>el("span","meta",x)),el("span","meta",""));
 $("m1").lastChild.id="el";tick();
 let names=Object.keys(s.manifest||{}).filter(k=>k[0]=="t").map(k=>k.replace(/\.py$/,"")).sort();
 if(!names.length)names=[...new Set([...(bv.passed||[]),...(bv.failed||[])])].sort();
 const now=new Set(lv.passed||[]),ever=new Set(s.passed_ever||[]),tot=names.length,bp=(s.best_passed||[]).length;
 $("pb").style.width=(tot?100*bp/tot:0)+"%";$("pt").textContent=bp+" / "+tot;
 $("tiles").replaceChildren(...names.map(n=>{const ok=[...now].some(x=>x.startsWith(n)||n.startsWith(x)),ev=[...ever].some(x=>x.startsWith(n)||n.startsWith(x));
  return el("div","t"+(ok?" g":ev?" o":""),n.replace(/^t(\d+)_/,"$1 ").replace(/_/g," "))}));
 const H=s.history||[];$("tl").replaceChildren(...H.map((h,i)=>{const c=el("div","col "+(h.status=="OK"?"":h.status=="NO_CHANGE"?"n":"f")),b=el("div"),r=el("i");
  r.style.height=(tot?100*(h.passed||[]).length/tot:0)+"%";b.append(r);c.append(b,el("div",0,"#"+(h.n??i+1)+" \u00b7 "+((h.elapsed_s||0)/60).toFixed(1)+" min \u00b7 "+Math.round((h.tokens_in||0)/1000)+"k in"));return c}));
 if(run){const c=el("div","col gh"),b=el("div");b.append(el("i"));c.append(b,el("div",0,"#"+(H.length+1)+" building\u2026"));$("tl").append(c)}
 const k=(s.screenshots||[]).join("|");if(k!==shotKey){shotKey=k;$("gal").replaceChildren(...s.screenshots.map(n=>{const u="/files/"+encodeURIComponent(rid)+"/shots/"+encodeURIComponent(n),i=el("img");i.src=u;i.title=n;i.loading="lazy";
  i.onclick=()=>{$("ovi").src=u;$("ov").style.display="flex"};return i}))}
 const last=H[H.length-1];$("claim").textContent=last?last.claim||"(no claim)":"(no iterations yet)";
 $("tail").textContent=lv.tail||"";$("log").textContent=(s.log_tail||[]).join("\n");
 $("up").textContent="last updated "+new Date().toLocaleTimeString([],{hour12:false});scale();frame(false)}
function tick(){if(S&&$("el"))$("el").textContent="elapsed "+(S.started_at?fmt(Date.now()/1000-S.started_at):"-")}
$("sel").onchange=e=>{rid=e.target.value;seen={best:-1,live:-1};poll()};
$("tg").onclick=()=>{live=!live;$("bt").textContent=live?"LIVE WORKSPACE - being edited":"BEST BUILD - playable";$("tg").textContent=live?"switch to BEST build":"switch to LIVE workspace";if(S)frame(true)};

const LY=["communication","work","tools","code","tokens"];let ly="work",lpage=1,liter="";
function li(parts,cls){const d=el("div","li"+(cls?" "+cls:""));parts.forEach(p=>{if(p&&p.t!=null){const s=el("span",p.c||"",p.t+" ");d.append(s)}});return d}
const T=(t,c)=>({t:t,c:c});
const unav=v=>v==null?"-":v;
async function layer(){if(!rid)return;const q="?page="+lpage+(liter?"&iter="+liter:"");let o;
 try{o=await get("/api/run/"+encodeURIComponent(rid)+"/"+ly+q)}catch(e){$("lyp").textContent="layer: "+e.message;return}
 const box=$("lyp"),out=[],pg=$("pg");pg.replaceChildren();
 const nav=()=>{if(o.pages>1){const a=el("button",0,"prev"),b=el("button",0,"next");a.onclick=()=>{lpage=Math.max(1,lpage-1);layer()};b.onclick=()=>{lpage=Math.min(o.pages,lpage+1);layer()};pg.append(a,el("span","meta","page "+o.page+"/"+o.pages+" ("+o.total+")"),b)}};
 const sel=()=>{if((ly=="tools"||ly=="tokens"||ly=="code")&&o.iterations){const s=el("select");o.iterations.forEach(n=>{const x=el("option",0,"iteration "+n);x.value=n;s.append(x)});s.value=o.iter;s.onchange=()=>{liter=s.value;lpage=1;layer()};pg.append(s)}};
 sel();nav();
 if(ly=="communication"){(o.items||[]).forEach(e=>out.push(li([T((e.ts||"").slice(5,16).replace("T"," ")),T(e.kind,"u"),T(e.text)])));if(!out.length)out.push(el("div","meta","no state changes yet"))}
 else if(ly=="work"){const f=o.focus||{},c=o.checkpoints;
  [["objective",o.objective],["iteration",o.iteration+(o.iteration_recorded?" (recorded)":" (in flight"+(o.in_flight_elapsed_s!=null?", "+fmt(o.in_flight_elapsed_s):"")+")")],["focus",(f.focus_test||f.subtask)+" ("+f.basis+")"],
   ["best",o.best_passed+" / "+unav(o.total)],["stall",o.stall+" / cap "+unav(o.stall_cap)],["invocations",o.invocations+" / cap "+unav(o.invocation_cap)],["segment",o.segment+(o.segment_label?" - "+o.segment_label:"")],
   ["checkpoints",typeof c=="string"?c:c.count+" ("+c.latest.join(", ")+")"],["still failing",(o.remaining_failing||[]).join(", ")||"none"]].forEach(r=>out.push(li([T(r[0],"u"),T(r[1])])))}
 else if(ly=="tools"){if(o.note){out.push(el("div","meta",o.note))}else{
  out.push(li([T("candidates","u"),T((o.candidate_tools||[]).join(", ")),T("unused:","u"),T((o.candidates_unused||[]).join(", ")||"-")]));
  out.push(li([T("route candidates","u"),T((o.route_candidates||[]).join(", ")),T("registry "+o.registry,"d")]));
  out.push(li([T("executed","u"),T(JSON.stringify(o.executed_counts||{})),T("status "+o.invocation_status)]));
  (o.calls||[]).forEach(c=>out.push(li([T("#"+c.n),T(c.tool,"u"),T(c.target||""),T(c.denied?"DENIED":c.status,c.denied||c.status=="error"?"d":""),T(c.error||"")])))}}
 else if(ly=="code"){if(o.discarded)out.push(li([T("edits of this iteration were DISCARDED (failed invocation), not applied","d")]));
  if(o.diff)out.push(Object.assign(el("pre"),{textContent:o.diff_source+"\n"+o.diff}));else if(o.diff_note)out.push(el("div","meta",o.diff_note));
  (o.rows||[]).forEach(r=>out.push(li([T("#"+r.iteration,"u"),T(r.commit||"no commit"),T(r.state,/DISCARD/.test(r.state)?"d":""),T(r.restored_best?"best restored":"")])))}
 else if(ly=="tokens"){if(o.note){out.push(el("div","meta",o.note))}else{
  out.push(li([T("totals","u"),T("in "+unav(o.totals.in)+" out "+unav(o.totals.out)+" reasoning "+unav(o.totals.reasoning)+" calls "+unav(o.totals.calls))]));
  out.push(li([T("cache "+o.cache,"u"),T("load time "+o.model_load_time,"u")]));
  (o.calls||[]).forEach(c=>out.push(li([T("#"+c.call),T(c.model),T("in "+unav(c.in)),T("out "+unav(c.out)),T(c.reasoning!=null?"reasoning "+c.reasoning:""),T(c.pct_context!=null?c.pct_context+"% of "+o.context:"",c.pct_context>75?"d":""),T(c.error||"","d")])))}}
 box.replaceChildren(...out)}
function tabs(){$("tabs").replaceChildren(...LY.map(n=>{const b=el("button",n==ly?"on":"",n);b.onclick=()=>{ly=n;lpage=1;liter="";tabs();layer()};return b}))}
tabs();setInterval(layer,5000);
addEventListener("resize",scale);scale();runs();setInterval(poll,5000);setInterval(runs,30000);setInterval(tick,1000);
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") else ""))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def js(self, o):
        self.send(200, json.dumps(o).encode(), "application/json")

    def do_GET(self):
        root, path = self.server.tasks, urlsplit(self.path).path
        try:
            if path == "/":
                return self.send(200, PAGE.encode(), "text/html")
            if path == "/api/runs":
                return self.js(runs(root))
            m = re.match(r"^/api/run/([^/]+)$", path)
            if m:
                d = run_dir(root, unquote(m[1]))
                return self.js(run_info(d)) if d else self.send(404, b"not found")
            m = re.match(r"^/api/run/([^/]+)/(\w+)$", path)
            if m and m[2] in LAYERS:
                d = run_dir(root, unquote(m[1]))
                return self.js(layer(d, m[2], parse_qs(urlsplit(self.path).query))) if d else self.send(404, b"not found")
            m = re.match(r"^/files/([^/]+)/(best|live|shots)/(.+)$", path)
            d = m and run_dir(root, unquote(m[1]))
            if d:
                base = (d / {"best": "best/build", "live": "workspace/build", "shots": "workspace/screenshots"}[m[2]]).resolve()
                f = (base / unquote(m[3])).resolve()
                if f.is_relative_to(base) and f.is_file():
                    ct = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                    return self.send(200, f.read_bytes(), ct)
        except Exception:
            pass
        self.send(404, b"not found")


def serve(tasks, host, port):
    srv = ThreadingHTTPServer((host, port), H)
    srv.tasks = Path(tasks)
    return srv


def selftest():
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "run-1"
        (d / "best/build").mkdir(parents=True)
        (d / "workspace/screenshots").mkdir(parents=True)
        (d / "best/build/index.html").write_text("<h1>hi</h1>")
        (d / "workspace/screenshots/a.png").write_bytes(b"\x89PNG")
        (d / "run.log").write_text("l1\nl2\n")
        (d / "state.json").write_text(json.dumps({
            "project": "p", "state": "running", "started_at": time.time(), "driver_pid": os.getpid(), "invocations": 2,
            "manifest": {"t01_a.py": "x", "t02_b.py": "y", "t03_c.py": "z", "common.py": "w"}, "best_passed": ["t01_a"],
            "history": [{"n": 1, "status": "OK", "passed": ["t01_a"]}, {"n": 2, "status": "NO_CHANGE", "passed": []}]}))
        os.environ["PROJECT_RUN_HARNESS"] = str(Path(t) / "h")
        inv = Path(t) / "h" / "1" / "inv" / "i2-run1"
        inv.mkdir(parents=True)
        (inv / "opencode.json").write_text(json.dumps({"permission": {"*": "deny", "read": "allow", "bash": {"*": "ask", "python check.py": "allow"}}}))
        (inv / "events.jsonl").write_text(chr(10) + json.dumps({"type": "tool_use", "part": {"tool": "bash", "state": {"status": "error", "input": {"command": "pytest"}, "error": "The user rejected permission"}}}) + chr(10) + chr(10))
        (inv / "proxy-ledger.jsonl").write_text(json.dumps({"state": "DONE", "ordinal": 1, "model_id": "m", "usage": {"prompt_tokens": 8192, "completion_tokens": 5}}) + chr(10))
        (inv / "result.json").write_text(json.dumps({"status": "OK", "usage": {"calls": 1}}))
        (d / "run.log").write_text("l1" + chr(10) + "l2" + chr(10) + "2026-01-01T00:00:01+00:00 iter 2: builder OK, verifier exit 1, 0/3 pass, stall 1" + chr(10))
        srv = serve(t, "127.0.0.1", 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]

        def get(p):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            c.request("GET", p)
            r = c.getresponse()
            return r.status, r.read(), r.getheader("Content-Type")

        s, b, ct = get("/")
        assert s == 200 and "html" in ct and b"HIVE WINDOW" in b
        s, b, _ = get("/api/runs")
        r = json.loads(b)
        assert s == 200 and r[0]["id"] == "run-1" and r[0]["total"] == 3 and r[0]["driver_alive"], r
        s, b, _ = get("/api/run/run-1")
        j = json.loads(b)
        assert s == 200 and j["log_tail"][:2] == ["l1", "l2"] and j["best_mtime"] > 0 and j["screenshots"] == ["a.png"]
        for ly in LAYERS:
            s, b, ct = get("/api/run/run-1/" + ly)
            assert s == 200 and "json" in ct and json.loads(b)["layer"] == ly, ly
        j = json.loads(get("/api/run/run-1/tools?iter=2")[1])
        assert j["registry"] == "not consulted" and j["calls"][0]["denied"] and j["candidate_tools"] == ["bash", "read"], j
        j = json.loads(get("/api/run/run-1/tokens?iter=2")[1])
        assert j["calls"][0]["pct_context"] == 25.0 and j["cache"].startswith("unavailable"), j
        assert json.loads(get("/api/run/run-1/tools?iter=zz&page=-3")[1])["iter"] is not None
        assert json.loads(get("/api/run/run-1/work")[1])["remaining_failing"] == [] and get("/api/run/run-1/bogus")[0] == 404
        assert get("/api/run/..%2f/work")[0] == 404 and get("/api/run/bad%20id/tools")[0] == 404
        s, b, _ = get("/files/run-1/best/index.html")
        assert s == 200 and b == b"<h1>hi</h1>"
        assert get("/files/run-1/shots/a.png")[0] == 200
        for p in ["/files/run-1/best/../../state.json", "/files/run-1/best/..%2f..%2fstate.json",
                  "/files/..%2f/best/x", "/files/bad%20id/best/index.html", "/api/run/..", "/nope"]:
            assert get(p)[0] == 404, p
        srv.shutdown()
        srv.server_close()
    print("selftest ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", default="D:/hive-work/tasks")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    else:
        print(f"HIVE WINDOW on http://{a.host}:{a.port}/  tasks={a.tasks}")
        serve(a.tasks, a.host, a.port).serve_forever()
