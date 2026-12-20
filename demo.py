"""Replay the example from a clean, temporary database and export evidence."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from workflow import Fault, apply, initialize, records

ROOT = Path(__file__).resolve().parent
DECISIONS = [
    (3, "cam", "approve", "Price change confirmed on PO03"),
    (4, "bea", "approve", "Receipt and order agree"),
    (4, "dev", "approve", "High value sign-off recorded"),
    (7, "cam", "reject", "Price change lacks supporting evidence"),
]


def run(db):
    initialize(db)
    actions = []
    with (ROOT / "invoices.csv").open(newline="") as source:
        for data in csv.DictReader(source):
            actor, key = data.pop("actor"), data.pop("key")
            data["cents"] = int(data["cents"])
            try:
                case = apply(db, "/invoices", actor, key, data)
                actions.append((key, case["id"], case["status"]))
            except Fault as exc:
                if exc.code != 409:
                    raise
                actions.append((key, None, str(exc)))
    for n, (case_id, actor, decision, note) in enumerate(DECISIONS):
        data = dict(id=case_id, decision=decision, note=note)
        apply(db, "/decisions", actor, f"vote-{n}", data)
    history = records(db, "/audit")
    for row in history:
        del row["at_utc"]  # Keep the checked-in example deterministic.
    return {"attempts": actions, "audit": history, "queue": records(db, "/queue")}


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        result = run(Path(temp) / "demo.sqlite")
        (ROOT / "example.json").write_text(json.dumps(result, indent=2) + "\n")
        print(result["attempts"])
        print(len(result["audit"]), "transitions and", len(result["queue"]), "pending reviews")
