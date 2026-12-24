"""Private, per-review SQLite store. Only the local viewer receives private events."""
from contextlib import closing, contextmanager
from datetime import datetime
import json
import gzip
import hashlib
from pathlib import Path
import secrets
import sqlite3
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import webbrowser

from .app import apply_answers, guidance_prompt, read, render, ticket, viewer_data
from .answer_tool import note_ticket, save_answers
from .desktop import Desktop
from .launch import EFFORTS, MODELS, Launcher, push_instructions

SCHEMA = """
CREATE TABLE IF NOT EXISTS review (id INTEGER PRIMARY KEY CHECK(id=1), scope TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rounds (number INTEGER PRIMARY KEY, base TEXT, head TEXT, snapshot TEXT);
CREATE TABLE IF NOT EXISTS units (round_no INTEGER, uid TEXT, stamp TEXT, path TEXT, name TEXT,
    PRIMARY KEY(round_no, uid));
CREATE TABLE IF NOT EXISTS dependencies (round_no INTEGER, caller TEXT, target TEXT,
    PRIMARY KEY(round_no, caller, target));
CREATE TABLE IF NOT EXISTS tasks (ticket TEXT PRIMARY KEY, body TEXT);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY, moment TEXT, uid TEXT, kind TEXT, payload TEXT UNIQUE);
CREATE INDEX IF NOT EXISTS event_lookup ON events(kind, uid, moment);
CREATE TABLE IF NOT EXISTS copilot_answers (
    note INTEGER PRIMARY KEY REFERENCES events(seq), round_no INTEGER NOT NULL,
    head TEXT NOT NULL, answer TEXT NOT NULL, reply_round INTEGER NOT NULL, saved_at TEXT,
    author TEXT NOT NULL DEFAULT 'Copilot');
CREATE TABLE IF NOT EXISTS opportunities (
    round_no INTEGER NOT NULL, uid TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(round_no,uid));
"""


