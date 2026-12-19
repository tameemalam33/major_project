"""Controlled Playwright checks. Every non-build request is fulfilled by a synthetic fixture."""
import argparse
import base64
import json
import mimetypes
import statistics
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "http://localhost:5272"
PATIENT = "/workspace/patient/"
DOCUMENT_BYTES = b"%PDF-1.4\n% Mediqo controlled browser fixture\n"
DATE = (date.today() + timedelta(days=18)).isoformat()
CREATED = "2026-12-05T08:00:00Z"
EMAIL = "anaya@example.test"
ORG = {"id": 4, "name": "Harbour Medical Centre", "type": "HOSPITAL", "city": "Mumbai", "state": "Maharashtra"}
DOCTOR = {"id": 7, "name": "Dr. Mira Shah", "specialization": "Cardiology", "qualification": "MBBS, MD",
          "experience_years": 12, "consultation_fee": "850.00", "bio": "Consultant cardiologist.", "organizations": [ORG]}
APPOINTMENT = {"id": 21, "doctor": DOCTOR, "organization": {**ORG, "address": "10 Sample St"},
               "appointment_date": DATE, "start_time": "10:30", "end_time": "11:00", "visit_type": "HOSPITAL",
               "status": "CONFIRMED", "patient_name": "Anaya Rao", "patient_age": 35, "patient_gender": "FEMALE",
               "patient_phone": "1234567890", "reason_for_visit": "Routine consultation", "created_at": CREATED}
RX = {"id": 31, "doctor_name": DOCTOR["name"], "doctor_specialization": DOCTOR["specialization"],
      "organization_name": ORG["name"], "appointment": 21, "prescribed_date": "2026-12-05",
      "diagnosis": "Synthetic diagnosis", "instructions": "Use recorded instructions.",
      "medicines": [{"name": "Example medicine", "dosage": "5 mg", "frequency": "Daily", "duration": "7 days"}]}
VITALS = {"id": 41, "recorded_at": CREATED, "systolic_bp": 118, "diastolic_bp": 76, "blood_pressure": "118/76",
          "heart_rate": 72, "temperature": "36.7", "oxygen_saturation": 98, "appointment": 21,
          "organization_name": ORG["name"], "recorded_by_name": "Example Clinician"}
NOTE = {"id": 51, "created_at": CREATED, "appointment": 21, "symptoms": "Routine care",
        "doctor_name": DOCTOR["name"], "organization_name": ORG["name"], "diagnosis": "Synthetic diagnosis",
        "clinical_observations": "Clinician-recorded notes", "treatment_plan": "Review at next visit"}


def document(pk, title, category, label):
    return {"id": pk, "title": title, "category": category, "category_display": label, "file_name": "synthetic.pdf",
            "file_type": "application/pdf", "formatted_file_size": "0.1 KB", "description": "Synthetic document",
            "created_at": CREATED, "document_date": "2026-12-05"}


