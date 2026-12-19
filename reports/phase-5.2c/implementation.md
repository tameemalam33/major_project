# Mediqo Phase 5.2C implementation report

## Summary and scope

Phase 5.2C replaces the patient dashboard with a responsive Personal Healthcare Hub. It brings the existing care workflows into one patient workspace with grouped navigation, an authorized overview, facility discovery and booking, appointment management, Health Vault, Access Control, clinician records, digital prescriptions, and account settings.

Verification used controlled fixtures as requested. The clinician Vault focus check was the only clinician UI change. Phase 5.2D and the deferred scheduling engine remain outside this implementation.

## Starting baseline and audit

| Check | Verified starting state |
| --- | --- |
| Frontend tests | 8 passed |
| Backend suite | 167 discovered, 164 passed, 3 PostgreSQL-only cases skipped on isolated SQLite |
| Core migrations | All 13 applied to an isolated in-memory database |
| Application tables | 19 concrete core models plus 2 Django auth relationship tables |
| Production entry | 266.03 kB minified, 82.53 kB gzip |

The starting shell already supported role verification, protected history routes, collapsible desktop and mobile navigation, theme tokens, and shared dialogs. The patient dashboard duplicated both public directories. Its overview had appointment data only. Medical Records queried clinical records but dropped vitals and prescriptions from its display, then fetched full appointments when consultation notes were empty. Health Vault loaded general health information before its document list and housed permissions in an internal tab. Several actions had generic failures or browser alerts. The dormant standalone profile component was outside the active patient route.

The first configured backend test attempt encountered an existing in-use `test_postgres` database and failed during Django's conventional test-database recreation step. Regression and migration checks then ran against isolated SQLite. The live schema and environment were outside the fixture verification.

## Patient workspace

| Area | Delivered behavior |
| --- | --- |
| Navigation | Workspace, My Health, Privacy and Safety, and Account groupings. Access Control has a protected route. Desktop collapse, mobile drawer, active states, browser history, refresh, session isolation, and logout use the existing workspace. |
| Overview | Personalized greeting, doctor discovery, actual appointment counts and next visit, recent documents and digital prescriptions, latest vitals, active permission count, and recent clinical or upload activity. Records link to their destination within the hub. Empty states describe how each item appears. |
| Discovery | Shared public doctor and facility directories, search, specialty, city, maximum fee and facility type filters, and in-workspace profile links. Doctor/facility affiliations come from public APIs. |
| Appointments | Upcoming, previous, pending, confirmed, completed, cancelled, and all views. Cards show the provider, organization, date, time and server status. Details and confirmation dialogs support the existing cancellation endpoint. Legacy home visits can appear in history. |
| Booking | Facility-only form with live slot responses, an appointment summary, required fields, pending feedback, and backend-confirmed request receipt. A slot conflict clears the selected slot and refreshes availability. |
| Health Vault | Document library with grid and list views, search, categories, sorting, neutral file illustrations, an audited detail request, authenticated download, archive-first deletion, and a link to Access Control. The existing health timeline remains available in the Vault. |
| Upload | File chooser and drag-and-drop, title, date, category and description, file size and type checks, measured transfer progress, a distinct server-processing state, and clear failure feedback. Success requires the upload endpoint to return HTTP 201 with a document ID. |
| Access Control | Active grants, prior permissions, and available audit history. The grant dialog uses confirmed or completed care appointments, defaults to Documents only, explains the four scopes, supports time-limited and indefinite grants, and requires explicit consent. Revocation is confirmed separately. |
| Medical Records | Chronological consultation and vital entries, clinician and organization details, notes and readings authorized by the existing records endpoint, and related appointment or prescription links when the records share an appointment. Uploaded files have a separate Vault entry point. |
| Prescriptions | Doctor-issued prescriptions with provider, facility, date, available diagnosis, medicines, dosage, frequency, duration, and instructions. Fields are shown as recorded. Uploaded prescription documents remain in Health Vault. |
| Profile and settings | Django-backed name and phone edits, account email display, local theme preference, Supabase password reset email, and confirmed sign-out. Django retains patient edits when a subsequent verification sees older signup metadata. |

### Scheduling finding

The existing facility booking endpoint rejects overlapping appointment intervals across a doctor's organizations. The legacy rescheduling endpoint checks matching start times, which can miss overlapping appointments with different start times or durations. The patient workspace offers cancellation and leaves rescheduling deferred to Phase 6A. Same-day slot comparison still follows the scheduler's current Django UTC clock.

### Vault reliability and deletion

