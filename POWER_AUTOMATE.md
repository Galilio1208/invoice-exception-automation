# Power Automate sandbox integration

The [OpenAPI 2.0 definition](connector.swagger.json) describes the local HTTP contract. The Python server binds to loopback. A cloud flow cannot reach that address. The connector is a template for an isolated test environment and has not been imported into a Microsoft tenant.

## Prepare the connector draft offline

```sh
python prepare_connector.py sandbox.example.invalid > connector.draft.json
```

The reserved example domain keeps the template disconnected. Replace it with the approved adapter hostname in a private sandbox. The generator removes both demo actor parameters, sets HTTPS, preserves idempotency headers and adds amount and note bounds. [Tests](test_controls.py) check that all four operations remain. Credentials, flow bindings and delegated identity configuration belong in the tenant. The draft has no authentication configuration and must stay disconnected until the security review is complete.

## Configure a sandbox

1. Run the local tests first. Use synthetic invoices exclusively. Keep the local service private. It trusts a caller-supplied actor and offers no authentication.
2. For a Power Platform trial, have a sandbox administrator provide an authenticated HTTPS adapter in front of a private instance. Use a gateway if required. The adapter must authenticate each caller, discard any incoming demo actor header and map the verified identity to the approved role. Restrict audit access and log rejected requests separately. Never expose the unprotected Python listener.
3. Generate a local draft using the approved adapter hostname. In Power Automate, open **Custom connectors → New custom connector → Import an OpenAPI file**. Import the copy, configure the adapter’s authentication under **Security**, review the four operations under **Definition** and create the connector. The environment needs permission and licensing for custom connectors.
4. Test the intake and queue operations on a fresh test database. Use the first entry of [invoices.csv](invoices.csv) with an integer amount. The column `key` supplies the Idempotency-Key header. The local `actor` column is test metadata, never an invoice field.

## Build the flows

**Intake.** Start with a manual trigger and a single synthetic invoice. Map supplier, invoice, PO, currency and integer cents into **SubmitInvoice**. Use a durable upstream message ID as the request key, for example `intake-03`. Persist that same key through retries. Switch on the returned status. End matched cases, route blocked cases to a reconciliation list and leave review cases in the API queue. Do not create a payment or ERP step.

**Review.** Use **ListPending** and a scheduled flow with concurrency one. Keep a unique work item per case ID and current stage so polling cannot start duplicate approvals. For `REVIEW`, assign a reviewer other than the submitter. For `SECOND_REVIEW`, assign a controller. Require an explanation. Submit **RecordDecision** from a delegated user connection or have the adapter verify a signed approval record including the actual responder and case. The flow owner’s identity alone cannot represent the reviewer. Pass `approve` or `reject` and a stable response key such as `approval-4-stage2-vote1`.

**Reconcile.** Compare **ListHistory** against the upstream message log daily. Track new cases, blocked value, outstanding stages and oldest open review. A replay returns the original response, which might predate a later decision. Recheck the current queue before assigning work.

| Failure | Flow behavior |
| --- | --- |
| 400 or 415 | Correct the input contract before retrying. |
| 403 | Verify the signer and permitted role. Keep the case pending. |
| 404 or 409 | Reconcile case, payload and key. Never mint a key to bypass a conflict. |
| Timeout or 5xx | Retry with bounded exponential backoff and the same key. Escalate unresolved failures. |

[Microsoft guide to importing an OpenAPI definition](https://learn.microsoft.com/en-us/connectors/custom-connectors/define-openapi-definition)
