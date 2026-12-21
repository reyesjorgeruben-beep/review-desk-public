import tempfile
import unittest
from pathlib import Path
from desk.storage import Store


class StorageTests(unittest.TestCase):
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
