# Phase 5.1B storage, audit and publishing operations

## Isolated Supabase setup

1. Use a dedicated staging project, a separate isolated Django PostgreSQL database,
   and synthetic patient, doctor and organization data. Use project-specific Auth,
   database and Storage credentials. Keep the Supabase secret or legacy service-role
   key in backend settings only. Configure the frontend with a publishable key or
   legacy anon key, and its staging API URL.
2. In the Supabase Storage dashboard or API, create `health-vault` as **private**.
   Set its limit to **10 MiB** and permitted MIME types to `application/pdf`,
   `image/jpeg` and `image/png`. The project-wide limit must accommodate 10 MiB.
   Configure upstream multipart request limits to allow the file plus form overhead.
3. As an authorized database owner, review and apply
   [the Storage policy SQL](supabase/health_vault_storage_policies.sql).
   The restrictive policy denies bucket reads, listing and writes to both
   `anon` and `authenticated`, even in the presence of broader permissive policies.
   The server credential bypasses Storage RLS, so Django performs patient and grant
   authorization. Keep hosted HTTP and client-library debug logging disabled for
   credentials, object URLs, request bodies and medical data.
4. Run `python manage.py migrate` against the isolated Django database. Verify that
   migration 0013 creates the operations table and PostgreSQL append-only trigger.
   Exercise two independent PostgreSQL connections for concurrent grant replacement,
   download versus revocation, and document archival versus download.
5. With synthetic files only, verify patient upload and binary download, anonymous
   and generic authenticated bucket read/list denial, cross-patient denial, permitted
   doctor download, report and prescription scopes, expired and revoked grants,
   deletion and storage failures. For failure tests, use an isolated credential or
   a staging proxy that can safely simulate failures. Confirm the expected audit
   events and the classification of pending operations.

The application checks that the bucket is private before upload and download.
The checked-in SQL and mocked integration tests do not verify a live deployment.

## Storage recovery

An upload commits a cleanup intent before contacting Storage. A successful upload
and matching Storage response are followed by an atomic metadata commit that also
completes the intent. After a confirmed upload and database failure, Django attempts
immediate object cleanup. Unknown upload outcomes wait for reconciliation. A known
key collision is held for manual review. New keys use server-generated UUIDs and
upsert is disabled.

Deletion first commits archival and a deletion job. Archived documents become
inaccessible through Mediqo. HTTP 200 means Storage confirmed the object absent.
HTTP 202 means archival succeeded and physical removal remains pending. Repeated
requests reuse the same job and preserve the original metadata.

```bash
python manage.py reconcile_vault_storage --dry-run
python manage.py reconcile_vault_storage --dry-run --inventory /secure/health-vault-objects.json
python manage.py reconcile_vault_storage --apply --limit 100
```

Run the apply command only against the intended environment. Use a secure inventory
obtained from the same project and bucket. An authorized storage operator can export
a JSON array of `storage.objects.name` values for `health-vault` and protect or
dispose of that file according to local retention policy. The command reports
unknown objects, missing active files and archived objects without pending jobs as
counts. Inventory entries cannot authorize deletion. The command retries only
known jobs with server-shaped keys and matching archival state. It never removes a
key referenced by active metadata. Unknown objects and failures held for manual
review require authorized investigation.

## Downloads and audit

Existing patient and doctor download routes now return authenticated attachments.
The Gunicorn WSGI deployment streams the private Storage body in bounded chunks
through Django. It holds a web worker and an upstream connection during transfer.
The frontend buffers the downloaded file in a browser blob to initiate an
authenticated attachment download. A switch to ASGI needs a separate streaming
compatibility check. Responses include no-store, private cache controls and
`nosniff`. New requests recheck ownership, account state and applicable grants.

Revocation blocks new requests. Files already downloaded and transfers already
authorized can continue to exist. Signed URLs from releases before Phase 5.1B may
remain valid until expiry. If an incident calls for invalidating legacy links,
evaluate Storage signing-key revocation and cache invalidation in the affected
project as a separate authorized operation.

The audit event names distinguish request, deny, authorize, stream start, stream
completion and stream failure. Completion means Django yielded the expected byte
count. It does not establish that a client saved the file. Errors emit a sanitized
application error log and use an inner savepoint, allowing an audit failure to be
alerted on without corrupting the outer transaction. Configure an operational
alert for the audit-write failure message. Audit metadata uses an allowlist.
Historical audit rows are preserved and their API details are filtered on output.
IP logging records the socket peer and does not trust forwarded headers. Behind
a reverse proxy this can identify the proxy.

The audit ORM and Django Admin block application mutation. The PostgreSQL migration
blocks row updates and deletes. These protections can also block hard deletion of
referenced users or organizations when Django would null their audit references.
Use the existing account and organization lifecycle controls for routine
offboarding. Use separate runtime and migration roles where practical. Privileged
operators with schema ownership, trigger controls or TRUNCATE privileges and
backup/restore access remain outside the append-only guarantee.

The PDF and image readers validate structure and reduce malformed upload risk.
Malware scanning, quarantine and deployment-level upload/worker limits remain
production security requirements.

## Publishing and consent

Organizations save drafts then submit for review. Review actions carry the story's
current `updated_at` value as `review_version`; edits invalidate an outstanding
review. Material changes remove public visibility and require a fresh submission.
The public list, detail and hospital profile all use the same visibility rules.
Legacy published stories with no reviewer are hidden and can be submitted for
review. Existing story and document rows remain intact.

The success-story consent attestation uses a strict JSON boolean. Submission and
approval revalidate it. Withdrawing consent archives the story immediately. The
attestation records the organization's statement only. It does not store consent
evidence, establish identity, detect patient information in free text, or establish
legally sufficient consent. Reviewers must inspect all public text and images.
