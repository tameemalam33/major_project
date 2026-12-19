"""Browser coverage for public and administrative routes with real isolated Django APIs."""
import argparse
import json
import mimetypes
import re
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import time as clock_time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from patient_browser import ORIGIN, PERFORMANCE_INIT, ROOT, assert_layout, click_nav, session


WIDTHS = (360, 390, 768, 1024, 1440)
WORKSPACES = {
    "PATIENT": "patient", "DOCTOR": "doctor", "NURSE": "nurse",
    "ORGANIZATION_ADMIN": "organization", "SUPER_ADMIN": "admin",
}
ORG_SECTIONS = {
    "overview": "Harbour Medical Centre", "staff": "Staff management", "departments": "Departments",
    "appointments": "Appointments", "availability": "Doctor availability",
    "profile": "Hospital profile", "stories": "Healthcare stories", "settings": "Settings",
}
ADMIN_SECTIONS = {
    "overview": "Platform Control Center", "organizations": "Organizations", "users": "User Management",
    "verification": "Professional Verification", "stories": "Content Moderation",
    "audit": "Security and Audit", "settings": "Settings",
}
CARE_SECTIONS = {
    "PATIENT": ("overview", "doctors", "hospitals", "appointments", "vault", "records",
                "prescriptions", "access-control", "profile", "settings"),
    "DOCTOR": ("overview", "appointments", "patients", "records", "availability", "profile", "settings"),
    "NURSE": ("overview", "assignments", "patient-care", "profile", "settings"),
}


def seed():
    from django.utils import timezone
    from core.models import (
        Appointment, AuditLog, CareTask, Department, DoctorAvailability, DoctorDepartment, DoctorProfile,
        HealthcareStory, NurseProfile, Organization, OrganizationApplication, OrganizationMembership, User,
    )

    names = ("Anaya Rao", "Mira Shah", "Leena Thomas", "Kavya Patel", "Rehan Singh")
    users = {}
    for role, full_name in zip(WORKSPACES, names, strict=True):
        first, last = full_name.split()
        users[role] = User.objects.create_user(
            username=WORKSPACES[role], email=f"{WORKSPACES[role]}@example.test", first_name=first, last_name=last,
            role=role, supabase_uid=uuid4(), is_staff=role == "SUPER_ADMIN",
        )
    admin = users["ORGANIZATION_ADMIN"]
    operator = users["SUPER_ADMIN"]
    orgs = []
    for index, name in enumerate(("Harbour Medical Centre", "Riverside Clinic", "Outside Hospital"), 1):
        org = Organization.objects.create(
            name=name, organization_type="HOSPITAL" if index != 2 else "CLINIC",
            registration_number=f"TEST-ORG-{index}", email=f"hospital{index}@example.test",
            city="Mumbai" if index == 1 else "Pune", state="Maharashtra", address_line="100 Sample Road",
            postal_code="400001", phone_number="0123456789", verification_status="APPROVED", created_by=operator,
            description="Providing outpatient and specialist care in a welcoming setting.",
            facilities_and_services=["Diagnostic imaging", "Outpatient care"],
            operating_hours={"Monday": "09:00–17:00", "Friday": "09:00–17:00"},
        )
        orgs.append(org)
        if index <= 2:
            for role in ("ORGANIZATION_ADMIN", "DOCTOR", "NURSE"):
                OrganizationMembership.objects.create(organization=org, user=users[role], role=role)
    first, second, outside = orgs
    department = Department.objects.create(organization=first, name="Cardiology", description="Specialist outpatient care")
    doctor = DoctorProfile.objects.create(
        user=users["DOCTOR"], specialization="Cardiology", qualification="MBBS, MD", experience_years=12,
        license_number="TEST-DOCTOR", consultation_fee=850, is_verified=True,
    )
    nurse = NurseProfile.objects.create(
        user=users["NURSE"], qualification="BSc Nursing", license_number="TEST-NURSE", is_verified=True,
    )
    DoctorDepartment.objects.create(organization=first, doctor=doctor, department=department)
    DoctorAvailability.objects.create(doctor=doctor, organization=first, start_time=clock_time(9),
                                      end_time=clock_time(12), weekday=0)
    for index, status in enumerate(("PENDING", "CONFIRMED", "COMPLETED"), 9):
        appt = Appointment.objects.create(
            doctor=doctor, patient=users["PATIENT"], organization=first, appointment_date=timezone.localdate(),
            start_time=clock_time(index), end_time=clock_time(index, 30), status=status,
            patient_name="Anaya Rao", patient_age=35, patient_gender="Other", patient_phone="0123456789",
            reason_for_visit="Fixture clinical detail must stay out of administrator responses.",
        )
        if status == "CONFIRMED":
            CareTask.objects.create(
                appointment=appt, organization=first, department=department, assigned_nurse=nurse,
                patient_name="Anaya Rao", task_description="Record intake observations",
            )
    OrganizationApplication.objects.create(
        organization_name="Northfield Health Clinic", organization_type="CLINIC", registration_number="TEST-APP",
        organization_email="northfield@example.test", organization_phone="0123456789",
        address_line="200 Test Road", city="Pune", state="Maharashtra", postal_code="411001",
        admin_full_name="Asha Kapur", admin_email="asha@example.test", admin_phone="0123456789",
    )
    story = HealthcareStory.objects.create(
        organization=first, author=admin, title="Community screening programme",
        description="A community screening programme opens next week.", category="PATIENT_SUCCESS_STORY",
        status="PENDING_REVIEW", patient_consent_confirmed=True,
    )
    published = HealthcareStory.objects.create(
        organization=first, author=admin, title="New outpatient services",
        description="The outpatient centre will offer additional services.", category="NEW_FACILITY",
        status="PUBLISHED", moderated_by=operator, published_at=timezone.now(),
    )
    AuditLog.objects.create(action=AuditLog.Action.STORY_SUBMIT, actor=admin, actor_role=admin.role,
                            organization=first, target_model="HealthcareStory", target_id=str(story.pk))
    return SimpleNamespace(users=users, first=first, second=second, outside=outside, doctor=doctor, published=published)


