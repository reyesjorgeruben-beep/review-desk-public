import unittest
from unittest.mock import patch
from desk import launch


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
