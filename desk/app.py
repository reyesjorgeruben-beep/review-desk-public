"""Assemble a private, portable review from local Git objects."""
import argparse
from .profiles import load_profile
import ast
import sys
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.parse import quote

HERE = Path(__file__).parent
VERSION = 1


def read(path, default):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default


def save(path, data):
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as fp:
        fp.write(text)
    os.replace(fp.name, path)


def normalize_comments(rows):
    result = []
    for c in rows:
        url = c.get("html_url") or c.get("url") or ""
        line = c.get("original_line") or c.get("line")
        result.append(dict(
            id=str(c.get("id", url)), author=(c.get("user") or {}).get("login") or c.get("author",""),
            parent=str(c.get("in_reply_to_id") or c.get("parent") or ""),
            side=c.get("side","RIGHT"), currentLine=c.get("line"), currentCommit=c.get("commit_id"),
            body=c.get("body") or "", path=c.get("path") or "",
            line=line if type(line) is int and line > 0 else None, date=c.get("created_at") or c.get("date",""),
            commit=c.get("original_commit_id") or c.get("commit") or "",
            url=url if url.startswith("https://github.com/") else ""))
    return result


def matched(note, unit):
    return all(note.get(key) == unit[key] for key in ("fingerprint", "context"))


def ticket(task):
    fields = [task[k] for k in ("id", "fingerprint", "context")]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()[:14]


def bind_answers(tasks, answers):
    lookup = {ticket(t): t for t in tasks}
    result = {}
    allowed = {"summary","check","expect","evidence","effect","role","group"}
    for key, fields in answers.items():
        if key not in lookup or not isinstance(fields,dict) or set(fields)-allowed or not fields.get("evidence"):
            raise ValueError(f"Unknown, stale or unsupported answer, or missing evidence: {key}")
        t = lookup[key]
        result[t["id"]] = dict(fields,fingerprint=t["fingerprint"],context=t["context"])
    return result


def apply_answers(out, answers):
    from .triage import prepare
    data = read(out/"history.json",{})
    if data.get("version") != VERSION or not data.get("rounds"):
        raise ValueError("No compatible review in this directory")
    rounds = data["rounds"]
    snap = rounds[-1]
    tasks = read(out/"tasks.json",[])
    additions = bind_answers(tasks,answers)
    units = {u["id"]:u for u in snap["units"]}
    valid = {k:v for k,v in data["annotations"].items() if k in units and matched(v,units[k])}
    for key,note in additions.items():
        if key not in units or not matched(note,units[key]):
            raise ValueError("The review changed. Refresh tasks first.")
        valid[key] = {**valid.get(key,{}),**note}
    prepare(snap,rounds[-2] if len(rounds)>1 else None,valid,0,profile=load_profile(out))
    if snap["annotationWarnings"]:
        raise ValueError("; ".join(snap["annotationWarnings"][:4]))
    data["annotations"].update(valid)
    remaining = [t for t in tasks if t["id"] not in additions]
    snap.update(annotated=len(valid),taskCount=len(remaining))
    html = render({k:v for k,v in data.items() if k!="annotations"})
    save(out/"history.json",data)
    save(out/"tasks.json",remaining)
    save(out/"index.html",html)
    print(f"Applied {len(additions)} answers locally. {len(remaining)} optional tasks remain.")


def history(rounds, current):
    if rounds and all(rounds[-1][k] == current[k] for k in ("base","head")):
        return rounds[:-1]+[current]
    return rounds+[current]


def links(snap, slug, pr):
    root = f"https://github.com/{slug}" if slug else ""
    target = f"pull/{pr}/files" if pr else f"compare/{snap['base']}...{snap['head']}"
    for f in snap["files"]:
        digest = hashlib.sha256(f["path"].encode()).hexdigest()
        f["url"] = f"{root}/{target}#diff-{digest}" if root else ""
        old = f["status"] == "D"
        rev, path = (snap["base"], f["oldPath"]) if old else (snap["head"], f["path"])
        f["source"] = f"{root}/blob/{rev}/{quote(path)}" if root else ""


def routine_import(unit, roots):
    if unit["kind"]!="alias" or unit.get("score",{}).get("pin"):
        return False
    for code in (unit["before"],unit["after"]):
        if not code.strip():
            continue
        try:
            nodes=ast.parse(code.strip()).body
        except SyntaxError:
            return False
        for node in nodes:
            if isinstance(node,ast.ImportFrom):
                if node.level:
                    continue
                modules=[node.module or ""]
            elif isinstance(node,ast.Import):
                modules=[n.name for n in node.names]
            else:
                return False
            if any(name.split(".")[0] not in roots for name in modules):
                return False
    return True


