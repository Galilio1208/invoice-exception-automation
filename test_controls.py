"""Local control checks and connector contract tests. No tenant is required."""
import csv
import io
import json
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from controls import ROOT, reconcile, report
from demo import run
from prepare_connector import prepare
from workflow import apply, initialize


class IntegrityChecks(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'demo.sqlite'
        run(self.path)

    def change(self, statement):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(statement)

    def test_consistency_and_source_preservation(self):
        before = self.path.read_bytes()
        rows = reconcile(self.path)
        self.assertEqual([len(rows[k]) for k in ('cases', 'history', 'requests')], [8, 12, 12])
        self.assertEqual(before, self.path.read_bytes())

    def test_catches_modified_signer(self):
        self.change("UPDATE history SET actor='alex' WHERE seq=11")
        with self.assertRaisesRegex(ValueError, 'history'):
            reconcile(self.path)

    def test_catches_missing_request(self):
        self.change("DELETE FROM requests WHERE key='vote-1'")
        with self.assertRaisesRegex(ValueError, 'counts'):
            reconcile(self.path)

    def test_catches_cache_change(self):
        self.change("UPDATE requests SET response='{}' WHERE key='vote-1'")
        with self.assertRaisesRegex(ValueError, 'requests'):
            reconcile(self.path)

    def test_catches_override(self):
        self.change("UPDATE cases SET status='APPROVED' WHERE id=5")
        with self.assertRaisesRegex(ValueError, 'cases'):
            reconcile(self.path)

    def test_replay_handles_pending_work(self):
        path = self.path.parent / 'pending.sqlite'
        initialize(path)
        request = dict(invoice='X1', supplier='WEST', po='PO04', cents=1500000, currency='USD')
        apply(path, '/invoices', 'alex', 'r', request)
        apply(path, '/decisions', 'bea', 's', dict(id=1, decision='approve', note='Verified order'))
        self.assertEqual(reconcile(path)['cases'][0]['status'], 'SECOND_REVIEW')

    def test_no_source_created_on_wrong_path(self):
        missing = self.path.parent / 'missing.sqlite'
        with self.assertRaises(sqlite3.OperationalError):
            reconcile(missing)
        self.assertFalse(missing.exists())


class ReleaseTests(unittest.TestCase):
    def test_dashboard_and_register(self):
        outputs = report()
        for path, content in outputs.items():
            self.assertEqual(path.read_text(encoding='utf-8'), content)
        rows = list(csv.DictReader(io.StringIO(outputs[ROOT / 'case_register.csv'])))
        self.assertEqual(len(rows), 8)
        self.assertEqual(sum(int(r['invoice_cents']) for r in rows), 3104500)
        self.assertEqual(sum(int(r['invoice_cents']) for r in rows if r['route']=='BLOCKED'), 1050000)
        self.assertEqual(sum(int(r['decisions']) for r in rows), 4)
        self.assertEqual([r['case_id'] for r in rows if r['decisions']=='2'], ['4'])

    def test_https_template_preserves_operation_names(self):
        draft = prepare('sandbox.example.invalid')
        self.assertEqual(draft['schemes'], ['https'])
        self.assertEqual(draft['host'], 'sandbox.example.invalid')
        self.assertNotIn('X-Demo-Actor', json.dumps(draft))
        ops = [op for methods in draft['paths'].values() for op in methods.values()]
        self.assertEqual({m['operationId'] for m in ops},
                         {'SubmitInvoice','RecordDecision','ListPending','ListHistory'})
        self.assertEqual(sum(p['name']=='Idempotency-Key' for op in ops for p in op['parameters']), 2)

    def test_reject_credentials_and_loopback(self):
        for host in ('localhost','127.0.0.1','https://example.invalid','a@b.net','a.b/path','x.y:80'):
            with self.assertRaises(ValueError):
                prepare(host)