The upload path commits a storage-operation intent before writing to the private bucket. It verifies the bucket, sends a non-upserting upload, writes document metadata in a durable database transaction, and completes the intent when metadata commits. A storage failure leaves a sanitized journal outcome. A metadata failure after a successful write triggers cleanup, with delayed reconciliation if cleanup remains uncertain. A retry uses a new object key, so a lost response after commit can result in a duplicate if the user submits the same file again. The UI makes one request per submission and can refresh the library after an uncertain attempt.

The installed SDK config uses a 5-second connect timeout and 20-second read/write/pool timeouts. Secure streaming uses a 5-second connect timeout and a 15-second timeout for other phases. The browser upload times out after 120 seconds. These settings are bounds on individual phases or the browser request. They do not identify the cause of the historical intermittent HTTP 503. Controlled regressions cover storage failure, metadata failure, journal cleanup, replay conflict, invalid content, private-bucket checks and binary streaming. The historical live failure remains unresolved pending live evidence.

Deletion first archives the document and then reconciles the stored object. A successful archive immediately removes the document from the accessible list. HTTP 202 displays physical removal as pending and offers an idempotent check in the open Vault view. HTTP 200 with completed status confirms object removal. Unconfirmed responses show recovery guidance. The server journal continues reconciliation across navigation and refresh.

### Revocation and stale display

Django checks the current grant and care relationship on protected clinician Vault requests. Controlled backend tests verify denial after revocation or expiry. The doctor workspace clears data when hidden, validates again on tab return, and also revalidates on window focus when the last check is at least ten seconds old. The existing visible-tab interval remains 30 seconds. Revalidation cancels the prior view request and clears the display before a new response. Downloads recheck the current browser session before handing the received blob to the browser.

An already visible view can retain data until the next check, nominally up to 30 seconds in an active tab. Browser scheduling and already authorized responses affect timing. Files already downloaded remain with their recipients. A controlled clinician browser check opened a shared report, advanced the focus-check clock by 11 seconds, simulated a revoked grant response, and verified that the report cleared on focus and a denial appeared. Live clinician-tab timing was unverified.

## Backend, requests and data protection

| Controlled comparison | Before | After |
| --- | --- | --- |
| Legacy appointment overview SQL, including local user lookup | 8 statements in a replay of the prior queries | 4 statements in regression test |
| Patient overview API | 1 patient overview call after account verification | 1 enriched patient overview call after account verification. 11 SQL statements in the test transaction, including audit savepoint and release |
| Five Vault documents with provider and facility | 22 SQL statements in a replay of the prior serializer and relationship loading | 2 SQL statements in regression test |
| Vault entry and filters | General Vault overview first, then a list and further requests on category or search changes | 1 document list on entry, no list calls for local filter, sort or view changes |
| Patient doctor discovery | A request for each filter change | 1 public list request for search/filter and return from profile during the short in-memory public cache window |
| Records | 1 clinical-records request and a conditional appointments fallback. Per-row patient-name lookups for consultation and vital entries | 1 clinical-records request with eagerly loaded patients. Its prescriptions link via existing appointment identifiers |
| Profile update | PATCH then GET | PATCH result updates the form and workspace name |

Django changes are confined to the opt-in overview projection and audit value, appointment count aggregation, patient document and records relationship loading, prescription appointment linkage, and patient profile metadata initialization. The overview sends at most three document summaries and three prescription summaries. It leaves complete records in their respective workspaces. Existing ownership and tenant checks, doctor scopes, audited streams, private-bucket enforcement, file parsers, upload journal and deletion reconciliation remain in use. Protected data is held in memory for the current workspace. The directory cache contains public records only.

## Browser, accessibility and performance verification

Headless Chrome served the before and after production builds through the same controlled fixture. The browser intercepted auth and application API requests and blocked other outbound traffic. Timing values below are medians from five fresh browser contexts per route at 1440 px. The patient test established a synthetic session before timing a full workspace load. Startup JavaScript is the total size of the unique requested minified scripts.

| Laboratory metric | Before | After |
| --- | ---: | ---: |
| Main entry minified | 266.03 kB | 254.80 kB |
| Main entry gzip | 82.53 kB | 79.30 kB |
| Public landing startup JavaScript | 489.10 kB | 484.95 kB |
| Public landing DOMContentLoaded | 64.5 ms | 63.4 ms |
| Public landing LCP | 176 ms | 172 ms |
| Public landing CLS | 0 | 0 |
| Public landing API requests | 3 | 3 |
| Patient overview startup JavaScript | 515.02 kB | 506.67 kB |
| Patient overview DOMContentLoaded | 44.4 ms | 53.1 ms |
| Patient overview LCP | 396 ms | 412 ms |
| Patient overview CLS | 0 | 0 |
| Patient overview API requests | 2 | 2 |

