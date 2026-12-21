import subprocess
import tempfile
import unittest
from pathlib import Path


class RelationsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.git("init", "--quiet")
        self.base = self.git("write-tree")

    def git(self, *args):
        return subprocess.check_output(
            ["git", "-c", "core.autocrlf=false", *args], cwd=self.repo
        ).decode().strip()

    def tree(self, **sources):
        for path, code in sources.items():
            file = self.repo / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(code, encoding="utf-8")
        self.git("add", ".")
        return self.git("write-tree")

    def index(self, head, *symbols):
        from desk.relations import enrich
        units = [dict(id=str(i), path=path, name=name)
                 for i, (path, name) in enumerate(symbols)]
        enrich(str(self.repo), dict(base=self.base, head=head, files=[], units=units))
        return units

    def test_import_aliases_distinguish_duplicate_definitions_and_shadowing(self):
        head = self.tree(**{
            "src/p/m.py": "def run(): return 10\n",
            "src/p/alt.py": "def run(): return 0\n",
            "src/p/app.py": (
                "from .m import run as invoke\nimport p.m as mod\n"
                "def outer(): return invoke() + mod.run()\n"
                "def shadow(invoke): return invoke()\n"
            ),
        })
        run, other, outer, shadow = self.index(
            head, ("src/p/m.py", "run"), ("src/p/alt.py", "run"),
            ("src/p/app.py", "outer"), ("src/p/app.py", "shadow"))
        self.assertEqual(outer["dependencies"], ["0"])
        self.assertEqual(shadow["dependencies"], [])
        self.assertEqual(other["uses"], [])
        self.assertEqual([u["name"] for u in run["uses"] if u["kind"] == "call"],
                         ["outer", "outer"])
        self.assertTrue(all(not u["uncertain"] for u in run["uses"]))

    def test_line_shifts_are_stable_but_changed_callees_and_arguments_reopen(self):
        def capture(n=1, pad="", arg=1, test_arg=1):
            tree = self.tree(**{
                "lib.py": pad + f"def add(x): return x + {n}\n",
                "app.py": pad + "from lib import add\ndef use(): return add(1)\n",
                "caller.py": pad + f"from app import use\nuse({arg})\n",
                "tests/test_app.py": f"from app import use\nuse({test_arg})\n",
            })
            return self.index(tree, ("app.py", "use"))[0]
        original = capture()
        shifted = capture(pad="\n# moved\n", test_arg=2)
        self.assertEqual(original["context"], shifted["context"])
        ref, = shifted["refs"]
        self.assertEqual((ref["line"], ref["target"]), (3, None))
        self.assertIn("return x + 1", ref["code"])
        self.assertNotEqual(original["context"], capture(n=2)["context"])
        self.assertNotEqual(original["context"], capture(arg=2)["context"])

    def test_only_resolved_method_is_a_dependency(self):
        head = self.tree(**{"x.py": (
            "class A:\n    def run(self): pass\n"
            "    def own(self): self.run()\n"
            "class B:\n    def run(self): pass\n"
            "def unknown(obj): obj.run()\n"
        )})
        a, b, own, unknown = self.index(
            head, *(("x.py", name) for name in ("A.run", "B.run", "A.own", "unknown")))
        self.assertEqual(own["dependencies"], [a["id"]])
        self.assertFalse(unknown["dependencies"])
        self.assertEqual({r["target"] for r in unknown["refs"]}, {a["id"], b["id"]})
        self.assertTrue(all(r["uncertain"] for r in unknown["refs"]))

    def test_retains_old_callers_and_ignores_invalid_python(self):
        self.base = self.tree(**{"x.py": "def old(): pass\ndef use(): old()\n"})
        head = self.tree(**{"x.py": "def use(): pass\n", "bad.py": "if !"})
        old, use = self.index(head, ("x.py", "old"), ("x.py", "use"))
        caller, = old["uses"]
        self.assertEqual((caller["side"], caller["name"], caller["line"]),
                         ("base", "use", 2))
        self.assertEqual(use["refs"][0]["side"], "base")

    def test_constructor_context_excludes_unrelated_method_bodies(self):
        def capture(initial=1, other=2):
            tree = self.tree(**{"x.py": (
                "class C:\n"
                f"    def __init__(self): self.n = {initial}\n"
                f"    def unrelated(self): return {other}\n"
                "def make(): return C()\n"
            )})
            return self.index(tree, ("x.py", "make"))[0]["context"]
        self.assertEqual(capture(), capture(other=3))
        self.assertNotEqual(capture(), capture(initial=2))

    def test_alias_unit_and_consumed_constants_link_to_the_actual_definition(self):
        def capture(value):
            tree = self.tree(**{
                "settings.py": f"SCALE = {value}\n",
                "app.py": "from settings import SCALE as factor\ndef compute(x): return x * factor\n",
            })
            return self.index(tree, ("settings.py", "SCALE"), ("app.py", "factor"),
                              ("app.py", "compute"))
        scale, alias, compute = capture(2)
        self.assertEqual(alias["dependencies"], [scale["id"]])
        self.assertEqual(compute["dependencies"], [scale["id"]])
        self.assertNotEqual(compute["context"], capture(3)[2]["context"])

    def test_same_file_alternatives_preserve_separate_evidence(self):
        tree = self.tree(**{"x.py": (
            "if option:\n    def run(): return 1\n"
            "else:\n    def run(): return 2\n"
            "def use(): return run()\n"
        )})
        first, second, use = self.index(
            tree, ("x.py", "run"), ("x.py", "run #1"), ("x.py", "use"))
        self.assertEqual([(r["target"], r["line"]) for r in use["refs"]],
                         [(first["id"], 2), (second["id"], 4)])
        self.assertTrue(all(r["uncertain"] for r in use["refs"]))
        self.assertEqual(use["dependencies"], [])