def session():
    def encode(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")
    user = {"id": "00112233-4455-6677-8899-aabbccddeeff", "email": EMAIL, "aud": "authenticated",
            "role": "authenticated", "app_metadata": {}, "user_metadata": {}, "created_at": CREATED}
    claims = {"sub": user["id"], "exp": int(time.time()) + 3600, "role": "authenticated"}
    return {"access_token": encode({"alg": "HS256", "typ": "JWT"}) + "." + encode(claims) + ".fixture",
            "expires_in": 3600, "refresh_token": "controlled-refresh", "token_type": "bearer", "user": user}


class Fixture:
    def __init__(self, dist, role="PATIENT"):
        self.dist = dist
        self.session = session()
        self.role = role
        self.requests = Counter()
        self.scripts = set()
        self.unexpected = []
        self.documents = {11: document(11, "Blood test results", "BLOOD_TEST", "Blood test"),
                          12: document(12, "Chest X-ray", "X_RAY", "X-ray"),
                          13: document(13, "ECG report", "ECG_REPORT", "ECG report")}
        self.appointments = [dict(APPOINTMENT), {**APPOINTMENT, "id": 22, "status": "COMPLETED", "appointment_date": "2026-12-05"}]
        self.grants = [self.grant(61, "REPORTS_ONLY")]
        self.delete_checks = Counter()
        self.booking_attempts = 0
        self.clinician_allowed = True
        self.error_path = None
        self.profile = {"id": 1, "role": role, "full_name": "Anaya Rao", "email": EMAIL, "phone_number": "1234567890"}

    def grant(self, pk, scope):
        return {"id": pk, "doctor": 7, "doctor_name": DOCTOR["name"], "doctor_specialization": DOCTOR["specialization"],
                "scope": scope, "scope_display": scope, "organization_name": ORG["name"], "status": "ACTIVE",
                "granted_at": CREATED, "expires_at": "2099-01-01T12:00:00Z"}

    def overview(self):
        upcoming = [appointment for appointment in self.appointments if appointment["status"] in {"CONFIRMED", "PENDING"}]
        next_visit = None
        if upcoming:
            first = upcoming[0]
            next_visit = {**first, "doctor_name": DOCTOR["name"], "specialization": DOCTOR["specialization"],
                          "organization_name": ORG["name"], "date": first["appointment_date"]}
        counts = Counter(item["status"] for item in self.appointments)
        return {"patient": self.profile,
                "stats": {"total_appointments": len(self.appointments), "upcoming_appointments": len(upcoming),
                          "pending_appointments": counts["PENDING"], "completed_appointments": counts["COMPLETED"],
                          "cancelled_appointments": counts["CANCELLED"]},
                "next_appointment": next_visit,
                "health": {"recent_documents": list(self.documents.values()), "latest_vitals": VITALS,
                           "recent_prescriptions": [{**RX, "created_at": CREATED}],
                           "latest_consultation": NOTE,
                           "active_grants": sum(grant["status"] == "ACTIVE" for grant in self.grants)}}

    def route(self, route):
        request = route.request
        url = urlparse(request.url)
        path = url.path
        headers = {"access-control-allow-origin": ORIGIN,
                   "access-control-allow-methods": "GET, POST, DELETE, PATCH, OPTIONS",
                   "access-control-allow-headers": request.headers.get("access-control-request-headers", "*"),
                   "access-control-expose-headers": "Content-Disposition"}

        def respond(data=None, status=200):
            route.fulfill(status=status, json=data if data is not None else {}, headers=headers)

        if request.method == "OPTIONS":
            return route.fulfill(status=204, headers=headers)
        if url.netloc == urlparse(ORIGIN).netloc and not path.startswith("/api/"):
            source = (self.dist / path.lstrip("/")) if path.startswith("/assets/") else self.dist / "index.html"
            if not source.exists():
                return route.fulfill(status=404)
            if source.suffix == ".js":
                self.scripts.add(source)
            return route.fulfill(path=source, content_type=mimetypes.guess_type(source)[0] or "application/javascript")
        self.requests[request.method + " " + path] += 1
        if path == self.error_path:
            return respond({"error": "Synthetic temporary service error."}, 503)
        if path.startswith("/auth/v1/token"):
            return respond(self.session)
        if path in {"/auth/v1/logout", "/auth/v1/recover"}:
            return respond()
        if path == "/auth/v1/user":
            return respond(self.session["user"])
        if path == "/api/public/doctors/":
            return respond({"count": 1, "results": [DOCTOR]})
        if path == "/api/public/doctors/7/":
            return respond(DOCTOR)
        if path == "/api/public/hospitals/":
            return respond({"count": 1, "results": [{**ORG, "departments": ["Cardiology"], "doctor_count": 1}]})
        if path == "/api/public/hospitals/4/":
            return respond({**ORG, "organization_type": "HOSPITAL", "doctors": [DOCTOR], "departments": [],
                            "active_stories": [], "verification_status": "APPROVED"})
        if path == "/api/public/stories/":
            return respond({"count": 0, "results": []})
        if path.startswith("/api/") and request.headers.get("authorization") != "Bearer " + self.session["access_token"]:
            return respond({"error": "Authentication required."}, 401)
        if path == "/api/patient/availability/":
            return respond({"timezone": "UTC", "slots": [
                {"start_time": "10:30", "end_time": "11:00", "status": "BOOKED" if self.booking_attempts else "AVAILABLE",
                 "is_available": not self.booking_attempts},
                {"start_time": "11:30", "end_time": "12:00", "status": "AVAILABLE", "is_available": True},
            ]})
        if path == "/api/profile/sync/":
            return respond(self.profile)
        if path == "/api/doctor/patients/":
            return respond({"patients": [{"patient_id": 1, "name": "Anaya Rao", "gender": "Female",
                                          "age": 35, "phone": "1234567890", "last_visit_date": DATE, "appointments": []}]})
        if path == "/api/doctor/patients/1/health-vault/":
            if not self.clinician_allowed:
                return respond({"error": "Access revoked in the controlled fixture."}, 403)
            return respond({"patient": {"id": 1}, "organization_id": ORG["id"],
                            "granted_scope": "REPORTS_ONLY", "permission_expires_at": None,
                            "documents": [self.documents[11]]})
        if path == "/api/doctor/patients/1/records/":
            return respond({"patient": {"id": 1, "name": "Anaya Rao"}, "vitals": [], "consultation_notes": [], "prescriptions": []})
        if path == "/api/patient/overview/":
            return respond(self.overview())
        if path == "/api/patient/appointments/":
            return respond({"appointments": self.appointments})
        if path == "/api/appointments/21/queue/":
            return respond({"queue": {"appointment_id": 21, "state": "SCHEDULED", "version": 0, "checked_in_at": None, "actions": []}})
        if path.endswith("/cancel/"):
            self.appointments[0]["status"] = "CANCELLED"
            return respond({"appointment": {"id": 21, "status": "CANCELLED"}})
        if path == "/api/appointments/book/":
            assert request.post_data_json["visit_type"] == "HOSPITAL"
            self.booking_attempts += 1
            if self.booking_attempts == 1:
                return respond({"error": "Time taken."}, 409)
            created = {**APPOINTMENT, "id": 23, "status": "PENDING"}
            self.appointments.append(created)
            return respond({"appointment": created}, 201)
        if path == "/api/patient/documents/":
            return respond({"documents": list(self.documents.values())})
        if path == "/api/patient/documents/upload/":
            number = self.requests["POST /api/patient/documents/upload/"]
            if number == 1:
                return respond({"error": "File content does not match allowed signatures."}, 400)
            if number == 2:
                self.documents[14] = document(14, "Uploaded synthetic report", "LAB_REPORT", "Lab report")
                return route.abort()
            if number == 3:
                return route.fulfill(status=400, json={"error": "The upload check could not be completed."}, headers={
                    **headers, "access-control-expose-headers": "X-Vault-Request-ID",
                    "x-vault-request-id": "14a8955eaf15472e8029002e9b5d51e0",
                })
            assert number == 4
            return respond({"document": self.documents[14]}, 200)
        if path.startswith("/api/patient/documents/"):
            pk = int(path.split("/")[4])
            if request.method == "DELETE":
                self.delete_checks[pk] += 1
                self.documents.pop(pk, None)
                return respond({"deletion_status": "pending"}, 202) if self.delete_checks[pk] == 1 else respond({"deletion_status": "completed"})
            if pk not in self.documents:
                return respond({"error": "Document not found or access denied."}, 404)
            if path.endswith("/download/"):
                return route.fulfill(status=200, body=DOCUMENT_BYTES,
                                     headers={**headers, "Content-Disposition": 'attachment; filename="synthetic.pdf"',
                                              "Content-Type": "application/pdf"})
            return respond(self.documents[pk])
        if path == "/api/patient/doctor-access/":
            if request.method == "POST":
                payload = request.post_data_json
                assert payload["organization_id"] == 4 and payload["doctor_id"] == 7
                grant = self.grant(62, payload["scope"])
                grant["expires_at"] = None if "expires_in_days" not in payload else grant["expires_at"]
                self.grants[0]["status"] = "REVOKED"
                self.grants.insert(0, grant)
                return respond({"grant": grant}, 201)
            return respond({"doctor_access_grants": self.grants})
        if path == "/api/patient/doctor-access/62/":
            self.grants[0]["status"] = "REVOKED"
            return respond({"status": "REVOKED"})
        if path == "/api/patient/access-history/":
            return respond({"access_logs": [{"id": 81, "action": "Doctor access revoked", "actor_name": "Anaya Rao",
                                             "actor_role": "PATIENT", "timestamp": "2026-12-05 12:04:00"}]})
        if path == "/api/patient/records/":
            return respond({"consultation_notes": [NOTE], "vitals": [VITALS], "prescriptions": [RX]})
        if path == "/api/patient/prescriptions/":
            return respond({"prescriptions": [RX]})
        if path == "/api/patient/profile/":
            if request.method == "PATCH":
                self.profile.update(request.post_data_json)
                return respond({"profile": self.profile})
            return respond(self.profile)
        if path == "/api/patient/health-timeline/":
            return respond({"timeline": [{"id": "doc_12", "type": "DOCUMENT", "date": "2026-12-05",
                                          "title": "Chest X-ray", "provider": "Patient Upload", "summary": "Synthetic file"}]})
        # Block remote fonts, images, and any unhandled network request.
        if path.startswith(("/auth/", "/api/")):
            self.unexpected.append(path)
            return respond({"error": "Unconfigured fixture route."}, 404)
        return route.abort()


def login(page, patient_path=PATIENT + "overview"):
    page.goto(ORIGIN + patient_path)
    page.get_by_label("Email address").fill(EMAIL)
    page.get_by_label("Password", exact=True).fill("synthetic-test-secret")
    page.get_by_role("button", name="Sign in", exact=True).click()


def visit(page, section):
    page.goto(ORIGIN + PATIENT + section)


def click_nav(page, name):
    if page.viewport_size["width"] < 768:
        page.get_by_role("button", name="Open navigation").click()
        scope = page.get_by_role("dialog", name="Workspace navigation")
    else:
        scope = page.locator(".workspace-sidebar")
    scope.get_by_role("link", name=name, exact=True).click()


def file_input(page, contents, name="synthetic.pdf"):
    page.locator("input[type=file]").set_input_files({"name": name, "mimeType": "application/pdf", "buffer": contents})


def assert_layout(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.url
    assert page.locator(".workspace-main").is_visible(), page.url


def run_flows(browser, dist, output):
    fixture = Fixture(dist)
    context = browser.new_context(viewport={"width": 1440, "height": 1000}, reduced_motion="reduce")
    context.route("**/*", fixture.route)
    page = context.new_page()
    # Chromium's interception payload can omit multipart file requests. Observe the
    # synthetic attempt field at the XHR boundary before Chromium encodes the form.
    page.add_init_script("""(() => {
      window.syntheticUploadAttempts = [];
      const send = XMLHttpRequest.prototype.send;
      XMLHttpRequest.prototype.send = function (body) {
        if (body instanceof FormData && body.has('file')) {
          window.syntheticUploadAttempts.push(body.get('upload_attempt_id'));
        }
        return send.call(this, body);
      };
    })();""")
    page.set_default_timeout(7000)
    page.emulate_media(reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    login(page)
    expect(page.get_by_role("heading", name="Welcome, Anaya")).to_be_visible()
    expect(page.get_by_text("118/76 mmHg")).to_be_visible()
    page.screenshot(path=output / "overview-desktop.png")
    page.set_viewport_size({"width": 390, "height": 900})
    page.screenshot(path=output / "overview-mobile.png")
    page.set_viewport_size({"width": 1440, "height": 1000})
    expect(page.get_by_role("link", name="View details", exact=True)).to_be_visible()
    page.get_by_role("button", name="Collapse sidebar").click()
    expect(page.get_by_role("button", name="Expand sidebar")).to_be_visible()
    page.get_by_role("button", name="Expand sidebar").click()

    click_nav(page, "Find Doctors")
    expect(page.get_by_role("button", name="Book appointment with Dr. Mira Shah")).to_be_visible()
    page.get_by_label("City").fill("Mumbai")
    page.locator('select[name="specialization"]').select_option("Cardiology")
    page.get_by_label("Maximum fee").fill("900")
    page.get_by_role("button", name="Search", exact=True).click()
    page.get_by_role("link", name="View profile for Dr. Mira Shah").click()
    expect(page.get_by_role("heading", name=DOCTOR["name"])).to_be_visible()
    page.go_back()
    expect(page.get_by_label("City")).to_have_value("Mumbai")
    assert fixture.requests["GET /api/public/doctors/"] == 1, fixture.requests
    page.go_forward()
    expect(page.get_by_role("heading", name=DOCTOR["name"])).to_be_visible()
    page.reload()
    expect(page.get_by_role("heading", name=DOCTOR["name"])).to_be_visible()
    click_nav(page, "Hospitals")
    page.get_by_label("Facility type").select_option("HOSPITAL")
    page.get_by_role("button", name="Search", exact=True).click()
    page.get_by_role("link", name="View hospital profile for Harbour Medical Centre").click()
    expect(page.get_by_role("heading", name=ORG["name"], exact=True)).to_be_visible()
    page.get_by_role("button", name="Book appointment with Dr. Mira Shah").click()
    page.get_by_label("Appointment date").fill(DATE)
    page.get_by_role("radio", name="10:30 am").check()
    page.get_by_label("Patient name").fill("Anaya Rao")
    page.get_by_label("Age", exact=True).fill("35")
    page.get_by_label("Gender").select_option("FEMALE")
    page.get_by_label("Phone number").fill("1234567890")
    page.get_by_label("Reason for visit").fill("Controlled appointment")
    page.get_by_role("button", name="Request appointment").click()
    expect(page.get_by_role("alert")).to_contain_text("no longer available")
    page.get_by_role("radio", name="11:30 am").check()
    page.get_by_role("button", name="Request appointment").click()
    expect(page.get_by_role("heading", name="Appointment requested")).to_be_visible()
    page.get_by_role("button", name="View appointments").click()
    expect(page.get_by_text("Pending approval", exact=True)).to_be_visible()
    page.get_by_role("link", name="Completed", exact=True).click()
    expect(page.get_by_text("Completed", exact=True).last).to_be_visible()
    visit(page, "appointments?appointment=21")
    page.get_by_role("button", name="Cancel appointment").click()
    page.get_by_role("button", name="Confirm cancellation").click()
    expect(page.get_by_text("Your appointment was cancelled.")).to_be_visible()

    click_nav(page, "Health Vault")
    expect(page.get_by_text("3 documents", exact=True)).to_be_visible()
    page.screenshot(path=output / "vault-desktop.png")
    page.get_by_role("button", name="List view").click()
    page.get_by_role("searchbox", name="Search documents").fill("Chest")
    expect(page.get_by_text("1 matching document")).to_be_visible()
    page.get_by_role("button", name="View details for Chest X-ray").click()
    with page.expect_download() as result:
        page.get_by_role("button", name="Download", exact=True).click()
    download = result.value
    assert download.suggested_filename == "synthetic.pdf"
    assert Path(download.path()).read_bytes() == DOCUMENT_BYTES
    page.get_by_role("button", name="Close", exact=True).click()
    page.get_by_role("button", name="Upload document").click()
    file_input(page, b"INVALID CONTENT")
    page.get_by_role("dialog").get_by_role("button", name="Upload document").click()
    expect(page.get_by_role("alert")).to_contain_text("File content does not match")
    file_input(page, DOCUMENT_BYTES)
    page.get_by_label("Document title").fill("Uploaded synthetic report")
    page.get_by_role("dialog").locator('select[name="category"]').select_option("LAB_REPORT")
    page.get_by_role("dialog").get_by_role("button", name="Upload document").click()
    expect(page.get_by_role("alert")).to_contain_text("The upload connection was interrupted.")
    expect(page.get_by_label("Document title")).to_be_disabled()
    page.get_by_role("dialog").get_by_role("button", name="Check upload again").click()
    expect(page.get_by_role("alert")).to_contain_text("Reference 14a8955eaf15472e8029002e9b5d51e0")
    expect(page.get_by_label("Document title")).to_be_disabled()
    page.get_by_role("dialog").get_by_role("button", name="Check upload again").click()
    expect(page.get_by_text("Document uploaded to your Health Vault.")).to_be_visible()
    attempts = page.evaluate("window.syntheticUploadAttempts")
    assert len(attempts) == 4 and all(attempts) and attempts[0] != attempts[1] == attempts[2] == attempts[3], attempts
    page.get_by_role("searchbox", name="Search documents").fill("")
    page.get_by_role("button", name="View details for Uploaded synthetic report").click()
    page.get_by_role("button", name="Delete document").click()
    page.get_by_role("button", name="Delete document").click()
    expect(page.get_by_text("Document archived and inaccessible. Physical file removal is pending.")).to_be_visible()
    page.get_by_role("button", name="Check removal").click()
    page.get_by_role("dialog").get_by_role("button", name="Check removal").click()
    expect(page.get_by_text("Document archived and physical file removal confirmed.")).to_be_visible()
    page.get_by_role("link", name="Health timeline").click()
    expect(page.get_by_text("Synthetic file")).to_be_visible()

    click_nav(page, "Access Control")
    expect(page.get_by_text("Reports only", exact=True)).to_be_visible()
    page.get_by_role("button", name="Grant access").click()
    expect(page.get_by_label("Permission scope")).to_have_value("DOCUMENTS_ONLY")
    assert page.get_by_label("Permission scope").locator("option").count() == 4
    page.get_by_label("Doctor and organization").select_option("7:4")
    page.get_by_label("Access duration").select_option("indefinite")
    page.get_by_text("I consent to share this scope", exact=False).click()
    page.get_by_role("button", name="Confirm access").click()
    expect(page.get_by_text("Until revoked")).to_be_visible()
    page.get_by_role("button", name="Revoke access").click()
    page.get_by_role("button", name="Confirm revocation").click()
    expect(page.get_by_text("No active permissions")).to_be_visible()
    page.get_by_role("link", name="Access history").click()
    expect(page.get_by_text("Doctor access revoked", exact=True)).to_be_visible()

    click_nav(page, "Medical records")
    expect(page.get_by_text("Clinician-recorded notes")).to_be_visible()
    click_nav(page, "Prescriptions")
    expect(page.get_by_text("Example medicine")).to_be_visible()
    click_nav(page, "My profile")
    page.get_by_label("Full name").fill("Anaya Rao Updated")
    page.get_by_role("button", name="Save changes").click()
    expect(page.get_by_text("Your profile was updated.")).to_be_visible()
    click_nav(page, "Settings")
    page.get_by_role("button", name="Use dark theme").click()
    expect(page.locator(".workspace")).to_have_attribute("data-theme", "dark")
    page.get_by_role("button", name="Use light theme").click()
    page.get_by_role("button", name="Send reset email").click()
    expect(page.get_by_text("Password reset email requested.", exact=False)).to_be_visible()

    for width in (360, 390, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 900})
        for section in ("overview", "doctors", "hospitals", "appointments", "vault", "records", "prescriptions",
                        "access-control", "profile", "settings"):
            visit(page, section)
            expect(page.locator(".workspace-main h1").first).to_be_visible()
            assert_layout(page)
        page.goto(ORIGIN + "/book/7")
        expect(page.get_by_role("heading", name="Book an appointment", exact=True)).to_be_visible()
        assert_layout(page)
    page.set_viewport_size({"width": 390, "height": 900})
    visit(page, "overview")
    expect(page.get_by_text("118/76 mmHg")).to_be_visible()
    click_nav(page, "Health Vault")
    expect(page.get_by_role("button", name="Upload document", exact=True)).to_be_visible()
    page.screenshot(path=output / "vault-mobile.png")
    page.get_by_role("button", name="Upload document", exact=True).focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("dialog", name="Upload a document")).to_be_visible()
    assert page.get_by_role("dialog").evaluate("el => el.scrollWidth <= el.clientWidth")
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="Upload document", exact=True)).to_be_focused()
    motion = page.get_by_role("button", name="Upload document", exact=True).evaluate(
        "el => ({ reduced: matchMedia('(prefers-reduced-motion: reduce)').matches, "
        "durations: getComputedStyle(el).transitionDuration.split(',').map(parseFloat) })"
    )
    assert motion["reduced"] and all(value <= 0.001 for value in motion["durations"]), motion
    click_nav(page, "Access Control")
    page.get_by_role("button", name="Grant access").click()
    expect(page.get_by_role("dialog", name="Grant Health Vault access")).to_be_visible()
    assert page.get_by_role("dialog").evaluate("el => el.scrollWidth <= el.clientWidth")
    page.keyboard.press("Escape")
    fixture.error_path = "/api/patient/prescriptions/"
    click_nav(page, "Prescriptions")
    expect(page.get_by_role("alert")).to_be_visible()
    fixture.error_path = None
    page.get_by_role("button", name="Try again").click()
    expect(page.get_by_text("Example medicine")).to_be_visible()
    visit(page, "vault?document=999")
    expect(page.get_by_role("dialog").get_by_role("alert")).to_have_text("Document not found or access denied.")
    page.goto(ORIGIN + "/workspace/doctor/patients")
    expect(page.get_by_role("heading", name="Access unavailable")).to_be_visible()
    visit(page, "settings")
    page.get_by_role("button", name="Log out", exact=True).click()
    page.get_by_role("dialog").get_by_role("button", name="Log out", exact=True).click()
    page.wait_for_url(ORIGIN + "/")
    visit(page, "vault")
    expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
    assert not errors, errors
    assert not fixture.unexpected, fixture.unexpected
    context.close()
    return {"viewports": [360, 390, 768, 1024, 1440], "screens_per_viewport": 11,
            "booking_requests": fixture.booking_attempts, "browser_errors": errors}


