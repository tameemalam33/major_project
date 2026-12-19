# Mediqo Sprint 1 · Phases 5.2E and 5.2F

## Implementation

| Area | Delivered |
| --- | --- |
| Organization overview | Organization approval and identity, active staff and department counts, appointment status totals, publishing activity, and links to operational pages. |
| Organization staff | Doctor and nurse directory with role, membership, credential and department filters. Staff setup, facility suspension and reactivation, and doctor department assignment use the existing roster. Professional verification remains a platform decision. |
| Organization appointments and availability | Tenant-scoped appointment search, status and date filters, and paginated operational details. Appointment decisions remain in the clinician and patient workspaces. Existing administrative availability and department controls remain available. |
| Hospital profile | Public description, contact and location, logo and cover URLs, facilities, specialties, operating hours, preview and public view. Saving an approved facility publishes its updated fields. |
| Healthcare Stories | Drafts, editing, submission, version-aware review, rejection feedback, consent withdrawal, and archive. Public visibility requires approval of the current submitted version and applicable patient consent. |
| Super Admin | Platform totals and queues, recent registrations, organization reviews and lifecycle, account directory and lifecycle, professional verification, versioned story moderation and removal, and filtered sanitized audit events. Organization setup requests send recovery instructions directly to the applicant. |
| Shared workspace | Persistent role navigation, URL-based organization context, protected routes, server-confirmed mutations, responsive cards and tables, loading and failure states, keyboard controls, pending feedback, toasts, theme and logout. |

The current membership model records active and inactive associations. It has no separate membership application queue. Professional verification shows stored qualification, specialization and registration fields. Professional evidence attachments have no existing record. The hospital profile uses public HTTPS URLs for media.

## Backend and regression gate

| Check | Result |
| --- | --- |
| PostgreSQL 17.12 complete regression | **199 passed, 0 failed, 0 skipped** on a disposable loopback database. The pre-sprint PostgreSQL baseline was 177 passed. |
| PostgreSQL-specific invariants | **4 passed**, covering concurrent grant replacement, the one-active-grant constraint, raw audit update and delete rejection, and concurrent upload replay. |
| Frontend tests | **18 passed, 0 failed, 0 skipped**. |
| Django checks and migration consistency | Passed. No new migration or model change. |
| TypeScript, production build and lint | TypeScript and production build passed. Lint passed with 21 warnings. |
| Git and production credentials | Diff check passed. The scan found zero server credentials in 77 production artifacts. |

Organization profile and appointment APIs apply tenant membership checks. Administrator appointment responses identify patients by name and omit patient IDs and phone numbers, including on the existing unpaginated response. Directory endpoints batch related records. Platform lifecycle operations protect privileged accounts and append sanitized audit events. Public doctor discovery, hospital display, availability and booking check active clinician accounts. Supabase outages return a generic HTTP 503 while invalid and revoked tokens remain denied.

## Staging integration

The authorized Supabase project supplied Auth and private Storage. The sprint build and Django fixtures used local infrastructure and a disposable PostgreSQL database. Staging’s configured Django database and deployed application were outside the test path.

| Workflow | Result |
| --- | --- |
| Sign-in and logout | Live Auth logins succeeded for all five roles. Supabase global logout caused Django to reject each old token. |
| Access control | Role and tenant denials, organization switching, and inactive account and suspended membership enforcement passed. Browser checks also exercised protected refresh and cross-role routing. |
| Discovery and clinical care | Public doctor and hospital discovery, booking, acceptance, consultation notes, prescriptions, assigned nurse tasks, and structured vitals passed. |
| Administration and publication | Membership suspension and reactivation, hospital profile publication, organization application approval and lifecycle, applicant Auth provisioning and scoped access, and professional verification passed. |
| Stories | Consent enforcement, stale-version rejection, approval, public visibility, and removal on consent withdrawal passed. |
| Recovery | Staging recovery token exchange, password update and sign-in passed. Organization onboarding exercised real Auth provisioning and recovery with intercepted email transport. Inbox delivery is open. |
| Vault | A staging run verified five uploads, one same-attempt replay, six byte-identical downloads, scope isolation, expiry, revocation, and reconciliation after an injected deletion failure. A later browser run with staging-validated bearer sessions cleared the foreground clinician view **29.48 seconds** after revocation. |
| Cleanup | Synthetic Auth identities were removed, including fixtures from interrupted runs. Exact synthetic Storage keys were verified absent. Local fixture accounts were deactivated before disposable database teardown. |

## Health Vault reliability

| Finding | Outcome |
| --- | --- |
| Intermittent upload HTTP 503 | Reproduced in staging after two successful byte-verified uploads. The local baseline log contained no matching historical event. A later clean five-upload run did not identify the source. The failure remains open pending correlated provider logs for the exact request. |
| Replay and recovery | The backend journals a per-patient attempt before writing. The upload dialog checks the same attempt after an ambiguous response. Controlled tests verified duplicate prevention, failure recovery and clean-up. Deliberately starting a new upload creates a new attempt. |
| Provider interruptions | A separate staging interruption affected Auth validation and cleanup. The API now distinguishes provider unavailability from invalid credentials. Cleanup succeeded when the connection recovered. |
| Doctor revocation | The server rechecks authorization on each protected request. The foreground check runs at 30 seconds while data is visible. Focus can trigger a check after five seconds, and tab return rechecks immediately. The view clears on recheck, expiry, context change, or failed authorization. Previously downloaded files and already authorized in-flight responses can remain available to the recipient. |

## Browser and performance evidence