def encode(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"))


class Store:
    def __init__(self, out, data):
        self.path = Path(out)/"review.sqlite3"
        self.scope = data["scope"]
        self.rounds = data["rounds"]
        self.units = [{u["id"]:u for u in r["units"]} for r in self.rounds]
        with self.connection() as con:
            con.executescript(SCHEMA)
            con.execute("BEGIN IMMEDIATE")
            con.execute("INSERT OR IGNORE INTO review VALUES (1,?)",(self.scope,))
            if con.execute("SELECT scope FROM review").fetchone()[0] != self.scope:
                raise ValueError("Database belongs to another review")
            saved = con.execute("SELECT number,base,head FROM rounds").fetchall()
            for i,base,head in saved:
                if i>=len(self.rounds) or (base,head)!=(self.rounds[i]["base"],self.rounds[i]["head"]):
                    raise ValueError("Review history differs from this database. Use the original folder.")
            # Older answers have no batch boundaries or capture dates. Group them once per snapshot.
            columns = {row[1] for row in con.execute("PRAGMA table_info(copilot_answers)")}
            if "author" not in columns:
                con.execute("ALTER TABLE copilot_answers ADD COLUMN author TEXT NOT NULL DEFAULT 'Copilot'")
            if "reply_round" not in columns:
                con.execute("ALTER TABLE copilot_answers ADD COLUMN reply_round INTEGER NOT NULL DEFAULT 1")
                con.execute("ALTER TABLE copilot_answers ADD COLUMN saved_at TEXT")
            for i,r in enumerate(self.rounds):
                if i<len(saved)-1:
                    continue
                con.execute("INSERT OR REPLACE INTO rounds VALUES (?,?,?,?)",(i,r["base"],r["head"],encode(r)))
                con.execute("DELETE FROM units WHERE round_no=?",(i,))
                con.execute("DELETE FROM dependencies WHERE round_no=?",(i,))
                con.executemany("INSERT INTO units VALUES (?,?,?,?,?)",
                                ((i,u["id"],u["stamp"],u["path"],u["name"]) for u in r["units"]))
                con.executemany("INSERT OR IGNORE INTO dependencies VALUES (?,?,?)",
                                ((i,u["id"],d) for u in r["units"] for d in u["dependencies"]))
            con.execute("DELETE FROM tasks")
            con.executemany("INSERT INTO tasks VALUES (?,?)",
                            ((t["ticket"],encode(t)) for t in read(Path(out)/"tasks.json",[])))

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path,timeout=10)) as con, con:
            yield con

    def validate(self, event):
        i = event["round"]
        if type(i) is not int or not 0<=i<len(self.rounds) or event["head"]!=self.rounds[i]["head"]:
            raise ValueError("Wrong revision")
        uid,kind = event["id"],event["type"]
        stamp = event["stamp"]
        if not all(isinstance(event.get(k),str) for k in ("id","name","path","stamp","time")):
            raise ValueError("Invalid event")
        datetime.fromisoformat(event["time"])
        if type(event["value"]) is not (str if kind=="note" else bool):
            raise ValueError("Invalid event value")
        if kind in ("read","note"):
            unit = self.units[i].get(uid)
            if not unit or unit["stamp"]!=stamp or event["path"]!=unit["path"] or event["name"]!=unit["name"]:
                raise ValueError("Stale block")
        elif kind=="overview":
            if not any("file:"+f["path"]==uid for f in self.rounds[i]["files"]):
                raise ValueError("Unknown file")
        elif kind=="finish":
            if not any("fix:"+str(f["id"])==uid for f in self.rounds[i]["findings"]):
                raise ValueError("Unknown finding")
        else:
            raise ValueError("Unknown action")

    def append(self, batch):
        if not isinstance(batch,list):
            raise ValueError("Expected event list")
        with self.connection() as con:
            for e in batch:
                self.validate(e)
                if "replyRound" in e and (type(e["replyRound"]) is not int or not con.execute(
                        "SELECT 1 FROM copilot_answers WHERE round_no=? AND reply_round=?",
                        (e["round"],e["replyRound"])).fetchone()):
                    raise ValueError("Unknown reply round")
                con.execute("INSERT OR IGNORE INTO events(moment,uid,kind,payload) VALUES(?,?,?,?)",
                            (e["time"],e["id"],e["type"],encode(e)))

    def events(self,kind=None):
        with self.connection() as con:
            sql = "SELECT payload FROM events"+(" WHERE kind=?" if kind else "")+" ORDER BY moment,seq"
            return [json.loads(row[0]) for row in con.execute(sql,(kind,) if kind else ())]

    def answers(self):
        with self.connection() as con:
            rows = con.execute("""SELECT uid,moment,round_no,head,answer,payload,reply_round,saved_at,author
                                  FROM copilot_answers JOIN events ON events.seq=copilot_answers.note
                                  ORDER BY round_no,reply_round,note""")
            return [dict(unit=uid,time=time,round=index,head=head,answer=answer,author=author,
                         ticket=note_ticket(payload),replyRound=batch,savedAt=date)
                    for uid,time,index,head,answer,payload,batch,date,author in rows]

    def shared(self, *, with_seq=False):
        latest = {}
        with self.connection() as con:
            for seq,uid,payload in con.execute("SELECT seq,uid,payload FROM events WHERE kind='note' ORDER BY moment,seq"):
                latest[uid] = (seq,payload)
        state = read(self.path.parent/"feedback.local.json",{})
        replies = state.get("responses",[]) if state.get("scope")==self.scope else []
        completed = {(r["unit"],r["time"]) for r in replies+self.answers()
                     if r.get("unit") and r.get("time") and (r.get("fixed") or r.get("answer","").strip())}
        pending = []
        for seq,payload in latest.values():
            e = json.loads(payload)
            if e.get("shared") is not True or not e["value"].strip() or (e["id"],e["time"]) in completed:
                continue
            if with_seq:
                e["seq"] = seq
            pending.append(dict(e,ticket=note_ticket(payload),
                                changed=self.units[-1].get(e["id"],{}).get("stamp")!=e["stamp"]))
        return pending

    def answer_context(self, tickets=None):
        context = dict(scope=self.scope,head=self.rounds[-1]["head"],round=len(self.rounds)-1,notes={})
        if tickets is None:
            return context
        if not isinstance(tickets,list) or not tickets or not all(isinstance(t,str) for t in tickets):
            raise ValueError("Select queued questions for this launch.")
        selected = set(tickets)
        notes = {e["ticket"]:e["seq"] for e in self.shared(with_seq=True) if e["ticket"] in selected}
        if len(notes)!=len(tickets):
            raise ValueError("The queue changed. Reopen the agent request.")
        return dict(context,notes=notes)

    def opportunity_targets(self):
        from .triage import MAX_TASKS, blank_units
        snap = self.rounds[-1]
        skip = blank_units(snap) | set(snap.get("opportunities",{}))
        with self.connection() as con:
            skip.update(uid for uid, in con.execute("SELECT uid FROM opportunities WHERE round_no=?",
                                                   (len(self.rounds)-1,)))
        candidates = [u for u in snap["units"] if u.get("kind") in ("method","function")
                      and u.get("after") and u["id"] not in skip and u.get("change")!="maintenance"]
        candidates.sort(key=lambda u:-u["score"]["combined"])
        return {"reuse-"+ticket(u):u for u in candidates[:MAX_TASKS]}

    def include_opportunities(self, context, prompt):
        targets = {key:u["id"] for key,u in self.opportunity_targets().items()
                   if isinstance(prompt,str) and f"[{key}]" in prompt}
        if not targets:
            raise ValueError("Keep at least one current opportunity ticket or turn off the search.")
        return dict(context,opportunities=targets)

    def summary(self):
        from .triage import blank_units
        latest = {e["id"]:e for e in self.events("read")}
        answers = self.answers()
        replied = {a["unit"]:(a["round"],a["replyRound"]) for a in answers}
        blank = blank_units(self.rounds[-1])
        def reviewed(uid):
            e = latest.get(uid)
            if uid in replied and (not e or (e["round"],e.get("replyRound",0)) < replied[uid]):
                return False
            if e and all(r.get(uid,{}).get("stamp")==e["stamp"] for r in self.units[e["round"]:]):
                return e["value"]
            return uid in blank
        batches = {(a["round"],a["replyRound"]) for a in answers}
        return dict(scope=self.scope,rounds=len(self.rounds)+len(batches),head=self.rounds[-1]["head"],
                    units=len(self.units[-1]),reviewed=sum(reviewed(uid) for uid in self.units[-1]),
                    saved_answers=len(answers),shared_notes=len(self.shared()))


