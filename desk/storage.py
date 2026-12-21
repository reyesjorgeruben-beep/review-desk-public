"""Private, per-review SQLite store. Only the local viewer receives private events."""
from contextlib import closing, contextmanager
from datetime import datetime
import json
import gzip
import hashlib
from pathlib import Path
import secrets
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import webbrowser

from .app import read, render, viewer_data
from .launch import Launcher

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
            con.execute("INSERT OR IGNORE INTO review VALUES (1,?)",(self.scope,))
            if con.execute("SELECT scope FROM review").fetchone()[0] != self.scope:
                raise ValueError("Database belongs to another review")
            saved = con.execute("SELECT number,base,head FROM rounds").fetchall()
            for i,base,head in saved:
                if i>=len(self.rounds) or (base,head)!=(self.rounds[i]["base"],self.rounds[i]["head"]):
                    raise ValueError("Review history differs from this database. Use the original folder.")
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
                con.execute("INSERT OR IGNORE INTO events(moment,uid,kind,payload) VALUES(?,?,?,?)",
                            (e["time"],e["id"],e["type"],encode(e)))

    def events(self,kind=None):
        with self.connection() as con:
            sql = "SELECT payload FROM events"+(" WHERE kind=?" if kind else "")+" ORDER BY moment,seq"
            return [json.loads(row[0]) for row in con.execute(sql,(kind,) if kind else ())]

    def shared(self):
        latest = {e["id"]:e for e in self.events("note")}
        state = read(self.path.parent/"feedback.local.json",{})
        replies = state.get("responses",[]) if state.get("scope")==self.scope else []
        completed = {(r["unit"],r["time"]) for r in replies
                     if r.get("unit") and r.get("time") and (r.get("fixed") or r.get("answer","").strip())}
        return [dict(e,ticket="note-"+hashlib.sha256(encode(e).encode()).hexdigest()[:16],
                     changed=self.units[-1].get(e["id"],{}).get("stamp")!=e["stamp"])
                for e in latest.values() if e.get("shared") is True and e["value"].strip()
                and (e["id"],e["time"]) not in completed]

    def summary(self):
        from .triage import blank_units
        latest = {e["id"]:e for e in self.events("read")}
        blank = blank_units(self.rounds[-1])
        def reviewed(uid):
            e = latest.get(uid)
            if e and all(r.get(uid,{}).get("stamp")==e["stamp"] for r in self.units[e["round"]:]):
                return e["value"]
            return uid in blank
        return dict(scope=self.scope,rounds=len(self.rounds),head=self.rounds[-1]["head"],
                    units=len(self.units[-1]),reviewed=sum(reviewed(uid) for uid in self.units[-1]),
                    shared_notes=len(self.shared()))


class LiveReview:
    """Keep the rendered report and the event validator on the same revision."""
    def __init__(self,store):
        self.store = store
        self.out = store.path.parent
        self.lock = threading.Lock()
        self.cached = None

    def revision(self):
        stamps = []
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
            report = dict(viewer_data(data),responses=replies,revision=revision)
            if data["rounds"]!=self.store.rounds:
                self.store = Store(self.out,data)
            self.cached = report
            return report


def local_server(store,data,repo=None):
    # A fresh capability per launch. No directory listing, arbitrary file reads, or CORS.
    route = "/"+secrets.token_urlsafe(24)+"/"
    launcher = Launcher(data,store.path.parent,repo)
    live = LiveReview(store)
    downloads = {}
    download_lock = threading.Lock()
    page = render({"rounds":[]},connected=True).encode()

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
            if self.path==route+"snapshot":
                try:
                    with download_lock:
                        report = live.load()
                        revision = report["revision"]
                        if revision not in downloads:
                            raw = encode(dict(report,agentPrompt=launcher.prompt)).encode()
                            downloads[revision] = [raw[i:i+48000] for i in range(0,len(raw),48000)]
                            if len(downloads)>2:
                                del downloads[next(iter(downloads))]
                        manifest = dict(revision=revision,parts=len(downloads[revision]))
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
            self.reply(404)

        def do_POST(self):
            if (not self.allowed() or self.path not in (route+"events",route+"continue") or self.headers.get("Origin")!=origin
                    or self.headers.get("Content-Type")!="application/json"):
                return self.reply(403)
            try:
                length=int(self.headers.get("Content-Length","0"))
                if self.path==route+"continue":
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


def run(out,mode,launch=False,repo=None):
    data=read(out/"history.json",{})
    if not data.get("rounds") or data.get("version")!=1:
        raise ValueError("Choose a review folder containing a compatible history.json")
    store=Store(out,data)
    if mode!="serve":
        print(json.dumps(store.shared() if mode=="shared" else store.summary(),indent=2))
        return
    server,url=local_server(store,data,repo)
    with server:
        print(f"Review Desk | {url}\nKeep this window open. Press Ctrl+C to stop.",flush=True)
        if launch:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
