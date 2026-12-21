import copy
import unittest

from desk.triage import prepare


def unit(uid, path, name, **extra):
    return dict(id=uid, path=path, name=name, kind="function", start=1,
                end=2, before="", after="def f(): pass", change="new",
                fingerprint=uid + "-v1", context="ctx", contextParts={}, **extra)


class TriageTests(unittest.TestCase):
    def setUp(self):
        self.data = {"units": [
            unit("adapter", "src/orders/handler.py", "Cart.total"),
            unit("model", "src/orders/handler.py", "calculate_total"),
            unit("test", "tests/test_handler.py", "test_total_is_stable"),
        ]}

    def test_blank_edits_use_no_agent_tickets(self):
        self.data["files"]=[dict(lines=[dict(unit="adapter",op="+",text=" ")])]
        tasks = prepare(self.data,None,{},8)
        self.assertNotIn("adapter",{t["id"] for t in tasks})
        self.assertIn("model",{t["id"] for t in tasks})

    def test_group_and_rank(self):
        tasks = prepare(self.data, None, {}, 1)
        self.assertEqual(len({u["group"] for u in self.data["units"]}), 1)
        self.assertEqual(self.data["units"][-1]["role"], "Tests")
        self.assertEqual(len(tasks), 1)
        self.assertIn(tasks[0]["id"], {"model", "adapter"})
        self.assertTrue(tasks[0]["questions"])
        self.assertTrue(all(u["score"]["reasons"] for u in self.data["units"]))

    def test_noop_context_and_verified_finding(self):
        old = copy.deepcopy(self.data)
        prepare(old, None, {})
        self.assertEqual(prepare(self.data, old, {}), [])
        self.data["units"][0].update(context="changed", contextParts={"callees": "digest"})
        self.data["findings"] = [{"id":"f", "units":["adapter"], "state":"confirmed",
                                  "title":"wrong total", "evidence":"test failure",
                                  "severity":"Important"}]
        tasks = prepare(self.data, old, {})
        self.assertEqual([t["id"] for t in tasks], ["adapter"])
        adapter = self.data["units"][0]
        self.assertGreaterEqual(adapter["score"]["risk"], 9)
        self.assertTrue(any("callees" in r for r in adapter["reasons"]))
        self.assertNotEqual(old["units"][0]["stamp"], adapter["stamp"])

    def test_annotations_and_caps(self):
        notes = {"model": {"fingerprint":"model-v1", "summary":"Checks totals.",
                           "check":"Inspect total.", "expect":"Total is positive.",
                           "evidence":"tests/test_handler.py:1"},
                 "test": {"fingerprint":"old", "group":"Stale"},
                 "adapter": {"fingerprint":"adapter-v1", "effect": "made up"}}
        tasks = prepare(self.data, None, notes)
        self.assertNotIn("model", [t["id"] for t in tasks])
        self.assertEqual(self.data["units"][1]["summary"], "Checks totals.")
        self.assertNotEqual(self.data["units"][2]["group"], "Stale")
        self.assertNotEqual(self.data["units"][0]["effect"], "made up")
        self.assertEqual(prepare(self.data, None, {}, -1), [])

    def test_replacing_annotation_clears_stale_fields(self):
        uid = "model"
        first = {uid: {"fingerprint":"model-v1", "summary":"Old text.", "group":"Old group"}}
        prepare(self.data, None, first)
        old = copy.deepcopy(self.data)
        prepare(self.data, old, {uid: {"fingerprint":"model-v1", "summary":"New text."}})
        model = self.data["units"][1]
        self.assertEqual(model["group"], "src/orders/handler")
        self.assertEqual(model["summary"], "New text.")
        self.assertEqual(model["stamp"], old["units"][1]["stamp"])
        self.assertEqual([u["component"] for u in self.data["units"]],
                         ["orders", "orders", "tests"])

    def test_task_scope_effect_and_mechanical_changes(self):
        imports, formatting, behavior = self.data["units"]
        imports.update(kind="hunk", before="import os", after="import sys", change="modified")
        formatting.update(change="maintenance")
        behavior.update(change="modified")
        tasks = prepare(self.data, None, {})
        self.assertEqual([task["id"] for task in tasks], ["test"])
        self.assertEqual(tasks[0]["context"], behavior["context"])
        self.assertEqual(behavior["effect"], "unknown")
        note = {"fingerprint":"test-v1", "effect":"extends", "evidence":"Added total assertion"}
        prepare(self.data, None, {"test": note})
        self.assertEqual(behavior["effect"], "extends")

    def test_verified_fix_floor_can_be_cleared_independently(self):
        self.data["findings"] = [
            {"id":"fix", "units":["adapter", "test"], "state":"verified-fix", "evidence":"suite passes"},
            {"id":"bug", "units":["test"], "state":"confirmed", "severity":"Important", "evidence":"failure"},
        ]
        prepare(self.data, None, {})
        adapter, _, test = self.data["units"]
        self.assertEqual(adapter["score"]["pin"], 2)
        self.assertEqual(adapter["baseScore"]["pin"], 0)
        self.assertEqual(test["baseScore"]["pin"], 3)

    def test_hard_limit_and_generic_cross_file_group(self):
        items = [unit(str(i), f"src/mod_{i}.py", "dispatch") for i in range(80)]
        items.append(unit("t", "tests/test_mod_1.py", "test_dispatch", dependencies=["1"]))
        data = {"units":items}
        self.assertLessEqual(len(prepare(data, None, {}, 100_000)), 32)
        self.assertEqual(items[1]["group"], items[-1]["group"])
