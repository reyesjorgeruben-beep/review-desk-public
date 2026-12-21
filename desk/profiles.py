"""Optional, local, data-only review rules. No imports from target repositories."""
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
import tomllib

MATCH = {"path", "stem", "name", "role", "in_group"}
TEXT = {"component", "group", "check", "expect", "reason"}
SCORES = {"risk", "importance", "human"}


def load_profile(out):
    path = out / "profile.toml"
    if not path.exists():
        return []
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    rules = data.get("rules")
    if set(data) != {"rules"} or not isinstance(rules, list):
        raise ValueError("profile.toml must contain [[rules]] tables")
    for number, rule in enumerate(rules, 1):
        if not isinstance(rule, dict):
            raise ValueError(f"Invalid profile rule {number}")
        for key, value in rule.items():
            if key in MATCH:
                valid = isinstance(value, list) and value and all(
                    isinstance(v, str) and 0 < len(v) <= 300 for v in value)
            elif key in TEXT:
                valid = isinstance(value, str) and 0 < len(value.strip()) <= 500
            elif key in SCORES:
                valid = type(value) is int and -9 <= value <= 9
            else:
                valid = False
            if not valid:
                raise ValueError(f"Invalid profile rule {number}, field {key}")
    return rules


def settings(rules, path, name="", role="", group="", component_only=False):
    fields = dict(path=path, stem=PurePosixPath(path).stem, name=name,
                  role=role, in_group=group)
    result = {}
    for rule in rules:
        if component_only and "component" not in rule:
            continue
        if all(any(fnmatchcase(fields[k].lower(), pattern.lower()) for pattern in rule[k])
               for k in MATCH.intersection(rule)):
            for k in rule.keys() - MATCH:
                result.setdefault(k, rule[k])
    return result
