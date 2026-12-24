"""Static clues about changed operations, not a prediction of runtime behavior."""
import ast
from bisect import bisect_left
from collections import Counter, defaultdict
import re
from textwrap import dedent


DISPLAY = {"print", "display", "show", "render", "format", "debug", "info", "warning", "log"}
TRANSFORM = {"withcolumn", "withcolumns", "assign", "filter", "where", "join", "merge",
             "dropna", "fillna", "dropduplicates", "drop_duplicates", "distinct", "groupby",
             "group_by", "pivot", "explode", "update", "insert", "saveastable", "to_sql",
             "drop", "replace", "cast", "astype", "coalesce", "union", "unionbyname"}
FORMULA = {"sum", "avg", "mean", "median", "agg", "aggregate", "when", "otherwise",
           "percentile", "quantile", "weighted_avg"}


def _name(node):
    if isinstance(node, ast.Call):
        node = node.func
    return getattr(node, "id", getattr(node, "attr", ""))


def _caught(handlers):
    names = set()
    for handler in handlers:
        if handler.type is None:
            names.add("BaseException")
        else:
            names.update(_name(t) for t in getattr(handler.type, "elts", [handler.type]))
    return names


def _number(node):
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        sign = -1 if isinstance(node.op, ast.USub) else 1
        node = node.operand
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return sign * node.value
    return None


def _literal_defaults(tree):
    if len(tree.body) != 1 or not isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
        return {}
    args = tree.body[0].args
    # Positional defaults align with the last parameters, keyword-only defaults by index.
    positional = zip(reversed(args.posonlyargs + args.args), reversed(args.defaults))
    keywords = zip(args.kwonlyargs, args.kw_defaults)
    return {arg.arg: ast.dump(value) for arg, value in (*positional, *keywords)
            if isinstance(value, ast.Constant) or _number(value) is not None}


def _touched(node, lines):
    if lines is None or not hasattr(node, "lineno"):
        return True
    i = bisect_left(lines, node.lineno)
    return i < len(lines) and lines[i] <= node.end_lineno


def _python(source, lines, signals, decisions):
    try:
        tree = ast.parse(dedent(source))
    except (SyntaxError, ValueError, RecursionError):
        return {}
    stack = [(tree, set(), False)]
    while stack:
        node, caught, displaying = stack.pop()
        if not _touched(node, lines):
            continue
        if isinstance(node, (ast.Try, ast.TryStar)):
            protected = caught | _caught(node.handlers)
            stack.extend((child, protected, False) for child in node.body)
            stack.extend((child, caught, False) for child in node.handlers + node.orelse + node.finalbody)
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            caught = set()
        # An edit inside a branch does not necessarily change the decision.
        if not displaying and isinstance(node, (ast.If, ast.IfExp)) and _touched(node.test, lines):
            decisions["branches"]["paths"] += 1
        elif isinstance(node, ast.Match):
            decisions["branches"]["paths"] += sum(_touched(case.pattern, lines) for case in node.cases)
        failure = ""
        if isinstance(node, ast.Call):
            name = _name(node).lower()
            if name in DISPLAY:
                displaying = True
                signals.add("display")
            elif name in TRANSFORM and not displaying:
                signals.add("data")
            elif name in FORMULA and not displaying:
                signals.add("formula")
                if name == "when" and node.args and _touched(node.args[0], lines):
                    decisions["branches"]["paths"] += 1
            elif name in {"expr", "sql"} and node.args:
                query = node.args[0]
                if isinstance(query, ast.Constant) and isinstance(query.value, str):
                    _sql(query.value, signals, decisions if not displaying else None)
            elif name in {"exit", "quit"}:
                failure = "SystemExit"
        elif isinstance(node, ast.Return) and isinstance(node.value, ast.Constant):
            decisions["literal return"][ast.dump(node.value)] += 1
        elif isinstance(node, ast.Compare) and not displaying:
            left = node.left
            for op, right in zip(node.ops, node.comparators):
                if isinstance(op, (ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                    low, high = (right, left) if isinstance(op, (ast.Gt, ast.GtE)) else (left, right)
                    bounds = _number(low), _number(high)
                    if (bounds[0] is None) != (bounds[1] is None):
                        decisions["cutoff"][bounds, isinstance(op, (ast.LtE, ast.GtE))] += 1
                elif isinstance(op, (ast.Eq, ast.NotEq, ast.Is, ast.IsNot)):
                    literals = tuple(ast.dump(v) for v in (left, right) if isinstance(v, ast.Constant))
                    decisions["comparison"][type(op), literals] += 1
                left = right
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del)):
            signals.add("data")
        elif isinstance(node, (ast.BinOp, ast.AugAssign)):
            right = node.right if isinstance(node, ast.BinOp) else node.value
            string_op = any(isinstance(c, ast.Constant) and isinstance(c.value, (str, bytes))
                            for c in ast.iter_child_nodes(node))
            if not string_op and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
                if not (isinstance(right, ast.Constant) and right.value):
                    failure = "ZeroDivisionError"
            if (not displaying and not string_op and isinstance(node.op, (
                    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.MatMult))):
                signals.add("formula")
                left = node.left if isinstance(node, ast.BinOp) else node.target
                decisions["calculation"][type(node.op), _number(left), _number(right)] += 1
        elif isinstance(node, ast.IfExp):
            if not displaying:
                signals.add("formula")
        elif isinstance(node, ast.Raise):
            failure = _name(node.exc) or "re-raise"
        elif isinstance(node, ast.Assert):
            failure = "AssertionError"
        if failure:
            handled = ("BaseException" in caught or failure in caught
                       or ("Exception" in caught and failure not in {"SystemExit", "re-raise", "KeyboardInterrupt"})
                       or (failure == "ZeroDivisionError" and "ArithmeticError" in caught))
            signals.add("handled" if handled else "stop:" + failure)
        stack.extend((child, caught, displaying) for child in ast.iter_child_nodes(node))
    return _literal_defaults(tree)