class BrowserAPI:
    def __init__(self, data, dist, role=None):
        from rest_framework.test import APIClient

        self.dist = dist.resolve()
        self.client = APIClient()
        self.user = data.users.get(role)
        self.session = session()
        if self.user:
            self.session["user"].update(id=str(self.user.supabase_uid), email=self.user.email)
        self.requests = defaultdict(list)
        self.scripts = set()
        self.revoked = False
        self.errors = []
        self.error_path = None
        self.executor = ThreadPoolExecutor(max_workers=1)

    def identity(self, token):
        return (SimpleNamespace(id=str(self.user.supabase_uid), email=self.user.email, user_metadata={})
                if self.user and not self.revoked and token == self.session["access_token"] else None)

    def route(self, route):
        request = route.request
        location = urlparse(request.url)
        path = location.path
        cors = {
            "access-control-allow-origin": ORIGIN,
            "access-control-allow-methods": "GET, POST, PUT, DELETE, PATCH, OPTIONS",
            "access-control-allow-headers": request.headers.get("access-control-request-headers", "*"),
        }
        if request.method == "OPTIONS":
            return route.fulfill(status=204, headers=cors)
        if location.netloc == urlparse(ORIGIN).netloc and not path.startswith("/api/"):
            source = (self.dist / path.lstrip("/")).resolve() if path.startswith("/assets/") else self.dist / "index.html"
            if not source.is_relative_to(self.dist) or not source.is_file():
                return route.fulfill(status=404)
            if source.suffix == ".js":
                self.scripts.add(source)
            return route.fulfill(path=source, content_type=mimetypes.guess_type(source)[0] or "application/javascript")
        if path == "/auth/v1/token" and self.user:
            self.revoked = False
            return route.fulfill(status=200, json=self.session, headers=cors)
        if path == "/auth/v1/user" and self.user:
            return route.fulfill(status=200, json=self.session["user"], headers=cors)
        if path == "/auth/v1/logout":
            self.revoked = True
            return route.fulfill(status=204, headers=cors)
        if path == "/auth/v1/recover":
            return route.fulfill(status=200, json={}, headers=cors)
        if path == self.error_path:
            return route.fulfill(status=503, json={"error": "Synthetic service interruption."}, headers=cors)
        if not path.startswith("/api/"):
            return route.abort()

        target = path + (f"?{location.query}" if location.query else "")
        response, count, elapsed = self.executor.submit(
            self.call_django, request.method, target, request.post_data_buffer or b"",
            request.headers.get("content-type", "application/json"), request.headers.get("authorization", ""),
        ).result()
        self.requests[f"{request.method} {path}"].append((count, elapsed))
        if response.status_code >= 500:
            self.errors.append((path, response.status_code))
        return route.fulfill(status=response.status_code, body=response.content,
                             headers={**cors, "content-type": response.headers["Content-Type"]})

    def call_django(self, method, target, data, content_type, authorization):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from core import views

        try:
            with patch.object(views, "get_supabase_user", side_effect=self.identity), CaptureQueriesContext(connection) as queries:
                started = time.perf_counter()
                response = self.client.generic(
                    method, target, data=data, content_type=content_type, HTTP_AUTHORIZATION=authorization,
                )
                elapsed = (time.perf_counter() - started) * 1000
            return response, len(queries), elapsed
        finally:
            connection.close()

    def close(self):
        from django.db import connections

        self.executor.submit(connections.close_all).result()
        self.executor.shutdown()


