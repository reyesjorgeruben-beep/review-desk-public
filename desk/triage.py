"""Offline review grouping and scoring. Source and annotations are treated as data."""
import ast
from .impact import changed_operations
from .profiles import settings
from .relations import REACH_LIMIT, RUNTIME, is_test
from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import log2
from pathlib import PurePosixPath
import re


BASELINES = {"Core": 6, "Interface": 6, "Styling": 2, "Data": 6,
             "Configuration": 6, "Tests": 5, "Documentation": 2,
             "Tooling": 5, "Unknown": 5}
EFFECTS = {"new", "extends", "changes", "removes", "maintenance", "unknown"}
TEXT_LIMITS = {"title": 100, "summary": 160, "check": 500, "expect": 500,
               "group": 100, "role": 30, "effect": 30, "evidence": 1200}
MAX_TASKS = 32


def digest(value):
    payload = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def component(path):
    p = PurePosixPath(path)
    parts = p.parts[1:] if p.parts[:1] == ("src",) else p.parts
    return parts[0] if len(parts) > 1 else "Repository root"


def profile_component(path, profile):
    role = classify({"path": path, "name": ""})[1]
    return settings(profile, path, role=role, component_only=True).get("component", component(path))


def classify(u):
    path = PurePosixPath(u["path"].lower())
    name = u["name"].lower()
    stem = path.stem.removeprefix("test_").removesuffix("_test")
    group = str(path.with_suffix("")) if not is_test(str(path)) else stem
    role = "Unknown"
    if is_test(str(path)):
        role = "Tests"
    elif path.suffix in {".md", ".rst", ".adoc"} or "docs" in path.parts:
        role = "Documentation"
    elif path.suffix in {".css", ".scss", ".less"}:
        role = "Styling"
    elif "scripts" in path.parts or "tools" in path.parts or ".github" in path.parts:
        role = "Tooling"
    elif path.suffix in {".toml", ".yaml", ".yml", ".ini", ".cfg"} or "config" in stem:
        role = "Configuration"
    elif path.suffix in {".json", ".csv", ".sql", ".parquet"} or "schema" in stem:
        role = "Data"
    elif stem in {"cli", "api", "main", "__main__"} or "cli" in path.parts:
        role = "Interface"
    elif path.suffix in {".py", ".rs", ".go", ".c", ".cpp", ".js", ".ts", ".java"}:
        role = "Core"
    return group, role


def _words(name):
    name = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return " ".join(re.findall(r"[^\W_]+", name.lower()))


def _topic(path, units):
    names = [_words(u["name"]) for u in units if u["kind"] not in {"alias", "hunk", "metadata"}]
    decorators = [_words(name) for u in units
                  for name in re.findall(r"(?m)^[ \t]*@(?:\w+\.)*(\w+)", u.get("after") or u.get("before", ""))]
    module = _words(str(path.with_suffix("")))
    signals = [*decorators, *names, module]
    if any(re.search(r"\bfeatures?\b", s) for s in signals):
        modes = {"real time":"real_time", "realtime":"real_time", "on demand":"on_demand",
                 "batch":"batch", "stream":"streaming", "streaming":"streaming"}
        for clues in (decorators, names, [module]):
            found = {modes[m] for s in clues for m in re.findall(r"\b(real ?time|on demand|batch|streaming|stream)\b", s)}
            if found:
                return f"{found.pop()} feature construction" if len(found) == 1 else "Feature construction"
        if "features" in path.parts and path.suffix in {".py", ".sql"} or any(
                "feature view" in s or "build features" in s for s in signals):
            return "Feature construction"

    subject = _words(path.stem.removeprefix("test_").removesuffix("_test"))
    actions = {"build":"construction", "calculate":"calculation", "validate":"validation",
               "parse":"parsing", "load":"loading", "transform":"transformation", "render":"rendering"}
    functions = {_words(u["name"]) for u in units if u["kind"] == "function"}
    if len(functions) == 1 and next(iter(functions)).partition(" ")[0] in actions:
        subject = functions.pop()
    elif subject in {"init", "index", "main", "api", "handler", "schema", "models", "config", "utils"}:
        parent = _words(path.parent.name)
        if parent and parent not in {"src", "tests", "test"}:
            subject = parent + " " + ("exports" if subject == "init" else subject)
        elif len(names) == 1:
            subject = names[0]
    verb, _, rest = subject.partition(" ")
    if rest and verb in actions:
        subject = f"{rest} {actions[verb]}"
    return (subject or "File changes").capitalize()


