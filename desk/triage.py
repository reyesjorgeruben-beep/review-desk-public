"""Offline review grouping and scoring. Source and annotations are treated as data."""
import ast
from .profiles import settings
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import PurePosixPath


BASELINES = {"Core": 8, "Interface": 6, "Styling": 2, "Data": 8,
             "Configuration": 6, "Tests": 5, "Documentation": 2,
             "Tooling": 5, "Unknown": 5}
EFFECTS = {"new", "extends", "changes", "removes", "maintenance", "unknown"}
TEXT_LIMITS = {"summary": 160, "check": 500, "expect": 500,
               "group": 100, "role": 30, "effect": 30, "evidence": 1200}
MAX_TASKS = 32


def digest(value):
    payload = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def is_test(path):
    p = PurePosixPath(path.lower())
    return ("tests" in p.parts or "test" in p.parts or p.stem.startswith("test_")
            or p.stem.endswith(("_test", ".test", ".spec")))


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


def score_unit(u, findings, profile, rule):
    role = u["role"]
    risk, importance, human = 1, BASELINES[role], 1
    reasons = [f"{role} importance baseline {importance}"]
    source_path = u["path"]
    runtime = [r for r in u.get("uses", []) if r.get("kind", "").lower() in
               {"call", "calls", "construction", "construct", "read", "write", "runtime"}
               and not is_test(r["path"]) and not r["path"].lower().endswith((".md", ".rst"))]
    side = "base" if u["change"] == "removed" else "head"
    runtime = [r for r in runtime if r.get("side", side) == side]
    consumers = {(r["path"], r.get("name")) for r in runtime if not r.get("uncertain")}
    if consumers:
        risk += 2
        reasons.append(f"Runtime use at {min(p for p, _ in consumers)} (+2 risk)")
    if len(consumers) > 1:
        risk += 1
        reasons.append("Multiple runtime consumers (+1 risk)")
    def component_for(path):
        return profile_component(path, profile)
    if any(component_for(p) != component_for(source_path) for p, _ in consumers):
        risk += 1
        reasons.append("Runtime use crosses a component boundary (+1 risk)")
    if any(r.get("uncertain") for r in runtime):
        risk += 1
        reasons.append("Unresolved runtime use (+1 risk)")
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
    risk = min(10, max(1, risk, floor[1]))
    human = min(10, max(1, human, floor[2]))
    importance = min(10, max(1, importance))
    return dict(risk=risk, importance=importance, human=human, reasons=reasons,
                combined=(45*risk + 35*importance + 20*human)/100, pin=floor[0])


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
    blank = blank_units(snapshot)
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
        verb = {"new":"Add", "removes":"Remove", "changes":"Update",
                "maintenance":"Maintain"}.get(effect, "Inspect")
        check, expect = draft_questions(u)
        rule = settings(profile,u["path"],name,u["role"],u["group"])
        check, expect = rule.get("check",check), rule.get("expect",expect)
        annotated_effect = note.get("effect", effect) if note.get("evidence") else effect
        u.update(effect=annotated_effect,
                 summary=note.get("summary", f"{verb} {name}."[:160]),
                 check=note.get("check", check), expect=note.get("expect", expect),
                 evidence=note.get("evidence", f"{u['path']}:{u.get('start', 1)}"))
        u["score"] = score_unit(u, findings, profile, rule)
        remaining = [f for f in findings if finding_floor(f)[0] != 2]
        u["baseScore"] = score_unit(u, remaining, profile, rule) if len(remaining) != len(findings) else dict(u["score"])
        missing = [k for k in ("summary","check","expect","evidence") if not note.get(k)]
        if reasons and missing and (findings or (uid not in blank and not mechanical(u))):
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