class LiveReview:
    """Keep the rendered report and the event validator on the same revision."""
    def __init__(self,store):
        self.store = store
        self.out = store.path.parent
        self.lock = threading.Lock()
        self.cached = None

    def revision(self):
        stamps = []
        with self.store.connection() as con:
            stamps.append(con.execute("SELECT count(*) FROM copilot_answers").fetchone()[0])
            stamps.append(con.execute("SELECT count(*) FROM opportunities").fetchone()[0])
        for name in ("history.json","feedback.local.json"):
            try:
                st = (self.out/name).stat()
                stamps.append((st.st_mtime_ns,st.st_size,st.st_ino))
            except FileNotFoundError:
                stamps.append(None)
        return hashlib.sha256(encode(stamps).encode()).hexdigest()

    def load(self):
        with self.lock:
            revision = self.revision()
            if self.cached and self.cached["revision"]==revision:
                return self.cached
            data = read(self.out/"history.json",{})
            if (data.get("version")!=1 or not data.get("rounds")
                    or data.get("scope")!=self.store.scope):
                raise ValueError("Invalid or different review")
            feedback = read(self.out/"feedback.local.json",{})
            replies = feedback.get("responses",[]) if feedback.get("scope")==self.store.scope else []
            report = dict(viewer_data(data),responses=replies+self.store.answers(),revision=revision)
            if data["rounds"]!=self.store.rounds:
                self.store = Store(self.out,data)
            for snap in report["rounds"]:
                if "opportunities" in snap:
                    snap["opportunities"] = dict(snap["opportunities"])
            with self.store.connection() as con:
                for index,uid,result in con.execute("SELECT round_no,uid,result FROM opportunities"):
                    report["rounds"][index].setdefault("opportunities",{})[uid] = json.loads(result)
            self.cached = report
            return report


