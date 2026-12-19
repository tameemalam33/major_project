from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.utils import timezone

from core.patient_hub_services import deliver_follow_ups, deliver_medication


class Command(BaseCommand):
    help = "Process due medication and follow-up reminders in bounded database transactions."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=100)
        parser.add_argument("--max-batches", type=int, default=10)

    def handle(self, *args, **options):
        size, batches = options["batch_size"], options["max_batches"]
        if not 1 <= size <= 500 or not 1 <= batches <= 100:
            raise CommandError("Choose a batch size of 1–500 and 1–100 batches.")
        processed = sent = 0
        try:
            for _ in range(batches):
                now = timezone.now()
                medication_count, medication_sent = deliver_medication(now, size)
                follow_up_count, follow_up_sent = deliver_follow_ups(now, size)
                processed += medication_count + follow_up_count
                sent += medication_sent + follow_up_sent
                if medication_count < size and follow_up_count < size:
                    break
        except DatabaseError:
            raise CommandError("Reminder processing paused after a database error. Retry at the next scheduled run.") from None
        self.stdout.write(f"Processed {processed} due reminders and recorded {sent} in-app notifications.")