def clinician_revocation(browser, dist):
    fixture = Fixture(dist, role="DOCTOR")
    fixture.profile["organizations"] = [{**ORG, "role": "DOCTOR", "verification_status": "APPROVED", "is_active": True}]
    context = browser.new_context()
    context.route("**/*", fixture.route)
    page = context.new_page()
    login(page, "/workspace/doctor/patients")
    page.get_by_role("link", name="Open chart", exact=True).click()
    page.get_by_role("link", name="Health Vault", exact=True).click()
    report = page.get_by_text("Blood test results", exact=True)
    expect(report).to_be_visible()
    endpoint = "GET /api/doctor/patients/1/health-vault/"
    fixture.clinician_allowed = False
    page.evaluate("""() => {
      const now = Date.now;
      Date.now = () => now() + 6000;
      window.dispatchEvent(new Event('focus'));
    }""")
    expect(page.get_by_text("Access revoked in the controlled fixture.")).to_be_visible()
    expect(report).to_have_count(0)
    assert fixture.requests[endpoint] == 2
    page.wait_for_timeout(31_000)
    assert fixture.requests[endpoint] == 2
    fixture.clinician_allowed = True
    page.get_by_role("button", name="Check access again").click()
    expect(report).to_be_visible()
    fixture.clinician_allowed = False
    expect(report).to_have_count(0, timeout=35_000)
    expect(page.get_by_text("Access revoked in the controlled fixture.")).to_be_visible()
    assert fixture.requests[endpoint] == 4
    assert not fixture.unexpected, fixture.unexpected
    context.close()


