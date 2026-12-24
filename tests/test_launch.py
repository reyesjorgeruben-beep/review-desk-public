import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import ANY, patch
from desk import launch, macos
from desk.extract import git


class FinderTests(unittest.TestCase):
    @patch("desk.macos.shutil.which",return_value="/mock/gh")
    def test_pasted_link_rejects_a_review_from_another_repository(self, which):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp).resolve()):
            out,_ = macos.pr_options("org/project","42")
            out.mkdir(parents=True)
            (out/"history.json").write_text(json.dumps(dict(slug="other/project",pr=42)))
            with self.assertRaisesRegex(ValueError,"different PR"):
                macos.pr_options("org/project","42")

    def test_pasted_pr_links(self):
        url = "https://github.com/org/sample.project/pull/42"
        for suffix in ("","/","/files#diff-abc","/changes?view=split","/commits/abc","?q=1#comment"):
            self.assertEqual(macos.parse_pr(f" {url}{suffix}\n"),("org/sample.project","42"))
        for invalid in ("42",url+" extra",url+";cmd",url.replace("github.com","othergithub.com"),
                        url.replace("sample.project",".."),url.replace("42","0"),url+"/unknown"):
            with self.assertRaises(ValueError):
                macos.parse_pr(invalid)

    @patch("desk.macos.storage.run")
    @patch("desk.macos.shutil.which",return_value="/mock/gh")
    def test_direct_pr_opens_exact_head_and_preserves_local_work(self, which, serve):
        from desk.storage import Store, record_answers
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp).resolve()):
            source = Path(tmp).resolve()/"source"
            source.mkdir()
            git(source,"init","--quiet")
            def commit(text,parent=None):
                blob = git(source,"hash-object","-w","--stdin",data=text).strip()
                tree = git(source,"mktree",data=b"100644 blob "+blob+b"\tfile.txt\n").strip().decode()
                args = ["-p",parent] if parent else []
                return git(source,"-c","user.name=Test","-c","user.email=test@example.invalid",
                           "commit-tree",tree,*args,"-m","sample").strip().decode()
            base = commit(b"base")
            first = commit(b"first",base)
            second = commit(b"second",first)
            info = dict(base={"sha":base},head={"sha":first},title="Sample PR")
            def local_git(repo,*args,**kwargs):
                if args[0]=="fetch":
                    self.assertEqual(args[-2],"https://github.com/org/project.git")
                    args = (*args[:-2],str(source),args[-1])
                return git(repo,*args,**kwargs)
            def fake_output(cmd,**kwargs):
                if cmd[:2]==["/usr/bin/osascript","-e"]:
                    self.assertEqual(len(cmd),3)
                    return f"\nPR URL\n{link}\n"
                self.assertEqual(cmd,["gh","api","repos/org/project/pulls/42"])
                return json.dumps(info).encode()
            with patch("desk.extract.git",side_effect=local_git), \
                    patch("desk.macos.subprocess.check_output",side_effect=fake_output), \
                    patch("desk.app.github",return_value=[]) as comments, patch("builtins.print"):
                link = "https://github.com/org/project/pull/42"
                macos.main()
                repo = serve.call_args.kwargs["repo"]
                out = serve.call_args.args[0]
                self.assertFalse(out.is_relative_to(repo))
                self.assertEqual(git(repo,"rev-parse","HEAD").strip().decode(),first)
                self.assertEqual((repo/"file.txt").read_bytes(),b"first")
                history = out/"history.json"
                store = Store(out,json.loads(history.read_text()))
                u = store.rounds[0]["units"][0]
                question = dict(id=u["id"],name=u["name"],path=u["path"],stamp=u["stamp"],round=0,
                                head=first,type="note",shared=True,value="Why?",time="2026-12-20T01:00:00Z")
                store.append([question])
                ticket = store.shared()[0]["ticket"]
                record_answers(out,first,[(ticket,"Because.")])
                link = "https://github.com/Org/Project/pull/42/files#diff-abc"
                macos.main()
                serve.assert_called_with(out,"serve",launch=True,repo=repo,sync=ANY)
                sync = serve.call_args.kwargs["sync"]
                comments.return_value = [dict(id=7,body="Same head comment",path="file.txt")]
                self.assertEqual(sync(),repo)
                reopened = Store(out,json.loads(history.read_text()))
                self.assertEqual(reopened.summary()["rounds"],2)
                self.assertEqual(reopened.answers()[0]["ticket"],ticket)
                self.assertEqual(len(reopened.rounds),1)
                self.assertEqual(reopened.rounds[0]["comments"][0]["body"],"Same head comment")
                followup = dict(question,value="What about this?",time="2026-12-20T01:02:00Z")
                store.append([followup])
                info["head"]["sha"] = second
                comments.return_value = [dict(id=7,body="New GitHub comment",path="file.txt")]
                (repo/"file.txt").write_bytes(b"local work")
                clean = sync()
                self.assertEqual((repo/"file.txt").read_bytes(),b"local work")
                self.assertEqual(git(repo,"rev-parse","HEAD").strip().decode(),first)
                self.assertEqual(clean,repo.with_name(repo.name+"-clean"))
                self.assertEqual(git(clean,"rev-parse","HEAD").decode().strip(),second)
                self.assertEqual(git(repo,"rev-parse","refs/review-desk/head").decode().strip(),first)
                updated = Store(out,json.loads(history.read_text()))
                self.assertEqual(updated.rounds[-1]["head"],second)
                self.assertEqual(updated.rounds[-1]["comments"][0]["body"],"New GitHub comment")
                self.assertEqual(updated.events("note"),[question,followup])
                self.assertEqual(updated.answers()[0]["ticket"],ticket)
                self.assertEqual(updated.shared()[0]["value"],followup["value"])
                third = commit(b"third",second)
                info["head"]["sha"] = third
                macos.main()
                serve.assert_called_with(out,"serve",launch=True,repo=clean,sync=ANY)
                self.assertEqual((clean/"file.txt").read_bytes(),b"third")
                self.assertEqual((repo/"file.txt").read_bytes(),b"local work")
                git(clean,"checkout","-b","feature")
                macos.main()
                serve.assert_called_with(out,"serve",launch=True,repo=clean,sync=ANY)
                fourth = commit(b"fourth",third)
                info["head"]["sha"] = fourth
                macos.main()
                alternate = serve.call_args.kwargs["repo"]
                self.assertNotIn(alternate,(None,repo,clean))
                self.assertEqual((alternate/"file.txt").read_bytes(),b"fourth")
                self.assertEqual(git(clean,"branch","--show-current").strip(),b"feature")
                self.assertEqual((clean/"file.txt").read_bytes(),b"third")
                (clean/"file.txt").write_bytes(b"other work")
                macos.main()
                serve.assert_called_with(out,"serve",launch=True,repo=alternate,sync=ANY)
                self.assertEqual((clean/"file.txt").read_bytes(),b"other work")
                (repo/"file.txt").write_bytes(b"first")
                macos.main()
                serve.assert_called_with(out,"serve",launch=True,repo=repo,sync=ANY)
                self.assertEqual((repo/"file.txt").read_bytes(),b"fourth")
                self.assertEqual(git(repo,"rev-parse","--abbrev-ref","HEAD").strip(),b"HEAD")
                rounds = json.loads((out/"history.json").read_text())["rounds"]
                self.assertEqual([r["head"] for r in rounds],[first,second,third,fourth])
                git(repo,"checkout","-b","my-work")
                macos.main()
                self.assertEqual(git(repo,"branch","--show-current").strip(),b"my-work")

    @patch("desk.macos.storage.run")
    @patch("desk.macos.app.main")
    @patch("desk.macos.subprocess.check_output",return_value="\n")
    def test_cancel_does_not_generate_or_serve(self, dialog, generate, serve):
        macos.main()
        generate.assert_not_called()
        serve.assert_not_called()

    def test_local_review_reuses_folder_and_serves_the_selected_checkout(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp)):
            repo = Path(tmp).resolve()/"sample checkout"
            (repo/".git").mkdir(parents=True)
            with patch("desk.macos.subprocess.check_output",return_value=f"{repo}/\nLocal\n\n"), \
                    patch("desk.macos.git",return_value=b"feature\n"), \
                    patch("desk.macos.app.main") as generate, patch("desk.macos.storage.run") as serve:
                macos.main()
                out,args = macos.review_options(repo,"Local","origin/main")
                self.assertEqual(out.parent,Path(tmp)/".reviews")
                self.assertNotEqual(out,macos.review_options(repo,"Local","other")[0])
                generate.assert_called_once_with(["--repo",str(repo),"--out",str(out),
                                                  "--base","origin/main","--head","HEAD"])
                serve.assert_called_once_with(out,"serve",launch=True,repo=repo,sync=None)

    @patch("desk.macos.shutil.which",return_value="/test/gh")
    @patch("desk.macos.app.github_origin",return_value="org/project")
    def test_pr_sync_requires_explicit_mode_and_matching_origin(self, origin, which):
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path,"home",return_value=Path(tmp)):
            repo = Path(tmp).resolve()/"checkout"
            (repo/".git").mkdir(parents=True)
            by_number = macos.review_options(repo,"GitHub PR","42")
            self.assertEqual(by_number,macos.review_options(repo,"GitHub PR","https://github.com/org/project/pull/42"))
            self.assertEqual(by_number[1],["--github","org/project","--pr","42","--sync"])
            for value in ("0","42 --sync","https://github.com/other/project/pull/42"):
                with self.assertRaises(ValueError):
                    macos.review_options(repo,"GitHub PR",value)


class CopilotTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve() / "test ' checkout"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        with patch("desk.launch.sys.platform", "darwin"):
            self.launcher = launch.Launcher(dict(slug="org/project", pr=42), folder.name, self.repo)
        self.request = {"repo":str(self.repo), "prompt":"--allow-all\n'$(echo test)' & <tag> ü  "}

    def setup_push(self):
        git(self.repo,"remote","add","origin","https://github.com/org/project.git")
        git(self.repo,"-c","user.name=Test","-c","user.email=test@example.invalid",
            "commit","--quiet","--allow-empty","-m","fixture")
        git(self.repo,"checkout","--detach","--quiet")
        sha = git(self.repo,"rev-parse","HEAD").decode().strip()
        report = dict(slug="org/project",pr=42,rounds=[dict(head=sha)])
        (Path(self.launcher.out)/"history.json").write_text(json.dumps(report))
        repo = dict(full_name="org/project",default_branch="main")
        return dict(state="open",head=dict(sha=sha,ref="fix/amount",repo=repo),base=dict(ref="main",repo=repo))

    def test_auto_push_checks_detached_pr_and_sends_only_confirmed_text(self):
        info = self.setup_push()
        with patch("desk.launch.subprocess.check_output",return_value=json.dumps(info)) as gh:
            target = self.launcher.push_target()
            gh.assert_called_once_with(["gh","api","--hostname","github.com","repos/org/project/pulls/42"],timeout=30)
        self.assertEqual(target,dict(slug="org/project",number=42,branch="fix/amount",head=info["head"]["sha"]))
        prompt = launch.push_instructions(target)+"\n\n"+self.request["prompt"]
        self.assertIn("git push origin HEAD:refs/heads/fix/amount",prompt)
        request = dict(self.request,pushTarget=target,prompt=prompt)
        with patch.object(self.launcher,"copilot_executable",return_value="/bin/copilot"), \
                patch.object(self.launcher,"push_target",return_value=target) as check, \
                patch("desk.launch.threading.Thread") as worker, \
                patch("desk.launch.subprocess.Popen") as spawn:
            for invalid in (dict(request,pushTarget=dict(target,branch="other")),
                            dict(request,pushTarget=dict(target,head="stale")),
                            dict(request,prompt="no confirmation"),dict(request,answersOnly=True)):
                with self.assertRaises(ValueError):
                    self.launcher.open_copilot(invalid)
            spawn.assert_not_called()
            check.reset_mock()
            self.launcher.open_copilot(request)
            check.assert_called_once_with()
            model,effort = launch.MODELS["astra"]
            spawn.assert_called_once_with(["/bin/copilot","--model",model,"--reasoning-effort",effort,
                                           "--interactive="+prompt],cwd=str(self.repo))
        self.assertEqual(self.launcher.push_status["state"],"running")
        spawn.return_value.wait.return_value = 0
        with patch("builtins.print"):
            worker.call_args.kwargs["target"](*worker.call_args.kwargs["args"])
        self.assertEqual(self.launcher.push_status["state"],"failed")
        self.assertIn("No new commit",self.launcher.push_status["message"])

    def test_fix_does_not_accept_hidden_test_or_staging_grants(self):
        target = dict(slug="org/project",number=42,branch="fix/amount",head="a")
        prompt = launch.push_instructions(target)+"\n\nFix it"
        self.assertIn("Ask before using staging",prompt)
        request = dict(self.request,prompt=prompt,pushTarget=target)
        with patch("desk.launch.subprocess.Popen") as spawn:
            for invalid in (dict(request,allowPytest=True),dict(request,allowStaging=True)):
                with self.assertRaises(ValueError):
                    self.launcher.open_copilot(invalid)
            spawn.assert_not_called()

    def test_auto_push_requires_a_clean_checkout_and_new_commit_on_confirmed_pr_branch(self):
        info = self.setup_push()
        with patch("desk.launch.subprocess.check_output",return_value=json.dumps(info)):
            target = self.launcher.push_target()
        source = self.repo/"main.py"
        source.write_text("x = 1\n")
        with self.assertRaisesRegex(ValueError,"uncommitted"):
            self.launcher.verify_push(target)
        git(self.repo,"add","main.py")
        git(self.repo,"-c","user.name=Test","-c","user.email=test@example.invalid","commit","-qm","local")
        sha = git(self.repo,"rev-parse","HEAD").decode().strip()
        for head in (info["head"],dict(info["head"],sha=sha,ref="other")):
            with patch("desk.launch.subprocess.check_output",return_value=json.dumps(dict(info,head=head))), \
                    self.assertRaises(ValueError):
                self.launcher.verify_push(target)
        with patch("desk.launch.subprocess.check_output",side_effect=subprocess.TimeoutExpired("gh",30)), \
                self.assertRaisesRegex(ValueError,"Cannot verify"):
            self.launcher.verify_push(target)
        info["head"]["sha"] = sha
        with patch("desk.launch.subprocess.check_output",return_value=json.dumps(info)):
            self.assertEqual(self.launcher.verify_push(target),sha)

    def test_auto_push_rejects_stale_closed_fork_or_unsafe_destinations(self):
        info = self.setup_push()
        head = info["head"]
        for change in (dict(state="closed"),dict(head=dict(head,sha="moved")),
                       dict(head=dict(head,repo={"full_name":"other/fork"})),
                       dict(head=dict(head,ref="main")),dict(head=dict(head,ref="fix;other"))):
            with self.subTest(change=change), \
                    patch("desk.launch.subprocess.check_output",return_value=json.dumps(dict(info,**change))), \
                    self.assertRaises(ValueError):
                self.launcher.push_target()
        with patch("desk.launch.subprocess.check_output",return_value=json.dumps(info)):
            git(self.repo,"checkout","-b","unrelated")
            with self.assertRaisesRegex(ValueError,"PR branch"):
                self.launcher.push_target()
            git(self.repo,"checkout","-b",head["ref"])
            self.assertEqual(self.launcher.push_target()["branch"],head["ref"])
        with patch("desk.launch.subprocess.check_output") as gh:
            git(self.repo,"remote","set-url","--push","origin","git@github.com:other/repo.git")
            with self.assertRaisesRegex(ValueError,"push destination"):
                self.launcher.push_target()
            (self.repo/"notes.txt").write_text("local work")
            with self.assertRaisesRegex(ValueError,"clean checkout"):
                self.launcher.push_target()
            gh.assert_not_called()

    @patch("desk.launch.sys.stdout.isatty", return_value=True)
    @patch("desk.launch.sys.stdin.isatty", return_value=True)
    @patch("desk.launch.shutil.which", return_value="/test path/copilot")
    def test_only_edited_text_in_confirmed_checkout(self, which, stdin, stdout):
        self.assertIsNone(self.launcher.prompt)
        with patch("desk.extract.git"), patch("desk.launch.subprocess.Popen") as spawn:
            spawn.return_value.poll.return_value = None
            self.launcher.open_copilot(self.request)
            with self.assertRaisesRegex(ValueError, "already running.* /exit"):
                self.launcher.open_copilot(self.request)
            model, effort = launch.MODELS["astra"]
            spawn.assert_called_once_with([str(Path(which.return_value).absolute()), "--model", model, "--reasoning-effort", effort,
                                           "--interactive="+self.request["prompt"]], cwd=str(self.repo))
            which.assert_called_once_with("copilot")

    @patch.dict(launch.MODELS, {"astra":("test-astra","high")})
    def test_answers_only_limits_astra_to_file_inspection_for_one_launch(self):
        with patch.object(self.launcher, "copilot_executable", return_value="/bin/copilot"), \
                patch("desk.launch.subprocess.Popen") as spawn:
            spawn.return_value.poll.return_value = 0
            self.launcher.open_copilot(dict(self.request, answersOnly=True))
            args = spawn.call_args.args[0]
            self.assertEqual(args[1:5], ["--model", "test-astra", "--reasoning-effort", "high"])
            self.assertEqual(args[5:-1], ["--available-tools", "view", "grep", "glob",
                                          "--deny-tool=shell", "--deny-tool=write"])
            self.assertEqual(args[-1], "--prompt="+self.request["prompt"])
            self.launcher.open_copilot(self.request)
            self.assertEqual(spawn.call_args.args[0], [*args[:5], "--interactive="+self.request["prompt"]])

    def test_missing_checkout_or_cli_never_falls_back_to_another_agent(self):
        with patch("desk.launch.shutil.which", return_value=None) as which:
            with self.assertRaisesRegex(ValueError, "PATH"):
                self.launcher.open_copilot(self.request)
            which.assert_called_once_with("copilot")
            which.reset_mock()
            with self.assertRaisesRegex(ValueError, "Codex CLI .*PATH"):
                self.launcher.open_codex(self.request)
            which.assert_called_once_with("codex")
            for repo in ("", str(self.repo.parent), str(self.repo/"absent")):
                with patch.object(self.launcher, "repo", repo), self.assertRaisesRegex(ValueError, "checkout"):
                    self.launcher.copilot_executable()

    def test_cli_effort_and_codex_sandbox_are_bound_to_each_request(self):
        import tomllib
        with patch.object(self.launcher,"terminal_executable",return_value="/test path/cli"), \
                patch("desk.launch.subprocess.Popen") as spawn:
            spawn.return_value.poll.return_value = 0
            for send in (self.launcher.open_copilot,self.launcher.open_codex):
                for value in (None,"high -c other=true",["low"]):
                    with self.assertRaisesRegex(ValueError,"effort"):
                        send(dict(self.request,effort=value))
            spawn.assert_not_called()
            self.launcher.open_copilot(dict(self.request,effort="low",answersOnly=True))
            self.assertEqual(spawn.call_args.args[0][3:5],["--reasoning-effort","low"])
            request = dict(self.request,effort="high",answersOnly=True)
            self.launcher.open_codex(request)
            args = spawn.call_args.args[0]
            self.assertEqual(args,["/test path/cli","--sandbox","read-only","--ask-for-approval","on-request",
                                   "-c","model_reasoning_effort=high","--",self.request["prompt"]])
            self.assertEqual(spawn.call_args.kwargs,{"cwd":str(self.repo)})
            context = dict(scope='ü"\\repo',head="a",round=0,notes={"selected":3})
            self.launcher.open_codex(dict(self.request,prompt="[selected] Why?"),answers=context)
            args = spawn.call_args.args[0]
            self.assertEqual(args[1:5],["--sandbox","workspace-write","--ask-for-approval","on-request"])
            server = tomllib.loads(args[-3])["mcp_servers"]["reviewdesk"]
            self.assertEqual(json.loads(server["args"][-1]),dict(context,author="Codex"))
            self.assertEqual(args[-2:],["--","[selected] Why?"])

    def test_reject_unconfirmed_destination_and_invalid_input_before_launch(self):
        with patch("desk.launch.subprocess.Popen") as spawn:
            for request in (None, {}, dict(self.request, repo="."), dict(self.request, args=["--allow-all"]),
                            dict(self.request, autoAllow=True), dict(self.request,pushTarget=True),
                            *(dict(self.request, answersOnly=value) for value in ("true", 1, None, ["shell"])),
                            *(dict(self.request, prompt=value) for value in ("  ", None, "\0", "ü"*32001))):
                with self.assertRaises(ValueError):
                    self.launcher.open_copilot(request)
            spawn.assert_not_called()