Controlled Chrome passed **255 route and viewport checks** at 360, 390, 768, 1024 and 1440 px across all six surfaces. The harness checks overflow, control labels, keyboard and focus behavior, reduced motion, protected refresh, Back and Forward, persistent navigation, and loading, empty and failure states. The detailed patient, doctor and nurse scenarios also passed, including the focus and foreground Vault revocation checks. Axe reported zero violations across 102 scans at 390 and 1440 px after correcting the Super Admin metric markup. A full WCAG conformance assessment remains open.

### Startup and navigation

The table shows medians from five fresh headless Chrome contexts per view and build at 1440 px. Both builds used the same local PostgreSQL-backed API fixture and intercepted Auth. Startup JavaScript sums the unique uncompressed scripts requested on load. Navigation feedback measures the sampled link click to the painted active navigation state.

| View | JS, kB | DCL, ms | LCP, ms | CLS | Nav feedback, ms | API calls | Startup SQL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Public landing | 485.47 → 486.08 | 111.1 → 90.3 | 268 → 232 | 0.00 → 0.00 | 11.5 → 10.1 | 3 → 3 | 5 → 5 |
| Patient | 507.68 → 508.97 | 78.5 → 88.3 | 556 → 596 | 0.00 → 0.00 | 10.4 → 10.0 | 2 → 2 | 16 → 16 |
| Doctor | 506.12 → 507.38 | 49.3 → 91.8 | 472 → 548 | 0.00 → 0.00 | 12.0 → 9.9 | 2 → 2 | 14 → 14 |
| Nurse | 504.78 → 506.00 | 44.1 → 87.5 | 456 → 532 | 0.00 → 0.00 | 7.9 → 9.0 | 2 → 2 | 12 → 12 |
| Organization Admin | 504.19 → 509.99 | 54.8 → 92.6 | 616 → 536 | 0.00 → 0.01 | 17.2 → 10.4 | 2 → 2 | 11 → 11 |
| Super Admin | 506.81 → 513.00 | 52.4 → 62.2 | 484 → 480 | 0.00 → 0.00 | 8.5 → 9.8 | 2 → 2 | 7 → 14 |

The new admin overviews add about 6 kB each. Super Admin still makes two startup requests and now loads platform statistics in place of the old applications list. The sampled navigation medians were at most 10.4 ms on the final build. The largest final median LCP was 596 ms, and the largest median CLS was 0.01. Hosted performance and real-user INP remain unmeasured.

| Representative landing API | Fixture median before → after |
| --- | ---: |
| Public doctor directory | 19.2 → 13.3 ms |
| Patient overview | 56.1 → 45.4 ms |
| Doctor overview | 34.9 → 45.6 ms |
| Nurse overview | 36.1 → 50.1 ms |
| Organization overview | 34.6 → 34.8 ms |
| Super Admin landing API | 10.6 → 25.7 ms |

### API response and SQL measurements

The same isolated PostgreSQL fixtures and intercepted authentication were used for local request timings. Five runs supplied each read median. Story approval was measured once. Earlier SQL counts replay the prior query sequence.

| Endpoint | Statements before → after | Local response |
| --- | ---: | ---: |
| Organization dashboard | 11 → 6 | 13.3 ms |
| Organization doctor roster, seven doctors for query counts | 12 → 4 | 7.4 ms with one doctor |
| Organization appointment operations | 4 on the paginated request | 7.0 ms |
| Super Admin account directory | 3 | 5.1 ms |
| Public hospital detail | 8 → 4 | 9.7 ms |
| Public doctor detail | 4 → 2 | 6.4 ms |
| Organization story library | 5 | 8.5 ms |
| Super Admin story queue and detail | 2 each | 3.5 ms and 5.4 ms |
| Story approval | 12 | 14.9 ms |

With real staging Auth and local Django, median profile synchronization was 107.6 ms across seven requests. Public discovery calls without Auth took 14.7 ms for doctors and 11.8 ms for hospitals in one local sample each.

| Screenshot | Desktop | Mobile |
| --- | --- | --- |
| Organization Admin | [Overview](organization-overview-desktop.png) | [Overview](organization-overview-mobile.png) |
| Super Admin | [Overview](admin-overview-desktop.png) | [Overview](admin-overview-mobile.png) |

## Changed files and readiness

| Files | Change |
| --- | --- |
| `frontend/src/features/organization/`, `frontend/src/features/superadmin/` | Admin views, forms, tables, role CSS, and settings. |
| `frontend/src/app/App.tsx`, `Workspace.tsx`, `routes.ts` | Workspace routing, navigation and organization context. |
| `frontend/src/features/patient/VaultUpload.tsx`, `HealthVault.tsx`, `frontend/src/features/doctors/DoctorVault.tsx` | Upload replay and clinician permission revalidation. |
| `backend/core/views.py`, `urls.py`, `serializers.py`, `vault_services.py`, `vault_storage.py`, `clinical_services.py` | Scoped admin workflows, visibility, transport and Vault handling. |
| `backend/core/test_admin_organization.py`, `test_superadmin_workspace.py`, `test_phase_51a.py`, `test_phase_51b.py`, `test_postgresql_invariants.py`, `test_supabase_client.py`, `publishing_tests.py`, `frontend/tests/` | API, PostgreSQL, route and browser regression coverage. |

Sprint 1 adds no dependency, migration, or deployed infrastructure changes. The work is in the existing working tree.

**Sprint 2 readiness is on hold.** PostgreSQL and the tested authorization paths passed. The reproduced staging upload 503 still needs a correlated provider trace and repeatable resolution. Inbox delivery and hosted performance also remain open.

The [final reliability checkpoint](reliability-checkpoint.md) records the follow-up fixes, staging recovery test, updated regression counts, and remaining provider-log blocker.
