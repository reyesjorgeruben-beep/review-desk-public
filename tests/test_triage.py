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

    def test_business_calculation_data_change_routine_and_display_are_distinct(self):
        cases = {
            "display": "print(f'Count: {x}')",
            "routine": "return x.copy()",
            "transform": "return x.filter(x.active)",
            "formula": "return x.withColumn('amount', col('price') * col('qty'))",
            "failure": "return x.withColumn('rate', col('cost') / col('exposure'))",
        }
        units = []
        for name,code in cases.items():
            u = unit(name,"data.py",name)
            u.update(after=f"def {name}(x):\n    {code}")
            units.append(u)
        tasks = prepare(dict(units=units),None,{})
        self.assertEqual([t["id"] for t in tasks],list(reversed(cases)))
        self.assertEqual(len({round(u["score"]["combined"],1) for u in units}),len(cases))

    def test_only_affected_operations_and_matching_exception_handlers_count(self):
        def score(source, line=None):
            u = unit("u","lib.py","work",newStart=10)
            u.update(after=source)
            files = [] if not line else [dict(lines=[dict(op="+",new=line,unit="u",text="edited")])]
            prepare(dict(units=[u],files=files),None,{})
            return u["score"]
        guarded = "def work(x):\n    try:\n        return 1 / x\n    except ZeroDivisionError:\n        return 0"
        self.assertGreater(score(guarded.replace("ZeroDivisionError","KeyError"))["risk"],score(guarded)["risk"])
        self.assertGreater(score("raise ValueError()")["risk"],score("print('raise ValueError()')")["risk"])
        display = score("def work(x):\n    print('new')\n    return 1 / x",11)
        self.assertEqual(display,score("print('new')"))
        self.assertEqual(score("def work(x):\n    # raise ValueError()")["risk"],1)

    def test_sql_calculated_column_vs_projection(self):
        plain, formula = [unit(name,"model.sql",name) for name in ("plain","formula")]
        plain.update(kind="hunk",after="SELECT * FROM orders -- sum(cost)")
        formula.update(kind="hunk",after="SELECT price * quantity AS amount FROM orders")
        prepare(dict(units=[plain,formula]),None,{})
        self.assertGreater(formula["score"]["combined"],plain["score"]["combined"])

    def test_cutoffs_and_changed_defaults_add_bounded_human_judgment_only(self):
        def score(before, after, path="rules.py"):
            u = unit("rule", path, "eligible")
            u.update(before=before, after=after, change="modified")
            prepare(dict(units=[u]), None, {})
            return u["score"]

        source = "def eligible(x, days=30, *, active=True):\n    return 0 < x <= 90 if active else False"
        base = score(source, source.replace("x <=", "x  <="))
        cutoff = score(source, source.replace("0 < x <= 90", "1 < x < 60"))
        defaults = score(source, source.replace("30", "60").replace("True", "False"))
        both = score(source, source.replace("30", "60").replace("<=", "<"))
        self.assertLess(base["human"], 7)
        for result, bonus in [(cutoff, 1), (defaults, 1), (both, 2)]:
            self.assertEqual(result["human"], 7 + bonus)
            self.assertEqual(result["risk"], base["risk"])
            self.assertEqual(result["importance"], base["importance"])
            self.assertAlmostEqual(result["combined"], base["combined"] + .2 * (result["human"] - base["human"]))
        self.assertIn("Numeric cutoff", " ".join(both["reasons"]))
        self.assertIn("Parameter default", " ".join(both["reasons"]))
        self.assertEqual(score(source, source.replace("True", "False"))["human"], defaults["human"])
        self.assertEqual(score(source, source.replace("90", "60"), "tests/test_rules.py")["human"], 1)

    def test_decision_signals_ignore_display_and_unchanged_policy(self):
        def human(path, before, after):
            u = unit("u", path, "check")
            u.update(before=before, after=after, change="modified" if before else "new")
            prepare(dict(units=[u]), None, {})
            return u["score"]["human"]

        self.assertEqual(human("lib.py", "", "def check(x=90):\n    print(x < 90)"), 1)
        self.assertEqual(human("lib.py", "", "def check(x):\n    return x >= -1"), 2)
        query = "SELECT * FROM orders WHERE amount >= 0.5"
        base = human("rules.sql", query, query + " -- amount > 30")
        self.assertLess(base, 7)
        self.assertGreaterEqual(human("rules.sql", query, query.replace("0.5", "0.8")), 7)
        self.assertEqual(human("rules.sql", query, query + " AND label = 'amount > 30'"), base)

    def test_existing_behavior_outranks_additions_without_promoting_every_edit(self):
        def score(before, after, note=None):
            u = unit("u", "rules.py", "price")
            u.update(before=before, after=after, change="removed" if not after else "modified" if before else "new")
            notes = {"u": dict(fingerprint=u["fingerprint"], **note)} if note else {}
            prepare(dict(units=[u]), None, notes)
            return u["score"]

        old = "def price(x):\n    return x * 0.9"
        new = old.replace("0.9", "0.8")
        revised = score(old, new)
        self.assertGreaterEqual(revised["human"], 7)
        self.assertGreater(revised["combined"], score("", new)["combined"])
        self.assertEqual(revised["pin"], 0)
        self.assertLess(score(old, old.replace("x", "amount"))["human"], 7)
        self.assertLess(score(old, "def price(x):\n    log(x)\n    return x * 0.9")["human"], 7)
        self.assertGreaterEqual(score(old, "")["human"], 7)
        self.assertGreaterEqual(score("def f(): return False", "def f(): return True")["human"], 7)
        self.assertLess(score(old, new, dict(effect="extends", evidence="New opt-in path only"))["human"], 7)
        before, after = "return old_price(x)", "return new_price(x)"
        self.assertLess(score(before, after, dict(effect="changes"))["human"], 7)
        self.assertGreaterEqual(score(before, after, dict(effect="changes", evidence="Caller now pays tax"))["human"], 7)

    def test_added_decision_paths_raise_judgment_without_counting_an_unchanged_guard(self):
        def human(source, path="rules.py", before="", lines=None):
            u = unit("u", path, "choose", oldStart=1, newStart=1)
            u.update(before=before, after=source, change="modified" if before else "new")
            prepare(dict(units=[u], files=[dict(lines=lines or [])]), None, {})
            return u["score"]["human"]

        plain = "def choose(x):\n    return standard()"
        one = "def choose(x):\n    if x:\n        return special()\n    return standard()"
        two = one.replace("    return standard()", "    elif enabled():\n        return other()\n    return standard()")
        self.assertLess(human(plain), human(one))
        self.assertLess(human(one), human(two))
        self.assertLess(human(one), 7)
        self.assertEqual(human(one.replace("return special()", "log(x)\n        return special()"),
                               before=one, lines=[dict(unit="u", op="+", new=3, text="log(x)")]), 1)
        self.assertEqual(human("def choose(x): return a if x else b"), human(one))
        self.assertEqual(human("SELECT CASE WHEN active THEN a ELSE b END", "rules.sql"), human(one))
        self.assertEqual(human("def choose(x): return when(x, a).otherwise(b)"), human(one))
        self.assertEqual(human("def choose(x):\n    match x:\n        case 1: return a\n        case _: return b"), human(two))
        self.assertEqual(human("print('a' if x else 'b')"), 1)

    def test_new_direct_tests_raise_human_once_each_with_a_cap(self):
        def score(n, change="new"):
            tests = [unit(str(i), "tests/test_prices.py", f"test_price_{i}") for i in range(n)]
            uses = []
            for t in tests:
                t["change"] = change
                call = dict(path=t["path"], name=t["name"], kind="call", side="head")
                uses.extend([dict(call, line=1), dict(call, line=2)])
            uses.extend([dict(path="tests/test_prices.py", name="test_existing", kind="call", side="head"),
                         dict(path="tests/test_prices.py", name="test_uncertain", kind="call", uncertain=True)])
            price = unit("price", "price.py", "price", uses=uses)
            prepare(dict(units=[price, *tests]), None, {})
            return price["score"]

        existing = score(3, "modified")
        self.assertEqual(existing["human"], score(0)["human"])
        self.assertGreater(score(1)["human"], existing["human"])
        self.assertGreater(score(3)["human"], score(1)["human"])
        self.assertEqual(score(3)["importance"], existing["importance"])
        self.assertEqual(score(3)["risk"], existing["risk"])
        self.assertIn("New direct test cases: 3 ", " ".join(score(3)["reasons"]))
        self.assertEqual(score(32)["human"], existing["human"] + 2)

    def test_priority_scales_with_distinct_consumers_sites_tests_and_reach(self):
        def score(*uses, indirect=0, children=0):
            u = unit("root","root.py","run",uses=uses,
                     runtimeReach=dict(indirectCallers=indirect,dependencies=1,indirectDependencies=children))
            prepare(dict(units=[u]),None,{})
            return u["score"]
        call = dict(path="a.py",name="work",line=1,kind="call",side="head")
        test = dict(call,path="test_a.py",name="test_work")
        once = score(call)
        self.assertEqual(once["combined"],score(call,call,dict(call,side="base"),
                         dict(call,kind="import"),dict(call,uncertain=True))["combined"])
        self.assertGreater(score(call,dict(call,line=2))["risk"],once["risk"])
        self.assertGreater(score(call,dict(call,name="more"))["risk"],once["risk"])
        self.assertGreater(score(call,indirect=7)["risk"],once["risk"])
        self.assertGreater(score(call,children=7)["human"],once["human"])
        self.assertEqual(score(call,test)["risk"],once["risk"])
        self.assertGreater(score(call,test)["importance"],once["importance"])
        self.assertEqual(score(call,test,dict(test,line=3)),score(call,test))
        self.assertGreater(score(call,test,dict(test,name="test_two"))["importance"],score(call,test)["importance"])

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

    def test_offline_titles_and_test_hints_leave_group_keys_and_overrides_intact(self):
        from desk.app import viewer_data
        model = unit("a", "src/features/orders.py", "amount")
        model["after"] = "@views.realtime_feature_view()\ndef amount(): return 5"
        test = unit("b", "tests/test_orders.py", "test_extracts_amount", dependencies=["a"])
        test["after"] = "def test_extracts_amount():\n    assert amount() == 5"
        data = dict(units=[test, model])
        prepare(data, None, {})
        rows = viewer_data(dict(rounds=[data]))["rounds"][0]["units"]
        self.assertEqual({u["groupTitle"] for u in rows}, {"real_time feature construction"})
        self.assertEqual({u["group"] for u in rows}, {"src/features/orders"})
        self.assertIn("amount() == 5", test["summary"])
        self.assertNotIn("test_extracts_amount", test["summary"])
        prepare(data, None, {}, profile=[dict(path=["src/features/*"], group="Order amounts")])
        rows = viewer_data(dict(rounds=[data]))["rounds"][0]["units"]
        self.assertEqual({u.get("groupTitle", u["group"]) for u in rows}, {"Order amounts"})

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
