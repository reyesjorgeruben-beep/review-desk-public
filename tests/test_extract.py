import subprocess
import tempfile
import unittest
from pathlib import Path

from desk.extract import extract


class ExtractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        area = tempfile.TemporaryDirectory()
        cls.addClassCleanup(area.cleanup)
        root = Path(area.name)
        cls.repo = str(root)

        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "user.name=Reviewer", "-c", "user.email=test@example.org",
                 "-c", "commit.gpgSign=false", "-c", "core.autocrlf=false",
                 "-c", "core.filemode=false", *args],
                cwd=root, text=True,
            ).strip()

        def save():
            git("add", "-A")
            git("commit", "-qm", "snapshot")
            return git("rev-parse", "HEAD")

        git("init", "-q")
        code = root / "example.py"
        code.write_text("class A:\n    def gone(self):\n        return 0\n", encoding="utf8")
        (root / "old file.txt").write_bytes(b"identical\n")
        (root / "guide.md").write_bytes(b"old\n")
        (root / "mode.txt").write_bytes(b"same\n")
        (root / "ending.txt").write_bytes(b"same")
        models = root / "models.py"
        models.write_text("class Existing:\n    old: int\n", encoding="utf8")

        def settings(testing, production, prefix=""):
            # The second fixture deliberately repeats the entire three-line
            # context around the edit, hiding the section from a normal diff.
            for name, padding in [("settings.ini", ""), ("repeated.ini", "x\ny\nz\n")]:
                text = prefix + "".join(
                    f"[{section}]\n{padding}enabled={value}\na\nb\nc\nd\n"
                    for section, value in [("testing", testing), ("production", production)]
                )
                (root / name).write_bytes(text.encode())

        settings("false", "false")
        cls.base = save()
        settings("true", "false")
        (root / "old file.txt").rename(root / "new file.txt")
        (root / "guide.md").write_bytes(b"<script>alert(1)</script>")
        git("update-index", "--chmod=+x", "mode.txt")
        (root / "ending.txt").write_bytes(b"same\n")
        (root / "space.py").write_bytes(b"import a\n\nimport b\n")
        (root / "duplicate.py").write_bytes(b"def f(): pass\ndef f(): return 1\n")
        (root / "bad.py").write_bytes(b"def (\n")
        (root / "image.bin").write_bytes(b"\x00\xff")
        (root / "empty").touch()
        source = (
            "from pkg import thing as alias\n"
            "LIMIT = 2\n"
            "class A:\n"
            "    label: str = 'a'\n"
            "    @decorator\n"
            "    async def work(self):\n"
            "        self.value = 42\n"
            "        def nested():\n"
            "            return 7\n"
            "        return nested()\n"
        )
        code.write_text(source, encoding="utf8")
        models.write_text(
            "class Existing:\n    new: str\n"
            "@register\n"
            "class Record(TypedDict):\n"
            '    """Fields in a record."""\n\n'
            "    title: str\n    count: int\n    enabled: bool\n"
            "    class Details:\n        LIMIT = 2\n"
            "    def update(self):\n        self.value = 1\n        cls.flag = True\n",
            encoding="utf8",
        )
        cls.head = save()
        code.write_text("# offset\n" + source.replace("return 7", "return 8"), encoding="utf8")
        settings("false", "true")
        cls.later = save()
        settings("false", "false", "# unrelated line\n")
        cls.shifted_base = save()
        settings("true", "false", "# unrelated line\n")
        cls.shifted_head = save()
        code.write_text("not committed", encoding="utf8")
        cls.snapshot = extract(cls.repo, cls.base, cls.head)

    def test_viewer_groups_class_declarations_without_reassigning_lines(self):
        from desk.app import viewer_data
        view = viewer_data({"rounds": [self.snapshot]})["rounds"][0]
        units = {u["id"]: u for u in view["units"] if u["path"] == "models.py"}
        self.assertEqual({u["name"]: u.get("declaration") for u in units.values()}, {
            "Existing.old": "Existing", "Existing.new": "Existing",
            "Record": "Record", "Record.title": "Record", "Record.count": "Record",
            "Record.enabled": "Record", "Record.Details": "Record.Details",
            "Record.Details.LIMIT": "Record.Details", "Record.update": None,
            "Record.value": None, "Record.flag": None,
        })
        lines = next(f["lines"] for f in view["files"] if f["path"] == "models.py")
        owners = [units[l["unit"]]["name"] for l in lines if l["op"] == "+"]
        self.assertEqual(owners[1:8], ["Record"] * 4 + ["Record.title", "Record.count", "Record.enabled"])
        self.assertFalse(any("declaration" in u for u in self.snapshot["units"]))

    def test_ownership_matches_both_git_sides(self):
        owners = {u["id"]: u for u in self.snapshot["units"]}
        self.assertEqual(len(owners), len(self.snapshot["units"]))
        for file in self.snapshot["files"]:
            for op, key in [("+", "added"), ("-", "deleted")]:
                lines = [line for line in file["lines"] if line["op"] == op]
                self.assertEqual(len(lines), file[key])
                for line in lines:
                    self.assertEqual(owners[line["unit"]]["path"], file["path"])
        example = next(f for f in self.snapshot["files"] if f["path"] == "example.py")
        self.assertEqual((example["added"], example["deleted"]), (9, 2))
        pairs = {(l["old"], l["new"]): owners[l["unit"]]["name"]
                 for l in example["lines"] if l["op"] in ("-", "+")}
        self.assertEqual(pairs[(2, None)], "A.gone")
        self.assertEqual(pairs[(None, 5)], "A.work")
        self.assertEqual(pairs[(None, 7)], "A.value")
        self.assertEqual(pairs[(None, 9)], "A.work.nested")
        self.assertEqual(pairs[(None, 4)], "A.label")
        self.assertEqual(pairs[(None, 1)], "alias")
        self.assertEqual(pairs[(None, 2)], "LIMIT")
        old = next(u for u in owners.values() if u["name"] == "A.gone")
        self.assertEqual((old["change"], old["after"]), ("removed", ""))
        self.assertIn("return 0", old["before"])

    def test_non_code_rename_and_binary_are_visible(self):
        units = {u["path"]: u for u in self.snapshot["units"]}
        self.assertIn("<script>", units["guide.md"]["after"])
        self.assertEqual(units["bad.py"]["kind"], "hunk")
        self.assertEqual(units["new file.txt"]["change"], "maintenance")
        self.assertIn("old file.txt", units["new file.txt"]["before"])
        for path in ["image.bin", "new file.txt", "empty"]:
            self.assertEqual(units[path]["kind"], "metadata")

    def test_line_shifts_and_nested_body_edits_have_separate_identities(self):
        later = extract(self.repo, self.base, self.later)
        old = {u["name"]: u for u in self.snapshot["units"]}
        new = {u["name"]: u for u in later["units"]}
        for name in ["A.work", "A.work.nested"]:
            self.assertEqual(old[name]["id"], new[name]["id"])
            self.assertEqual(old[name]["start"] + 1, new[name]["start"])
        self.assertEqual(old["A.work"]["fingerprint"], new["A.work"]["fingerprint"])
        self.assertNotEqual(old["A.work.nested"]["fingerprint"], new["A.work.nested"]["fingerprint"])
        self.assertIn("return 7", old["A.work"]["after"])

    def test_text_review_is_bound_to_context_even_when_nearby_lines_repeat(self):
        def inventory(snapshot):
            return {u["path"]: u for u in snapshot["units"] if u["path"].endswith(".ini")}

        first = inventory(self.snapshot)
        moved = inventory(extract(self.repo, self.base, self.later))
        for path in ("settings.ini", "repeated.ini"):
            with self.subTest(path=path):
                self.assertEqual(first[path]["before"], moved[path]["before"])
                self.assertEqual(first[path]["after"], moved[path]["after"])
                self.assertNotEqual(first[path]["fingerprint"], moved[path]["fingerprint"])

        shifted = inventory(extract(self.repo, self.shifted_base, self.shifted_head))
        for key in ("id", "fingerprint"):
            self.assertEqual(first["settings.ini"][key], shifted["settings.ini"][key])

    def test_exact_line_endings_and_metadata(self):
        units = self.snapshot["units"]
        ending = next(u for u in units if u["path"] == "ending.txt")
        self.assertEqual((ending["before"], ending["after"]), ("same", "same\n"))
        mode = next(u for u in units if u["path"] == "mode.txt")
        self.assertEqual(mode["kind"], "metadata")
        self.assertIn("100755", mode["after"])
        spacing = next(u for u in units if u["path"] == "space.py" and u["kind"] == "hunk")
        self.assertEqual((spacing["change"], spacing["after"]), ("maintenance", "\n"))
        self.assertEqual(len([u for u in units if u["path"] == "duplicate.py"]), 2)

    def test_direct_and_merge_base_comparisons(self):
        self.assertEqual(extract(self.repo, self.later, self.head)["files"], [])
        reverse = extract(self.repo, self.later, self.head, merge_base=False)
        self.assertEqual(reverse["base"], self.later)
        self.assertEqual(len(reverse["files"]), 3)
        with self.assertRaises(ValueError):
            extract(self.repo, self.base, "--help")
