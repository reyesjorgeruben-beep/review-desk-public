"""Read a Git comparison and assign every changed line to a review unit."""
import ast
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tokenize
from collections.abc import Iterable


def git(repo, *args, data=None):
    """Run plumbing commands without a checkout, fetch or optional index writes."""
    root = Path(repo).resolve()
    env = {k: v for k, v in os.environ.items() if k not in {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR",
    }}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", f"--git-dir={root / '.git'}", f"--work-tree={root}", *args],
        input=data, capture_output=True, env=env,
    )
    if result.returncode:
        raise ValueError(result.stderr.decode("utf8", "replace").strip() or "Git read failed")
    return result.stdout


def resolve(repo, ref):
    if not ref or ref.startswith("-") or "\0" in ref:
        raise ValueError("Invalid Git revision")
    return git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()


def blobs(repo, oids: Iterable[str]) -> dict[str, bytes]:
    """Batch reads are especially important on Windows with many small files."""
    keys = list(dict.fromkeys(oids))
    if not keys:
        return {}
    raw = io.BytesIO(git(repo, "cat-file", "--batch", data="".join(k + "\n" for k in keys).encode()))
    result = {}
    for key in keys:
        header = raw.readline().split()
        if len(header) != 3 or header[1] != b"blob":
            raise ValueError(f"Missing Git blob {key}")
        result[key] = raw.read(int(header[2]))
        if raw.read(1) != b"\n":
            raise ValueError(f"Incomplete Git blob {key}")
    return result


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def _diff(repo, base, head):
    data = git(repo, "diff", "--no-color", "--no-ext-diff", "--no-textconv",
               "--ignore-submodules=none", "--submodule=short", "--find-renames",
               "--raw", "--no-abbrev", "--numstat", "-z", "--patch", "-U3",
               "--src-prefix=a/", "--dst-prefix=b/", base, head, "--")
    if not data:
        return []
    raw, sep, patch = data.partition(b"\0\0")
    if not sep:
        raise ValueError("Git returned an incomplete comparison")
    fields = iter(raw.split(b"\0"))
    files = []
    field = next(fields)
    while field.startswith(b":"):
        mode1, mode2, oid1, oid2, status = field[1:].decode().split()
        old = next(fields)
        new = next(fields) if status.startswith("R") else old
        files.append(dict(path=new.decode("utf8", "replace"), oldPath=old.decode("utf8", "replace"),
                          status=status[0], oldMode=mode1, newMode=mode2, oldOid=oid1,
                          newOid=oid2, lines=[]))
        field = next(fields)
    patches = iter(re.split(rb"(?m)^diff --git ", patch)[1:])
    for file in files:
        plus, minus, path = field.split(b"\t", 2)
        if not path:
            next(fields)
            path = next(fields)
        if path.decode("utf8", "replace") != file["path"]:
            raise ValueError("Git file order mismatch")
        file.update(added=int(plus) if plus != b"-" else 0,
                    deleted=int(minus) if minus != b"-" else 0, binary=plus == b"-")
        # A file type transition produces a delete patch followed by an add.
        for _ in range(2 if file["status"] == "T" else 1):
            _lines(file, next(patches))
        for op, total in [("+", "added"), ("-", "deleted")]:
            if sum(line["op"] == op for line in file["lines"]) != file[total]:
                raise ValueError(f"Git {total} count mismatch in {file['path']}")
        field = next(fields, None)
    if field is not None or next(patches, None) is not None:
        raise ValueError("Unexpected extra Git changes")
    return files


