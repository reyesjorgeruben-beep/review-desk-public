"""Finder launcher for synced PRs and local comparisons."""
import hashlib
from itertools import count
from pathlib import Path
import re
import shutil
import subprocess
import sys

from . import app, storage
from .extract import git
from .launch import pr_identity


DIALOG = """
try
    set linkText to ""
    set message to "Paste a GitHub PR link, or leave blank to choose a checkout."
    repeat
        set choice to display dialog message with title "Review Desk" default answer linkText buttons {"Cancel", "Paste", "Continue"} default button "Continue" cancel button "Cancel"
        if button returned of choice is "Continue" then exit repeat
        try
            set linkText to the clipboard as text
        on error
            display alert "Copy a GitHub PR link first."
        end try
    end repeat
    set linkText to text returned of choice
    if linkText is not "" then return linefeed & "PR URL" & linefeed & linkText
    set checkout to POSIX path of (choose folder with prompt "Review Desk: choose the target Git checkout")
    if checkout contains linefeed or checkout contains return then error "Choose a checkout without a newline in its path."
    set message to "Enter a PR number or link for GitHub, or a base revision for Local (default: origin/main)."
    set choice to display dialog message with title "Review Desk" default answer "" buttons {"Cancel", "GitHub PR", "Local"} default button "Local" cancel button "Cancel"
    return checkout & linefeed & (button returned of choice) & linefeed & (text returned of choice)
on error number -128
    return ""
end try
"""


def parse_pr(value):
    match = re.fullmatch(
        r"https://github\.com/([a-zA-Z0-9-]+/[\w.-]+)/pull/([1-9][0-9]*)"
        r"(?:/(?:files|changes|commits|checks)(?:/[a-fA-F0-9]+)?)?/?(?:[?#]\S*)?",
        value.strip(),re.ASCII)
    if not match or match[1].split("/")[1] in (".",".."):
        raise ValueError("Paste a GitHub PR URL like https://github.com/owner/repo/pull/42.")
    return match[1],match[2]


def pr_options(slug, number):
    if not shutil.which("gh"):
        raise ValueError("GitHub PR sync requires the authenticated gh CLI on PATH.")
    key = f"{slug.lower()}#{number}"
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    out = Path.home()/".reviews"/f"pr-{number}-{digest}"
    if (out/"history.json").is_file():
        data = app.read(out/"history.json",{})
        identity = pr_identity(data)
        if not identity or f"{identity[0].lower()}#{identity[1]}" != key:
            raise ValueError("The saved review belongs to a different PR.")
        slug = identity[0]
    return out,["--github",slug,"--pr",number,"--sync"]


def review_options(repo, mode, value):
    if not (repo/".git").exists():
        raise ValueError("Select the root of a Git checkout.")
    value = value.strip()
    if mode == "GitHub PR":
        slug = app.github_origin(repo)
        if re.fullmatch(r"#?[1-9][0-9]*",value):
            owner_repo,number = slug,value.lstrip("#")
        else:
            owner_repo,number = parse_pr(value)
        if not slug or owner_repo.lower() != slug.lower():
            raise ValueError("Choose the checkout whose GitHub origin matches the PR.")
        out,args = pr_options(slug,number)
    elif mode == "Local":
        base = value or "origin/main"
        branch = git(repo,"rev-parse","--abbrev-ref","HEAD").decode().strip()
        key = f"{repo}\0{branch}\0{base}"
        digest = hashlib.sha256(key.encode()).hexdigest()[:16]
        out = Path.home()/".reviews"/f"local-{digest}"
        args = ["--base",base,"--head","HEAD"]
    else:
        raise ValueError("Unknown review type.")
    if out.resolve().is_relative_to(repo):
        raise ValueError("The report would be inside the checkout. Use review.py with a separate --out folder.")
    return out,args


def can_update_checkout(repo,marker="refs/review-desk/head"):
    # Only move a detached checkout still at the last revision we placed there.
    head = git(repo,"rev-parse","--revs-only","HEAD").strip()
    last = git(repo,"rev-parse","--revs-only",marker).strip()
    return (head == last and (not head or git(repo,"rev-parse","--abbrev-ref","HEAD").strip() == b"HEAD")
            and not git(repo,"status","--porcelain","--ignored","--untracked-files=normal"))


def matches_checkout(repo,slug,*,allow_worktree=False):
    metadata = repo/".git"
    return (not repo.is_symlink() and not metadata.is_symlink()
            and (metadata.is_dir() or (allow_worktree and metadata.is_file()))
            and app.github_origin(repo).lower() == slug.lower())


def agent_checkout(repo,slug,head):
    # A linked worktree needs its own marker, not the primary checkout's shared ref.
    marker = "refs/worktree/review-desk/head"
    for n in count(1):
        target = repo.with_name(repo.name+("-clean" if n==1 else f"-clean-{n}"))
        if not target.exists() and not target.is_symlink():
            git(repo,"worktree","add","--quiet","--detach",str(target),head)
        elif not matches_checkout(target,slug,allow_worktree=True):
            continue
        elif git(target,"rev-parse","HEAD").decode().strip() == head:
            if git(target,"status","--porcelain","--untracked-files=normal"):
                continue
            return target
        elif (target/".git").is_file() and can_update_checkout(target,marker):
            git(target,"checkout","--detach","--no-recurse-submodules","--no-overwrite-ignore",head)
        else:
            continue
        git(target,"update-ref",marker,head)
        return target


def prepare_pr(slug,number):
    out,args = pr_options(slug,number)
    repo = out.parent/"checkouts"/out.name
    if not repo.exists():
        repo.mkdir(mode=0o700,parents=True)
        git(repo,"init","--quiet")
        git(repo,"remote","add","origin",f"https://github.com/{slug}.git")
    if not matches_checkout(repo,slug):
        raise ValueError(f"Unexpected checkout at {repo}. Choose a different folder for review.")
    movable = can_update_checkout(repo)
    print(f"Preparing {slug} PR {number} in {repo}",flush=True)
    # Sync already fetches both exact commits, including heads from forks.
    head = app.main(["--repo",str(repo),"--out",str(out),*args])
    if movable and can_update_checkout(repo):
        git(repo,"checkout","--detach","--no-recurse-submodules","--no-overwrite-ignore",head)
        git(repo,"update-ref","refs/review-desk/head",head)
    else:
        repo = agent_checkout(repo,slug,head)
        print(f"Preserved local work. Using {repo} for agent requests.",flush=True)
    return repo,out


def main():
    selection = subprocess.check_output(["/usr/bin/osascript","-e",DIALOG],text=True).removesuffix("\n")
    if not selection:
        return
    checkout,mode,value = selection.split("\n",2)
    if mode == "PR URL":
        pr = parse_pr(value)
        repo,out = prepare_pr(*pr)
        def sync():
            return prepare_pr(*pr)[0]
    else:
        repo = Path(checkout).resolve(strict=True)
        out,args = review_options(repo,mode,value)
        def sync():
            app.main(["--repo",str(repo),"--out",str(out),*args])
            return repo
        sync()
    storage.run(out,"serve",launch=True,repo=repo,sync=sync if mode!="Local" else None)


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError,subprocess.CalledProcessError) as exc:
        sys.exit(f"Review Desk: {exc}")