def local_server(store,data,repo=None,*,sync=None):
    # A fresh capability per launch. No directory listing, arbitrary file reads, or CORS.
    route = "/"+secrets.token_urlsafe(24)+"/"
    launcher = Launcher(data,store.path.parent,repo)
    desktop = Desktop(launcher)
    live = LiveReview(store)
    downloads = {}
    download_lock = threading.Lock()
    page = render({"rounds":[],"canSync":sync is not None},connected=True).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def reply(self,status,body=b"",mime="application/json"):
            self.send_response(status)
            if len(body)>4096 and "gzip" in self.headers.get("Accept-Encoding",""):
                body = gzip.compress(body,compresslevel=3)
                self.send_header("Content-Encoding","gzip")
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("X-Content-Type-Options","nosniff")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            return self.headers.get("Host")==host and self.headers.get("Origin",origin)==origin

        def do_GET(self):
            if not self.allowed():
                return self.reply(403)
            if self.path==route:
                return self.reply(200,page,"text/html; charset=utf-8")
            if self.path==route+"revision":
                return self.reply(200,encode(live.revision()).encode())
            if self.path==route+"status":
                return self.reply(200,encode(dict(revision=live.revision(),push=launcher.push_status)).encode())
            if self.path==route+"snapshot":
                try:
                    with download_lock:
                        report = live.load()
                        revision = report["revision"]
                        if revision not in downloads:
                            raw = encode(dict(report,agentPrompt=launcher.prompt,copilot=launcher.copilot)).encode()
                            downloads[revision] = [raw[i:i+48000] for i in range(0,len(raw),48000)]
                            if len(downloads)>2:
                                del downloads[next(iter(downloads))]
                        manifest = dict(revision=revision,parts=len(downloads[revision]),push=launcher.push_status)
                except (ValueError,KeyError,OSError,sqlite3.Error):
                    return self.reply(503)
                return self.reply(200,encode(manifest).encode())
            if self.path.startswith(route+"snapshot/"):
                key,_,part = self.path[len(route+"snapshot/"):].partition("/")
                parts = downloads.get(key,())
                if part.isdecimal() and len(part)<9 and int(part)<len(parts):
                    return self.reply(200,parts[int(part)],"text/plain; charset=utf-8")
                return self.reply(404)
            if self.path==route+"events":
                return self.reply(200,encode(store.events()).encode())
            if self.path in (route+"copilot", route+"guidance") and launcher.copilot:
                try:
                    if self.path == route+"guidance":
                        report = live.load()
                        if self.headers.get("X-Review-Revision") != report["revision"]:
                            return self.reply(409)
                        draft = dict(prompt=guidance_prompt(report["rounds"][-1]))
                    else:
                        with live.lock:
                            draft = dict(canPush=bool(launcher.pr),questions=[
                                {key:e[key] for key in ("id","round","replyRound","head","stamp","span","value","changed","ticket") if key in e}
                                for e in live.store.shared()
                            ])
                            draft["opportunityTargets"] = [
                                dict(ticket=key,path=u["path"],name=u["name"])
                                for key,u in live.store.opportunity_targets().items()]
                            if launcher.repo:
                                draft["desktop"] = desktop.preview(server.server_port)
                except (OSError,ValueError,KeyError,sqlite3.Error):
                    return self.reply(503)
                error = ""
                try:
                    if draft.get("desktop",{}).get("id"):
                        launcher.check_checkout()
                    else:
                        launcher.copilot_executable()
                except ValueError as exc:
                    error = str(exc)
                codex_error = ""
                try:
                    launcher.terminal_executable("codex","Codex")
                except ValueError as exc:
                    codex_error = str(exc)
                return self.reply(200,encode(dict(repo=launcher.repo,error=error,codexError=codex_error,
                                                  efforts=EFFORTS,defaultEffort=MODELS["astra"][1],**draft)).encode())
            self.reply(404)

        def desktop_request(self):
            # No browser access or viewer URL. A one-use pairing code opens an outbound
            # stream; each confirmed turn then has its own short-lived answer capability.
            auth = self.headers.get("Authorization","")
            if ("Origin" in self.headers or not auth.startswith("Bearer ") or not auth.isascii()
                    or self.headers.get("Content-Type")!="application/json"):
                return self.reply(403)
            try:
                length = int(self.headers.get("Content-Length","0"))
                if not 0<length<=400_000:
                    return self.reply(413)
                data = json.loads(self.rfile.read(length))
                if not isinstance(data,dict):
                    return self.reply(400)
                with live.lock:
                    if self.path=="/desktop/tool":
                        value = desktop.call(auth[7:],data)
                        return self.reply(200,encode(value).encode())
                    connection = desktop.pair(auth[7:],data,self.wfile)
                    self.connection.settimeout(5)
                    self.send_response(200)
                    self.send_header("Content-Type","application/x-ndjson")
                    self.send_header("Cache-Control","no-store")
                    self.send_header("Connection","close")
                    self.end_headers()
            except (ValueError,sqlite3.Error) as exc:
                return self.reply(400,encode(str(exc)).encode())
            try:
                while True:
                    with live.lock:
                        if desktop.connection!=connection:
                            return
                        self.wfile.write(b"\n")
                    time.sleep(3)
            except OSError:
                with live.lock:
                    if desktop.connection==connection:
                        desktop.disconnect()

        def reject_post(self):
            # Windows may reset the connection before delivering a 403 if a
            # small request body is still unread. Discard it without parsing.
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if 0 < size <= 400_000:
                    self.connection.settimeout(1)
                    self.rfile.read(size)
            except (OSError, ValueError):
                pass
            return self.reply(403)

        def do_POST(self):
            if launcher.copilot and self.allowed() and self.path in ("/desktop/connect","/desktop/tool"):
                return self.desktop_request()
            if (not self.allowed() or self.path not in (route+"events",route+"continue",route+"guidance",route+"push-target",route+"sync",route+"open-app",route+"disconnect") or self.headers.get("Origin")!=origin
                    or self.headers.get("Content-Type")!="application/json"):
                return self.reject_post()
            try:
                length=int(self.headers.get("Content-Length","0"))
                if self.path in (route+"open-app",route+"disconnect"):
                    if not launcher.copilot or not 0<length<=4096:
                        return self.reply(403)
                    body = json.loads(self.rfile.read(length))
                    with live.lock:
                        if self.headers.get("X-Review-Revision")!=live.revision() or body!={"repo":launcher.repo}:
                            return self.reply(409,encode("Reload the review and check the destination.").encode())
                        if self.path==route+"disconnect":
                            if desktop.turn:
                                return self.reply(409,encode("Finish the active request first.").encode())
                            desktop.disconnect()
                        else:
                            try:
                                subprocess.run([launcher.copilot_executable(app=True),"app"],cwd=launcher.repo,
                                               check=True,timeout=15)
                            except (ValueError,OSError,subprocess.SubprocessError):
                                return self.reply(503,encode("Open Copilot manually in the displayed checkout.").encode())
                    return self.reply(204)
                if self.path==route+"sync":
                    if sync is None:
                        return self.reject_post()
                    if length!=2 or self.rfile.read(2)!=b"{}":
                        return self.reply(400)
                    with live.lock:
                        if (desktop.turn or (launcher.process and launcher.process.poll() is None)
                                or (launcher.push_status and launcher.push_status["state"]=="running")):
                            return self.reply(409,encode("Finish the agent session before refreshing from GitHub.").encode())
                        try:
                            repo = str(sync().resolve())
                            if repo!=launcher.repo:
                                desktop.disconnect()
                            launcher.repo = repo
                        except (OSError,ValueError,KeyError,subprocess.SubprocessError,SystemExit) as exc:
                            print(f"Review Desk: GitHub refresh failed: {exc}",flush=True)
                            return self.reply(503,encode("GitHub refresh failed. Check the viewer terminal.").encode())
                    return self.reply(204)
                if self.path == route+"push-target":
                    if not launcher.copilot or length!=2 or self.rfile.read(2)!=b"{}":
                        return self.reply(400)
                    if self.headers.get("X-Review-Revision") != live.revision():
                        return self.reply(409,encode("Review updated. Reload before using Answer + fix.").encode())
                    try:
                        target = launcher.push_target()
                    except (ValueError, OSError) as exc:
                        return self.reply(400,encode(str(exc)).encode())
                    preview = dict(target=target,instructions=push_instructions(target))
                    return self.reply(200,encode(preview).encode())
                if self.path == route+"guidance":
                    if not launcher.copilot:
                        return self.reply(403)
                    if not 0 < length <= 400_000:
                        return self.reply(413)
                    try:
                        answers = json.loads(self.rfile.read(length))
                        with live.lock:
                            if self.headers.get("X-Review-Revision") != live.revision():
                                return self.reply(409,encode("Review updated. Reload before applying suggestions.").encode())
                            apply_answers(live.out, answers, guidance=True)
                    except (ValueError, RecursionError) as exc:
                        return self.reply(400,encode(str(exc)).encode())
                    except OSError:
                        return self.reply(503,encode("Could not save the report. Check the review folder.").encode())
                    return self.reply(204)
                if self.path==route+"continue":
                    if launcher.copilot:
                        if not 0<length<=400_000:
                            return self.reply(413)
                        request = json.loads(self.rfile.read(length))
                        try:
                            with live.lock:
                                if self.headers.get("X-Review-Revision") != live.revision():
                                    return self.reply(409,encode("Review updated. Reload and confirm again.").encode())
                                if (not isinstance(request,dict) or set(request)-{"repo","prompt","mode","replyTickets","pushTarget","desktopId","guidance","provider","effort","searchOpportunities"}
                                        or request.get("mode") not in ("answer","fix")):
                                    raise ValueError("Choose Answer or Answer + fix.")
                                provider = request.pop("provider","copilot")
                                if provider not in ("copilot","codex"):
                                    raise ValueError("Choose Copilot or Codex.")
                                if "desktopId" in request and (provider!="copilot" or "effort" in request):
                                    raise ValueError("Paired Copilot chats use the conversation's own effort.")
                                answer = request.pop("mode") == "answer"
                                if ("pushTarget" in request) != (not answer and bool(launcher.pr)):
                                    raise ValueError("Confirm the PR branch for Answer + fix.")
                                guidance = request.pop("guidance",False)
                                if type(guidance) is not bool or (guidance and (not answer or "replyTickets" in request or "desktopId" in request)):
                                    raise ValueError("Suggestions require a standalone read-only request.")
                                context = None if guidance else live.store.answer_context(request.pop("replyTickets",None))
                                search = request.pop("searchOpportunities",False)
                                if type(search) is not bool or (search and guidance):
                                    raise ValueError("Choose opportunity search only in the agent request.")
                                if search:
                                    context = live.store.include_opportunities(context,request.get("prompt"))
                                request["answersOnly"] = answer
                                if "desktopId" in request:
                                    desktop.send(request.pop("desktopId"),request,context)
                                elif desktop.turn or (desktop.connection and provider=="copilot" and not guidance):
                                    raise ValueError("The conversation changed or is busy. Reopen the agent request.")
                                elif provider=="codex":
                                    launcher.open_codex(request,answers=context)
                                else:
                                    launcher.open_copilot(request,answers=context)
                        except ValueError as exc:
                            return self.reply(400,encode(str(exc)).encode())
                        except OSError:
                            return self.reply(503,encode("Could not start the selected agent. Check the terminal and PATH.").encode())
                        return self.reply(204)
                    if length!=2 or self.rfile.read(2)!=b"{}":
                        return self.reply(400)
                    return self.reply(launcher.open())
                if not 0<length<=8_000_000:
                    return self.reply(413)
                live.store.append(json.loads(self.rfile.read(length)))
            except (TypeError,KeyError,ValueError,AttributeError):
                return self.reply(400)
            except sqlite3.Error:
                return self.reply(503)
            self.reply(204)

    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    host=f"127.0.0.1:{server.server_port}"
    origin="http://"+host
    return server,origin+route


def record_answers(out,head,answers):
    out = out.resolve()
    data = read(out/"history.json",{})
    if data.get("version")!=1 or not data.get("rounds") or not (out/"review.sqlite3").is_file():
        raise ValueError("Choose an existing SQLite review.")
    if data["rounds"][-1]["head"]!=head:
        raise ValueError("Supply the exact saved --head from --summary.")
    try:
        store = Store(out,data)
        context = store.answer_context([ticket for ticket,_ in answers])
        save_answers(store.path,context,answers)
    except sqlite3.Error as exc:
        raise ValueError("Could not save the replies. Check the review database.") from exc


def run(out,mode,launch=False,repo=None,*,sync=None):
    data=read(out/"history.json",{})
    if not data.get("rounds") or data.get("version")!=1:
        raise ValueError("Choose a review folder containing a compatible history.json")
    store=Store(out,data)
    if mode!="serve":
        print(json.dumps(store.shared() if mode=="shared" else store.summary(),indent=2))
        return
    server,url=local_server(store,data,repo,sync=sync)
    with server:
        print(f"Review Desk | {url}\nKeep this window open. Press Ctrl+C to stop.",flush=True)
        if launch:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
