import unittest
from desk.feedback import select_items, check_scope, acknowledge


class FeedbackTests(unittest.TestCase):
    def test_save_reply_and_receipt_together(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from desk.app import read, save
        from desk.feedback import main
        item = dict(self.items[0],kind="inline")
        key = select_items([item],"me",{})[0]["fingerprint"][:16]
        with TemporaryDirectory() as tmp:
            save(Path(tmp)/"history.json",dict(scope="org/pr#1",rounds=[dict(head="h")]))
            argv = ["feedback","--out",tmp,"--github","org/pr","--pr","1","--author","me",
                    "--verified-head","h","--answer",key,"answer","--fixed",key]
            with patch("sys.argv",argv), patch("desk.feedback.api",return_value={"head":{"sha":"h"}}), \
                    patch("desk.feedback.collect",return_value=[item]), patch("builtins.print"):
                main()
            state = read(Path(tmp)/"feedback.local.json",{})
            self.assertEqual(state["receipts"]["a"]["head"],"h")
            self.assertTrue(state["responses"][0]["fixed"])
            self.assertEqual(state["responses"][0]["answer"],"answer")

    def test_scoped_responses(self):
        from desk.feedback import responses
        items = {"abc":dict(url="github",body="why?",kind="inline")}
        notes = {"note-1":dict(id="u",time="t")}
        rows = responses(items,notes,[["abc","because"]],["note-1"],"h",2)
        self.assertEqual(rows[0]["answer"],"because")
        self.assertEqual(rows[1]["unit"],"u")
        self.assertTrue(rows[1]["fixed"])
        self.assertEqual(rows[1]["round"],2)
        with self.assertRaises(ValueError):
            responses(items,notes,[],["private"],"h",2)
        with self.assertRaises(ValueError):
            responses(items,notes,[["abc","  "]],[],"h",2)

    def setUp(self):
        self.items = [dict(id="a",author="me",body="fix",url="url",updated="1"),
                      dict(id="b",author="other",body="fix",url="url"),
                      dict(id="c",author="me",body="resolved",resolved=True,url="url"),
                      dict(id="d",author="me",body="old",outdated=True,url="url")]

    def test_scoped_incremental(self):
        selected = select_items(self.items,"ME",{})
        self.assertEqual([x["id"] for x in selected],["a","d"])
        receipts = acknowledge({},selected,["a"],"abc")
        self.assertEqual([x["id"] for x in select_items(self.items,"me",receipts)],["d"])
        self.items[0]["body"]="edited"
        self.assertEqual(len(select_items(self.items,"me",receipts)),2)
        self.assertEqual(len(select_items(self.items,"*",{})),3)

    def test_wrong_review_and_unknown_id(self):
        with self.assertRaises(ValueError):
            check_scope("owner/repo#1","owner/repo#2")
        with self.assertRaises(ValueError):
            acknowledge({},[],["unknown"],"abc")

    def test_line_moves_preserve_ticket_but_replies_reopen(self):
        comment=dict(self.items[0],line=12,outdated=False,discussion=[["a","1"]])
        selected=select_items([comment],"me",{})
        receipts=acknowledge({},selected,["a"],"abc")
        comment.update(line=None,outdated=True)
        self.assertEqual(select_items([comment],"me",receipts),[])
        comment["discussion"].append(["reply","2"])
        self.assertEqual(len(select_items([comment],"me",receipts)),1)
