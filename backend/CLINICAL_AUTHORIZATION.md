# Clinical and Health Vault authorization

Mediqo resolves a Supabase bearer identity by its UID and requires an active local
account. Doctor and nurse clinical operations require a verified profile and active
membership for that role in an approved organization. Patient self-access to records
continues even when the organization that created them is suspended.

## Clinical endpoints

| Endpoint | Authorization |
|---|---|
| `GET /api/vitals/` | Patients read their own records. A doctor reads vitals attached to their confirmed or completed appointments in approved organizations where they remain an active member. A nurse reads vitals attached to eligible appointments linked to their own assigned tasks. Both administrative roles are denied. |
| `POST /api/vitals/` | Verified doctor with an eligible appointment, or verified nurse with an eligible assigned task. The patient must be active. An explicit appointment, task, patient or organization must agree with the resolved encounter. A nurse can supply `care_task_id` directly. When there are multiple matching appointments or tasks, provide the exact ID. Each submission appends a structured record. Synchronization to legacy task JSON is limited to the authorized nurse task. |
| `GET /api/doctor/patients/{patient}/records/` | Returns the doctor's notes and prescriptions and the vitals attached to their eligible encounters. Optional `organization_id` and `appointment_id` further restrict the set. A doctor may also read their own unlinked legacy records for a patient and organization with an eligible encounter. Filtering to one appointment excludes those unlinked rows. |
| `GET /api/doctor/consultations/` | Own notes from eligible encounters plus qualifying own unlinked legacy notes. Optional `patient_id`, `organization_id` and `appointment_id` narrow the result. |
| `POST /api/doctor/consultations/` | Create a note for one confirmed or completed appointment of the authenticated doctor in an eligible organization. The supplied patient and organization must agree with the appointment. |
| `GET/POST /api/doctor/prescriptions/` | GET returns own prescriptions from eligible encounters plus qualifying own unlinked legacy prescriptions. POST requires one eligible encounter. Send `appointment_id` or an explicit patient and organization with exactly one eligible encounter. The server snapshots the encounter's patient name. Diagnosis and a nonempty medication list are required, with name, dosage and frequency on each item. |
| `GET /api/patient/records/`, `GET /api/patient/prescriptions/` | Active patient, own records. The clinician's current affiliation and the original encounter's status do not remove the patient's history. |
| `GET /api/nurse/overview/`, `GET /api/nurse/assignments/`, `POST /api/nurse/tasks/{id}/update/` | Verified nurse, own existing tasks in eligible organizations. Tasks must reference a confirmed or completed appointment in the same organization. A linked department must belong to that organization. Status, notes and legacy vitals updates preserve the assignment. |
| `GET /api/nurse/schedule/`, `GET/PATCH /api/nurse/profile/` | Require an active verified nurse profile. Returned organization memberships are current and approved. |
| `GET /api/doctor/overview/`, `GET /api/doctor/appointments/`, `POST /api/doctor/appointments/{id}/decision/` | Doctor-owned scheduling data in current approved memberships. All scheduling statuses remain visible for eligible appointments. |
| `GET /api/doctor/patients/` | Patients reached through the doctor's own confirmed or completed encounters in current approved memberships. |
| `POST /api/appointments/book/`, both appointment reschedule aliases, and patient cancellation | Booking requires an active patient. Rescheduling requires an active authorized actor and an eligible doctor/facility membership. Patient cancellation remains available for their own eligible appointment statuses. |
| `GET /api/organization/{org}/appointments/`, `GET /api/superadmin/audit-logs/` | Existing tenant admin scheduling and platform audit authorization apply. The tenant scheduling response contains contact and appointment details, with encounter notes, reasons and home addresses excluded. |
| `GET/POST /api/profile/sync/` | Prefer the validated UID. An unbound email match can link once. Bound conflicts, ambiguous email matches and inactive accounts are rejected. |

Confirmed and completed encounters can support charting while the doctor retains an
eligible membership. Pending, rejected and cancelled appointments grant no clinical
access. A completed encounter does not grant access to another clinician's records
or authorize Health Vault access by itself. Records with inconsistent encounter links
remain stored and are excluded from clinician reads.

## Health Vault

| Endpoint | Authorization and behavior |
|---|---|
| `GET /api/patient/doctor-access/`, `GET /api/patient/health-vault/` | Active patient, own grants. Grant listings show expired status by timestamp. The patient overview excludes expired grants from its active subset. |
| `POST /api/patient/doctor-access/` | Active patient, verified active doctor, and a direct confirmed or completed encounter in an approved organization where the doctor is an active member. Supply a known scope and an eligible organization. The organization can be omitted when exactly one is eligible. Supply either a positive integral `expires_in_days` or a future ISO `expires_at`. Omit both for a grant that lasts until revoked. Invalid inputs leave existing grants intact. |
| `DELETE /api/patient/doctor-access/{grant}/` | Active patient revokes their own current grant. Revocation stops subsequent Mediqo authorization. |
| Doctor `health-vault/`, `documents/`, `documents/{id}/download/`, and `timeline/` under `/api/doctor/patients/{patient}/` | Active verified doctor, eligible encounter in the grant's organization, and one current patient grant. Scope, expiry and revoked state are checked together. A legacy grant with no organization needs exactly one qualifying care organization from appointments created by the time of the grant, and that organization must still qualify. An archived, foreign or out-of-scope document returns 404 after the grant check. |

### Scope matrix

| Scope | Document list, download and counts | Timeline | Health summary and clinical aggregates |
|---|---|---|---|
| `FULL_VAULT` | All permitted non-archived patient documents | Patient-wide clinical events and documents | Patient-wide summary with explicit consent and a current tenant-backed care context |
| `DOCUMENTS_ONLY` | All non-archived patient document categories | Document events only | `null` summary |
| `REPORTS_ONLY` | Blood tests, lab reports, X-rays, MRI, CT, ultrasound and ECG reports | Matching document events only | `null` summary |
| `PRESCRIPTIONS_ONLY` | Uploaded documents marked Prescription | Matching document events only | `null` summary |

Restricted scopes exclude narrative descriptions and linked clinician, facility and
appointment metadata from document listing responses. Timeline entries for restricted
scopes are derived from the same document set. Counts describe returned documents.

Doctor Vault reads and download authorization, grant replacement and revocation hold a common patient
row lock. Replacement and revocation are atomic. The database still enforces one active
grant per doctor–patient pair. Doctor Vault responses carry no-store cache controls.
Phase 5.1B replaced signed URLs with authenticated binary downloads on the same
routes. **Legacy signed URLs can remain usable until expiry after Mediqo
revocation.** See [storage and audit operations](PHASE_51B_OPERATIONS.md).

## Test compatibility

The existing positive nurse and prescription tests now seed verified nurses,
owned tasks and eligible encounters. Earlier fixtures allowed unassigned or unverified
nurses and prescriptions with no qualifying visit. Positive status assertions were
preserved with legitimate fixtures. New regressions cover those denials. The existing
cross-tenant prescription test now supplies a complete medication payload so it tests
authorization. Run the full suite with `python manage.py test core`.
