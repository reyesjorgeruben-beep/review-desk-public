import tempfile
import unittest
from pathlib import Path
from desk.profiles import load_profile
from desk.triage import prepare


class ProfileTests(unittest.TestCase):
    def test_isolation_and_overrides(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            self.assertEqual(load_profile(out), [])
            path = out/"profile.toml"
            path.write_text('[[rules]]\npath=["src/orders/*"]\ncomponent="Checkout"\ngroup="Orders"\nrisk=3\ncheck="Trace totals"\nexpect="Balanced"')
            rules = load_profile(out)
            u = dict(id="1",path="src/orders/api.py",name="total",kind="function",
                     start=1,end=2,before="",after="pass",change="new",fingerprint="abc")
            snap = {"units":[u]}
            prepare(snap,None,{},profile=rules)
            self.assertEqual((u["component"],u["group"],u["score"]["risk"]),("Checkout","Orders",6))
            self.assertEqual((u["check"],u["expect"]),("Trace totals","Balanced"))
            prepare(snap,None,{})
            self.assertEqual((u["component"],u["group"],u["score"]["risk"]),("orders","src/orders/api",3))
            path.write_text('[[rules]]\nrisk=90')
            with self.assertRaises(ValueError):
                load_profile(out)
