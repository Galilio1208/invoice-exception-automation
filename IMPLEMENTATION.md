# Accounts payable | Exception routing and control design

[Case study](README.md) · [Case register](case_register.csv) · [Decision history](example.json) · [Power Automate setup](POWER_AUTOMATE.md)

**Decision requested — pilot intake and exception routing in shadow mode.** Keep payment and posting outside the pilot. The eight fictional invoices include $10,500 in hard blocks and a $15,000 invoice that requires a second signer. Confirm both supplier reconciliation and controller cover before widening access.

## Business requirements and ownership

The proposed process replaces an assumed shared review queue with separate routes for matches, evidence requests and approvals. Confirm the actual intake channels and escalation times with AP during discovery.

| ID and user need | Business rule | Proposed owner and acceptance example |
| --- | --- | --- |
| A1 · An intake clerk needs safe retries | Reuse a stable request key. Separately enforce a normalised supplier and invoice identity | Integration lead replays intake-01. It returns the original result. Intake-09 is refused as a duplicate. [Attempts](example.json) |
| A2 · AP needs consistent tolerances | Compare absolute cents and percentage variance against the authorised order. Supplier and receipt controls take priority | AP lead verifies INV002 matches at exactly $5 above the $800 order. A further cent routes to review. [Boundary tests](test_workflow.py) |
| A3 · Procurement needs an evidence queue | Block missing receipts, supplier mismatches, reserved or unknown orders and intolerable variance | Reconciliation owner inspects INV005, INV006 and INV008 in the [register](case_register.csv). No reviewer can override a block |
| A4 · Finance needs separation of duties | Prevent self-approval. Require a distinct controller if the invoice or order reaches $10,000 | Controller verifies INV004 moves from review to second review with Bea, then approval with Dev. [Events 4, 10 and 11](example.json) |
| A5 · Audit needs reproducible outcomes | Compare every committed request with a clean replay and verify the stored state | Data lead checks that changing a signer, cached response or blocked status stops [reconciliation](test_controls.py) |

## Architecture and process flow

```mermaid
flowchart TD
  A[Synthetic intake or loopback HTTP] --> B{Request key already seen?}
  B -->|Yes| C[Return cached result or reject changed request]
  B -->|No| D{Valid role, fields and unique invoice?}
  D -->|No| E[Refuse request without changing state]
  D -->|Yes| F[Match supplier, receipt, order and price]
  F --> G[SQLite transaction for case, history and response]
  G --> H{Initial route}
  H -->|Matched| I[End with reserved order]
  H -->|Blocked| J[Reconciliation outside approval flow]
  H -->|Review| K[Independent reviewer]
  K -->|High value approved| L[Controller]
  K -->|Other approval or rejection| M[Record final decision]
  L --> M
  M --> N[Replay committed requests and reconcile]
  G --> N
  N --> O[Fixture register and offline simulator]
```

Each decision updates the case, adds one transition and caches one response atomically. The [worker](workflow.py) reserves a purchase order during review and after approval or matching. A rejected or blocked invoice keeps its identity while releasing its order. A corrected invoice with that identity needs an approved remediation process.

## Evidence and interpretation

| Measure | Calculation | Synthetic replay |
| --- | --- | ---: |
| Intake disposition | Requests less replayed and duplicate submissions | 10 − 1 − 1 = 8 cases |
| Automatic match rate | Matched cases divided by unique cases | 2 / 8 = 25% |
| Review workload | Decisions across cases initially in review | 4 decisions for 3 cases |
| Blocked exposure | Sum invoice value for blocked cases, each counted once | $10,500 |
| Outstanding reviews | Cases awaiting an independent signer after the replay | 0 |

**Reconciliation still has three cases to investigate.** An empty approval queue can coexist with blocked invoices. Track blocked age separately from reviewer turnaround. The test fixture has deliberately selected paths and cannot establish production volumes, time savings or fraud losses.

## Staged delivery and acceptance

1. **Local control review.** Run `python demo.py`, `python controls.py --check` and `python -m unittest -v`. The [reconciler](controls.py) checks 12 committed requests against 12 transitions. Keep the original policies and order snapshot available. The check excludes timestamps and cannot establish tamper resistance.
2. **Power Automate sandbox.** Prepare the [HTTPS connector draft](prepare_connector.py) and configure a verified identity adapter using the [integration guide](POWER_AUTOMATE.md). Require one work item per case and stage. Test lost responses, duplicate messages and controller unavailability. Log refused requests separately. The local API trusts demo actor headers and must remain private.
3. **Shadow comparison.** AP independently records manual dispositions and handling minutes by route. Review every difference involving a hard block or signer. Estimate benefit from measured minutes saved multiplied by loaded labour cost, less licence, hosting and exception handling costs. Count neither blocked value nor time awaiting a supplier as savings.
4. **Release or hold.** Require finance approval of tolerances, an independent audit trail, a correction process and successful identity tests. Stop on duplicate cases, unexpected matches, missing evidence or invalid approvals. Pause flow triggers and reconcile open work with the original queue before resuming.

The connector, staffing assumptions and rollout remain proposals. Partial receipts, multi-invoice orders, taxes, foreign currencies and live ERP interfaces are outside this prototype.
