from collections import defaultdict
from heapq import heappop, heappush
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from ...models import Appointment
from ...scheduling import ACTIVE_APPOINTMENTS, appointment_interval


def overlap_pairs(reservations):
    doctor_ends, patient_ends = defaultdict(list), defaultdict(list)
    totals = [0, 0]
    for start, end, doctor_id, patient_id, _ in sorted(reservations):
        for position, ends in enumerate((doctor_ends[doctor_id], patient_ends[patient_id])):
            while ends and ends[0] <= start:
                heappop(ends)
            totals[position] += len(ends)
            heappush(ends, end)
    return {"doctor_pairs": totals[0], "patient_pairs": totals[1]}


class Command(BaseCommand):
    help = "Report active reservation overlap counts without changing rows or printing record identifiers."

    def add_arguments(self, parser):
        parser.add_argument("--require-clean", action="store_true", help="Return a failure code if the preflight detects overlap or invalid intervals.")

    def handle(self, *args, **options):
        reservations, invalid, legacy = [], 0, 0
        fields = (
            "doctor_id", "patient_id", "scheduled_start", "scheduled_end",
            "schedule_timezone", "appointment_date", "start_time", "end_time",
        )
        for appointment in Appointment.objects.filter(status__in=ACTIVE_APPOINTMENTS).only(*fields).order_by().iterator():
            start, end = appointment_interval(appointment)
            pre_utc_columns = appointment.scheduled_start is None
            legacy += pre_utc_columns
            if start is None or end is None or end <= start:
                invalid += 1
                continue
            reservations.append((start, end, appointment.doctor_id, appointment.patient_id, pre_utc_columns))
        result = {
            "active_reservations": len(reservations) + invalid,
            "legacy_reservations": legacy,
            "unusable_intervals": invalid,
            "all_active_overlaps": overlap_pairs(reservations),
            "canonical_active_overlaps": overlap_pairs(row for row in reservations if not row[-1]),
        }
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT name, installed_version IS NOT NULL FROM pg_available_extensions WHERE name = %s", ["btree_gist"],
                )
                result["btree_gist"] = "unavailable"
                extension = cursor.fetchone()
                if extension:
                    result["btree_gist"] = "installed" if extension[1] else "available"
        self.stdout.write(json.dumps(result, sort_keys=True))
        if options["require_clean"] and (invalid or any(result["all_active_overlaps"].values())):
            raise CommandError("Active appointments are incompatible with a complete overlap exclusion constraint.")