def open_page(browser, api, role=None, *, reduced=True):
    context = browser.new_context(
        viewport={"width": 1440, "height": 960}, reduced_motion="reduce" if reduced else "no-preference",
    )
    context.route("**/*", api.route)
    page = context.new_page()
    page.set_default_timeout(8000)
    page.on("pageerror", lambda error: api.errors.append(str(error)))
    if role:
        start = f"/workspace/{WORKSPACES[role]}/overview"
        page.goto(ORIGIN + start)
        page.get_by_label("Email address").fill(api.user.email)
        page.get_by_label("Password", exact=True).fill("browser-test-password")
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.locator(".workspace-main")).to_be_visible()
        page.wait_for_load_state("networkidle")
    return context, page


def assert_accessible_controls(page):
    missing = page.locator("main").evaluate("""root => Array.from(
      root.querySelectorAll('input:not([type=hidden]), select, textarea, button')
    ).filter(el => el.getClientRects().length && !el.closest('[inert]') &&
      !(el.labels?.length || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby') ||
        (el.tagName === 'BUTTON' && el.innerText.trim())))
      .map(el => [el.tagName, el.name, el.className])""")
    assert not missing, (page.url, missing)


def measure_accessibility(page, script, violations):
    if not script or page.viewport_size["width"] not in (390, 1440):
        return
    page.add_script_tag(path=script)
    findings = page.evaluate("""async () => (await axe.run({
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] }
    })).violations.map(({id, impact, nodes}) => ({id, impact, nodes: nodes.map(({target}) => target)}))""")
    if findings:
        violations[f"{page.viewport_size['width']} {page.url}"] = findings


def assert_focus_and_motion(page, trigger):
    trigger.focus()
    assert trigger.evaluate("""el => {
      const css = getComputedStyle(el);
      return el.matches(':focus-visible') && (css.outlineStyle !== 'none' || css.boxShadow !== 'none');
    }"""), page.url
    assert page.evaluate("matchMedia('(prefers-reduced-motion: reduce)').matches")


def keyboard_dismiss(page, trigger, dialog):
    trigger.focus()
    page.keyboard.press("Enter")
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    expect(trigger).to_be_focused()