def group_titles(units):
    """Name default groups without changing membership, profile matching or saved history."""
    groups = defaultdict(list)
    for u in units:
        if u.get("group"):
            groups[u["group"]].append(u)
    titles = {}
    for group, rows in groups.items():
        production = [u for u in rows if u.get("role") != "Tests"]
        source = production or rows
        if any(classify(u)[0] != group or u.get("annotation", {}).get("group") for u in source):
            continue
        title = next((u["annotation"]["title"] for u in rows if u.get("annotation", {}).get("title")), None)
        if not title:
            path = PurePosixPath(source[0]["path"])
            title = _topic(path, source) if production else _words(group).capitalize() + " tests"
        titles[group] = title
    # Qualify repeated topics with the nearest distinguishing module or package.
    by_title = defaultdict(list)
    for group in groups:
        by_title[titles.get(group, group)].append(group)
    for title, keys in by_title.items():
        if len(keys) < 2:
            continue
        parts = {k: PurePosixPath(k).parts for k in keys}
        labels = {k: _words(p[-1]) for k, p in parts.items() if k in titles and p}
        counts = Counter(labels.values())
        for key, label in labels.items():
            if counts[label] > 1:
                label = _words(" ".join(parts[key][:-1])) or label
            titles[key] = f"{title} · {label}"
    return titles


def annotations_for(u, annotations, warnings):
    raw = annotations.get(u["id"])
    if raw is None:
        return {}
    if not isinstance(raw, dict) or raw.get("fingerprint") != u["fingerprint"]:
        warnings.append(f"{u['id']}: annotation fingerprint missing or stale")
        return {}
    result = {}
    for key, bound in TEXT_LIMITS.items():
        if key not in raw:
            continue
        value = raw[key]
        if key == "evidence" and isinstance(value, list) and all(isinstance(s, str) for s in value):
            value = "\n".join(value)
        if (not isinstance(value, str) or not value.strip() or len(value) > bound
                or (key == "summary" and len(value.splitlines()) > 2)
                or (key == "effect" and value not in EFFECTS)
                or (key == "role" and value not in BASELINES)):
            warnings.append(f"{u['id']}: invalid annotation field {key}")
        else:
            result[key] = value.strip()
    return result


def finding_floor(f):
    state = str(f.get("state", "")).casefold().replace("_", "-").replace(" ", "-")
    severity = str(f.get("severity", "")).casefold()
    if not f.get("evidence"):
        return (0, 0, 0)
    if state in {"verified-fix", "fix-verified", "verified-fixed", "pending-recheck", "fixed-awaiting-review"}:
        return (2, 7, 8)
    if state in {"recurrence", "recurred", "confirmed", "open-confirmed"}:
        if state in {"recurrence", "recurred"} or severity == "blocker":
            return (4, 10, 10)
        if severity == "important":
            return (3, 9, 9)
        if severity in {"minor", "minor bug"}:
            return (1, 6, 6)
    return (0, 0, 0)


def behavior_change(u, operations):
    if u["change"] == "removed" and u["kind"] in {"function", "method", "class"}:
        return "Existing definition removed"
    if u["annotation"].get("evidence") and u["effect"] in {"changes", "removes"}:
        return "Review evidence identifies changed or removed behavior"
    if u["change"] != "modified" or u["effect"] in {"extends", "maintenance", "new"}:
        return ""
    revised = sorted(s.removeprefix("revised:") for s in operations if s.startswith("revised:"))
    if "default" in operations:
        revised.append("parameter default")
    return "Possible change to existing behavior: " + ", ".join(revised) if revised else ""


def test_weight(count):
    return round(min(2, .5*log2(1+count)), 1)


