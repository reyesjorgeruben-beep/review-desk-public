"""Read GitHub feedback and track explicitly handled items outside Git."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

from .app import read, save


def check_scope(expected, actual):
    if expected.casefold() != actual.casefold():
        raise ValueError("Wrong review directory for this repository and PR")


def select_items(items, author, receipts):
    selected = []
    for item in items:
        if item.get("resolved") or not item["body"].strip():
            continue
        if author != "*" and item["author"].casefold() != author.casefold():
            continue
        stable = {k:v for k,v in item.items() if k not in ("line","outdated")}
        fingerprint = hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()
        if receipts.get(item["id"], {}).get("fingerprint") == fingerprint:
            continue
        selected.append(dict(item, fingerprint=fingerprint))
    return selected


def acknowledge(receipts, selected, ids, head):
    by_id = {i["id"]:i for i in selected}
    if not set(ids) <= by_id.keys():
        raise ValueError("Unknown or stale item. Refresh feedback first.")
    return {**receipts, **{key:dict(head=head, fingerprint=by_id[key]["fingerprint"]) for key in ids}}


def api(*args):
    return json.loads(subprocess.check_output(["gh","api",*args]))


def pages(endpoint):
    for page in api(endpoint+"?per_page=100","--paginate","--slurp"):
        yield from page


def nodes(query, field, **variables):
    cursor = None
    while True:
        params = dict(variables)
        if cursor:
            params["cursor"] = cursor
        args = ["graphql","-f","query="+query]
        for k,v in params.items():
            args.extend(["-F" if isinstance(v,int) else "-f",f"{k}={v}"])
        payload = api(*args)
        if payload.get("errors"):
            raise ValueError("GitHub returned incomplete feedback")
        connection = payload["data"]
        for key in field:
            connection = connection[key]
        yield from connection["nodes"]
        if not connection["pageInfo"]["hasNextPage"]:
            return
        cursor = connection["pageInfo"]["endCursor"]


COMMENT = """nodes { id body url updatedAt author {login} originalCommit {oid} }
pageInfo {hasNextPage endCursor}"""
THREADS = """query($owner:String!,$repo:String!,$pr:Int!,$cursor:String){
 repository(owner:$owner,name:$repo){pullRequest(number:$pr){
 reviewThreads(first:50,after:$cursor){pageInfo {hasNextPage endCursor}
 nodes {id isResolved isOutdated path line originalLine comments(first:20){""" + COMMENT + """}}
 }}}}"""
REPLIES = """query($id:ID!,$cursor:String){
 node(id:$id){... on PullRequestReviewThread {
 comments(first:100,after:$cursor){""" + COMMENT + """}}}}"""


def collect(slug, pr):
    owner,repo = slug.split("/")
    for t in nodes(THREADS,["repository","pullRequest","reviewThreads"],owner=owner,repo=repo,pr=pr):
        if t["isResolved"]:
            continue
        comments = t["comments"]["nodes"]
        if t["comments"]["pageInfo"]["hasNextPage"]:
            comments = list(nodes(REPLIES,["node","comments"],id=t["id"]))
        revision = [(c["id"],c["updatedAt"]) for c in comments]
        for c in comments:
            yield dict(id=c["id"],kind="inline",thread=t["id"],discussion=revision,
                       path=t["path"],line=t["line"],originalLine=t["originalLine"],
                       outdated=t["isOutdated"],commit=(c["originalCommit"] or {}).get("oid"),
                       author=(c["author"] or {}).get("login",""),body=c["body"],url=c["url"])
    for kind,endpoint in [("review",f"pulls/{pr}/reviews"),("discussion",f"issues/{pr}/comments")]:
        for c in pages(f"repos/{slug}/{endpoint}"):
            if c.get("state") in ("PENDING","DISMISSED"):
                continue
            yield dict(id=c["node_id"],kind=kind,author=(c.get("user") or {}).get("login",""),
                       body=c.get("body") or "",url=c["html_url"],updated=c.get("updated_at"),
                       commit=c.get("commit_id"))


def responses(items, notes, answers, fixes, head, index):
    texts = dict(answers)
    if len(texts)!=len(answers) or any(not v.strip() for v in texts.values()):
        raise ValueError("Supply one nonempty answer per ticket")
    rows = []
    for key in dict.fromkeys([*texts,*fixes]):
        row = dict(head=head,round=index,fixed=key in fixes,answer=texts.get(key,"").strip())
        if key in notes:
            row.update(unit=notes[key]["id"],time=notes[key]["time"])
        elif key in items and items[key]["kind"]=="inline":
            row.update(url=items[key]["url"],question=items[key]["body"])
        else:
            raise ValueError("Unknown or stale block ticket. Refresh inline comments and shared notes.")
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github",required=True)
    parser.add_argument("--pr",type=int,required=True)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--author",help="Defaults to the authenticated login. * includes all.")
    parser.add_argument("--record",nargs="+",help="Exact tickets to acknowledge locally")
    parser.add_argument("--answer",action="append",nargs=2,default=[],metavar=("TICKET","TEXT"))
    parser.add_argument("--fixed",action="append",default=[],metavar="TICKET")
    parser.add_argument("--verified-head",help="Expected live commit for --record")
    parser.add_argument("--counts",action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[\w.-]+/[\w.-]+",args.github) or args.pr<1:
        parser.error("Expected owner/repository and a positive PR number")
    scope = f"{args.github}#{args.pr}"
    path = args.out/"feedback.local.json"
    state = read(path,dict(scope=scope,receipts={}))
    check_scope(scope,state["scope"])
    ledger = args.out/"history.json"
    if ledger.exists():
        check_scope(scope,read(ledger,{})["scope"])
    author = args.author or api("user")["login"]
    endpoint = f"repos/{args.github}/pulls/{args.pr}"
    info = api(endpoint)
    head = info["head"]["sha"]
    selected = select_items(collect(args.github,args.pr),author,state["receipts"])
    if api(endpoint)["head"]["sha"] != head:
        parser.error("PR head moved while reading feedback. Re-run the scan.")
    if args.record or args.answer or args.fixed:
        if head != args.verified_head:
            parser.error("Expected verified head does not match the live PR")
        tickets = {x["fingerprint"][:16]:x["id"] for x in selected}
        ids = set(args.record or [])
        if args.answer or args.fixed:
            data = read(ledger,{})
            rounds = data.get("rounds",[])
            if not rounds or rounds[-1]["head"]!=head:
                parser.error("Sync the review to the verified head before saving replies.")
            notes = {}
            if (args.out/"review.sqlite3").exists():
                from .storage import Store
                notes = {n["ticket"]:n for n in Store(args.out,data).shared()}
            items = {x["fingerprint"][:16]:x for x in selected}
            replies = responses(items,notes,args.answer,args.fixed,head,len(rounds)-1)
            for row in replies:
                if row not in state.setdefault("responses",[]):
                    state["responses"].append(row)
            ids.update(({k for k,_ in args.answer}|set(args.fixed)) & tickets.keys())
        if not ids<=tickets.keys():
            parser.error("Feedback changed or was already handled. Refresh and re-evaluate.")
        state["receipts"] = acknowledge(state["receipts"],selected,[tickets[t] for t in ids],head)
        args.out.mkdir(exist_ok=True,parents=True)
        save(path,state)
        print(f"Recorded {len(ids)} GitHub receipts and {len(args.answer)} answers, {len(args.fixed)} fixes locally. No GitHub writes.")
        return
    report = dict(scope=scope,author=author,state=info["state"],head=head,
                  branch=info["head"]["ref"],source=(info["head"]["repo"] or {}).get("full_name"),
                  base=info["base"]["sha"],pending=len(selected))
    if not args.counts:
        report["items"] = [dict(ticket=x["fingerprint"][:16],**{
            k:v for k,v in x.items() if k not in ("fingerprint","discussion","body")},
            body=x["body"][:1200],truncated=len(x["body"])>1200) for x in selected]
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    try:
        main()
    except (ValueError, subprocess.CalledProcessError, OSError) as exc:
        raise SystemExit(f"Feedback scan stopped: {exc}") from exc