PERFORMANCE_INIT = """(() => {
  window.phaseLcp = 0;
  window.phaseCls = 0;
  new PerformanceObserver(list => {
    for (const event of list.getEntries()) window.phaseLcp = event.startTime;
  }).observe({ type: 'largest-contentful-paint', buffered: true });
  new PerformanceObserver(list => {
    for (const event of list.getEntries()) if (!event.hadRecentInput) window.phaseCls += event.value;
  }).observe({ type: 'layout-shift', buffered: true });
})()"""


def bench(browser, dist, landing=False):
    samples = []
    request_counts = Counter()
    for _ in range(5):
        fixture = Fixture(dist)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        context.route("**/*", fixture.route)
        page = context.new_page()
        if not landing:
            login(page)
            page.wait_for_url(ORIGIN + PATIENT + "overview")
            expect(page.get_by_text(DOCTOR["name"], exact=True).first).to_be_visible()
            page.wait_for_load_state("networkidle")
            fixture.requests.clear()
            fixture.scripts.clear()
        page.add_init_script(PERFORMANCE_INIT)
        page.goto(ORIGIN + ("/" if landing else PATIENT + "overview"), wait_until="networkidle")
        if not landing:
            expect(page.get_by_text(DOCTOR["name"], exact=True).first).to_be_visible()
        timing = page.evaluate("""() => ({
          dom_ms: performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd,
          lcp_ms: window.phaseLcp, cls: window.phaseCls
        })""")
        timing["js_kb"] = sum(path.stat().st_size for path in fixture.scripts) / 1000
        timing["requests"] = sum(count for path, count in fixture.requests.items() if "/api/" in path)
        request_counts.update({path: count for path, count in fixture.requests.items() if "/api/" in path})
        samples.append(timing)
        context.close()
    return {**{key: round(statistics.median(sample[key] for sample in samples), 2) for key in samples[0]},
            "api_calls_across_samples": dict(request_counts)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", required=True, help="Path to a locally installed Chromium executable.")
    parser.add_argument("--baseline", type=Path, help="Optional pre-change production build directory.")
    parser.add_argument("--output", type=Path, default=ROOT / "reports" / "phase-5.2c")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--bench-only", action="store_true")
    mode.add_argument("--flows-only", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    after = ROOT / "frontend" / "dist"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.browser)
        results = {}
        if not args.flows_only:
            results["after_overview"] = bench(browser, after)
            results["after_landing"] = bench(browser, after, landing=True)
            if args.baseline:
                results["before_overview"] = bench(browser, args.baseline)
                results["before_landing"] = bench(browser, args.baseline, landing=True)
            print(json.dumps(results, indent=2), flush=True)
        if not args.bench_only:
            results["flows"] = run_flows(browser, after, args.output)
            clinician_revocation(browser, after)
            results["flows"]["clinician_focus_revalidation"] = "passed"
            print(json.dumps({"flows": results["flows"]}), flush=True)
        browser.close()


if __name__ == "__main__":
    main()
