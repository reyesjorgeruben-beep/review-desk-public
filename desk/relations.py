"""Static Python evidence for the two Git trees. Never import reviewed code."""

import ast
import hashlib
import io
import json
import tokenize
from collections import defaultdict, deque
from pathlib import PurePosixPath

from .extract import _syntax, blobs, git

RUNTIME = {"call", "construct", "read", "write", "calls", "construction", "runtime"}
REACH_LIMIT = 512


def _reach(graph, root):
    """Count indirect symbols once, even through cycles and converging paths."""
    direct = graph.get(root, ())
    seen = {root, *direct}
    queue = deque(direct)
    extra = 0
    while queue:
        for target in graph.get(queue.popleft(), ()):
            if target not in seen:
                seen.add(target)
                extra += 1
                if extra == REACH_LIMIT:
                    return extra
                queue.append(target)
    return extra


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _tree(repo, revision):
    paths = {}
    for row in git(repo, "ls-tree", "-r", "-z", revision).split(b"\0"):
        if row.endswith((b".py", b".pyi")) and row.startswith(b"100"):
            metadata, path = row.split(b"\t", 1)
            paths[path.decode("utf8", "replace")] = metadata.split()[2].decode()
    return paths


def _parse(raw):
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        text = raw.decode(encoding)
        return ast.parse(text), text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    except (SyntaxError, ValueError, LookupError, RecursionError):
        return None


def block_outline(unit):
    """Describe syntax inside a saved definition, using relative source lines."""
    if unit["kind"] not in {"class", "function", "method", "constant", "field", "alias"}:
        return []
    source = unit.get("after") or unit.get("before")
    if not source or not unit["path"].endswith((".py", ".pyi")):
        return []
    # An indented method may contain multiline strings with unindented lines.
    wrapped = source.startswith((" ", "\t"))
    scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    kinds = {ast.Assign: "Assignment", ast.AnnAssign: "Declaration", ast.AugAssign: "Update",
             ast.If: "Condition", ast.For: "Loop", ast.AsyncFor: "Loop", ast.While: "Loop",
             ast.ImportFrom: "Import", ast.Expr: "Expression", ast.ExceptHandler: "Except"}

    def part(node, kind, label="", children=None):
        row = dict(kind=kind, start=node.lineno-wrapped, end=node.end_lineno-wrapped)
        if label:
            row["label"] = label
        if children:
            row["children"] = children
        return row

    def elements(node, depth=0):
        if isinstance(node, scopes):
            yield part(node, "Class" if isinstance(node, ast.ClassDef) else "Function", node.name)
            return
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            node = node.value
        if isinstance(node, (ast.stmt, ast.Call, ast.ExceptHandler)):
            label = ""
            if isinstance(node, ast.Call):
                label = getattr(node.func, "id", None) or getattr(node.func, "attr", "")
            children = [] if depth >= 3 else [
                item for child in ast.iter_child_nodes(node) for item in elements(child, depth+1)]
            yield part(node, kinds.get(type(node), type(node).__name__), label, children)
        else:
            for child in ast.iter_child_nodes(node):
                yield from elements(child, depth)

    try:
        body = ast.parse(("if True:\n" if wrapped else "") + source).body
        if wrapped:
            body = body[0].body
        result = []
        if len(body) == 1 and isinstance(body[0], scopes):
            root = body[0]
            if not isinstance(root, ast.ClassDef):
                args = root.args
                params = [a for a in (*args.posonlyargs, *args.args, args.vararg,
                                      *args.kwonlyargs, args.kwarg) if a]
                if params:
                    result.append(dict(kind="Inputs", label=", ".join(a.arg for a in params),
                                       start=params[0].lineno-wrapped, end=params[-1].end_lineno-wrapped))
            body = root.body[1:] if ast.get_docstring(root, clean=False) is not None else root.body
        return result + [item for stmt in body for item in elements(stmt)]
    except (SyntaxError, ValueError, RecursionError):
        # Older snapshots may use a newer grammar. The viewer can show source lines.
        return []


def _join(*parts):
    return ".".join(p for p in parts if p)


def is_test(path):
    p = PurePosixPath(path.lower())
    return ("tests" in p.parts or "test" in p.parts or
            p.stem.startswith("test_") or p.stem.endswith(("_test", ".test", ".spec")))