The overview adds clinical content while retaining one verification request and one overview request. Patient sections and the workspace shell load separately from the public landing page. These measurements describe local fixture behavior. Real-user INP and the 100 ms interaction feedback target were unmeasured. The earlier reported 220 ms doctor and 126 ms hospital discovery API medians were live development figures and were outside this fixture comparison.

| Controlled coverage | Result |
| --- | --- |
| Responsive layouts | 11 screens at each of 360, 390, 768, 1024, and 1440 px. No horizontal overflow in the tested fixtures. |
| Navigation and authentication | Synthetic sign-in and logout, protected refresh, browser Back and Forward, sidebar collapse, mobile drawer, and cross-role denial passed. |
| Discovery and booking | Search and filters, public profiles and affiliations, facility booking conflict and retry, pending success, appointment history and cancellation passed. |
| Document lifecycle | Filtering and list view, authenticated download with byte-for-byte comparison, rejected upload response, successful upload, pending archival, physical confirmation, timeline and inaccessible document response passed. The stubbed browser responses and Django's actual synthetic file validation were checked separately. |
| Care data and account | Access consent and scope choices, indefinite grant, revocation and history, clinician notes, prescriptions, profile save, theme and password reset request passed. |
| Keyboard and accessibility | Mobile dialog opening with Enter and dismissal with Escape, focus return to the trigger, dialog widths, visible navigation, named form controls, reduced-motion behavior and a retryable error state were exercised. Light-theme normal text and button sample contrast measured 5.35:1 to 15.68:1. The sampled control border measured 3.17:1 against white. A full assistive-technology audit was outside this verification. |

| Page | Desktop | Mobile |
| --- | --- | --- |
| Patient overview | [Desktop overview](overview-desktop.png) | [Mobile overview](overview-mobile.png) |
| Health Vault | [Desktop Health Vault](vault-desktop.png) | [Mobile Health Vault](vault-mobile.png) |

## Checks, dependencies and database

- Django regression suite on isolated SQLite passed 167 tests out of 170 discovered. Three PostgreSQL-only tests were skipped.
- Frontend suite passed 13 tests, including five focused Phase 5.2C tests.
- Django system checks, migration consistency, TypeScript build, Vite production build, and Git diff validation completed. The production credential scan found zero server credentials in 37 compiled files. Oxlint reported existing warnings with zero errors.
- Package manifests and lockfiles were left intact. The browser harness uses the workstation's preinstalled Python Playwright and Chrome.
- Phase 5.2C adds no schema migrations or infrastructure changes. Controlled database and browser fixtures are disposable. This phase was left in the working tree.

## Files

| Type | Files |
| --- | --- |
| Backend updates | `backend/core/views.py`, `backend/core/clinical_services.py`, `backend/core/test_phase_51b.py` |
| Shared frontend updates | `frontend/src/app/App.tsx`, `Workspace.tsx`, `routes.ts`, `useAccount.ts`, and `frontend/src/lib/vaultDownload.ts` |
| Discovery updates | `frontend/src/features/public/Directory.tsx`, `PublicCards.tsx`, `PublicProfile.tsx`, `data.ts`, `usePublicResource.ts` |
| Appointment and booking updates | `frontend/src/features/appointments/AppointmentDetails.tsx`, `AppointmentHistory.tsx`, `BookingPage.tsx`, `BookingPage.css` |
| Patient updates | `frontend/src/features/patient/PatientDashboard.tsx` and `HealthVault.tsx` |
| New patient files | `frontend/src/features/patient/AccessControl.tsx`, `MedicalRecords.tsx`, `PatientAccount.tsx`, `PatientOverview.tsx`, `PatientUI.tsx`, `Prescriptions.tsx`, `VaultUpload.tsx`, `patient.css`, `patientData.ts`, `patientRequest.ts` |
| Clinician update | `frontend/src/features/doctors/DoctorDashboard.tsx` |
| Verification and report | `frontend/tests/patient.test.mjs`, `frontend/tests/patient_browser.py`, this report and four screenshots |
| Files deleted by this phase | None |

## Remaining and unverified work

- PostgreSQL-only concurrency cases, production real-user Web Vitals, live discovery latency, live upload/download throughput, and live clinician-tab revocation timing were outside the approved fixture run.
- Large Vault libraries and clinical histories still use the existing list endpoints. Their large-account payload and latency were unmeasured.
- The historical live upload 503 and the legacy rescheduling overlap inconsistency remain open.
- The grouped navigation and feature-level lazy loading give Phase 5.2D a defined extension point. Future tools remain outside the patient navigation.