def performance(browser, data, dist):
    results = {}
    for role in (None, *WORKSPACES):
        samples = []
        api_samples = defaultdict(list)
        for _ in range(5):
            api = BrowserAPI(data, dist, role)
            context, page = open_page(browser, api, role, reduced=False)
            path = f"/workspace/{WORKSPACES[role]}/overview" if role else "/"
            api.requests.clear()
            api.scripts.clear()
            page.add_init_script(PERFORMANCE_INIT)
            page.goto(ORIGIN + path, wait_until="networkidle")
            expect(page.locator("main")).to_be_visible()
            assert not api.errors, api.errors
            timing = page.evaluate("""() => ({
              dom_ms: performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd,
              lcp_ms: window.phaseLcp,
              cls: window.phaseCls
            })""")
            timing.update(
                startup_kb=sum(script.stat().st_size for script in api.scripts) / 1000,
                requests=sum(map(len, api.requests.values())),
                sql=sum(row[0] for rows in api.requests.values() for row in rows),
            )
            for endpoint, rows in api.requests.items():
                api_samples[re.sub(r"/\d+/", "/:id/", endpoint)].extend(rows)
            alternate = page.locator(".workspace-sidebar nav a:not([aria-current])").first if role else (
                page.locator(".public-header-desktop nav a[href='/doctors']")
            )
            if alternate.is_visible():
                alternate.evaluate("""el => el.addEventListener('click', () => {
                    const start = performance.now();
                    function measure() {
                        if (el.getAttribute('aria-current') === 'page')
                            requestAnimationFrame(() => { window.navFeedback = performance.now() - start; });
                        else if (performance.now() - start < 1000) requestAnimationFrame(measure);
                    }
                    requestAnimationFrame(measure);
                }, {once: true})""")
                alternate.click()
                page.wait_for_function("window.navFeedback !== undefined", timeout=3500)
                timing["nav_ms"] = page.evaluate("window.navFeedback")
            samples.append(timing)
            context.close()
            api.close()
        results[role or "PUBLIC"] = {
            **{key: round(statistics.median(row[key] for row in samples), 2) for key in samples[0]},
            "representative_apis": {
                endpoint: {"sql": statistics.median(row[0] for row in rows),
                           "ms": round(statistics.median(row[1] for row in rows), 2)}
                for endpoint, rows in api_samples.items()
            },
        }
    return results


def public_flows(browser, data, dist, axe, violations):
    api = BrowserAPI(data, dist)
    context, page = open_page(browser, api)
    paths = ("/", "/doctors", f"/doctors/{data.doctor.pk}", "/hospitals", f"/hospitals/{data.first.pk}",
             "/stories", f"/stories/{data.published.pk}", "/organizations/apply",
             "/sign-in", "/sign-in?mode=signup", "/sign-in?mode=recover")
    for width in WIDTHS:
        page.set_viewport_size({"width": width, "height": 900})
        for path in paths:
            page.goto(ORIGIN + path)
            expect(page.get_by_role("heading", level=1)).to_be_visible()
            page.wait_for_load_state("networkidle")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), page.url
            assert_accessible_controls(page)
            measure_accessibility(page, axe, violations)
    page.set_viewport_size({"width": 390, "height": 900})
    page.goto(ORIGIN + "/doctors")
    search = page.get_by_label("Doctor or specialty")
    assert_focus_and_motion(page, search)
    search.fill("unknown")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.get_by_text("No results match your filters")).to_be_visible()
    page.go_back()
    expect(page.get_by_text("Mira Shah", exact=True)).to_be_visible()
    page.go_forward()
    expect(page.get_by_text("No results match your filters")).to_be_visible()
    page.goto(ORIGIN + "/")
    keyboard_dismiss(page, page.get_by_role("button", name="Open navigation"), page.get_by_role("dialog"))
    assert not api.errors, api.errors
    context.close()
    api.close()
    return len(paths) * len(WIDTHS)


