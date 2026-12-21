# Accounts payable | Invoice exception automation

[Interactive case study](https://galilio1208.github.io/Galilio1208/cases/invoices.html) · [2-minute walkthrough](https://galilio1208.github.io/Galilio1208/cases/invoices.html#film) · [Requirements and rollout](IMPLEMENTATION.md) · [Download offline simulator](dashboard.html?raw=true) · [Case register](case_register.csv)

[![Verify analysis](https://github.com/Galilio1208/invoice-exception-automation/actions/workflows/analysis.yml/badge.svg?branch=main)](https://github.com/Galilio1208/invoice-exception-automation/actions/workflows/analysis.yml) · [Portfolio](https://galilio1208.github.io/Galilio1208/) · [All six studies](https://github.com/Galilio1208/Galilio1208/tree/main/projects)

**Python · SQLite · HTTP API · [Power Automate connector](connector.swagger.json)**

Which invoices can pass a three-way match, and which require evidence or an independent sign-off? This local prototype compares a synthetic invoice against a purchase order and a full-receipt flag. It records the decision and stops before payment.

![Eight synthetic invoice cases split into two automatic matches, three manual reviews and three hard blocks](routing.svg)

## Decision for an AP lead

In the [ten-request replay](invoices.csv), one retry returned its original response and one duplicate invoice was refused. Of the eight cases, **two matched automatically** and **three required review**. The remaining **$10,500 across three blocks** involved a missing receipt, excessive variance or a supplier mismatch. Give those cases to reconciliation before expanding reviewer permissions. The blocked amount measures exposure awaiting investigation. No cost savings are assumed.

Four decisions closed the three reviews. One $15,000 invoice needed two distinct signers. [Inspect all 12 recorded transitions](example.json). The cases were selected to exercise the controls. Their frequencies cannot predict production workload.

### Explore the controls

Open the [simulator](https://galilio1208.github.io/Galilio1208/cases/invoices.html), choose INV004 and select **Simulate routing**. Approve as Bea and try the same signer again. Only Dev can complete the controller stage. Remove the receipt to see why the invoice must go to reconciliation. Switch to **Recorded history** to inspect the original event sequence. These changes stay in memory.

The eight invoices total **$31,045**. The three entering review total $18,740. One $15,000 invoice accounts for 80% of that review value and two of the four reviewer actions. Test controller availability before introducing the second approval in a live queue.

## Control rules and acceptance criteria

The [policy](workflow.py) assumes one full invoice per PO, positive USD cents and absolute price differences. The thresholds are illustrative.

| Condition | Expected behavior |
| --- | --- |
| Same key, actor, route and body | Return the first response with no extra case or audit event. Changed payload under the same key returns 409. |
| Repeated supplier and invoice number | Reject even under a fresh key. Comparison ignores case, spaces and hyphens. |
| Unknown PO, wrong supplier, missing receipt or reserved PO | Block the invoice. Reviewers cannot override it. |
| Difference above $500 **or** 10% | Block it. This rule precedes all approvals. |
| Order or invoice of $10,000 or more | Require an independent reviewer and a controller. Either may reject. |
| Other differences above $5 **or** 1% | Require one independent review. All smaller differences match automatically. |
| Missing evidence note, self-approval or decision on a closed case | Reject the request without changing state. |

SQLite serializes writes so the key, state transition and history entry commit together. A matched, approved or pending case reserves its PO. Blocked and rejected cases release the order but retain their invoice identity. Correcting that same invoice requires a separate remediation process outside this demo.

## Reproduce in Python 3.12

No packages or credentials are required. The replay uses a temporary database and regenerates `example.json`. The tests also exercise all four endpoints on an ephemeral loopback port.

```sh
python demo.py
python controls.py
python -m unittest -v
python server.py
```

The optional server uses a persistent local `demo.sqlite`. In a second terminal, submit a review case and repeat the same request to test replay behavior.

```sh
curl -s http://127.0.0.1:8765/invoices \
  -H 'Content-Type: application/json' -H 'X-Demo-Actor: bea' \
  -H 'Idempotency-Key: intake-03' \
  -d '{"supplier":"EAST","invoice":"INV-003","po":"PO03","cents":249000,"currency":"USD"}'
curl -s http://127.0.0.1:8765/queue
curl -s http://127.0.0.1:8765/audit
```

Use the returned ID with `POST /decisions`, an independent actor, a new key and a JSON body containing `id`, `decision` and `note`. The synthetic users are Alex (clerk), Bea and Cam (reviewers), and Dev (controller). Header values use lowercase names.

## Reconciliation and release checks

Run `python controls.py --check` to compare a fresh replay with the published register and dashboard. For an existing local sample database, run `python controls.py --database demo.sqlite` to check it in read-only mode. The verifier replays the committed requests against a new temporary database, then compares decisions, case details and cached responses. It prints counts and never publishes the local database.

This check assumes the same policy, users and purchase orders as the original run. It ignores generated timestamps. An independent audit store would still be needed to detect coordinated changes to the database.

## Integration boundary

The local demo trusts actor headers and records successful transitions only. Its history can be edited by a database administrator. Production use would require verified identities, restricted audit access, tamper-resistant retention, rejected-request logging and live PO and receipt feeds. No external calls, messages, postings or payments are configured.

[Power Automate setup and failure handling](POWER_AUTOMATE.md) · [Test cases](test_workflow.py) · [API implementation](server.py)