def score_unit(u, findings, profile, rule, operations, added_paths, new_tests):
    role = u["role"]
    risk, importance, human = 1, BASELINES[role], 1
    reasons = [f"{role} importance baseline {importance}"]
    source_path = u["path"]
    side = "base" if u["change"] == "removed" else "head"
    uses = [r for r in u.get("uses", []) if r.get("side", side) == side
            and r.get("kind", "").lower() in RUNTIME
            and not r["path"].lower().endswith((".md", ".rst"))]
    tests = {(r["path"], r["name"]) for r in uses if not r.get("uncertain") and is_test(r["path"])
             and (r.get("name") or "").split(".")[-1].startswith("test")}
    runtime = [r for r in uses if not is_test(r["path"])]
    sites = {(r["path"], r.get("name"), r.get("line"), r.get("column")) for r in runtime
             if not r.get("uncertain")}
    consumers = {(path, name) for path, name, _, _ in sites}
    reach = u.get("runtimeReach", {})
    indirect = reach.get("indirectCallers", 0)
    dependencies = reach.get("dependencies", 0)
    children = reach.get("indirectDependencies", 0)
    # Diminishing returns keep a popular helper from crowding out high-impact logic.
    exposure = round(min(5, .55*log2(1+len(consumers)) + .3*log2(1+len(sites))
                         + .35*log2(1+indirect)), 1)
    breadth = round(min(2.5, .5*log2(1+dependencies) + .3*log2(1+children)), 1)
    importance_weight = test_weight(len(tests))
    risk += exposure
    human += breadth
    importance += importance_weight
    if uses or (reach and u["path"].endswith(".py") and u["kind"] not in {"metadata", "hunk"}):
        def count(n):
            return f"{n}+" if n == REACH_LIMIT else str(n)
        reasons.extend([
            f"{side.capitalize()} use sites: {len(sites)} · Direct consumers: {len(consumers)} · "
            f"Indirect consumers: {count(indirect)} (+{exposure:g} risk)",
            f"Direct dependencies: {dependencies} · Indirect dependencies: {count(children)} (+{breadth:g} human)",
            f"Directly referencing test cases: {len(tests)} (+{importance_weight:g} importance)",
        ])
    def component_for(path):
        return profile_component(path, profile)
    if any(component_for(p) != component_for(source_path) for p, _ in consumers):
        risk += 1
        reasons.append("Runtime use crosses a component boundary (+1 risk)")
    if any(r.get("uncertain") for r in runtime):
        reasons.append("Ambiguous uses excluded from runtime counts")
    if "mechanical" in operations:
        importance -= 3
        reasons.append("Mechanical edit or imports (-3 importance)")
    elif role not in {"Tests", "Documentation", "Styling"}:
        failures = sorted(s.removeprefix("stop:") for s in operations if s.startswith("stop:"))
        if "formula" in operations:
            risk += 2
            importance += 2
            human += 3
            reasons.append("Possible business logic: calculation, aggregation or conditional value "
                           "(+2 risk, +2 importance, +3 human)")
        elif "data" in operations:
            risk += 1
            importance += 1
            human += 1
            reasons.append("Data transformation or write (+1 risk, +1 importance, +1 human)")
        elif "display" in operations and not failures:
            importance -= 3
            reasons.append("Likely display or logging change (-3 importance)")
        if failures:
            risk += 2
            human += 2
            reasons.append(f"Possible interruption: {', '.join(failures)} without a matching local handler "
                           "(+2 risk, +2 human)")
        elif "handled" in operations:
            reasons.append("Potential interruption has a matching local handler; verify recovery")
        if added_paths:
            baseline = min(7, 4 + added_paths)
            human = max(human, baseline)
            reasons.append(f"Added decision paths: {added_paths}. Check each outcome (human baseline at least {baseline})")
        behavior = behavior_change(u, operations)
        if behavior:
            human = max(human, 7)
            reasons.append(f"{behavior} (human baseline at least 7 before project adjustments)")
        if "cutoff" in operations:
            human += 1
            reasons.append("Numeric cutoff added, removed or changed: check values below, at and above the boundary (+1 human)")
        if "default" in operations:
            human += 1
            reasons.append("Parameter default changed: check callers that omit the argument (+1 human)")
        added_tests = len(tests & new_tests) if side == "head" else 0
        if added_tests:
            weight = test_weight(added_tests)
            human += weight
            reasons.append(f"New direct test cases: {added_tests} (+{weight:g} human)")
    if any(rule.get(k) for k in ("risk","importance","human")):
        risk += rule.get("risk",0)
        importance += rule.get("importance",0)
        human += rule.get("human",0)
        reasons.append(rule.get("reason","Project profile") + " (" + ", ".join(
            f"{k} {rule[k]:+d}" for k in ("risk","importance","human") if rule.get(k)) + ")")
    if role == "Interface" and u["kind"] in {"function", "class", "method"} and not u["name"].split(".")[-1].startswith("_"):
        risk += 2
        human += 3
        reasons.append("Public interface declaration (+2 risk, +3 human)")
    floor = max((finding_floor(f) for f in findings), default=(0, 0, 0))
    if floor[0]:
        reasons.append(f"Finding floor (risk {floor[1]}, human {floor[2]})")
    risk = round(min(10, max(1, risk, floor[1])), 1)
    human = round(min(10, max(1, human, floor[2])), 1)
    importance = round(min(10, max(1, importance)), 1)
    return dict(risk=risk, importance=importance, human=human, reasons=reasons,
                combined=round((45*risk + 35*importance + 20*human)/100, 3), pin=floor[0])


