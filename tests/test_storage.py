from contextlib import closing
from http.client import HTTPConnection
import json
import subprocess
import tempfile
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from desk.storage import Store, local_server


class StorageTests(unittest.TestCase):
    def test_desktop_setup_is_shown_only_when_extension_files_are_missing(self):
        from desk.desktop import Desktop
        from desk.launch import Launcher
        home = self.path/"copilot"
        desktop = Desktop(Launcher({},self.path,self.path))
        with patch.dict("os.environ",COPILOT_HOME=str(home)):
            setup = desktop.preview(1234)["setup"]
            self.assertTrue((Path(setup["source"])/"extension.mjs").is_file())
            self.assertEqual(Path(setup["destination"]),home/"extensions")
            self.assertFalse(home.exists())
            folder = home/"extensions"/"review-desk"
            folder.mkdir(parents=True)
            (folder/"extension.mjs").touch()
            self.assertIn("setup",desktop.preview(1234))
            (folder/"bridge.mjs").touch()
            self.assertNotIn("setup",desktop.preview(1234))

    def test_stdio_mcp_limits_reads_and_rolls_back_unselected_answers(self):
        from desk.launch import answer_config
        units = self.data["rounds"][0]["units"]
        units.extend(dict(units[0],id=uid) for uid in ("other","private"))
        store = Store(self.path,self.data)
        note = dict(self.event,type="note",shared=True,value="Why?")
        store.append([note,dict(note,id="other",value="Not selected"),
                      dict(note,id="private",shared=False,value="Private note")])
        selected,other = [q["ticket"] for q in store.shared()]
        context = store.answer_context([selected])
        def rpc(context,*calls):
            server = answer_config(self.path,context)["mcpServers"]["reviewdesk"]
            messages = [dict(method="initialize",id=0,params=dict(protocolVersion="2025-06-18")),
                        dict(method="notifications/initialized"),dict(method="tools/list",id=1)]
            messages.extend(dict(method="tools/call",id=i,params=dict(name=name,arguments=args))
                            for i,(name,args) in enumerate(calls,2))
            raw = "".join(json.dumps(dict(m,jsonrpc="2.0"))+"\n" for m in messages)
            output = subprocess.check_output([server["command"],*server["args"]],input=raw,text=True,cwd=self.path)
            self.assertNotIn("Private note",output)
            self.assertNotIn("Not selected",output)
            results = [json.loads(line)["result"] for line in output.splitlines()]
            self.assertEqual(results[0]["protocolVersion"],"2025-06-18")
            self.assertEqual([t["name"] for t in results[1]["tools"]],["list_answers","save_answers"])
            return results[2:]
        reply = dict(ticket=selected,answer="Because.\nMore detail.")
        read = ("list_answers",{})
        write = ("save_answers",dict(answers=[reply]))
        rejected,empty,saved,duplicate,bad = rpc(dict(context,author="Codex"),
            ("save_answers",dict(answers=[reply,dict(reply,ticket=other)])),read,write,write,
            ("list_answers",dict(sql="SELECT * FROM events")))
        self.assertTrue(rejected["isError"] and duplicate["isError"] and bad["isError"])
        self.assertEqual(json.loads(empty["content"][0]["text"])["answers"],[])
        self.assertEqual(json.loads(saved["content"][0]["text"]),{"saved":1})
        self.assertEqual(store.answers()[0]["author"],"Codex")
        history, = rpc(store.answer_context(),read)
        self.assertEqual(json.loads(history["content"][0]["text"])["answers"],
                         [dict(reply,question="Why?",head="a",unit="x")])
        self.data["rounds"].append(dict(self.data["rounds"][0],head="b"))
        Store(self.path,self.data)
        self.assertTrue(all(r["isError"] for r in rpc(context,read,write)))

    def test_desktop_pairing_binds_the_checkout_and_one_confirmed_turn(self):
        from desk.launch import Launcher
        self.store.append([dict(self.event,type="note",shared=True,value="Why?")])
        ticket = self.store.shared()[0]["ticket"]
        with patch("desk.launch.sys.platform","darwin"):
            server,url = local_server(self.store,self.data,self.path)
        origin,route = url.rsplit("/",2)[:2]
        def call(path,body=None,headers=None):
            with closing(HTTPConnection(*server.server_address,timeout=5)) as conn:
                conn.request("GET" if body is None else "POST",path,
                             None if body is None else json.dumps(body),{"Content-Type":"application/json",**(headers or {})})
                res = conn.getresponse()
                raw = res.read()
                return res.status,json.loads(raw) if raw else None
        root = f"/{route}/"
        with server,patch.object(Launcher,"check_checkout"),patch.object(Launcher,"open_copilot") as cli, \
                patch.object(Launcher,"copilot_executable",return_value="/bin/copilot"), \
                patch("desk.storage.subprocess.run") as run:
            thread = Thread(target=server.serve_forever)
            thread.start()
            stream = HTTPConnection(*server.server_address,timeout=5)
            try:
                headers = {"Origin":origin,"X-Review-Revision":call(root+"revision")[1]}
                preview = call(root+"copilot")[1]
                repo = preview["repo"]
                self.assertEqual(call(root+"open-app",dict(repo=repo),headers)[0],204)
                run.assert_called_once_with(["/bin/copilot","app"],cwd=repo,check=True,timeout=15)
                command,port,code = preview["desktop"]["command"].split()
                self.assertEqual((command,int(port)),("/review-desk",server.server_port))
                auth = {"Authorization":"Bearer "+code,"Content-Type":"application/json"}
                pair = dict(repo=repo,session="abcdef01")
                self.assertEqual(call("/desktop/connect",pair,{**auth,"Origin":origin})[0],403)
                self.assertEqual(call("/desktop/connect",dict(pair,repo="/other"),auth)[0],400)
                stream.request("POST","/desktop/connect",json.dumps(pair),auth)
                response = stream.getresponse()
                self.assertEqual(response.status,200)
                self.assertEqual(call("/desktop/connect",pair,auth)[0],400)
                connected = call(root+"copilot")[1]["desktop"]
                self.assertEqual(connected["session"],pair["session"])
                request = dict(repo=repo,prompt=f"  [{ticket}] Why?\n",mode="answer",replyTickets=[ticket])
                for invalid in (request,dict(request,desktopId="stale")):
                    self.assertEqual(call(root+"continue",invalid,headers)[0],400)
                request["desktopId"] = connected["id"]
                for invalid in (dict(request,provider="codex"),dict(request,effort="high")):
                    self.assertEqual(call(root+"continue",invalid,headers)[0],400)
                self.assertEqual(call(root+"continue",request,headers)[0],204)
                self.assertEqual(call(root+"continue",request,headers)[0],400)
                while not (line:=response.readline().strip()):
                    self.assertFalse(response.isclosed())
                turn = json.loads(line)
                self.assertEqual(turn["prompt"],request["prompt"])
                self.assertTrue(turn["answer"])
                grant = {"Authorization":"Bearer "+turn["token"]}
                save = dict(name="save_answers",arguments=dict(answers=[dict(ticket=ticket,answer="Because.")]))
                self.assertEqual(call("/desktop/tool",save,auth)[0],400)
                self.assertEqual(call("/desktop/tool",save,grant),(200,{"saved":1}))
                self.assertEqual(call("/desktop/tool",dict(name="complete"),grant)[0],200)
                self.assertEqual(call("/desktop/tool",dict(name="list_answers",arguments={}),grant)[0],400)
                self.assertEqual(self.store.answers()[0]["answer"],"Because.")
                headers["X-Review-Revision"] = call(root+"revision")[1]
                self.assertEqual(call(root+"disconnect",dict(repo=repo),headers)[0],204)
                self.assertEqual(call("/desktop/connect",pair,auth)[0],400)
                cli.assert_not_called()
                response.close()
            finally:
                stream.close()
                server.shutdown()
                thread.join()

    def test_desktop_fix_rechecks_target_and_verifies_github_only_after_completion(self):
        from io import BytesIO
        from desk.desktop import Desktop
        from desk.launch import Launcher, push_instructions
        with patch("desk.launch.sys.platform","darwin"):
            launcher = Launcher(dict(slug="org/project",pr=1),self.path,self.path)
        desktop = Desktop(launcher)
        target = dict(slug="org/project",number=1,branch="feature",head="a")
        request = dict(repo=launcher.repo,answersOnly=False,pushTarget=target,prompt=push_instructions(target)+"\n\nFix")
        stream = BytesIO()
        code = desktop.preview(1234)["command"].split()[-1]
        with patch.object(launcher,"check_checkout"),patch.object(launcher,"push_target") as check, \
                patch.object(launcher,"verify_push",return_value="b") as verify,patch("builtins.print"):
            connection = desktop.pair(code,dict(repo=launcher.repo,session="0123abcd"),stream)
            check.return_value = dict(target,head="b")
            with self.assertRaisesRegex(ValueError,"destination changed"):
                desktop.send(connection,request,self.store.answer_context())
            self.assertEqual(stream.getvalue(),b"")
            check.return_value = target
            desktop.send(connection,request,self.store.answer_context())
            message = json.loads(stream.getvalue())
            self.assertFalse(message["answer"])
            self.assertEqual(launcher.push_status["state"],"running")
            verify.assert_not_called()
            desktop.call(message["token"],dict(name="complete"))
            verify.assert_called_once_with(target)
            self.assertEqual(launcher.push_status["state"],"verified")
            desktop.send(connection,request,self.store.answer_context())
            desktop.disconnect()
            self.assertEqual(launcher.push_status["state"],"failed")
            verify.assert_called_once_with(target)

    def test_local_answer_command_is_revision_bound_and_atomic(self):
        from desk.app import main, save
        self.data.update(version=1)
        units = self.data["rounds"][0]["units"]
        units.append(dict(units[0],id="y"))
        save(self.path/"history.json",self.data)
        store = Store(self.path,self.data)
        note = dict(self.event,type="note",shared=True,value="Why?")
        store.append([self.event,note,dict(note,id="y")])
        x,y = [e["ticket"] for e in store.shared()]
        command = ["--out",str(self.path),"--head","a","--answer",x,"First","--answer",y,"Second"]
        with patch("desk.app.github") as github,patch("sys.stderr"),patch("builtins.print"):
            for invalid in (command[:3]+["old"]+command[4:],command[:-1]+[" "],command[:-2]+["unknown","Text"]):
                with self.assertRaises(SystemExit):
                    main(invalid)
                self.assertEqual(store.answers(),[])
            main(command)
            self.assertEqual([(a["unit"],a["answer"]) for a in store.answers()],[("x","First"),("y","Second")])
            self.assertEqual(store.shared(),[])
            self.assertEqual(store.summary()["rounds"],2)
            self.assertEqual(store.summary()["reviewed"],0)
            self.assertEqual(store.events("read"),[self.event])
            with self.assertRaisesRegex(ValueError,"reply round"):
                store.append([dict(self.event,replyRound=2)])
            store.append([dict(self.event,replyRound=1,time="2026-12-22T00:00:00Z")])
            self.assertEqual(Store(self.path,self.data).summary()["reviewed"],1)
            with self.assertRaises(SystemExit):
                main(command)
            github.assert_not_called()

    def test_legacy_answers_reopen_once_and_new_batches_survive_a_git_round(self):
        from desk.answer_tool import save_answers
        first = self.data["rounds"][0]
        first["units"].extend(dict(first["units"][0],id=uid) for uid in ("y","z"))
        store = Store(self.path,self.data)
        note = dict(self.event,type="note",shared=True,value="Why?")
        store.append([dict(self.event,id=u["id"]) for u in first["units"]]+[note,dict(note,id="y")])
        tickets = [e["ticket"] for e in store.shared()]
        with store.connection() as con:
            con.execute("DROP TABLE copilot_answers")
            con.execute("""CREATE TABLE copilot_answers (
                note INTEGER PRIMARY KEY, round_no INTEGER, head TEXT, answer TEXT)""")
            con.execute("INSERT INTO copilot_answers SELECT seq,0,'a','Reply' FROM events WHERE kind='note'")
        store = Store(self.path,self.data)
        self.assertEqual([a["ticket"] for a in store.answers()],tickets)
        self.assertEqual([a["author"] for a in store.answers()],["Copilot","Copilot"])
        self.assertEqual(store.summary()["rounds"],2)
        self.assertEqual(store.summary()["saved_answers"],2)
        self.assertEqual(store.summary()["reviewed"],1)
        self.assertEqual(store.shared(),[])
        store.append([dict(self.event,replyRound=1,time="2026-12-22T00:00:00Z"),
                      dict(note,replyRound=1,time="2026-12-22T00:01:00Z",value="What else?")])
        self.assertEqual(store.summary()["reviewed"],2)
        ticket = store.shared()[0]["ticket"]
        save_answers(store.path,store.answer_context([ticket]),[(ticket,"New answer")])
        self.assertEqual(store.summary()["rounds"],3)
        self.assertEqual(store.summary()["reviewed"],1)
        self.data["rounds"].append(dict(first,head="b"))
        again = Store(self.path,self.data)
        self.assertEqual(again.summary()["rounds"],4)
        self.assertEqual(again.summary()["reviewed"],1)
        again.append([dict(self.event,head="b",round=1,time="2026-12-23T00:00:00Z")])
        self.assertEqual(again.summary()["reviewed"],2)

    def test_copilot_saves_only_launched_questions_and_survives_restart(self):
        from desk.app import save
        from desk.answer_tool import collect
        from desk.launch import Launcher
        from desk.storage import LiveReview
        self.data.update(version=1)
        current = self.data["rounds"][0]
        current["units"][0]["kind"]="function"
        current["units"].extend(dict(current["units"][0],id=uid) for uid in ("edited","omit","private"))
        save(self.path/"history.json",self.data)
        store = Store(self.path,self.data)
        live = LiveReview(store)
        first = live.load()
        note = dict(self.event,type="note",shared=True,value="Why?")
        store.append([note,dict(note,id="edited"),dict(note,id="omit"),
                      dict(note,id="private",shared=False,value="Private note")])
        tickets = {e["id"]:e["ticket"] for e in store.shared()}
        selected = [tickets["x"],tickets["edited"]]
        context = store.answer_context(selected)
        prompt = "\n".join(f"[{ticket}] Why?" for ticket in selected)
        with patch("desk.launch.sys.platform","darwin"), \
                patch.object(Launcher,"copilot_executable",return_value="mock-copilot"), \
                patch.dict("os.environ",COPILOT_HOME=str(self.path)), \
                patch("desk.launch.threading.Thread") as worker, \
                patch("desk.launch.subprocess.Popen") as spawn:
            launcher = Launcher(self.data,self.path,self.path)
            request = dict(repo=launcher.repo,prompt=prompt)
            with self.assertRaisesRegex(ValueError,"tagged"):
                launcher.open_copilot(dict(request,prompt="Why?"),answers=context)
            spawn.assert_not_called()
            launcher.open_copilot(request,answers=context)
        args = spawn.call_args.args[0]
        config, = [json.loads(arg.split("=",1)[1]) for arg in args if arg.startswith("--additional-mcp-config=")]
        self.assertEqual(json.loads(config["mcpServers"]["reviewdesk"]["args"][-1]),context)
        self.assertEqual(args[-1],"--interactive="+prompt)
        self.assertNotIn("Private note",str(args))
        self.assertNotIn(tickets["omit"],str(args))
        worker.return_value.start.assert_called_once_with()
        process,path,context,events,sent = worker.call_args.kwargs["args"]
        self.assertEqual(events.parent.parent,self.path/"session-state")
        self.assertIn("--session-id="+events.parent.name,args)
        self.assertEqual(sent,prompt)
        store.append([dict(note,id="edited",value="New question",time="2026-12-21T02:00:00Z")])
        with self.assertRaisesRegex(ValueError,"queue changed"):
            store.answer_context(selected)
        events.parent.mkdir(parents=True)
        wrong = f"[{tickets['x']}] Wrong answer"
        text = f"[{tickets['edited']}] Stale\n[{tickets['omit']}] Not selected\n[{tickets['x']}] Because."
        messages = [dict(type="user.message",data=dict(source="memory",content="",transformedContent="Context")),
                    dict(type="user.message",data=dict(content=prompt)),
                    dict(type="tool.execution_complete",data=dict(content=wrong)),
                    dict(type="assistant.message",data=dict(content=wrong,toolRequests=[{}])),
                    dict(type="assistant.message",agentId="child",data=dict(content=wrong)),
                    dict(type="assistant.message",data=dict(content=text))]
        events.write_text("".join(json.dumps(m)+"\n" for m in messages))
        process.poll.return_value = 0
        with patch("builtins.print") as output:
            collect(process,path,context,events,sent)
        status = output.call_args.args[0]
        self.assertIn("saved 1 of 2 replies locally",status)
        self.assertIn("Imported 1 from inline output",status)
        self.assertIn("check the queue",status)
        self.assertNotEqual(first["revision"],live.revision())
        response, = live.load()["responses"]
        self.assertTrue(response["savedAt"])
        self.assertEqual(response,dict(unit="x",time=note["time"],round=0,head="a",ticket=tickets["x"],
                                       replyRound=1,savedAt=response["savedAt"],answer="Because.",author="Copilot"))
        reopened = Store(self.path,self.data)
        self.assertEqual(reopened.answers(),live.load()["responses"])
        self.assertEqual({e["id"] for e in reopened.shared()},{"edited","omit"})
        self.assertEqual(reopened.summary()["reviewed"],0)

    def test_interactive_replies_never_follow_a_different_request(self):
        from desk.answer_tool import interactive_replies
        from unittest.mock import Mock
        ticket = "note-0123456789abcdef"
        prompt = f"[{ticket}] Why?"
        events = self.path/"events.jsonl"
        for requests in (["Other",prompt],[prompt,"Follow-up"]):
            with self.subTest(requests=requests):
                messages = [dict(type="user.message",data=dict(content=text)) for text in requests]
                messages.append(dict(type="assistant.message",data=dict(content=f"[{ticket}] Wrong turn")))
                events.write_text("".join(json.dumps(m)+"\n" for m in messages))
                self.assertEqual(interactive_replies(Mock(),events,prompt,[ticket]),[])

    def test_answers_only_saves_stdout_and_allows_the_next_batch_after_exit(self):
        from desk.answer_tool import collect
        from desk.launch import Launcher
        with patch("desk.launch.sys.platform","darwin"), \
                patch.object(Launcher,"copilot_executable",return_value="mock-copilot"), \
                patch("desk.launch.threading.Thread") as worker, patch("desk.launch.subprocess.Popen") as spawn:
            launcher = Launcher(self.data,self.path,self.path)
            for day,question in enumerate(("Why?","Why not?"),start=20):
                self.store.append([dict(self.event,type="note",shared=True,value=question,time=f"2026-12-{day}T02:00:00Z")])
                entry, = self.store.shared()
                ticket = entry["ticket"]
                prompt = f"[{ticket}] {question}"
                request = dict(repo=launcher.repo,prompt=prompt,answersOnly=True)
                context = self.store.answer_context([ticket])
                launcher.open_copilot(request,answers=context)
                args = spawn.call_args.args[0]
                self.assertEqual(args[-1],"--prompt="+prompt)
                self.assertIn("--deny-tool=write",args)
                self.assertIn("--deny-tool=shell",args)
                self.assertIn("reviewdesk-list_answers",args)
                self.assertIn("reviewdesk-save_answers",args)
                self.assertEqual([a for a in args if a.startswith("--allow")],
                                 ["--allow-tool=reviewdesk(list_answers)","--allow-tool=reviewdesk(save_answers)"])
                self.assertNotIn("--assisted-approval",args)
                self.assertEqual(spawn.call_args.kwargs["stdout"],subprocess.PIPE)
                process = spawn.return_value
                process.poll.return_value = None
                with self.assertRaisesRegex(ValueError,"already running"):
                    launcher.open_copilot(request,answers=context)
                process.poll.return_value = process.returncode = 0
                process.communicate.return_value = (f"[{ticket}] Because.".encode(),None)
                with patch("builtins.print"):
                    collect(*worker.call_args.kwargs["args"])
                self.assertEqual(self.store.shared(),[])
            self.assertEqual(spawn.call_count,2)
            self.assertEqual(self.store.summary()["saved_answers"],2)

    def test_inline_fallback_reports_verified_local_saves_separately_from_tool_replies(self):
        from desk.answer_tool import collect, save_answers
        units = self.data["rounds"][0]["units"]
        units.extend(dict(units[0],id=uid) for uid in ("y","z"))
        store = Store(self.path,self.data)
        store.append([dict(self.event,id=u["id"],type="note",shared=True,value="Why?") for u in units])
        tickets = [q["ticket"] for q in store.shared()]
        context = store.answer_context(tickets)
        save_answers(store.path,context,[(tickets[0],"Direct reply")])
        text = "\n\n".join(f"[{ticket}] Inline reply" for ticket in tickets)
        text += "\n\nPublication: Replies provided inline because Review Desk tools were unavailable."
        process = Mock(returncode=0)
        process.communicate.return_value = (text.encode(),None)
        with patch("builtins.print") as output:
            collect(process,store.path,context,None,"")
        status = output.call_args.args[0]
        self.assertIn("saved 3 of 3 replies locally",status)
        self.assertIn("Imported 2 from inline output",status)
        self.assertNotIn("queue",status)
        self.assertEqual(store.shared(),[])
        self.assertCountEqual([a["answer"] for a in store.answers()],["Direct reply","Inline reply","Inline reply"])

    def test_one_shot_saves_markdown_answers_not_status_or_duplicate_tickets(self):
        from desk.answer_tool import collect
        from desk.launch import Launcher
        self.store.append([dict(self.event,type="note",shared=True,value="Why?")])
        ticket = self.store.shared()[0]["ticket"]
        context = self.store.answer_context([ticket])
        prompt = f"[{ticket}] Why?"
        with patch("desk.launch.sys.platform","darwin"), \
                patch.object(Launcher,"copilot_executable",return_value="mock-copilot"), \
                patch("desk.launch.threading.Thread") as worker,patch("desk.launch.subprocess.Popen") as spawn:
            launcher = Launcher(self.data,self.path,self.path)
            launcher.open_copilot(dict(repo=launcher.repo,prompt=prompt,answersOnly=True),answers=context)
        args = spawn.call_args.args[0]
        self.assertIn("--silent",args)
        self.assertEqual(args[-1],"--prompt="+prompt)
        self.assertEqual(spawn.call_args.kwargs["stdout"],subprocess.PIPE)
        process = spawn.return_value
        reply = f"**Not pushed.** Tests unavailable.\n\n1. `{ticket}` — Preserves `None`.\n".encode()
        with patch("builtins.print"):
            for code,output in [(1,reply),(0,reply+reply),(0,b"No answers")]:
                process.returncode = code
                process.communicate.return_value = (output,None)
                collect(*worker.call_args.kwargs["args"])
                self.assertEqual(self.store.answers(),[])
            process.communicate.return_value = (reply,None)
            collect(*worker.call_args.kwargs["args"])
        self.assertEqual(self.store.answers()[0]["answer"],"Preserves `None`.")
        self.assertEqual(self.store.shared(),[])

    def test_interactive_push_saves_local_answer_without_claiming_publication(self):
        from desk.launch import Launcher, push_instructions
        self.data.update(slug="org/project",pr=1)
        self.store.append([dict(self.event,type="note",shared=True,value="Why?")])
        ticket = self.store.shared()[0]["ticket"]
        target = dict(slug="org/project",number=1,branch="fix/test",head="a")
        prompt = push_instructions(target)+f"\n\n[{ticket}] Why?"
        with patch("desk.launch.sys.platform","darwin"), \
                patch.dict("os.environ",COPILOT_HOME=str(self.path)), \
                patch.object(Launcher,"copilot_executable",return_value="mock-copilot"), \
                patch.object(Launcher,"push_target",return_value=target), \
                patch("desk.launch.threading.Thread") as worker,patch("desk.launch.subprocess.Popen") as spawn:
            launcher = Launcher(self.data,self.path,self.path)
            launcher.open_copilot(dict(repo=launcher.repo,prompt=prompt,pushTarget=target),
                                  answers=self.store.answer_context([ticket]))
        args = spawn.call_args.args[0]
        self.assertFalse(any(a.startswith("--allow-tool=shell") for a in args))
        self.assertEqual(args[-1],"--interactive="+prompt)
        self.assertNotIn("env",spawn.call_args.kwargs)
        self.assertNotIn("stdout",spawn.call_args.kwargs)
        process,_,_,events,_ = worker.call_args.kwargs["args"]
        events.parent.mkdir(parents=True)
        messages = [dict(type="user.message",data=dict(content=prompt)),
                    dict(type="assistant.message",data=dict(content=f"[{ticket}] Local edits only."))]
        events.write_text("".join(json.dumps(m)+"\n" for m in messages))
        process.poll.return_value = process.wait.return_value = 0
        with patch.object(launcher,"verify_push",side_effect=ValueError("Not published")),patch("builtins.print"):
            worker.call_args.kwargs["target"](*worker.call_args.kwargs["args"])
        self.assertEqual(self.store.answers()[0]["answer"],"Local edits only.")
        with patch("desk.launch.sys.platform","darwin"):
            reopened = Launcher(self.data,self.path,self.path)
        self.assertEqual(reopened.push_status["state"],"failed")
        self.assertIn("Not published",reopened.push_status["message"])

    def test_guidance_is_previewed_separately_and_applied_only_to_matching_tickets(self):
        from desk.app import read, save, ticket
        from desk.launch import Launcher
        from desk.triage import prepare
        self.data.update(version=1, annotations={})
        snap = self.data["rounds"][0]
        impl = snap["units"][0]
        impl.update(kind="function", name="parse", change="new", fingerprint="a", context="context",
                    before="", after="def parse(data): return data['amount']")
        test = dict(impl, id="t", name="test_valid_payload", path="tests/test_orders.py",
                    after="def test_valid_payload():\n    assert parse(payload) == 10", dependencies=["x"])
        snap["units"].append(test)
        prepare(snap, None, {})
        save(self.path/"history.json", self.data)
        store = Store(self.path, self.data)
        event = dict(self.event, name=impl["name"], stamp=impl["stamp"])
        store.append([event, dict(event, type="note", value="Queued question", shared=True)])
        with patch("desk.launch.sys.platform", "darwin"):
            server, url = local_server(store, self.data, self.path)
        origin, route = url.rsplit("/", 2)[:2]
        conn = HTTPConnection(*server.server_address, timeout=5)
        headers = {"Origin": origin, "Content-Type": "application/json"}

        def call(path, body=None):
            conn.request("GET" if body is None else "POST", f"/{route}/{path}",
                         None if body is None else json.dumps(body), headers)
            response = conn.getresponse()
            return response.status, response.read()

        with server, patch.object(Launcher, "open_copilot") as launch, \
                patch.object(Launcher, "copilot_executable", return_value="copilot"):
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                headers["X-Review-Revision"] = json.loads(call("revision")[1])
                status, body = call("guidance")
                self.assertEqual(status, 200)
                prompt = json.loads(body)["prompt"]
                self.assertIn(ticket(test), prompt)
                self.assertNotIn("opportunities",prompt)
                self.assertNotIn("Queued question", prompt)
                self.assertNotIn("data['amount']", prompt)
                answer = dict(title="Payload extraction", summary="Valid payloads yield the supplied amount.",
                              check="Compare the fixture amount to the assertion.", expect="The result is 10.",
                              evidence="tests/test_orders.py:2")
                edge = {"from":ticket(test),"to":ticket(impl),"kind":"uses","label":"Runs parser","evidence":"tests/test_orders.py:2"}
                payload = dict(base="0", head="a", answers={ticket(test): answer},
                               map=dict(areas={ticket(impl):"Parsing"},links=[edge]))
                for bad in (dict(payload, head="stale"), dict(payload, answers={"invalid":answer}),
                            dict(payload,answers={},error="Blocked",opportunities={ticket(impl):dict(abstraction=False)}),
                            dict(payload, map=dict(links=[dict(edge,to="stale")])),
                            dict(payload, map=dict(links=[dict(edge,evidence="")])),
                            dict(payload, map=dict(areas={ticket(test):"x"*61})),
                            dict(payload, answers={ticket(test): dict(answer, group="Move tests")}),
                            dict(payload, answers={ticket(test): dict(answer, summary="x"*161)})):
                    self.assertEqual(call("guidance", bad)[0], 400)
                self.assertEqual(read(self.path/"history.json", {})["annotations"], {})
                self.assertEqual(call("guidance", payload)[0], 204)
                self.assertEqual(call("guidance", payload)[0], 409)
                launch.assert_not_called()
                saved = read(self.path/"history.json", {})
                from desk.app import viewer_data
                snapshot = viewer_data(saved)["rounds"][0]
                rows = snapshot["units"]
                self.assertNotIn("opportunities",snapshot)
                self.assertEqual(snapshot["mapHints"]["areas"], [dict(path=impl["path"],name="Parsing")])
                self.assertEqual(snapshot["mapHints"]["links"], [{**edge,"from":"t","to":"x"}])
                self.assertEqual([u["groupTitle"] for u in rows], ["Payload extraction"]*2)
                self.assertEqual([u["group"] for u in rows], ["main"]*2)
                self.assertEqual(rows[1]["summary"], answer["summary"])
                self.assertIn(answer["summary"], (self.path/"index.html").read_text())
                self.assertEqual(Store(self.path, saved).summary()["reviewed"], 1)
                headers["X-Review-Revision"] = json.loads(call("revision")[1])
                self.assertNotIn(ticket(test), json.loads(call("guidance")[1])["prompt"])
                preview = json.loads(call("copilot")[1])
                targets = preview["opportunityTargets"]
                self.assertEqual({t["name"] for t in targets},{"parse","test_valid_payload"})
                key = targets[0]["ticket"]
                request = dict(repo=preview["repo"],mode="answer",prompt=f"[{key}] Inspect this method.")
                for bad in (dict(request,searchOpportunities="true"),dict(request,searchOpportunities=True,guidance=True),
                            dict(request,searchOpportunities=True,prompt="No selected tickets")):
                    self.assertEqual(call("continue",bad)[0],400)
                self.assertEqual(call("continue",request)[0],204)
                self.assertNotIn("opportunities",launch.call_args.kwargs["answers"])
                self.assertEqual(call("continue",dict(request,searchOpportunities=True))[0],204)
                context = launch.call_args.kwargs["answers"]
                self.assertEqual(context["opportunities"],{key:next(u["id"] for u in rows if u["name"]==targets[0]["name"])})
                self.assertEqual(context["notes"],{})
            finally:
                conn.close()
                server.shutdown()
                thread.join()

    def test_opportunity_checks_are_scoped_local_and_never_create_conversations(self):
        from desk.answer_tool import answer_call, collect
        from desk.app import save
        from desk.storage import LiveReview
        self.data.update(version=1,annotations={})
        snap = self.data["rounds"][0]
        unit = snap["units"][0]
        unit.update(kind="method",after="def read(): pass",fingerprint="a",context="b",
                    annotation=dict(summary="Existing hint"),score=dict(combined=8))
        snap["units"].extend([dict(unit,id="other",name="parse"),dict(unit,id="removed",after="")])
        save(self.path/"history.json",self.data)
        store = Store(self.path,self.data)
        live = LiveReview(store)
        original = live.revision()
        yes,no = store.opportunity_targets()
        ctx = store.include_opportunities(store.answer_context(),f"[{yes}] [{no}]")
        def write(context,value):
            return answer_call(store.path,context,"save_answers",dict(answers=[dict(ticket=yes,answer=value)]))
        with self.assertRaises(ValueError):
            write(store.answer_context(),"false")
        for bad in ("unverified","true | no source | reason | cost","true | x.py:2 | reuse | "):
            with self.assertRaises(ValueError):
                write(ctx,bad)
        self.assertEqual(original,live.revision())
        self.assertEqual(write(ctx,"true | helper.py:5 read | Same rules | Shared dependency"),{"saved":1})
        process = Mock(returncode=0)
        process.communicate.return_value = (f"[{no}] false".encode(),None)
        with patch("builtins.print"):
            collect(process,store.path,ctx,None,"")
        self.assertNotEqual(original,live.revision())
        report = LiveReview(Store(self.path,self.data)).load()
        results = report["rounds"][0]["opportunities"]
        self.assertEqual(results["x"],dict(abstraction=True,match="helper.py:5 read",reason="Same rules",tradeoff="Shared dependency"))
        self.assertEqual(results["other"],dict(abstraction=False))
        self.assertEqual(store.opportunity_targets(),{})
        self.assertEqual(report["responses"],[])
        self.assertEqual(store.summary()["rounds"],1)
        self.data["rounds"].append(dict(snap,head="b"))
        again = Store(self.path,self.data)
        self.assertEqual(len(again.opportunity_targets()),2)
        with self.assertRaisesRegex(ValueError,"Review changed"):
            write(ctx,"false")

    def test_copilot_preview_and_launch_are_separate_and_local(self):
        from desk.app import save
        from desk.launch import Launcher
        units = self.data["rounds"][0]["units"]
        units.extend(dict(units[0],id=uid) for uid in ("private","done","clear","second"))
        self.store = Store(self.path,self.data)
        note = dict(self.event,type="note",shared=True,value="First?")
        self.store.append([note,dict(note,id="private",shared=False,value="Private note"),
                           dict(note,id="done",value="Answered?"),dict(note,id="clear",value="Deleted?"),
                           dict(note,id="clear",value="",time="2026-12-20T02:00:00Z"),
                           dict(note,id="second",value="Second?\nMore text")])
        save(self.path/"feedback.local.json",dict(scope=self.data["scope"],responses=[
            dict(unit="done",time=note["time"],answer="Done")]))
        with patch("desk.launch.sys.platform","darwin"):
            server,url = local_server(self.store,self.data,self.path)
        origin,route = url.rsplit("/",2)[:2]
        conn = HTTPConnection(*server.server_address,timeout=5)
        def call(method,path,body=None,source=origin,revision=""):
            conn.request(method,f"/{route}/{path}",body,{"Origin":source,"Content-Type":"application/json",
                                                       "X-Review-Revision":revision})
            response = conn.getresponse()
            return response.status,response.read()
        with server, patch.object(Launcher,"open_copilot") as launch, \
                patch.object(Launcher,"copilot_executable",side_effect=ValueError("CLI unavailable")):
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                status,body = call("GET","copilot")
                self.assertEqual(status,200)
                preview = json.loads(body)
                self.assertEqual(preview["repo"], str(self.path.resolve()))
                self.assertEqual(preview["error"], "CLI unavailable")
                self.assertEqual(call("POST","sync","{}")[0],403)
                self.assertEqual([(q["id"],q["value"]) for q in preview["questions"]],
                                 [("x","First?"),("second","Second?\nMore text")])
                self.assertNotIn("Private note", body.decode())
                request = dict(repo=str(self.path.resolve()),prompt=" My edited text only\n",mode="answer")
                self.assertEqual(call("POST","continue",json.dumps(request),"https://example.invalid")[0],403)
                launch.assert_not_called()
                revision = json.loads(call("GET","revision")[1])
                self.assertEqual(call("POST","continue",json.dumps(request),revision=revision)[0],204)
                launch.assert_called_once_with(dict(repo=request["repo"],prompt=request["prompt"],answersOnly=True),
                                               answers=self.store.answer_context())
                launch.reset_mock()
                self.assertEqual(call("POST","continue",json.dumps(dict(request,guidance=True)),revision=revision)[0],204)
                self.assertIsNone(launch.call_args.kwargs["answers"])
                launch.reset_mock()
                local = dict(request,mode="fix")
                self.assertEqual(call("POST","continue",json.dumps(local),revision=revision)[0],204)
                launch.assert_called_once_with(dict(repo=request["repo"],prompt=request["prompt"],answersOnly=False),
                                               answers=self.store.answer_context())
                launch.reset_mock()
                ticket = preview["questions"][0]["ticket"]
                tagged = dict(request,prompt=f"[{ticket}] First?")
                payload = json.dumps(dict(tagged,replyTickets=[ticket]))
                self.assertEqual(call("POST","continue",payload)[0],409)
                self.assertEqual(call("POST","continue",payload,revision=revision)[0],204)
                launch.assert_called_once_with(dict(repo=request["repo"],prompt=tagged["prompt"],answersOnly=True),
                                               answers=self.store.answer_context([ticket]))
                launch.reset_mock()
                with patch.object(Launcher,"open_codex") as codex:
                    for provider in ("unknown",None,["codex"]):
                        self.assertEqual(call("POST","continue",json.dumps(dict(request,provider=provider)),revision=revision)[0],400)
                    codex.assert_not_called()
                    choice = dict(tagged,provider="codex",effort="high",replyTickets=[ticket])
                    self.assertEqual(call("POST","continue",json.dumps(choice),revision=revision)[0],204)
                    codex.assert_called_once_with(dict(repo=request["repo"],prompt=tagged["prompt"],answersOnly=True,effort="high"),
                                                  answers=self.store.answer_context([ticket]))
                    launch.assert_not_called()
                self.assertEqual(len(self.store.shared()),2)
            finally:
                conn.close()
                server.shutdown()
                thread.join()

    def test_refresh_syncs_only_the_bound_pr_and_updates_the_live_checkout(self):
        from desk.app import save
        from desk.launch import Launcher
        self.data.update(version=1,slug="org/project",pr=1)
        first = self.data["rounds"][0]
        first["units"][0]["kind"] = "function"
        self.store.append([self.event])
        history = self.path/"history.json"
        save(history,self.data)
        clean = self.path/"clean"
        def sync():
            save(history,dict(self.data,rounds=[first,dict(first,head="b")]))
            return clean
        refresh = Mock(side_effect=sync)
        with patch("desk.launch.sys.platform","darwin"), patch("builtins.print"), \
                patch.object(Launcher,"copilot_executable",return_value="copilot"), \
                patch("desk.launch.subprocess.Popen") as launch:
            server,url = local_server(self.store,self.data,self.path,sync=refresh)
            origin,route = url.rsplit("/",2)[:2]
            headers = {"Origin":origin,"Content-Type":"application/json"}
            conn = HTTPConnection(*server.server_address,timeout=5)
            def call(path,body=None):
                conn.request("GET" if body is None else "POST",f"/{route}/{path}",body,headers)
                response = conn.getresponse()
                return response.status,response.read()
            with server:
                thread = Thread(target=server.serve_forever)
                thread.start()
                try:
                    headers["X-Review-Revision"] = json.loads(call("snapshot")[1])["revision"]
                    self.assertEqual(call("sync")[0],404)
                    headers["Origin"] = "https://example.invalid"
                    self.assertEqual(call("sync","{}")[0],403)
                    headers["Origin"] = origin
                    self.assertEqual(call("sync",'{"pr":2}')[0],400)
                    refresh.assert_not_called()
                    self.assertEqual(call("sync","{}")[0],204)
                    refresh.assert_called_once_with()
                    revision = json.loads(call("snapshot")[1])["revision"]
                    report = json.loads(call(f"snapshot/{revision}/0")[1])
                    self.assertEqual([r["head"] for r in report["rounds"]],["a","b"])
                    self.assertEqual(json.loads(call("events")[1]),[self.event])
                    repo = json.loads(call("copilot")[1])["repo"]
                    self.assertEqual(repo,str(clean.resolve()))
                    request = json.dumps(dict(repo=repo,prompt="Review the changes",mode="answer"))
                    self.assertEqual(call("continue",request)[0],409)
                    launch.assert_not_called()
                    refresh.side_effect = subprocess.CalledProcessError(1,"gh")
                    self.assertEqual(call("sync","{}")[0],503)
                    self.assertEqual(json.loads(call("snapshot")[1])["revision"],revision)
                    headers["X-Review-Revision"] = revision
                    launch.return_value.poll.return_value = None
                    self.assertEqual(call("continue",request)[0],204)
                    self.assertEqual(launch.call_args.kwargs["cwd"],repo)
                    self.assertEqual(call("sync","{}")[0],409)
                    self.assertEqual(refresh.call_count,2)
                finally:
                    conn.close()
                    server.shutdown()
                    thread.join()

    def test_answer_and_fix_requires_same_origin_current_report_and_pr_target(self):
        from desk.launch import Launcher
        self.data.update(slug="org/project",pr=1)
        with patch("desk.launch.sys.platform","darwin"):
            server,url = local_server(self.store,self.data,self.path)
        origin,route = url.rsplit("/",2)[:2]
        conn = HTTPConnection(*server.server_address,timeout=5)
        headers = {"Origin":origin,"Content-Type":"application/json"}
        def call(path,body=None):
            conn.request("POST" if body is not None else "GET",f"/{route}/{path}",
                         None if body is None else json.dumps(body),headers)
            response = conn.getresponse()
            return response.status,response.read()
        target = dict(slug="org/project",number=1,branch="fix/amount",head="a")
        with server, patch.object(Launcher,"push_target",return_value=target) as check, \
                patch.object(Launcher,"open_copilot") as launch, \
                patch.object(Launcher,"copilot_executable",return_value="copilot"):
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                self.assertTrue(json.loads(call("copilot")[1])["canPush"])
                self.assertEqual(call("push-target",{})[0],409)
                headers["X-Review-Revision"] = json.loads(call("revision")[1])
                headers["Origin"] = "https://example.invalid"
                self.assertEqual(call("push-target",{})[0],403)
                check.assert_not_called()
                headers["Origin"] = origin
                status,body = call("push-target",{})
                self.assertEqual(status,200)
                preview = json.loads(body)
                self.assertEqual(preview["target"],target)
                self.assertIn("HEAD:refs/heads/fix/amount",preview["instructions"])
                self.assertEqual(set(preview),{"target","instructions"})
                self.assertIn("project's documented test runner",preview["instructions"])
                self.assertEqual(json.loads(call("status")[1]),dict(revision=headers["X-Review-Revision"],push=None))
                request = dict(repo=str(self.path.resolve()),pushTarget=target,prompt=preview["instructions"]+"\n\nFix")
                for invalid in (request,dict(request,mode="answer"),dict(request,mode="manual"),
                                dict(request,mode="fix",allowPytest=True),dict(mode="fix",repo=request["repo"],prompt="Fix")):
                    self.assertEqual(call("continue",invalid)[0],400)
                launch.assert_not_called()
                self.assertEqual(call("continue",dict(request,mode="fix"))[0],204)
                headers["X-Review-Revision"] = "stale"
                self.assertEqual(call("continue",dict(request,mode="fix"))[0],409)
                launch.assert_called_once_with(dict(request,answersOnly=False),answers=self.store.answer_context())
            finally:
                conn.close()
                server.shutdown()
                thread.join()

    def test_answers_and_fixes_retire_only_the_matching_question(self):
        from desk.app import save
        note = dict(self.event,type="note",shared=True,value="Why?")
        self.store.append([note])
        first = self.store.shared()[0]["ticket"]
        self.assertEqual(self.store.shared()[0]["ticket"],first)
        path = self.path/"feedback.local.json"
        response = dict(unit="x",time=note["time"],round=0,head="a",answer="Because")
        for result in (response,dict(response,answer="",fixed=True)):
            save(path,dict(scope=self.data["scope"],responses=[result]))
            self.assertEqual(Store(self.path,self.data).shared(),[])
        self.assertEqual(self.store.summary()["shared_notes"],0)
        self.store.append([dict(note,time="2026-12-21T01:02:03.123Z",value="Why now?")])
        self.assertNotEqual(self.store.shared()[0]["ticket"],first)
        self.store.append([dict(note,time="2026-12-21T02:02:03.123Z",value="")])
        self.assertEqual(self.store.shared(),[])

    def test_running_viewer_refreshes_rounds_and_replies(self):
        from desk.app import save
        from desk.storage import LiveReview
        self.data.update(version=1)
        self.data["rounds"][0]["units"][0]["kind"]="function"
        history=self.path/"history.json"
        save(history,self.data)
        live=LiveReview(self.store)
        first=live.load()
        self.store.append([self.event])
        self.assertIs(live.load(),first)
        second=dict(self.data["rounds"][0],head="b")
        save(history,dict(self.data,rounds=[self.data["rounds"][0],second]))
        self.assertNotEqual(first["revision"],live.revision())
        self.assertEqual(len(live.load()["rounds"]),2)
        live.store.append([dict(self.event,round=1,head="b")])
        self.assertEqual(len(live.store.events()),2)
        save(self.path/"feedback.local.json",dict(scope=self.data["scope"],responses=[{"answer":"ok"}]))
        self.assertEqual(live.load()["responses"],[{"answer":"ok"}])
        save(history,dict(self.data,scope="other"))
        with self.assertRaises(ValueError):
            live.load()
        self.assertEqual(len(live.store.rounds),2)

    def test_blank_default_can_be_reopened_without_fake_events(self):
        from desk.app import viewer_data
        r=self.data["rounds"][0]
        r["units"][0]["kind"]="class"
        r["files"]=[dict(lines=[dict(unit="x",op="+",text="  "),dict(unit="x",op="-",text="")])]
        self.assertTrue(viewer_data(self.data)["rounds"][0]["units"][0]["blankOnly"])
        self.assertEqual(self.store.summary()["reviewed"],1)
        self.assertEqual(self.store.events(),[])
        self.store.append([dict(self.event,value=False)])
        self.assertEqual(Store(self.path,self.data).summary()["reviewed"],0)

    def test_keep_nonblank_and_flagged_changes(self):
        from desk.triage import blank_units
        r=self.data["rounds"][0]
        rows=[dict(op="+",unit="x",text="\t")]
        r["files"]=[dict(lines=rows)]
        self.assertEqual(blank_units(r),{"x"})
        r["findings"]=[dict(units=["x"])]
        self.assertFalse(blank_units(r))
        r["findings"]=[]
        rows.append(dict(op="-",unit="x",text="  return x"))
        self.assertFalse(blank_units(r))
        rows.clear()
        self.assertFalse(blank_units(r))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.data = dict(scope="org/project#1", rounds=[dict(head="a",base="0",units=[
            dict(id="x",name="main",path="main.py",stamp="v1",dependencies=[])])])
        self.store = Store(self.path,self.data)
        self.event = dict(id="x",head="a",round=0,type="read",value=True,
                          time="2026-12-20T01:02:03.123Z",stamp="v1",name="main",path="main.py")

    def test_restart_and_duplicate(self):
        self.store.append([self.event,self.event])
        again = Store(self.path,self.data)
        self.assertEqual(again.events(),[self.event])
        self.assertEqual(again.summary()["reviewed"],1)

    def test_note_opt_in_and_revocation(self):
        note = dict(self.event,type="note",value="private")
        self.store.append([note])
        self.assertEqual(self.store.shared(),[])
        self.store.append([dict(note,shared=True,value="visible",time="2026-12-20T01:03:00.000Z")])
        self.assertEqual(self.store.shared()[0]["value"],"visible")
        self.store.append([dict(note,time="2026-12-20T01:04:00.000Z")])
        self.assertEqual(self.store.shared(),[])

    def test_new_round_and_invalid_batch(self):
        self.store.append([self.event])
        old = self.data["rounds"][0]
        self.data["rounds"].append(dict(old,head="b",units=[dict(old["units"][0],stamp="v2")]))
        again = Store(self.path,self.data)
        self.assertEqual(again.summary()["reviewed"],0)
        with self.assertRaises(ValueError):
            again.append([dict(self.event,value=False),dict(self.event,stamp="bad")])
        self.assertEqual(again.events(),[self.event])

    def test_refuse_different_project(self):
        with self.assertRaises(ValueError):
            Store(self.path,dict(self.data,scope="other#1"))
