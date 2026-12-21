import unittest
from desk.app import render, history, normalize_comments, links, matched, ticket, bind_answers


class AppTests(unittest.TestCase):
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