class LaunchTests(unittest.TestCase):
    def test_routes(self):
        def route(*texts):
            return launch.route([{"body":t,"path":str(i)} for i,t in enumerate(texts)])
        self.assertEqual(route(),(None,False))
        self.assertEqual(route("Why is this needed?", "Fix typo in docs"),("luna",False))
        self.assertEqual(route("Can you fix this bug?"),("sol",False))
        self.assertEqual(route("Refactor the architecture", "Why this?"),("astra",False))
        self.assertEqual(route("Refactor the architecture","Why this?","What is x?","Explain y"),("astra",True))
        self.assertEqual(route("Refactor the architecture",*["Why this?"]*4),("astra",False))

    @patch("desk.launch.preflight",return_value=(None,False))
    @patch("desk.launch.subprocess.run")
    def test_empty_queue(self,run,scan):
        with patch("builtins.input",return_value="auto push intelligent"),patch("builtins.print"):
            launch.confirm("codex","draft","out","repo")
        run.assert_not_called()

    @patch("desk.launch.preflight",return_value=("astra",True))
    @patch("builtins.print", lambda *args: None)
    @patch("desk.launch.subprocess.run")
    def test_intelligent(self, run, scan):
        import tomllib
        roles = []
        def capture(args,**kwargs):
            setting = next(s for s in args if s.startswith("agents.review_questions.config_file="))
            path = tomllib.loads(setting)["agents"]["review_questions"]["config_file"]
            roles.append(tomllib.loads(launch.Path(path).read_text(encoding="utf8")))
            return launch.subprocess.CompletedProcess(args,0)
        run.side_effect = capture
        for action in ("", "auto", "push", "auto push"):
            with patch("builtins.input",return_value=(action+" intelligent").strip()):
                launch.confirm("codex.exe","draft","out","repo")
            args = run.call_args.args[0]
            self.assertEqual(args[args.index("--model")+1],launch.MODELS["astra"][0])
            self.assertIn("model_reasoning_effort="+launch.MODELS["astra"][1],args)
            role = roles[-1]
            self.assertEqual((role["model"],role["model_reasoning_effort"]),launch.MODELS["luna"])
            self.assertEqual(role["sandbox_mode"],"read-only")
            self.assertIn("review_questions",args[-1])
            self.assertEqual("Commit and push" in args[-1],"push" in action)
            self.assertEqual("--approve-for-me" in args,"auto" in action)

    @patch("builtins.print", lambda *args: None)
    @patch("desk.launch.subprocess.run")
    def test_model_choice_is_scoped_to_this_run(self, run):
        run.return_value.returncode = 0
        for label,(model,effort) in launch.MODELS.items():
            for action in ("", "auto", "push", "auto push"):
                with patch("builtins.input", return_value=(action+" "+label).strip()):
                    launch.confirm("codex.exe","draft","out","repo")
                argv = run.call_args.args[0]
                self.assertEqual(argv[argv.index("--model")+1],model)
                self.assertIn("model_reasoning_effort="+effort,argv)
                self.assertEqual("--approve-for-me" in argv, "auto" in action)
                self.assertEqual("Commit and push" in argv[-1],"push" in action)
        run.reset_mock()
        with patch("builtins.input", return_value="auto push unknown"):
            launch.confirm("codex.exe","draft","out","repo")
        run.assert_not_called()

    @patch.dict(launch.MODELS,{"luna":("test-small","medium"),"astra":("test-large","high")})
    def test_reconfigured_models(self):
        self.test_intelligent()

    def test_only_valid_pr_identifiers(self):
        data = dict(slug="org/project", pr=42, title="PRIVATE", comments=["PRIVATE"])
        draft = launch.draft(data, "review folder", "target")
        self.assertIn("org/project/pull/42", draft)
        self.assertIn("review folder", draft)
        self.assertNotIn("PRIVATE", draft)
        for slug in ["bad", "x/y\nrun", "x/y & cmd", "../repo"]:
            self.assertIsNone(launch.draft(dict(data, slug=slug), "out"))

    @patch("builtins.print", lambda *args: None)
    @patch("desk.launch.subprocess.run")
    def test_explicit_choice(self, run):
        for choice in ["cancel", "yes", "", "push", "auto", "auto push"]:
            run.reset_mock()
            with patch("builtins.input", return_value=choice):
                launch.confirm("codex.exe", "draft", "out", "my checkout")
            if choice in ("cancel", "yes"):
                run.assert_not_called()
            else:
                argv = run.call_args.args[0]
                mode = ["--approve-for-me"] if choice.startswith("auto") else ["--sandbox", "workspace-write"]
                self.assertEqual(argv[1:-1], mode + ["--add-dir", "out", "--add-dir", "my checkout"])
                self.assertEqual("Commit and push" in argv[-1], choice in ("push", "auto push"))
                self.assertEqual("Do not push" in argv[-1], choice in ("", "auto"))
                self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", argv)

    @unittest.skipUnless(launch.os.name == "nt", "Windows console")
    @patch("desk.launch.shutil.which", return_value="codex.exe")
    @patch("desk.launch.subprocess.Popen")
    def test_one_fixed_console(self, spawn, which):
        launcher = launch.Launcher(dict(slug="org/repo", pr=42), "my review")
        spawn.return_value.poll.return_value = None
        self.assertEqual(launcher.open(), 204)
        self.assertEqual(launcher.open(), 409)
        spawn.assert_called_once()
        args, kwargs = spawn.call_args
        self.assertEqual(args[0][1], "-I")
        self.assertIn("org/repo/pull/42", args[0][4])
        self.assertEqual(kwargs["creationflags"], launch.subprocess.CREATE_NEW_CONSOLE)
        self.assertFalse(kwargs.get("shell"))