class _Index(ast.NodeVisitor):
    def __init__(self):
        self.defs = defaultdict(list)
        self.methods = defaultdict(list)
        self.exports = {}
        self.events = []
        self.test_paths = set()

    def scan(self, path, tree, lines):
        self.path, self.lines = path, lines
        if is_test(path):
            self.test_paths.add(path)
        parts = path.removeprefix("src/").rsplit(".", 1)[0].split("/")
        self.package = parts[:-1]
        self.module = ".".join(self.package if parts[-1] == "__init__" else parts)
        self.owner = self.cls = ""
        self.scope = {}
        self.occurrences = defaultdict(int)
        self.in_function = self.in_type = False
        self.visit(tree)

    def define(self, name, node):
        key = _join(self.module, name)
        # Match the extractor's distinct unit names for conditional definitions.
        number = self.occurrences[name]
        self.occurrences[name] += 1
        if number:
            if self.owner == name:
                self.owner = f"{name} #{number}"
            name = f"{name} #{number}"
        item = self.path, name, node, self.lines
        self.defs[key].append(item)
        if self.cls and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.methods[node.name].append(item)
        return key

    def emit(self, key, node, kind, call=None, dynamic=None):
        if key or dynamic:
            self.events.append((self.path, self.owner or "<module>", node.lineno, node.col_offset,
                                key, "type" if self.in_type else kind, call, dynamic))

    def visit_Import(self, node):
        previous = self.owner
        if not self.in_function:
            self.owner = _join(previous, ", ".join(a.asname or a.name for a in node.names))
        for alias in node.names:
            local = alias.asname or alias.name.split(".")[0]
            if isinstance(node, ast.ImportFrom):
                prefix = ""
                if node.level:
                    prefix = ".".join(self.package[:len(self.package) - node.level + 1])
                key = _join(prefix, node.module, alias.name)
            else:
                key = alias.name if alias.asname else local
            self.scope[local] = key
            if not previous:
                self.exports[_join(self.module, local)] = key
            self.emit(key, alias, "import")
        self.owner = previous

    visit_ImportFrom = visit_Import

    def annotation(self, node):
        if node:
            self.in_type = True
            self.visit(node)
            self.in_type = False

    def visit_FunctionDef(self, node):
        saved = self.owner, self.cls, self.scope, self.in_function
        self.owner = _join(self.owner, node.name)
        self.scope[node.name] = self.define(self.owner, node)
        self.scope = self.scope.copy()
        for decorator in node.decorator_list:
            self.visit(decorator)
        if isinstance(node, ast.ClassDef):
            self.cls, self.in_function = self.owner, False
            for value in node.bases + node.keywords:
                self.visit(value)
        else:
            self.in_function = True
            args = node.args
            self.annotation(node.returns)
            for value in args.defaults + args.kw_defaults:
                if value:
                    self.visit(value)
            for arg in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]:
                if arg:
                    self.annotation(arg.annotation)
                    self.scope[arg.arg] = None
            if self.cls:
                self.scope["self"] = self.scope["cls"] = _join(self.module, self.cls)
        for stmt in node.body:
            self.visit(stmt)
        self.owner, self.cls, self.scope, self.in_function = saved

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Assign(self, node):
        previous = self.owner
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if isinstance(target, ast.Name) and not self.in_function:
                self.owner = _join(previous, target.id)
                self.scope[target.id] = self.define(self.owner, node)
            elif (self.cls and previous.endswith(".__init__") and
                  isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                  and target.value.id == "self"):
                name = _join(self.cls, target.attr)
                if _join(self.module, name) not in self.defs:
                    self.define(name, node)
                self.visit(target)
            else:
                self.visit(target)
        if isinstance(node, ast.AnnAssign):
            self.annotation(node.annotation)
        if node.value:
            self.visit(node.value)
        self.owner = previous

    visit_AnnAssign = visit_Assign

    def visit_TypeAlias(self, node):
        previous = self.owner
        self.owner = _join(previous, node.name.id)
        self.scope[node.name.id] = self.define(self.owner, node)
        self.annotation(node.value)
        self.owner = previous

    def resolve(self, node):
        if isinstance(node, ast.Name):
            return self.scope.get(node.id, _join(self.module, node.id))
        if isinstance(node, ast.Attribute):
            base = self.resolve(node.value)
            return _join(base, node.attr) if base else None
        return None

    def visit_Call(self, node):
        f = node.func
        if isinstance(f, (ast.Name, ast.Attribute)):
            key = self.resolve(f)
            dynamic = f.attr if isinstance(f, ast.Attribute) and not key else None
            self.emit(key, f, "call", node, dynamic)
            if isinstance(f, ast.Attribute):
                self.visit(f.value)
        else:
            self.visit(f)
        for arg in node.args + node.keywords:
            self.visit(arg)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            self.scope[node.id] = None
        elif node.id not in {"self", "cls"}:
            self.emit(self.resolve(node), node, "read")

    def visit_Attribute(self, node):
        self.emit(self.resolve(node), node, "write" if isinstance(node.ctx, ast.Store) else "read")
        self.visit(node.value)

    def candidates(self, key, dynamic):
        if dynamic:
            return self.methods.get(dynamic, ())
        seen = set()
        while key in self.exports and key not in seen:
            seen.add(key)
            key = self.exports[key]
        return self.defs.get(key, ())


