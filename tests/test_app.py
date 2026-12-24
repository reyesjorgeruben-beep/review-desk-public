import unittest
from desk.app import render, history, normalize_comments, links, matched, ticket, bind_answers


class AppTests(unittest.TestCase):
    def test_viewer_outlines_saved_method_and_removed_class_without_mutating_history(self):
        from desk.app import viewer_data
        method = dict(kind="method", name="Record.run", path="model.py", before="", after=(
            "    async def run(self, data):\n"
            "        batch = prepare(data)\n"
            "        if batch:\n"
            "            return await self.fit(batch)"))
        removed = dict(kind="class", name="Old", path="model.py", after="",
                       before="class Old:\n    size: int\n    def get(self): return self.size")
        units = viewer_data({"rounds":[{"units":[method,removed]}]})["rounds"][0]["units"]
        inputs, assignment, branch = units[0]["outline"]
        self.assertEqual(inputs["label"], "self, data")
        self.assertEqual(assignment["children"][0]["label"], "prepare")
        self.assertEqual((branch["kind"],branch["start"],branch["end"]), ("Condition",3,4))
        self.assertEqual(branch["children"][0]["children"][0]["label"], "fit")
        self.assertEqual(units[1]["outline"][1]["label"], "get")
        self.assertNotIn("outline", method)

    def test_guidance_requests_one_hint_for_a_class_and_its_fields(self):
        from desk.app import guidance_units
        cls = dict(kind="class", name="Record", id="a", path="model.py", group="model",
                   change="new", before="", after="class Record:\n    size: int", role="Data",
                   score=dict(pin=0, combined=3))
        field = dict(cls, kind="field", name="Record.size", id="b", after="    size: int")
        snap = dict(units=[field,cls])
        self.assertEqual(guidance_units(snap), [cls])
        cls["annotation"] = dict(summary="A record now includes its size.")
        self.assertEqual(guidance_units(snap), [])

    def test_recover_comment_coordinates_without_future_text(self):
        from desk.app import viewer_data
        old = dict(id="1",commit="sha",line=None,body="original")
        new = dict(old,line=18,body="updated",parent="3")
        view = viewer_data(dict(rounds=[dict(units=[],comments=[c]) for c in (old,new)]))
        first = view["rounds"][0]["comments"][0]
        self.assertEqual((first["line"],first["body"],first["parent"]),(18,"original","3"))
        self.assertIsNone(old["line"])

    def test_group_only_known_local_and_standard_imports(self):
        from desk.app import viewer_data
        rows = [dict(kind="alias", path="src/mine/a.py", before="", after=t)
                for t in ("from abc import ABC","import math","from mine.b import f",
                          "from .local import x","import requests","import math, numpy")]
        data = viewer_data({"rounds":[{"units":rows}]})
        self.assertEqual([bool(x.get("routine")) for x in data["rounds"][0]["units"]],
                         [True,True,True,True,False,False])
    def test_scoped_answers(self):
        task = {"id":"a","fingerprint":"f","context":"x"}
        key = ticket(task)
        answers = {key:{"summary":"Keep the default","evidence":"cli.py:11"}}
        self.assertEqual(bind_answers([task],answers)["a"]["context"],"x")
        with self.assertRaises(ValueError):
            bind_answers([dict(task,context="new")],answers)
        with self.assertRaises(ValueError):
            bind_answers([task],{key:{"fingerprint":"fake"}})

    def test_rounds_do_not_overwrite_old_heads(self):
        one = dict(head="a",base="x",files=[],units=[],comments=[])
        two = dict(one,head="b")
        data = history(history([],one),two)
        self.assertEqual(len(history(data,dict(two,title="update"))),2)
        self.assertEqual(data[0]["head"],"a")
        self.assertEqual(len(history(data,one)),3)

    def test_untrusted_markup(self):
        page = render({"title":"</script><img src=x onerror=alert()>", "rounds":[]})
        self.assertNotIn("<img src=x",page)
        self.assertIn("Content-Security-Policy", page)

    def test_comment_import(self):
        rows = normalize_comments([dict(user={"login":"abc"},body="test",html_url="javascript:alert()",original_commit_id="abc",original_line=4)])
        self.assertEqual(rows[0]["url"],"")
        self.assertEqual(rows[0]["author"],"abc")
        self.assertEqual(rows[0]["line"],4)
        self.assertIsNone(normalize_comments([{"line":"<img>"}])[0]["line"])

    def test_context_bound_annotations(self):
        source = {"fingerprint":"f","context":"c"}
        self.assertTrue(matched(source,source))
        self.assertFalse(matched(dict(source,context="old"),source))
        self.assertFalse(matched({"fingerprint":"f"},source))

    def test_github_anchor(self):
        f={"path":"test a.py","oldPath":"test a.py","status":"M","lines":[]}
        links({"files":[f],"units":[],"base":"1","head":"2"},"a/b",42)
        self.assertIn("/pull/42/files#diff-",f["url"])
        self.assertEqual(len(f["url"].split("-")[-1]),64)
