# Mediqo Sprint 2 checkpoint

17 December 2026 · Phase 6A and 6B
## Delivered
- **Scheduling.** Organizations configure an IANA time zone. Doctors configure durations, working windows, breaks, exceptions and leave. Patient booking and rescheduling use available slots from the scheduling service. Doctors have daily and weekly calendars. Each new reservation retains its facility time zone and UTC interval, and older reservations retain their UTC interpretation. The service withholds ambiguous or nonexistent local times at daylight saving transitions.
- **Queue.** Patients can check in for eligible visits. The doctor and assigned nurses can make role-specific transitions. A doctor can start a consultation without nurse participation. No-show closes the appointment after its scheduled end and respects active consultation safeguards.
- **Connected care.** The encounter workspace brings together scoped history, vitals, notes, patient-authorized Vault documents, prescriptions, nurse tasks, follow-up recommendations and care team messages. Drafts autosave to the server with version checking. Explicit completion creates the final note. Personal prescription templates populate a draft for review. Medication administration refers to a doctor-authorized prescription item and records the time, professional, status and observations. Nurses can record respiratory rate and glucose, update assigned tasks and communicate within the encounter.
- **Notifications.** Appointment, queue, task, prescription, follow-up and messaging events use a recipient-scoped inbox with read status. Each event is created inside its originating transaction with a database uniqueness constraint.

## API and data

`0014_sprint2_scheduling_connected_care` adds nine models, bringing the application to 28 models and 14 migrations. It adds availability exceptions, queues, consultation drafts, prescription templates, follow-up recommendations, encounter messages, medication orders, medication administrations and in-app notifications. Existing appointments, availability, organizations, care tasks and vitals gain scheduling or clinical fields.

Scheduling API changes cover real slot availability, booking, rescheduling, exceptions and the doctor calendar. Queue endpoints are under `/api/appointments/{id}/queue/` and `/api/doctor/queue/`. Connected workflows use `/api/encounters/{id}/` with separate template, patient follow-up and notification resources. The React workspaces use their existing navigation, secure requests, facility context and confirmation dialogs.

## Verification

- 221 PostgreSQL backend tests passed, including the four existing PostgreSQL invariants. No tests were skipped. The 20 new tests cover scheduling, connected care, queue and notifications.
- 18 frontend regression tests passed. Django checks, migration drift, TypeScript compilation, the production build and diff whitespace checks passed. Lint reported zero errors and 23 warnings.
- PostgreSQL tests used separate sessions to verify that competing doctor or patient bookings with overlapping intervals cannot both commit. Concurrent check-in produced one transition. Concurrent draft saves produced one success and one conflict, and concurrent completion requests returned the same final note with one completion notification.
- Credential scanning found zero matches for configured secret values or Supabase service-role and private-key patterns in the checked source and production assets.
- Chromium with synthetic data and isolated Django/PostgreSQL verified booking, stale-slot conflict recovery, rescheduling, cancellation, calendar views, breaks, closures and facility time zone configuration at 390, 768 and 1440 px.
- A separate Chromium flow verified patient check-in, nurse task assignment and reassignment, care observations and review, structured vitals, queue transitions, draft recovery after refresh, explicit completion, template creation and reuse, medication administration, follow-up booking, messages and inbox read state. Opening the Vault first returned a permission denial and then displayed a synthetic report after an explicit grant.

## Screenshots

| Workflow | Desktop | Mobile |
| --- | --- | --- |
| Patient booking | [1440 px](screenshots/booking-1440.png) | [390 px](screenshots/booking-390.png) |
| Doctor week | [1440 px](screenshots/calendar-week-1440.png) | [390 px](screenshots/calendar-week-390.png) |
| Doctor day | [1440 px](screenshots/calendar-day-1440.png) | [390 px](screenshots/calendar-day-390.png) |
| Encounter workspace | [1440 px](screenshots/encounter-desktop.png) | [390 px](screenshots/encounter-mobile.png) |
| Assigned nurse care | | [390 px](screenshots/nurse-care-mobile.png) |

## Performance

The scheduling change preserves the patient overview’s existing 11-query health and four-query summary budgets. The encounter route is lazy-loaded. Its own JavaScript chunk is 16.18 kB, or 5.14 kB gzip, with shared dependencies loaded separately. Vault access is checked when its panel opens.

| Local request | Samples | Median server time | Maximum SQL queries |
| --- | ---: | ---: | ---: |
| Doctor queue | 1 | 27.0 ms | 3 |
| Encounter workspace | 4 | 111.3 ms | 18 |
| Draft save | 1 | 30.9 ms | 8 |
| Inbox | 2 | 9.4 ms | 3 |

These are synthetic local samples with intercepted Auth and disposable PostgreSQL.

## Remaining deployment checks

The historical intermittent Health Vault HTTP 503 remains unclassified. The existing replay, journal, private storage and diagnostics regression tests passed. Hosted performance, inbox email delivery and full WCAG conformance remain separate deployment checks. Direct Django admin and raw database appointment edits bypass application reservation locks.

**Sprint 3 readiness.** Sprint 2 is ready for independent Sprint 3 development. Production readiness remains open. Verification used synthetic identities and disposable PostgreSQL.