def draft_questions(u):
    if u["role"] == "Tests":
        for line in u["after"].splitlines():
            if line.strip().startswith("assert "):
                return ("Compare the assertion with the changed implementation.",
                        line.strip()[:240])
    if u["change"] == "removed":
        return ("Inspect the baseline definition and its former callers.",
                "Each supported caller has a replacement or was removed with this definition.")
    return (f"Inspect the {u['kind']} and its linked uses.",
            "Expected behavior needs source-backed review.")


def draft_summary(u, effect, expect):
    name = u["name"].split(".")[-1]
    if u["role"] == "Tests" and name.startswith("test_"):
        if effect == "removes":
            return f"Removed test: {_words(name[5:])}."[:160]
        if expect.startswith("assert ") and len(expect) <= 135 and not expect.endswith(("(", "[", "{", "\\")):
            return f"Verify the assertion: {expect[7:]}"
        return f"Check that the test covers {_words(name[5:])}."[:160]
    verb = {"new":"Add", "removes":"Remove", "changes":"Update",
            "maintenance":"Maintain"}.get(effect, "Inspect")
    return f"{verb} {u['name']}."[:160]


def mechanical(u):
    if u["change"] == "maintenance":
        return True
    if u["kind"] not in {"alias", "hunk", "import"} or not u["path"].endswith(".py"):
        return False
    for source in (u["before"], u["after"]):
        try:
            body = ast.parse(source.strip()).body
        except (ValueError, SyntaxError, RecursionError):
            return False
        if any(not isinstance(node, (ast.Import, ast.ImportFrom)) for node in body):
            return False
    return True


def blank_units(snapshot):
    """Default only blocks with actual edits and no changed text to reviewed."""
    blank = set()
    keep = {u["id"] for u in snapshot["units"] if u.get("kind")=="metadata"}
    for finding in snapshot.get("findings",[]):
        keep.update(finding.get("units",[]))
    for file in snapshot.get("files",[]):
        for line in file.get("lines",[]):
            if line.get("unit") and line.get("op") in ("+", "-"):
                (keep if line["text"].strip(" \t\r") else blank).add(line["unit"])
    return blank - keep