def viewer_data(data):
    from .triage import blank_units
    result={k:v for k,v in data.items() if k not in ("annotations","rounds")}
    result["rounds"]=[]
    # Older imports paired the current line with the original commit. Recover
    # coordinates only, without leaking a later edit or reply into earlier rounds.
    anchors={(c["id"],c["commit"]):c for r in data["rounds"] for c in r.get("comments",[])
             if c.get("commit") and c.get("line")}
    for r in data["rounds"]:
        comments=[]
        for c in r.get("comments",[]):
            anchor=anchors.get((c.get("id"),c.get("commit")),c)
            comments.append(dict(c,**{k:anchor[k] for k in ("line","side","parent") if k in anchor}))
        roots=set(sys.stdlib_module_names)
        for u in r["units"]:
            path=u["path"].removeprefix("src/")
            if path.endswith(".py"):
                roots.add(path.split("/")[0].removesuffix(".py"))
        blank = blank_units(r)
        units = [dict(u,blankOnly=True) if u["id"] in blank else u for u in r["units"]] if blank else r["units"]
        result["rounds"].append(dict(r,comments=comments,units=[dict(u,routine=True) if routine_import(u,roots) else u
                                               for u in units]))
    return result


def render(data, connected=False):
    if not connected:
        data=viewer_data(data)
    connect = "connect-src 'self'; " if connected else ""
    mode = "sqlite" if connected else "offline"
    raw = json.dumps(data,ensure_ascii=True,separators=(",",":")).replace("<",r"\u003c")
    css = (HERE/"style.css").read_text(encoding="utf-8")
    js = "\n".join((HERE/name).read_text(encoding="utf-8")
                   for name in ("syntax.js", "feedback.js", "map.js", "ui.js"))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; {connect}script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>Review Desk</title><style>{css}</style></head>