def admin_flows(browser, data, dist, output, axe, violations):
    for role, sections, slug in (
        ("ORGANIZATION_ADMIN", ORG_SECTIONS, "organization"), ("SUPER_ADMIN", ADMIN_SECTIONS, "admin")
    ):
        api = BrowserAPI(data, dist, role)
        context, page = open_page(browser, api, role)
        path = f"/workspace/{slug}/"
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 960})
            for section, heading in sections.items():
                page.goto(ORIGIN + path + section)
                expect(page.get_by_role("heading", level=1, name=heading, exact=True)).to_be_visible()
                page.wait_for_load_state("networkidle")
                assert_layout(page)
                assert_accessible_controls(page)
                measure_accessibility(page, axe, violations)
                if section == "overview" and width in (390, 1440):
                    page.screenshot(path=output / f"{slug}-overview-{'mobile' if width == 390 else 'desktop'}.png")
        page.goto(ORIGIN + path + "overview")
        sidebar = page.locator(".workspace-sidebar")
        page.locator(".workspace-sidebar").evaluate("el => { el.dataset.testPersistent = 'yes' }")
        target = "Staff" if role == "ORGANIZATION_ADMIN" else "Organizations"
        assert_focus_and_motion(page, sidebar.get_by_role("link", name=target, exact=True))
        click_nav(page, target)
        expect(sidebar).to_have_attribute("data-test-persistent", "yes")
        if role == "ORGANIZATION_ADMIN":
            membership = page.get_by_role("combobox", name="Select organization")
            membership.select_option(str(data.second.pk))
            expect(page).to_have_url(re.compile(f"organization={data.second.pk}"))
            expect(page.get_by_role("rowheader", name=re.compile("Mira Shah"))).to_be_visible()
            page.go_back()
            expect(membership).to_have_value(str(data.first.pk))
            staff = page.get_by_role("button", name="Details for Mira Shah")
            keyboard_dismiss(page, staff, page.get_by_role("dialog"))
            page.get_by_role("button", name="Suspend Mira Shah").click()
            page.get_by_role("dialog").get_by_role("button", name="Suspend", exact=True).click()
            page.get_by_role("button", name="Reactivate Mira Shah").click()
            page.get_by_role("dialog").get_by_role("button", name="Reactivate", exact=True).click()
            expect(page.get_by_role("button", name="Suspend Mira Shah")).to_be_visible()
            page.go_forward()
            expect(membership).to_have_value(str(data.second.pk))
            page.goto(ORIGIN + path + f"profile?organization={data.first.pk}")
            page.get_by_label("Public description").fill("Synthetic hospital profile verified in Chrome.")
            page.get_by_role("button", name="Save and publish", exact=True).click()
            expect(page.get_by_text("Public profile updated.", exact=True)).to_be_visible()
            page.get_by_role("link", name="View public profile").click()
            expect(page.get_by_text("Synthetic hospital profile verified in Chrome.", exact=True)).to_be_visible()
            page.goto(ORIGIN + path + f"overview?organization={data.outside.pk}")
            expect(page.get_by_role("heading", name=re.compile("access|membership", re.I)).first).to_be_visible()
            page.goto(ORIGIN + "/workspace/admin/overview")
            expect(page.get_by_role("heading", name="Access unavailable")).to_be_visible()
        else:
            button = page.get_by_role("button", name="Review application").first
            keyboard_dismiss(page, button, page.get_by_role("dialog"))
            button.click()
            page.get_by_role("button", name="Approve application", exact=True).click()
            with page.expect_response(lambda response: response.url.endswith("/review/")) as review:
                page.get_by_role("button", name="Confirm", exact=True).click()
            expect(page.get_by_text("Organization application approved successfully.", exact=True)).to_be_visible()
            assert review.value.json()["status"] == "APPROVED"
            click_nav(page, "Story moderation")
            page.get_by_role("button", name="Review story", exact=True).click()
            expect(page.get_by_text("Confirmed by the organization", exact=True)).to_be_visible()
            page.get_by_role("button", name="Approve story", exact=True).click()
            page.get_by_role("button", name="Confirm", exact=True).click()
            expect(page.get_by_text("Moderation decision recorded.", exact=True)).to_be_visible()
        page.goto(ORIGIN + path + "overview")
        endpoint = "/api/superadmin/stats/" if role == "SUPER_ADMIN" else f"/api/organization/{data.first.pk}/dashboard/"
        api.error_path = endpoint
        page.reload()
        expect(page.get_by_text("Synthetic service interruption.", exact=True)).to_be_visible()
        api.error_path = None
        page.get_by_role("button", name="Try again", exact=True).click()
        page.wait_for_load_state("networkidle")
        expect(page.get_by_text("Synthetic service interruption.", exact=True)).not_to_be_visible()
        page.get_by_label("Account options").click()
        page.get_by_role("button", name="Log out", exact=True).click()
        expect(page).to_have_url(ORIGIN + "/")
        assert api.revoked
        page.goto(ORIGIN + path + "overview")
        expect(page.get_by_role("button", name="Sign in", exact=True)).to_be_visible()
        assert not api.errors, api.errors
        context.close()
        api.close()
    return (len(ORG_SECTIONS) + len(ADMIN_SECTIONS)) * len(WIDTHS)


