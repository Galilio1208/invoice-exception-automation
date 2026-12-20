"""Local-only invoice controls. Monetary amounts are positive integer USD cents."""

import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

ROLES = {"alex": "clerk", "bea": "reviewer", "cam": "reviewer", "dev": "controller"}
PO = {
    # supplier, authorized cents, full receipt confirmed
    "PO01": ("NORTH", 100000, True), "PO02": ("NORTH", 80000, True),
    "PO03": ("EAST", 240000, True), "PO04": ("WEST", 1500000, True),
    "PO05": ("EAST", 480000, False), "PO06": ("WEST", 350000, True),
    "PO09": ("NORTH", 20000, True), "PO10": ("EAST", 750000, True),
    "PO07": ("NORTH", 120000, True), "PO08": ("WEST", 150000, True),
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS cases(
 id INTEGER PRIMARY KEY, supplier TEXT, invoice TEXT, po TEXT, cents INTEGER,
 submitter TEXT, status TEXT, reason TEXT, reviewer TEXT, UNIQUE(supplier, invoice));
CREATE UNIQUE INDEX IF NOT EXISTS reserve_po ON cases(po)
 WHERE status NOT IN ('BLOCKED','REJECTED');
CREATE TABLE IF NOT EXISTS requests(
 key TEXT PRIMARY KEY, payload TEXT, response TEXT);
CREATE TABLE IF NOT EXISTS history(
 seq INTEGER PRIMARY KEY, at_utc TEXT, case_id INTEGER, actor TEXT,
 action TEXT, old_status TEXT, new_status TEXT, note TEXT, request_key TEXT UNIQUE);
"""


class Fault(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def require(ok, code, message):
    if not ok:
        raise Fault(code, message)


def initialize(path):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)


def normalize(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9 -]{1,40}", value),
            400, "Invalid identifier")
    result = value.replace("-", "").replace(" ", "").upper()
    require(result, 400, "Identifier is empty")
    return result


def classify(db, po, supplier, amount):
    order = PO.get(po)
    if not order:
        return "BLOCKED", "Unknown order"
    owner, authorized, received = order
    if supplier != owner:
        return "BLOCKED", "Supplier mismatch"
    if not received:
        return "BLOCKED", "Missing receipt"
    if db.execute("SELECT 1 FROM cases WHERE po=? AND status NOT IN ('BLOCKED','REJECTED')",
                  (po,)).fetchone():
        return "BLOCKED", "Order already reserved"
    delta = abs(amount - authorized)
    if delta > 50000 or 100 * delta > 10 * authorized:
        return "BLOCKED", "Outside review limit"
    if amount >= 1000000 or authorized >= 1000000:
        return "REVIEW", "Dual approval required"
    if delta > 500 or delta * 100 > authorized:
        return "REVIEW", "Price variance"
    return "MATCHED", "Within tolerance"


def submit(db, actor, body):
    required = {"supplier", "invoice", "po", "cents", "currency"}
    require(set(body) == required, 400, "Invalid invoice fields")
    require(ROLES.get(actor) in ("clerk", "reviewer"), 403, "Submission role required")
    amount = body["cents"]
    require(body["currency"] == "USD" and type(amount) is int and 0 < amount <= 10**9,
            400, "Expected a positive USD amount in cents")
    supplier, invoice, po = (normalize(body[k]) for k in ["supplier", "invoice", "po"])
    require(not db.execute("SELECT 1 FROM cases WHERE supplier=? AND invoice=?",
                           (supplier, invoice)).fetchone(), 409, "Duplicate supplier invoice")
    state, reason = classify(db, po, supplier, amount)
    case_id = db.execute("""INSERT INTO cases
        (supplier, invoice, po, cents, submitter, status, reason) VALUES (?,?,?,?,?,?,?)""",
        (supplier, invoice, po, amount, actor, state, reason)).lastrowid
    return case_id, None, state, reason


def decide(db, actor, body):
    require(set(body) == {"id", "decision", "note"} and type(body["id"]) is int
            and 0 < body["id"] < 2**63 and body["decision"] in ("approve", "reject")
            and isinstance(body["note"], str) and 3 <= len(body["note"].strip()) <= 240,
            400, "Expected case ID, decision and reason")
    row = db.execute("SELECT * FROM cases WHERE id=?", (body["id"],)).fetchone()
    require(row, 404, "Unknown case")
    old = row["status"]
    require(old in ("REVIEW", "SECOND_REVIEW"), 409, "Case is closed")
    role = "reviewer" if old == "REVIEW" else "controller"
    require(ROLES.get(actor) == role and actor not in (row["submitter"], row["reviewer"]),
            403, "Independent authorized decision required")
    if body["decision"] == "reject":
        new = "REJECTED"
    elif old == "REVIEW" and row["reason"] == "Dual approval required":
        new = "SECOND_REVIEW"
    else:
        new = "APPROVED"
    db.execute("UPDATE cases SET status=?, reviewer=COALESCE(reviewer,?) WHERE id=?",
               (new, actor, row["id"]))
    return row["id"], old, new, body["note"].strip()


def apply(path, route, actor, key, body):
    require(route in ("/invoices", "/decisions"), 404, "Unknown endpoint")
    require(actor in ROLES, 403, "Unknown demo actor")
    require(re.fullmatch(r"[A-Za-z0-9._:-]{1,96}", key), 400, "Invalid idempotency key")
    require(isinstance(body, dict), 400, "Expected a JSON object")
    payload = json.dumps([route, actor, body], sort_keys=True)
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        # Serialize checks, state changes, history and replay response in one transaction.
        db.execute("BEGIN IMMEDIATE")
        cached = db.execute("SELECT * FROM requests WHERE key=?", (key,)).fetchone()
        if cached:
            require(cached["payload"] == payload, 409, "Key already used for another request")
            return json.loads(cached["response"])
        operation = submit if route == "/invoices" else decide
        case_id, old, state, note = operation(db, actor, body)
        action = "submit" if route == "/invoices" else body["decision"]
        db.execute("""INSERT INTO history
            (at_utc,case_id,actor,action,old_status,new_status,note,request_key)
            VALUES (?,?,?,?,?,?,?,?)""",
            (datetime.now(timezone.utc).isoformat(), case_id, actor, action, old, state, note, key))
        row = dict(db.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone())
        result = {k: v for k, v in row.items() if k != "reviewer"}
        db.execute("INSERT INTO requests VALUES (?,?,?)", (key, payload, json.dumps(result)))
        return result


def records(path, route):
    queries = {
        "/queue": """SELECT id,supplier,invoice,po,cents,submitter,status,reason FROM cases
                     WHERE status IN ('REVIEW','SECOND_REVIEW') ORDER BY id""",
        "/audit": "SELECT * FROM history ORDER BY seq",
    }
    require(route in queries, 404, "Unknown endpoint")
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(queries[route])]
