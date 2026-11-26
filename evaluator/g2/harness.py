"""G2 shared harness (stdlib only): the static check for proposed code and the wrapper that batches many cases into ONE
container run. The container runner calls apply(text, checks); here text is a JSON list of envs, the reply a JSON list of results."""
import ast
import json

FORBID = {"open", "exec", "eval", "compile", "__import__", "globals", "locals", "vars", "os", "sys", "subprocess", "socket", "input", "breakpoint"}


def static_problems(body, allowed=("json",)):
    """Why `body` may not run (empty = ok): must parse, define run(env), import only the `allowed` top-level modules (the contract's stdlib list
    plus the staged packages, decided by the trusted caller), no star-import, no forbidden builtin/module name, no dunder attribute."""
    ok = set(allowed)
    try:
        tree = ast.parse(body)
    except (SyntaxError, ValueError) as e:
        return [f"does not parse: {type(e).__name__}"]
    bad = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] not in ok or a.name.split(".")[0] in FORBID for a in n.names):
            bad.append("import outside the allowed modules")
        elif isinstance(n, ast.ImportFrom) and (n.level or (n.module or "").split(".")[0] not in ok or (n.module or "").split(".")[0] in FORBID or any(a.name == "*" for a in n.names)):
            bad.append("import outside the allowed modules")
        elif isinstance(n, ast.Name) and n.id in FORBID:
            bad.append(f"forbidden name {n.id}")
        elif isinstance(n, ast.Attribute) and n.attr.startswith("__"):
            bad.append(f"forbidden attribute {n.attr}")
    if not any(isinstance(n, ast.FunctionDef) and n.name == "run" and len(n.args.args) == 1 for n in tree.body):
        bad.append("no top-level def run(env)")
    return sorted(set(bad))


def wrap(body):
    """Container source: the candidate body plus apply(). A case that raises or returns a non-str yields null (never a pass)."""
    return ("import json as _hj\n" + body + "\n\ndef apply(_t, _c):\n    _o = []\n    for _e in _hj.loads(_t):\n        try:\n"
            "            _r = run(_e)\n            _o.append(_r if isinstance(_r, str) else None)\n        except Exception:\n"
            "            _o.append(None)\n    return _hj.dumps(_o)\n")