def _lines(file, patch):
    active = False
    for raw in patch.split(b"\n"):
        line = raw.decode("utf8", "replace")
        match = re.match(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", line)
        if match:
            old, new = map(int, match.groups())
            active = True
            row = dict(op="@", old=None, new=None, text=line)
        elif active and line[:1] in ("+", "-", " "):
            op = line[0]
            row = dict(op=op, old=old if op != "+" else None,
                       new=new if op != "-" else None, text=line[1:])
            old += op != "+"
            new += op != "-"
        elif active and line.startswith("\\"):
            file["lines"][-1]["noNewline"] = True
            row = dict(op="@", old=None, new=None, text=line)
        else:
            continue
        file["lines"].append(dict(row, unit=None))


_SCOPES = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


class _Signatures(ast.NodeTransformer):
    """Include child contracts in the parent, but track child body edits separately."""

    def visit_FunctionDef(self, node):
        node.body = []
        return node

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef


def _syntax(node):
    if isinstance(node, _SCOPES):
        node = copy.deepcopy(node)
        _Signatures().generic_visit(node)
    return ast.dump(node, include_attributes=False)


def _definitions(path, data):
    definitions, owners = {}, {}
    if not path.endswith((".py", ".pyi")) or not data:
        return definitions, owners, set()
    try:
        tree = ast.parse(data)
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        source = data.decode(encoding).split("\n")
        comments = [(tok.start[0], tok.string) for tok in tokenize.tokenize(io.BytesIO(data).readline)
                    if tok.type == tokenize.COMMENT]
    except (SyntaxError, UnicodeError, LookupError, ValueError, RecursionError, tokenize.TokenError):
        return definitions, owners, set()

    def add(node, name, kind):
        start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
        end = node.end_lineno
        key = name
        number = 1
        while key in definitions:
            number += 1
            key = f"{name} #{number}"
        definitions[key] = dict(start=start, end=end, kind=kind,
                                text="\n".join(source[start-1:end]), syntax=_syntax(node),
                                comments=[])
        for line in range(start, end + 1):
            owners[line] = key
        return key

    def walk(node, prefix="", scope="module", cls=""):
        if isinstance(node, _SCOPES):
            if isinstance(node, ast.ClassDef):
                kind = "class"
            else:
                kind = "method" if scope == "class" else "function"
            prefix = add(node, prefix + node.name, kind) + "."
            if kind == "class":
                cls = prefix
            scope = kind
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.TypeAlias)):
            if isinstance(node, ast.TypeAlias):
                target = node.name
            else:
                target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if isinstance(target, ast.Name) and scope in ("module", "class"):
                kind = ("alias" if isinstance(node, ast.TypeAlias) else
                        "constant" if target.id.isupper() else "field")
                add(node, prefix + target.id, kind)
            elif (isinstance(target, ast.Attribute) and cls and
                  isinstance(target.value, ast.Name) and target.value.id in ("self", "cls")):
                add(node, cls + target.attr, "field")
        elif isinstance(node, (ast.Import, ast.ImportFrom)) and scope in ("module", "class"):
            aliases = ", ".join(a.asname or a.name for a in node.names)
            add(node, prefix + aliases, "alias")
        for child in ast.iter_child_nodes(node):
            walk(child, prefix, scope, cls)

    walk(tree)
    for line, comment in comments:
        if line in owners:
            definitions[owners[line]]["comments"].append(comment)
    # Only blank lines outside statements are safe to label as formatting.
    spacing = {i for i, line in enumerate(source, 1) if not line.strip()}
    for node in tree.body:
        spacing.difference_update(range(node.lineno, node.end_lineno + 1))
    return definitions, owners, spacing


def _unit(file, name, old, new, change=None):
    preferred = new or old
    kind = preferred["kind"]
    fingerprint = _digest(kind, [(side.get("syntax", side["text"]), side.get("comments"))
                                 if side else None for side in (old, new)])
    if not change:
        if not old or not new:
            change = "new" if new else "removed"
        elif kind != "hunk" and old.get("syntax") == new.get("syntax") and old.get("comments") == new.get("comments"):
            change = "maintenance"
        else:
            change = "modified"
    return dict(id=_digest(file["path"], name)[:24], name=name, kind=kind,
                path=file["path"], oldPath=file["oldPath"], change=change, fingerprint=fingerprint,
                start=preferred["start"], end=preferred["end"],
                oldStart=old.get("start"), oldEnd=old.get("end"),
                newStart=new.get("start"), newEnd=new.get("end"),
                before=old.get("text", ""), after=new.get("text", ""))


def _fallback(rows, side):
    selected = [r for r in rows if r[side] is not None]
    if not selected:
        return {}
    return dict(kind="hunk", start=selected[0][side], end=selected[-1][side],
                text="".join(r["text"] + ("" if r.get("noNewline") else "\n") for r in selected))


