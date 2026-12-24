"""Record local answers only for questions selected in this Review Desk launch."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys


def note_ticket(payload):
    return "note-"+hashlib.sha256(payload.encode()).hexdigest()[:16]


def check_review(con, context):
    if con.execute("SELECT scope FROM review WHERE id=1").fetchone() != (context["scope"],):
        raise ValueError("Review folder changed.")
    current = con.execute("SELECT number,head FROM rounds ORDER BY number DESC LIMIT 1").fetchone()
    if current != (context["round"],context["head"]):
        raise ValueError("Review changed. Reopen the latest round.")
    return current


def opportunity_result(answer):
    if answer.strip()=="false":
        return dict(abstraction=False)
    parts = [s.strip() for s in answer.split("|")]
    if (len(parts)!=4 or parts[0]!="true" or not all(0<len(s)<=500 for s in parts[1:])
            or not re.search(r":\d+",parts[1])):
        raise ValueError("Use false or true | file:line symbol | reuse benefit | coupling cost.")
    return dict(abstraction=True,match=parts[1],reason=parts[2],tradeoff=parts[3])


def save_answers(path, context, answers, *, skip_stale=False):
    """One reply round per batch. Manual imports are all-or-nothing."""
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        current = check_review(con,context)
        batch = con.execute("SELECT coalesce(max(reply_round),0)+1 FROM copilot_answers WHERE round_no=?",
                            (current[0],)).fetchone()[0]
        saved_at = datetime.now(timezone.utc).isoformat()
        saved = 0
        targets = context.get("opportunities",{})
        for ticket,answer in answers:
            if not isinstance(ticket,str) or (ticket not in context["notes"] and ticket not in targets):
                raise ValueError("Question not included in this launch.")
            if not isinstance(answer,str) or not answer.strip() or len(answer)>64_000 or "\0" in answer:
                raise ValueError("Supply a nonempty answer of at most 64000 characters.")
            if ticket in targets:
                try:
                    result = opportunity_result(answer)
                    if not con.execute("INSERT OR IGNORE INTO opportunities VALUES(?,?,?)",
                                       (current[0],targets[ticket],json.dumps(result))).rowcount:
                        raise ValueError("This block already has an assessment.")
                except ValueError as exc:
                    if not skip_stale:
                        raise
                    print(f"Review Desk: {ticket}: {exc}",flush=True)
                    continue
                saved += 1
                continue
            seq = context["notes"][ticket]
            row = con.execute("""
                SELECT payload FROM events AS e WHERE seq=? AND kind='note'
                AND seq=(SELECT seq FROM events WHERE uid=e.uid AND kind='note'
                         ORDER BY moment DESC,seq DESC LIMIT 1)
            """,(seq,)).fetchone()
            if (not row or note_ticket(row[0]) != ticket
                    or json.loads(row[0]).get("shared") is not True):
                if skip_stale:
                    print(f"Review Desk: {ticket}: question changed or was cleared.",flush=True)
                    continue
                raise ValueError("Question changed or was cleared. Leave it pending.")
            if not con.execute("""INSERT OR IGNORE INTO copilot_answers
                    (note,round_no,head,answer,reply_round,saved_at,author) VALUES(?,?,?,?,?,?,?)""",
                               (seq,*current,answer.strip(),batch,saved_at,context.get("author","Copilot"))).rowcount:
                if skip_stale:
                    print(f"Review Desk: {ticket}: already answered.",flush=True)
                    continue
                raise ValueError("This question already has a saved reply.")
            saved += 1
        return saved


TOOLS = [
    dict(name="list_answers",description="Read shared questions and saved answers in this review, newest first.",
         annotations=dict(readOnlyHint=True),
         inputSchema=dict(type="object",properties=dict(offset=dict(type="integer",minimum=0)),
                          additionalProperties=False)),
    dict(name="save_answers",description="Save one batch of replies to selected Review Desk tickets. Never overwrite.",
         inputSchema=dict(type="object",required=["answers"],additionalProperties=False,
                          properties=dict(answers=dict(type="array",minItems=1,maxItems=100,
                              items=dict(type="object",required=["ticket","answer"],additionalProperties=False,
                                         properties=dict(ticket=dict(type="string"),answer=dict(type="string")))))))
]


def answer_call(path, context, name, args):
    if not isinstance(args,dict):
        raise ValueError("Expected tool arguments.")
    if name=="list_answers":
        offset = args.get("offset",0)
        if set(args)-{"offset"} or type(offset)!=int or not 0<=offset<=2**63-1:
            raise ValueError("Expected a nonnegative offset.")
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as con:
            con.execute("BEGIN")
            check_review(con,context)
            rows = con.execute("""
                SELECT e.payload,a.head,a.answer FROM copilot_answers a JOIN events e ON e.seq=a.note
                WHERE e.kind='note' AND json_type(e.payload,'$.shared')='true'
                ORDER BY a.round_no DESC,a.reply_round DESC,a.note DESC LIMIT 11 OFFSET ?
            """,(offset,)).fetchall()
        replies = []
        for payload,head,answer in rows[:10]:
            q = json.loads(payload)
            replies.append(dict(ticket=note_ticket(payload),unit=q["id"],question=q["value"],head=head,answer=answer))
        return dict(answers=replies,nextOffset=offset+10 if len(rows)>10 else None)
    if name!="save_answers" or set(args)!={"answers"}:
        raise ValueError("Unknown Review Desk operation.")
    rows = args["answers"]
    if (not isinstance(rows,list) or not 1<=len(rows)<=100
            or any(not isinstance(r,dict) or set(r)!={"ticket","answer"} for r in rows)):
        raise ValueError("Supply 1 to 100 ticket/answer pairs.")
    return dict(saved=save_answers(path,context,[(r["ticket"],r["answer"]) for r in rows]))


def serve_answers(path, context):
    """MCP stdio: the launcher fixes the database and ticket set, never the caller."""
    for line in sys.stdin:
        result = {"jsonrpc":"2.0","id":None}
        try:
            message = json.loads(line)
            if not isinstance(message,dict) or message.get("jsonrpc")!="2.0" or not isinstance(message.get("method"),str):
                raise ValueError("Invalid JSON-RPC request.")
            if "id" not in message:
                continue
            result["id"] = message["id"]
            method = message["method"]
            params = message.get("params",{})
            if not isinstance(params,dict):
                raise ValueError("Invalid parameters.")
            if method=="initialize":
                version = params.get("protocolVersion")
                if version not in ("2024-11-05","2025-03-26","2025-06-18","2025-11-25"):
                    version = "2025-11-25"
                result["result"] = dict(protocolVersion=version,capabilities=dict(tools={}),
                                        serverInfo=dict(name="reviewdesk",version="1.0"))
            elif method=="ping":
                result["result"] = {}
            elif method=="tools/list":
                result["result"] = dict(tools=TOOLS)
            elif method=="tools/call":
                try:
                    value = answer_call(path,context,params.get("name"),params.get("arguments",{}))
                    result["result"] = dict(content=[dict(type="text",text=json.dumps(value))])
                except (ValueError,sqlite3.Error) as exc:
                    result["result"] = dict(isError=True,content=[dict(type="text",text=str(exc))])
            else:
                result["error"] = dict(code=-32601,message="Unknown method")
        except json.JSONDecodeError:
            result["error"] = dict(code=-32700,message="Invalid JSON")
        except ValueError as exc:
            result["error"] = dict(code=-32600,message=str(exc))
        print(json.dumps(result),flush=True)


def tagged_answers(text, tickets):
    # Accept plain [ticket] lines and Markdown numbered lists with backticked tickets.
    answers = {}
    for line in text.splitlines():
        match = re.fullmatch(r"\s*(?:(?:\d+[.)]|[-*])\s+)?(?:\[([\w-]+)\]|`([\w-]+)`)"
                             r"(?:\s*[:—–-])?\s+(.+)",line)
        if match:
            ticket = match[1] or match[2]
            if ticket in tickets:
                answers[ticket] = match[3].strip() if ticket not in answers else None
    return [(ticket,answer) for ticket,answer in answers.items() if answer]


def interactive_replies(process, events, prompt, tickets):
    # Interactive stdout belongs to the terminal. Follow just this new session's first request.
    offset = 0
    submitted = False
    while True:
        finished = process.poll() is not None
        if events.is_file():
            with events.open("rb") as stream:
                stream.seek(offset)
                for line in stream:
                    if not line.endswith(b"\n") and not finished:
                        break
                    offset += len(line)
                    event = json.loads(line)
                    data = event.get("data") or {}
                    if event.get("agentId") or data.get("parentToolCallId") or data.get("agentId"):
                        continue
                    if event.get("type") == "user.message":
                        # Copilot can emit startup memory as an empty user message before --interactive.
                        if not submitted and data.get("source") == "memory" and not data.get("content"):
                            continue
                        if submitted or (data.get("content") or "").strip()!=prompt.strip():
                            return []
                        submitted = True
                    elif submitted and event.get("type") == "assistant.message" and not data.get("toolRequests"):
                        replies = tagged_answers(data.get("content") or "",tickets)
                        if replies:
                            return replies
        if finished:
            return []
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            continue


def collect(process, path, context, events, prompt):
    try:
        targets = context.get("opportunities",{})
        tickets = context["notes"].keys() | targets.keys()
        if events is None:
            output,_ = process.communicate()
            text = output.decode("utf8")
            print(text,flush=True)
            if process.returncode:
                raise ValueError(f"Copilot exited with status {process.returncode}.")
            replies = tagged_answers(text,tickets)
        else:
            replies = interactive_replies(process,events,prompt,tickets)
        imported = save_answers(path,context,replies,skip_stale=True) if replies else 0
        # Include replies already saved directly by the MCP tools.
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as con:
            con.execute("BEGIN")
            check_review(con,context)
            saved = sum(con.execute("SELECT 1 FROM copilot_answers WHERE note=?",(seq,)).fetchone() is not None
                        for seq in context["notes"].values())
            assessed = sum(con.execute("SELECT 1 FROM opportunities WHERE round_no=? AND uid=?",
                                       (context["round"],uid)).fetchone() is not None for uid in targets.values())
        total = len(context["notes"])
        status = "Review Desk:"
        if total:
            status += f" saved {saved} of {total} replies locally."
        if targets:
            status += f" Saved {assessed} of {len(targets)} opportunity checks locally."
        if imported:
            status += f" Imported {imported} from inline output."
        if saved or assessed:
            status += " Choose Load updated review to see results."
        if saved < total:
            status += " Some replies are missing; check the queue before retrying."
        print(status,flush=True)
    except (OSError,ValueError,sqlite3.Error) as exc:
        print(f"Review Desk: could not save Copilot answers: {exc}",flush=True)


if __name__=="__main__":
    serve_answers(Path(sys.argv[1]),json.loads(sys.argv[2]))