<body data-storage="{mode}"><div id="app"></div><dialog id="modal"></dialog><div role="status" id="toast"></div>
<input hidden id="import" type="file" accept=".json">
<script type="application/json" id="data">{raw}</script><script>{js}</script></body></html>"""


def github(endpoint):
    raw = subprocess.check_output(["gh","api","--paginate","--slurp",endpoint])
    return [c for page in json.loads(raw) for c in page]


def main():
    from .extract import extract, resolve, git
    from .relations import enrich
    from .triage import prepare
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo",help="Target checkout for generation or the local Codex handoff")
    p.add_argument("--base",help="Local base ref or commit. Omit with --sync.")
    p.add_argument("--head",default="HEAD")
    p.add_argument("--pr",type=int)
    p.add_argument("--github",help="GitHub owner/repository, inferred from origin when possible")
    p.add_argument("--title")
    p.add_argument("--out",type=Path,required=True,help="One private directory per PR")
    local = p.add_mutually_exclusive_group()
    local.add_argument("--serve",action="store_true",help="Serve this saved review on localhost with SQLite")
    local.add_argument("--summary",action="store_true",help="Show SQLite counts without private notes")
    local.add_argument("--shared",action="store_true",help="Print pending agent questions, excluding private and completed notes")
    p.add_argument("--open",action="store_true",help="Open the local viewer with --serve")
    p.add_argument("--limit",type=int,default=8,choices=range(0,33),metavar="0..32")
    p.add_argument("--reissue",action="store_true",help="Reprint optional questions on an unchanged head")
    p.add_argument("--annotations",type=Path)
    p.add_argument("--apply",type=Path,help="Apply small ticket-keyed answers to the saved review without scanning Git")
    p.add_argument("--findings",type=Path)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--comments",type=Path,help="JSON array of GitHub review comments")
    group.add_argument("--sync-comments",action="store_true",help="Fetch review comments using gh (read only)")
    group.add_argument("--sync",action="store_true",help="Read live PR metadata and comments. Fetch missing Git objects without checking out code.")
    a = p.parse_args()
    if a.serve or a.summary or a.shared:
        from .storage import run
        try:
            return run(a.out,"serve" if a.serve else "shared" if a.shared else "summary",a.open,a.repo)
        except ValueError as exc:
            p.error(str(exc))
    if a.apply:
        if not a.apply.is_file():
            p.error(f"Cannot read {a.apply}")
        try:
            return apply_answers(a.out,read(a.apply,{}))
        except ValueError as exc:
            p.error(str(exc))
    repo = str(Path(a.repo or ".").resolve())
    if not a.github:
        try:
            origin = git(repo,"remote","get-url","origin").decode().strip()
        except (ValueError,RuntimeError,subprocess.CalledProcessError):
            origin = ""
        match = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+)$",origin)
        a.github = match[1].removesuffix(".git") if match else ""
    if a.github and not re.fullmatch(r"[\w.-]+/[\w.-]+",a.github):
        p.error("Expected --github owner/name")
    if a.sync:
        if not (a.github and a.pr):
            p.error("--sync requires a GitHub origin and PR number")
        info = json.loads(subprocess.check_output(["gh","api",f"repos/{a.github}/pulls/{a.pr}"]))
        a.base, a.head = info["base"]["sha"], info["head"]["sha"]
        a.title = a.title or info["title"]
        a.sync_comments = True
        for ref in (a.base, a.head):
            try:
                resolve(repo,ref)
            except ValueError:
                git(repo,"fetch","--no-tags","--no-write-fetch-head","--no-recurse-submodules",
                    f"https://github.com/{a.github}.git",ref)
    if not a.base:
        p.error("Supply --base or use --sync with a PR number")
    if a.sync_comments and not (a.github and a.pr):
        p.error("--sync-comments requires a GitHub origin and PR number")
    for path in (a.comments,a.annotations,a.findings):
        if path and not path.is_file():
            p.error(f"Cannot read {path}")
    out = a.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    identity = a.github or hashlib.sha256(repo.encode()).hexdigest()
    scope = f"{identity}#{a.pr or out.name}"
    ledger = out/"history.json"
    db = read(ledger,dict(version=VERSION,scope=scope,rounds=[],slug=a.github,pr=a.pr,
                          repo=a.github or Path(repo).name,annotations={}))
    if db["scope"] != scope or db["version"] != VERSION:
        p.error("This output directory belongs to another review or schema")
    rounds = db["rounds"]
    head, tip = resolve(repo,a.head),resolve(repo,a.base)
    base = git(repo,"merge-base",tip,head).decode().strip()
    same = bool(rounds and rounds[-1]["head"]==head and rounds[-1]["base"]==base)
    prior = rounds[:-1] if same else rounds
    prev = prior[-1] if prior else None
    current = rounds[-1] if rounds else {}
    if same:
        snap = dict(current)
        snap["baseTip"] = tip
    else:
        snap = extract(repo,tip,head)
        snap["baseTip"] = tip
        enrich(repo,snap)
        links(snap,a.github,a.pr)
        snap["date"] = git(repo,"show","-s","--format=%cI",head).decode().strip()
        snap["message"] = git(repo,"show","-s","--format=%s",head).decode(errors="replace").strip()
        if prev:
            delta = extract(repo,prev["head"],head,merge_base=False)
            links(delta,a.github,None)
            snap["delta"] = delta["files"]
    db["title"] = a.title or db.get("title") or snap["message"]
    comments = current.get("comments",[])
    if a.comments or a.sync_comments:
        rows = (github(f"repos/{a.github}/pulls/{a.pr}/comments?per_page=100")
                if a.sync_comments else read(a.comments,[]))
        comments = normalize_comments(rows)
    snap["comments"] = comments
    snap["findings"] = read(a.findings,[]) if a.findings else current.get("findings",[])
    annotations = db["annotations"]
    if a.annotations:
        additions = read(a.annotations,{})
        by_id = {u["id"]:u for u in snap["units"]}
        for key,note in additions.items():
            if key not in by_id or not matched(note,by_id[key]):
                p.error(f"Stale or unknown annotation: {key}")
            annotations[key] = note
    valid = {}
    for u in snap["units"]:
        note = annotations.get(u["id"])
        if note and matched(note,u):
            valid[u["id"]] = note
    old = {u["id"]:u["stamp"] for u in current.get("units",[])}
    try:
        profile = load_profile(out)
    except (ValueError,OSError) as exc:
        p.error(str(exc))
    tasks = prepare(snap,prev,valid,a.limit,profile=profile)
    if snap["annotationWarnings"]:
        p.error("; ".join(snap["annotationWarnings"][:4]))
    if same and not a.reissue:
        tasks = [t for t in tasks if old.get(t["id"]) != next(u["stamp"] for u in snap["units"] if u["id"] == t["id"])]
    snap["annotated"] = len(valid)
    for task in tasks:
        task["ticket"] = ticket(task)
    snap["taskCount"] = len(tasks)
    db["rounds"] = history(rounds,snap)
    html = render({k:v for k,v in db.items() if k!="annotations"})
    save(ledger,db)
    save(out/"tasks.json",tasks)
    save(out/"index.html",html)
    print(f"Round {len(db['rounds'])} | {len(snap['files'])} files | {len(snap['units'])} units | "
          f"{len(tasks)} optional questions | {out/'index.html'}")