def _anchor(file, patch, fallback, sources):
    """Match text edits by context, never by hunk number and payload alone."""
    # Trim excess leading/trailing diff context so a shift outside the
    # immediate neighbours does not invalidate a unique, unchanged edit.
    changed = [i for i, row in enumerate(patch) if row["op"] != " "]
    window = patch[max(0, changed[0] - 1):changed[-1] + 2]
    owned = {id(r) for r in fallback}
    anchor = [(r["op"], r["text"], r.get("noNewline", False))
              for r in window if r["op"] == " " or id(r) in owned]
    for side in ("old", "new"):
        data = sources.get(file[side + "Oid"])
        if not data:
            continue
        rows = [r for r in window if r[side] is not None]
        if not rows:
            continue
        # A corresponding source window must identify exactly one location
        # on each side, including the original gap for insertion-only edits.
        needle = b"\n" + "".join(r["text"] + ("" if r.get("noNewline") else "\n")
                                  for r in rows).encode("utf8")
        haystack = b"\n" + data
        pos = haystack.find(needle)
        if pos < 0 or haystack.find(needle, pos + 1) >= 0:
            return _digest(file["oldOid"], file["newOid"], rows[0][side])
    return _digest(file["oldPath"], anchor)


def _metadata(file):
    def describe(side):
        mode = file[side + "Mode"]
        if mode == "000000":
            return {}
        path = file["oldPath" if side == "old" else "path"]
        return dict(kind="metadata", start=1, end=1,
                    text=f"{path}\nMode {mode}\n{file[side + 'Oid']}")

    rename = file["status"] == "R" and file["oldOid"] == file["newOid"]
    label = ("Binary file" if file["binary"] else
             "Submodule" if "160000" in (file["oldMode"], file["newMode"]) else
             "Rename" if file["status"] == "R" else "File metadata")
    change = ("maintenance" if rename and file["oldMode"] == file["newMode"] else
              "new" if file["status"] == "A" else "removed" if file["status"] == "D" else "modified")
    return _unit(file, label, describe("old"), describe("new"), change)


def _assign(file, sources):
    before, old, old_spaces = _definitions(file["oldPath"], sources.get(file["oldOid"]))
    after, new, new_spaces = _definitions(file["path"], sources.get(file["newOid"]))
    submodule = "160000" in (file["oldMode"], file["newMode"])
    groups = {}
    patches = {}
    hunk = 0
    for row in file["lines"]:
        if row["op"] == "@" and row["text"].startswith("@@ "):
            hunk += 1
            patches[f"Hunk {hunk}"] = []
        if row["op"] != "@":
            patches[f"Hunk {hunk}"].append(row)
        if row["op"] in ("-", "+"):
            owner = old.get(row["old"]) if row["op"] == "-" else new.get(row["new"])
            groups.setdefault(owner or f"Hunk {hunk}", []).append(row)
    if submodule or not groups or file["status"] == "R" or (
            file["status"] not in ("A", "D") and file["oldMode"] != file["newMode"]):
        meta = _metadata(file)
        if submodule:
            for rows in groups.values():
                for row in rows:
                    row["unit"] = meta["id"]
            groups.clear()
        yield meta
    for name, rows in groups.items():
        if name in before or name in after:
            unit = _unit(file, name, before.get(name, {}), after.get(name, {}))
        else:
            formatting = all(r["old"] in old_spaces or r["new"] in new_spaces for r in rows)
            unit = _unit(file, name, _fallback(rows, "old"), _fallback(rows, "new"),
                         "maintenance" if formatting else None)
            unit["fingerprint"] = _digest(unit["fingerprint"], _anchor(file, patches[name], rows, sources))
        for row in rows:
            row["unit"] = unit["id"]
        yield unit


def extract(repo: str, base: str, head: str, *, merge_base=True) -> dict:
    """Compare the merge base to head. Disable merge_base for a round-to-round diff."""
    tip, head = resolve(repo, base), resolve(repo, head)
    base = git(repo, "merge-base", tip, head).decode().strip() if merge_base else tip
    files = _diff(repo, base, head)
    sources = blobs(repo, (
        f[side + "Oid"] for f in files for side in ("old", "new")
        if f[side + "Mode"].startswith("100") and not f["binary"]
    ))
    units = [unit for file in files for unit in _assign(file, sources)]
    ids = {unit["id"] for unit in units}
    if len(ids) != len(units) or any(row["unit"] not in ids for f in files
                                   for row in f["lines"] if row["op"] in ("+", "-")):
        raise ValueError("Missing or duplicate review ownership")
    return dict(baseTip=tip, base=base, head=head, files=files, units=units)
