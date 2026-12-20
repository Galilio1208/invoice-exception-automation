import json
import tempfile
import threading
import unittest
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from demo import ROOT, run
from server import create
from workflow import Fault, apply, initialize, records


def invoice(amount=100000, number="INV-1", vendor="NORTH", order="PO01"):
    return dict(cents=amount, invoice=number, supplier=vendor, po=order, currency="USD")


class Workflow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "test.sqlite"
        initialize(self.db)

    def submit(self, data, key="ticket", actor="alex"):
        return apply(self.db, "/invoices", actor, key, data)

    def vote(self, actor, key="vote", decision="approve"):
        return apply(self.db, "/decisions", actor, key,
                     dict(id=1, decision=decision, note="Verified record"))

    def test_retry_race(self):
        with ThreadPoolExecutor(8) as pool:
            responses = list(pool.map(self.submit, [invoice()] * 16))
        self.assertTrue(all(r == responses[0] for r in responses))
        self.assertEqual(len(records(self.db, "/audit")), 1)

    def test_conflict_and_duplicate(self):
        self.submit(invoice())
        with self.assertRaisesRegex(Fault, "Key already"):
            self.submit(invoice(amount=102000))
        with self.assertRaisesRegex(Fault, "Duplicate"):
            self.submit(invoice(number="inv 1"), "new")
        self.assertEqual(self.submit(invoice(number="INV2"), "other")["status"], "BLOCKED")

    def test_self_approval_and_stale_decision(self):
        self.submit(invoice(102000), actor="bea")
        with self.assertRaisesRegex(Fault, "Independent"):
            self.vote("bea")
        self.assertEqual(self.vote("cam")["status"], "APPROVED")
        self.assertEqual(self.vote("cam")["status"], "APPROVED")
        with self.assertRaisesRegex(Fault, "closed"):
            self.vote("cam", "new")
        self.assertEqual(len(records(self.db, "/audit")), 2)

    def test_second_approval(self):
        self.submit(invoice(1500000, vendor="WEST", order="PO04"))
        self.assertEqual(self.vote("bea")["status"], "SECOND_REVIEW")
        with self.assertRaises(Fault):
            self.vote("cam", "new")
        self.assertEqual(self.vote("dev", "second")["status"], "APPROVED")

    def test_blocked_cannot_be_overridden(self):
        self.assertEqual(self.submit(invoice(110001))["status"], "BLOCKED")
        with self.assertRaises(Fault):
            self.vote("bea")

    def test_tolerance_boundaries(self):
        self.assertEqual(self.submit(invoice(100500))["status"], "MATCHED")
        self.assertEqual(self.submit(invoice(80501,"INV2",order="PO02"),"k2")["status"],"REVIEW")
        self.assertEqual(self.submit(invoice(132000,"INV3",order="PO07"),"k3")["status"],"REVIEW")

    def test_percentage_and_dollar_thresholds_apply_independently(self):
        # A $2.01 variance breaches 1% on a $200 order.
        self.assertEqual(self.submit(invoice(20201, order="PO09"))["status"], "REVIEW")
        # A $500.01 variance is under 10% but beyond the hard dollar limit.
        high = invoice(800001, "other", "EAST", "PO10")
        self.assertEqual(self.submit(high, "high")["status"], "BLOCKED")

    def test_failure_has_no_side_effects(self):
        self.submit(invoice(102000), actor="bea")
        with self.assertRaises(Fault):
            apply(self.db, "/decisions", "cam", "key",
                  dict(id=1, decision="approve", note=" "))
        self.assertEqual(len(records(self.db, "/audit")), 1)
        self.assertEqual(self.vote("cam", "key", "reject")["status"], "REJECTED")
        self.assertEqual(self.submit(invoice(number="INV2"), "next")["status"], "MATCHED")

    def test_invalid_amounts(self):
        for amount in [-1, 0, 2.01, True, "10"]:
            with self.assertRaises(Fault):
                self.submit(invoice(amount))
        self.assertEqual(records(self.db, "/audit"), [])

    def test_example(self):
        result = run(self.db)
        self.assertEqual(len(result["audit"]), 12)
        self.assertEqual(result["queue"], [])
        self.assertEqual(json.loads(json.dumps(result)), json.loads((ROOT / "example.json").read_text()))

    def test_connector_http(self):
        spec = json.loads((ROOT / "connector.swagger.json").read_text())
        with create(self.db, 0) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                for route, data, actor, expected in [
                    ("/invoices", invoice(102000), "alex", "REVIEW"),
                    ("/queue", None, "", 1),
                    ("/decisions", dict(id=1, decision="reject", note="No evidence"), "bea", "REJECTED"),
                    ("/audit", None, "", 2)]:
                    method = "post" if data else "get"
                    self.assertIn(method, spec["paths"][route])
                    req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{route}",
                            data=json.dumps(data).encode() if data else None,
                            headers={"Content-Type": "application/json", "X-Demo-Actor": actor,
                                     "Idempotency-Key": actor})
                    with urllib.request.urlopen(req, timeout=4) as response:
                        output = json.load(response)
                    self.assertEqual(output["status"] if data else len(output), expected)
                    shape = spec["definitions"]["Case" if data or route=="/queue" else "Transition"]
                    self.assertEqual(set(output if data else output[0]),set(shape["properties"]))
            finally:
                httpd.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