def _contract(node, construction):
    if not isinstance(node, ast.ClassDef):
        return _digest(ast.dump(node))
    # Construction invokes the initializer, but does not execute sibling methods.
    initializers = [_syntax(n) for n in node.body if isinstance(n, ast.FunctionDef)
                    and n.name in {"__init__", "__new__"}] if construction else []
    return _digest([_syntax(node), *initializers])


def _connect(index, side, units, parts):
    digests, seen = {}, set()
    callers, dependencies = defaultdict(set), defaultdict(set)
    for path, owner, line, column, key, kind, call, dynamic in index.events:
        source = units.get((path, owner))
        candidates = index.candidates(key, dynamic)
        uncertain = bool(dynamic) or len(candidates) > 1
        for dest, name, node, lines in candidates:
            target = units.get((dest, name))
            # Keep unchanged intermediate symbols in the graph, not in the report.
            if (not uncertain and kind in RUNTIME and (path, owner) != (dest, name)
                    and path not in index.test_paths and dest not in index.test_paths):
                callers[dest, name].add((path, owner))
                dependencies[path, owner].add((dest, name))
            if source is target:
                continue
            relation = "construct" if kind == "call" and isinstance(node, ast.ClassDef) else kind
            if target:
                target["uses"].append(dict(path=path, name=owner, line=line, column=column, kind=relation,
                                           side=side, uncertain=uncertain))
                if call and not uncertain and kind == "call" and path not in index.test_paths:
                    reason = f"{side} caller {path} · {owner}"
                    parts[target["id"]][reason].append(_digest(ast.dump(call)))
            if not source:
                continue
            ident = source["id"], dest, name, node.lineno, relation, uncertain
            if ident in seen:
                continue
            seen.add(ident)
            start = min([node.lineno] + [d.lineno for d in getattr(node, "decorator_list", [])])
            code = "" if target else "\n".join(lines[start - 1:node.end_lineno])
            if len(code) > 8000:
                code = code[:8000] + "\n… [preview truncated]"
            source["refs"].append(dict(name=name, path=dest, line=start, sourceLine=line,
                                       side=side, target=target["id"] if target else None,
                                       code=code, kind=relation, uncertain=uncertain))
            if not uncertain:
                if target:
                    source["dependencies"].add(target["id"])
                contract = node, relation == "construct"
                if contract not in digests:
                    digests[contract] = _contract(*contract)
                reason = f"{side} {relation} {dest} · {name}"
                parts[source["id"]][reason].append(digests[contract])
    for root, unit in units.items():
        if side == ("base" if unit.get("change") == "removed" else "head"):
            unit["runtimeReach"] = dict(indirectCallers=_reach(callers, root),
                                        dependencies=len(dependencies.get(root, ())),
                                        indirectDependencies=_reach(dependencies, root))


def enrich(repo: str, snapshot: dict) -> None:
    """Attach navigable evidence and line-independent context to changed units."""
    parts = defaultdict(lambda: defaultdict(list))
    for unit in snapshot["units"]:
        unit.update(uses=[], refs=[], dependencies=set())
    paths = {f["path"]: f.get("oldPath") or f["path"] for f in snapshot["files"]}
    trees = {side: _tree(repo, snapshot[side]) for side in ("base", "head")}
    objects = blobs(repo, sorted({oid for tree in trees.values() for oid in tree.values()}))
    parsed = {oid: _parse(raw) for oid, raw in objects.items()}
    for side, tree in trees.items():
        units = {}
        for u in snapshot["units"]:
            path = u["path"]
            if side == "base":
                path = paths.get(path, path)
            units[path, u["name"]] = u
        index = _Index()
        for path, oid in tree.items():
            if parsed[oid]:
                index.scan(path, *parsed[oid])
        _connect(index, side, units, parts)
    for unit in snapshot["units"]:
        unit["dependencies"] = sorted(unit["dependencies"])
        unit["contextParts"] = {k: _digest(sorted(v)) for k, v in parts[unit["id"]].items()}
        unit["context"] = _digest(unit["contextParts"])
