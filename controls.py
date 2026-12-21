"""Reconcile an invoice ledger by replaying committed requests in isolation."""
import argparse
import csv
import io
import json
from pathlib import Path
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory

from demo import ROOT, run
from workflow import PO, ROLES, apply, initialize, Fault


def snapshot(path):
    """Read related tables in one consistent transaction, without editing the source."""
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        tables = {}
        for table, order in [('cases', 'id'), ('history', 'seq'), ('requests', 'key')]:
            tables[table] = [dict(row) for row in db.execute(f'SELECT * FROM {table} ORDER BY {order}')]
    for event in tables['history']:
        del event['at_utc']
    return tables


def reconcile(path):
    """Compare state, history and every cached response with a clean replay."""
    source = snapshot(path)
    cache = {row['key']: row for row in source['requests']}
    if len(cache) != len(source['history']):
        raise ValueError('History and committed request counts differ')
    with TemporaryDirectory() as folder:
        copy = Path(folder) / 'replay.sqlite'
        initialize(copy)
        for event in source['history']:
            key = event['request_key']
            if key not in cache:
                raise ValueError('Transition without a committed request')
            try:
                route, actor, payload = json.loads(cache[key]['payload'])
                apply(copy, route, actor, key, payload)
            except (Fault, ValueError, TypeError) as err:
                raise ValueError(f"Invalid request at transition {event['seq']}") from err
        rebuilt = snapshot(copy)
    for table in source:
        if source[table] != rebuilt[table]:
            raise ValueError(f'Control mismatch in {table}')
    return source


def report():
    """Publish only the fixture ledger, never a server or external database."""
    with TemporaryDirectory() as folder:
        db = Path(folder) / 'fixture.sqlite'
        sample = run(db)
        ledger = reconcile(db)
    if json.loads(json.dumps(sample)) != json.loads((ROOT / 'example.json').read_text()):
        raise ValueError('Refresh the demonstration using python demo.py')
    result = []
    for case in ledger['cases']:
        events = [r for r in ledger['history'] if r['case_id'] == case['id']]
        owner, amount, received = PO[case['po']]
        result.append(dict(case_id=case['id'], supplier=case['supplier'], invoice=case['invoice'],
                           po=case['po'], owner=owner, authorized_cents=amount, received=received,
                           invoice_cents=case['cents'], delta_cents=case['cents'] - amount,
                           route=events[0]['new_status'], reason=case['reason'], final=case['status'],
                           decisions=len(events)-1, submitter=case['submitter']))
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=result[0].keys(), lineterminator='\n')
    writer.writeheader()
    writer.writerows(result)
    values = dict(cases=result, roles=ROLES, attempts=sample['attempts'], events=ledger['history'])
    data = json.dumps(values, separators=(',', ':')).replace('<', r'\u003c')
    html = (ROOT / 'review.html.in').read_text(encoding='utf-8').replace('/*REPLAY*/', data)
    return {ROOT / 'case_register.csv': stream.getvalue(), ROOT / 'dashboard.html': html}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument('--check', action='store_true')
    group.add_argument('--database', type=Path, help='Read-only local integrity check. Prints counts only.')
    args = cli.parse_args()
    if args.database:
        tables = reconcile(args.database)
        print({key: len(rows) for key, rows in tables.items()})
        return
    for path, text in report().items():
        if args.check:
            if path.read_text(encoding='utf-8') != text:
                raise ValueError(f'Stale fixture report {path.name}')
        else:
            path.write_text(text, encoding='utf-8', newline='\n')
    print('Reconciled fixture requests, case statuses and transitions.')


if __name__ == '__main__':
    main()