def prepare(snapshot: dict, previous: dict | None, annotations: dict, limit: int = 8, profile=()) -> list:
    """Enrich units in place, returning at most min(limit, MAX_TASKS) scoped questions."""
    units = snapshot["units"]
    prior = {u["id"]: u for u in (previous or {}).get("units", [])}
    by_id = {u["id"]: u for u in units}
    explicit_groups = set()
    warnings = []
    snapshot["annotationWarnings"] = warnings
    for uid in sorted(annotations.keys() - by_id.keys()):
        warnings.append(f"{uid}: unknown annotation unit")
    linked = defaultdict(list)
    for f in snapshot.get("findings", []):
        for uid in set(f.get("units", [])):
            linked[uid].append(f)
    notes = {}
    for u in units:
        uid = u["id"]
        group, role = classify(u)
        defaults = settings(profile,u["path"],u["name"],role)
        if "group" in defaults:
            explicit_groups.add(uid)
            group = defaults["group"]
        notes[uid] = annotations_for(u, annotations, warnings)
        u.update(group=notes[uid].get("group", group), component=profile_component(u["path"],profile),
                 role=notes[uid].get("role", role))

    module_groups = defaultdict(set)
    for u in units:
        if u["role"] != "Tests":
            module_groups[PurePosixPath(u["path"]).stem].add(u["group"])
    pending = []
    new_tests = {(u["path"], u["name"]) for u in units
                 if u["change"] == "new" and u["kind"] in {"function", "method"} and is_test(u["path"])}
    blank = blank_units(snapshot)
    edits = defaultdict(lambda: defaultdict(list))
    for file in snapshot.get("files", []):
        for line in file.get("lines", []):
            op = line["op"]
            if op in ("+", "-") and line.get("unit"):
                number = line.get("new" if op == "+" else "old")
                if number is not None:
                    edits[line["unit"]][op].append(number)
    for u in units:
        uid, name = u["id"], u["name"]
        old = prior.get(uid)
        findings = linked[uid]
        note = notes[uid]
        if u["role"] == "Tests" and not note.get("group"):
            groups = Counter(by_id[d]["group"] for d in set(u.get("dependencies", []))
                             if d in by_id and by_id[d]["role"] != "Tests")
            if groups and uid not in explicit_groups:
                u["group"] = min(groups, key=lambda g: (-groups[g], g))
            elif not groups and uid not in explicit_groups:
                stem = PurePosixPath(u["path"]).stem.removeprefix("test_").removesuffix("_test")
                matches = module_groups.get(stem, set())
                if len(matches) == 1:
                    u["group"] = next(iter(matches))
        effect = {"new":"new", "removed":"removes",
                  "maintenance":"maintenance"}.get(u["change"], "unknown")
        finding_data = [{k: f[k] for k in ("id", "severity", "state", "evidence", "epoch") if k in f}
                        for f in sorted(findings, key=lambda f: f["id"])]
        u["findingStamp"] = digest(finding_data)
        u["stamp"] = digest([u["fingerprint"], u.get("context"), u["findingStamp"]])
        reasons = []
        if old is None:
            reasons.append("New to this review")
        else:
            if old.get("fingerprint") != u["fingerprint"]:
                reasons.append("Definition changed")
            if old.get("context") != u.get("context"):
                a, b = old.get("contextParts", {}), u.get("contextParts", {})
                reasons.extend("Context changed: " + k for k in sorted(a.keys() | b.keys())
                               if a.get(k) != b.get(k))
                if not any(r.startswith("Context changed") for r in reasons):
                    reasons.append("Reference context changed")
            if old.get("findingStamp") != u["findingStamp"]:
                reasons.append("Finding evidence or state changed")
        u.update(reasons=reasons, fresh=old is None)
        u["annotation"] = dict(note)
        u.update({k:v for k,v in note.items() if k in {"group","role"}})
        check, expect = draft_questions(u)
        summary = note.get("summary") or draft_summary(u, effect, expect)
        rule = settings(profile,u["path"],name,u["role"],u["group"])
        check, expect = rule.get("check",check), rule.get("expect",expect)
        annotated_effect = note.get("effect", effect) if note.get("evidence") else effect
        u.update(effect=annotated_effect,
                 summary=summary,
                 check=note.get("check", check), expect=note.get("expect", expect),
                 evidence=note.get("evidence", f"{u['path']}:{u.get('start', 1)}"))
        operations, added_paths = ({"mechanical"}, 0) if mechanical(u) else changed_operations(u, edits.get(uid))
        u["score"] = score_unit(u, findings, profile, rule, operations, added_paths, new_tests)
        remaining = [f for f in findings if finding_floor(f)[0] != 2]
        u["baseScore"] = (score_unit(u, remaining, profile, rule, operations, added_paths, new_tests)
                          if len(remaining) != len(findings) else dict(u["score"]))
        missing = [k for k in ("summary","check","expect","evidence") if not note.get(k)]
        if reasons and missing and (findings or (uid not in blank and "mechanical" not in operations)):
            pending.append((u, missing))
    def order(item):
        u, _ = item
        s = u["score"]
        return (-s["pin"], -s["combined"], -s["risk"], -s["importance"],
                u["path"], u["name"], u["id"])
    questions = {"summary":"What behavior changed here?", "check":"What should the reviewer check?",
                 "expect":"What concrete result should that check produce?",
                 "evidence":"Which definition, test or caller supports that explanation?"}
    return [dict(id=u["id"], path=u["path"], name=u["name"], fingerprint=u["fingerprint"],
                 context=u.get("context", ""), questions=[questions[k] for k in missing], evidence=u["evidence"],
                 excerpt=(u["after"] or u["before"])[:900])
            for u, missing in sorted(pending, key=order)[:max(0,min(limit, MAX_TASKS))]]
