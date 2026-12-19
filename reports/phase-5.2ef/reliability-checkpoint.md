# Sprint 1 Health Vault reliability checkpoint

**The historical intermittent HTTP 503 remains unclassified.** The original staging reproduction recorded an application 503 after two successful uploads. It did not capture a Supabase request ID or the failing stage, and the local server log has no matching entry. This checkpoint fixed two replay defects and verified recovery with a real Storage write followed by an injected response loss.

| Finding | Fix and evidence |
| --- | --- |
| One attempt could reserve two objects when its file extension changed | The journal now reserves the attempt once per active patient under a short PostgreSQL row lock. Existing paths and format checks still apply. Concurrent PDF and JPEG submissions using one attempt returned HTTP 201 and 200 in staging. A later replay returned the committed document ID. |
| A validation response during an ambiguous replay could clear the browser’s attempt ID | The upload dialog keeps that attempt until the API explicitly confirms another submission is safe. A focused Chrome test exercised a lost response, a replay-time validation error, the displayed support reference, and successful recovery with the original attempt. |
| Failures lacked end-to-end diagnostics | Each upload has a server-generated reference in `X-Vault-Request-ID`, structured UTC logs, and its upload audit event when available. Auth, validation, journal, Storage preflight and write, metadata transaction, and cleanup have separate timings or failure stages. Outbound Supabase calls carry the trace ID and record returned provider IDs, HTTP status and time to response headers. The structured diagnostic events omit file content, filenames, object paths, user identifiers and credentials. |
| Connection failures and lost responses previously shared broad outcomes | The application distinguishes Auth availability, Storage HTTP failures, connection and timeout types, invalid upstream responses, and database or file errors. A failure before the write can prompt safe resubmission. A write with an uncertain result keeps the existing journal and requires a manual check. |

## Verification

| Check | Result |
| --- | --- |
| Bounded staging uploads through Django with real Supabase Auth and private Storage | 6 of 6 ordinary uploads returned HTTP 201, with two each for PDF, JPEG and PNG. Staging returned Supabase correlation IDs for Auth, bucket preflight and object upload. |
| Ambiguous response after a real Storage write | Injected HTTP 503 after Storage returned 200. Replay returned HTTP 409 pending and made one Storage write in total. Reconciliation confirmed removal. A subsequent replay authorized a new submission, which returned HTTP 201. |
| Binary integrity and cleanup | 8 byte-for-byte downloads verified. One synthetic Auth identity and all 10 possible synthetic object keys were confirmed absent. Local fixture records and journals used a disposable PostgreSQL database. |
| Focused and full backend suites | 46 focused tests and 201 full regression tests passed on PostgreSQL 17.12. The full run includes all four PostgreSQL invariants. Zero failures or skips. |
| Frontend | 18 regression tests passed. TypeScript and the production build passed. The targeted Vault browser flow passed at 390 px. |
| Configuration | Django system checks and migration checks passed. The schema remains at 13 core migrations and 19 application models. |

Across the eight committed staging uploads, median Django upload time was 1,038 ms. Median Auth, Storage preflight and Storage write times were 282 ms, 310 ms and 245 ms. These are small-fixture measurements using local Django and PostgreSQL with staging Auth and Storage. The injected response-loss trace was `a2e0469bb1d644ee8cebcf2f47913e04`, and the corresponding Storage upload returned HTTP 200 under Supabase request ID `01a2661c-f1e3-7146-988d-5d5d9c247131`.

## Remaining blocker and readiness

**Sprint 2 remains on hold under the current reliability gate.** The clean ordinary uploads show that the workflow worked during the test window. The injected failure demonstrates safe recovery. Neither observation identifies the source of the prior spontaneous 503.

To correlate the original incident, use the authorized staging project’s API Gateway and Storage logs around **December 10, 2026, 23:10 IST (17:40 UTC), plus or minus five minutes**. The time is approximate. Share the timestamp, service, request ID, HTTP method and status, duration, and sanitized error code for matching synthetic events. If that window has expired, capture the next failure’s UTC timestamp and Mediqo reference so the operator can locate its structured event and use its Supabase request IDs or trace ID in Logs Explorer. When an error has no Mediqo reference, the ingress log for its timestamp and upload route is the starting point. This session has staging Auth and Storage access. Provider log access requires separate project permissions. [Supabase log correlation](https://supabase.com/docs/guides/observability/advanced-log-filtering#correlate-requests)

An ambiguous upload can remain pending until reconciliation runs. Inbox delivery, hosted performance and full WCAG conformance remain separate deployment-readiness checkpoints.