def care_layouts(browser, data, dist, axe, violations):
    checks = 0
    for role, sections in CARE_SECTIONS.items():
        api = BrowserAPI(data, dist, role)
        context, page = open_page(browser, api, role)
        paths = [f"/workspace/{WORKSPACES[role]}/{section}" for section in sections]
        if role == "PATIENT":
            paths += [f"/book/{data.doctor.pk}", f"/workspace/patient/doctors/{data.doctor.pk}",
                      f"/workspace/patient/hospitals/{data.first.pk}"]
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 960})
            for path in paths:
                page.goto(ORIGIN + path)
                expect(page.locator(".workspace-main")).to_be_visible()
                page.wait_for_load_state("networkidle")
                assert_layout(page)
                assert_accessible_controls(page)
                measure_accessibility(page, axe, violations)
                checks += 1
        assert not api.errors, api.errors
        context.close()
        api.close()
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--cluster", type=Path, required=True, help="Data directory of the disposable loopback PostgreSQL cluster.")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--dist", type=Path, default=ROOT / "frontend" / "dist")
    parser.add_argument("--output", type=Path, default=ROOT / "reports" / "phase-5.2ef")
    parser.add_argument("--axe-script", type=Path, help="Optional local axe-core script.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--bench-only", action="store_true")
    modes.add_argument("--flows-only", action="store_true")
    modes.add_argument("--public-only", action="store_true")
    modes.add_argument("--admins-only", action="store_true")
    modes.add_argument("--care-only", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "backend"))
    import django
    from django.conf import settings
    from django.db import connection
    from django.test.utils import setup_databases, teardown_databases

    django.setup()
    assert connection.vendor == "postgresql" and connection.settings_dict["HOST"] == "127.0.0.1"
    assert settings.SUPABASE_URL == "https://auth.mediqo.test", "Select the controlled Auth settings before running."
    with connection.cursor() as cursor:
        cursor.execute("SHOW data_directory")
        assert Path(cursor.fetchone()[0]).resolve() == args.cluster.resolve()
    settings.DATABASES["default"]["TEST"]["NAME"] = f"test_mediqo_browser_{uuid4().hex[:12]}"
    databases = setup_databases(verbosity=0, interactive=False)
    violations = {}
    try:
        data = seed()
        args.output.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(executable_path=args.browser)
            if not (args.flows_only or args.public_only or args.admins_only or args.care_only):
                if args.baseline:
                    print("BEFORE", json.dumps(performance(browser, data, args.baseline)), flush=True)
                print("AFTER", json.dumps(performance(browser, data, args.dist)), flush=True)
            if not (args.bench_only or args.admins_only or args.care_only):
                print(f"Public checks at all five widths: {public_flows(browser, data, args.dist, args.axe_script, violations)}", flush=True)
            if not (args.bench_only or args.public_only or args.care_only):
                count = admin_flows(browser, data, args.dist, args.output, args.axe_script, violations)
                print(f"Administrative checks at all five widths: {count}", flush=True)
            if not (args.bench_only or args.public_only or args.admins_only):
                print(f"Patient and clinician layout checks at all five widths: "
                      f"{care_layouts(browser, data, args.dist, args.axe_script, violations)}", flush=True)
            browser.close()
    finally:
        if args.axe_script:
            print("AXE", json.dumps(violations), flush=True)
        teardown_databases(databases, verbosity=0)


if __name__ == "__main__":
    main()