def _sql(source, signals, decisions):
    code = re.sub(r"(?s)/\*.*?\*/|--[^\n]*|'(?:''|[^'])*'", " ", source.lower())
    code = re.sub(r"(\bselect\s+(?:distinct\s+)?)\*", r"\1", code)
    if re.search(r"\b(?:case\s+when|(?:sum|avg|count|median)\s*\()|[\w)]\s*[-+*/]\s*[\w(]", code):
        signals.add("formula")
    if re.search(r"\b(?:join|where|having|group\s+by|insert|update|delete|merge|distinct)\b", code):
        signals.add("data")
    if decisions is not None:
        decisions["cutoff"].update(re.findall(r"(?<![<>=!-])(<=?|>=?)\s*([+-]?(?:\d*\.)?\d+(?:e[+-]?\d+)?)\b", code))
        decisions["branches"]["paths"] += len(re.findall(r"\bwhen\b", code))


def changed_operations(unit, edits):
    """Return changed operation clues and the net number of added decision paths."""
    signals = set()
    if unit["kind"] == "metadata" or unit["change"] == "maintenance":
        return signals, 0
    decisions = {"-": defaultdict(Counter), "+": defaultdict(Counter)}
    defaults = {"-": {}, "+": {}}
    for key, start, op in (("before", "oldStart", "-"), ("after", "newStart", "+")):
        source = unit[key]
        if not source or (edits and not edits.get(op)):
            continue
        if unit["path"].endswith(".py"):
            lines = None
            if edits and unit.get(start):
                lines = sorted(n - unit[start] + 1 for n in edits[op])
            defaults[op] = _python(source, lines, signals, decisions[op])
        elif unit["path"].lower().endswith(".sql"):
            _sql(source, signals, decisions[op])
    before, after = decisions["-"], decisions["+"]
    added_paths = max(0, after["branches"]["paths"] - before["branches"]["paths"])
    if before["cutoff"] != after["cutoff"]:
        signals.add("cutoff")
    # A new operation alone is not evidence that an old one was replaced.
    for kind, previous in before.items():
        current = after[kind]
        if previous - current and (kind == "cutoff" or current - previous):
            signals.add("revised:" + kind)
    old, new = defaults["-"], defaults["+"]
    if any(old[k] != new[k] for k in old.keys() & new.keys()):
        signals.add("default")
    return signals, added_paths
