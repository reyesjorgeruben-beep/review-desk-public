"""Local Windows console handoff. No command or prompt comes from HTTP."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import tempfile
import tomllib
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parents[1]
CONFIG = tomllib.loads((ROOT/"models.toml").read_text(encoding="utf8"))
MODELS = {k:(CONFIG[k]["model"],CONFIG[k]["effort"]) for k in ("luna","sol","astra")}
LOCAL = "Implement and test locally. Do not push or post replies."
PUBLISH = "Commit and push verified fixes to this PR branch, then refresh this review and record completed tickets."


def draft(data, out, repo=""):
    slug, number = data.get("slug"), data.get("pr")
    if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9-]+/[\w.-]+", slug, re.ASCII):
        return None
    if slug.split("/")[1] in (".", "..") or type(number) is not int or number < 1:
        return None
    target = f' Target checkout "{repo}".' if repo else ""
    return (f"$continue-pr Continue https://github.com/{slug}/pull/{number} using my latest "
            f'GitHub feedback and pending Review Desk questions from --shared. Reuse review folder "{out}".'
            f"{target} Verify the live PR head and protect existing changes.")


def route(items):
    if not items:
        return None,False
    questions,work = {},set()
    tier = 0
    for item in items:
        text = " ".join((item.get("body") or item.get("value","")).lower().split())
        path = item.get("path") or ""
        change = re.search(r"\b(add|implement|fix|remove|replace|change|update|rewrite|refactor|move|rename|support|make|drop|use)\b",text)
        if not item.get("truncated") and not change and (
                text.endswith("?") or re.match(r"^(explain|why|what|how|where|when|clarify)\b",text)):
            questions.setdefault(text,set()).add(path)
            continue
        work.add(path)
        if item.get("truncated") or re.search(r"\b(architectur\w*|refactor\w*|redesign|migration|concurren\w*|race condition|security|breaking change|composition|backward compatibility|deadlock|authentication)\b",text):
            tier = 2
        elif not (re.search(r"\b(typos?|docstrings?|docs|documentation|rename|spelling|grammar|comments?)\b",text)
                  or path.lower().endswith((".md",".rst"))) or re.search(r"\b(bug|logic|behavior|behaviour|implement|algorithm|crash)\b",text):
            tier = max(tier,1)
    independent = sum(bool(paths) and "" not in paths and paths.isdisjoint(work)
                      for paths in questions.values()) if "" not in work else 0
    return ("luna","sol","astra")[tier], tier==2 and independent>=max(1,CONFIG["parallel_questions"])


def preflight(out):
    folder = Path(out).resolve()
    data = json.loads((folder/"history.json").read_text(encoding="utf-8-sig"))
    def scan(*args):
        return json.loads(subprocess.check_output([sys.executable,"-X","utf8",*args,"--out",str(folder)],
                                                  cwd=ROOT,timeout=120))
    report = scan("-m","desk.feedback","--github",data["slug"],"--pr",str(data["pr"]))
    if report["state"].lower()!="open":
        raise ValueError("The PR is no longer open")
    notes = scan("review.py","--shared") if (folder/"review.sqlite3").exists() else []
    print(f"Pending: {len(report['items'])} GitHub items, {len(notes)} local questions.")
    return route(report["items"]+notes)


def confirm(exe, prompt, out, repo):
    print("\n  Review Desk  /  Continue in Codex\n\n" + prompt + "\n")
    print("  Enter       " + LOCAL + "\n  push        " + PUBLISH)
    print("\n  Automatic approval review for this run (workspace sandbox stays on)")
    print("  auto        Local fixes and tests only.")
    print("  auto push   Also publish verified fixes and refresh the review.")
    print("\n  Optional model for this run only")
    for label, (model, effort) in MODELS.items():
        print(f"  {label:<12}{model}  /  {effort} effort")
    print("  intelligent Select automatically from pending feedback.")
    print("\n  Examples: luna (local), auto sol, auto push intelligent")
    print("  Omit the model for your Codex default. Type cancel to exit.\n")
    words = input("Your choice > ").lower().split()
    intelligent = bool(words and words[-1]=="intelligent")
    if intelligent:
        words.pop()
        if words and words[-1] in MODELS:
            return
    preset = MODELS[words.pop()] if words and words[-1] in MODELS else None
    choice = " ".join(words)
    if choice not in ("", "push", "auto", "auto push"):
        return
    parallel = False
    if intelligent:
        print("Checking pending feedback before starting Codex...")
        try:
            label,parallel = preflight(out)
        except (OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
            input(f"Scan failed. No agent started. {error}\nPress Enter to close.")
            return
        if not label:
            input("Nothing pending. No agent started. Press Enter to close.")
            return
        preset = MODELS[label]
        print("Selected:",*preset,("+ "+MODELS["luna"][0]+" for questions") if parallel else "(solo)")
        if not parallel:
            prompt += " Work solo. Do not delegate. Record answers even if no code changes are needed."
    # --approve-for-me already selects workspace-write and conflicts with --sandbox.
    mode = ["--approve-for-me"] if choice.startswith("auto") else ["--sandbox", "workspace-write"]
    args = [exe, *mode, "--add-dir", out]
    if preset:
        model, effort = preset
        args.extend(["--model", model, "-c", f"model_reasoning_effort={effort}"])
    if repo:
        args.extend(["--add-dir", repo])
    with ExitStack() as stack:
        if parallel:
            role = Path(stack.enter_context(tempfile.TemporaryDirectory()))/"questions.toml"
            model,effort = MODELS["luna"]
            role.write_text(f"model = {json.dumps(model)}\nmodel_reasoning_effort = {json.dumps(effort)}\n"
                            + (ROOT/"desk"/"review_questions.toml").read_text(encoding="utf8"),encoding="utf8")
            args.extend(["-c", "agents.review_questions.config_file="+json.dumps(role.as_posix()),
                         "-c", 'agents.review_questions.description="Read-only reviewer for PR questions"'])
            prompt += (" Use intelligent mode. Delegate independent questions to one review_questions "
                       f"subagent ({model}, {effort}) in parallel with implementation. "
                       "Follow the intelligent mode section of $continue-pr and report any fallback.")
        args.append(prompt + " " + (PUBLISH if choice in ("push", "auto push") else LOCAL))
        result = subprocess.run(args, cwd=ROOT)
    if result.returncode:
        input("Codex exited with an error. Press Enter to close.")


class Launcher:
    def __init__(self, data, out, repo=None):
        self.out = str(Path(out).resolve())
        self.repo = str(Path(repo).resolve()) if repo else ""
        self.prompt = draft(data, self.out, self.repo)
        self.lock = threading.Lock()
        self.process = None

    def open(self):
        if not self.prompt or os.name != "nt":
            return 503
        exe = shutil.which("codex.exe")
        if not exe:
            return 503
        with self.lock:
            if self.process and self.process.poll() is None:
                return 409
            try:
                self.process = subprocess.Popen(
                    [sys.executable, "-I", str(Path(__file__).resolve()), exe,
                     self.prompt, self.out, self.repo], cwd=ROOT,
                    creationflags=subprocess.CREATE_NEW_CONSOLE)
            except OSError:
                return 503
        return 204


if __name__ == "__main__":
    try:
        confirm(*sys.argv[1:])
    except (KeyboardInterrupt, EOFError):
        pass
    except OSError as error:
        input(f"{error}\nPress Enter to close.")
