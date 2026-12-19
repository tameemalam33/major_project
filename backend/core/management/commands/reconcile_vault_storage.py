import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.utils import timezone

from core.clinical_services import log_audit_event
from core.models import AuditLog, MedicalDocument, VaultStorageOperation
from core.vault_storage import reconcile_storage_operation


class Command(BaseCommand):
    help = "Review or retry known Health Vault cleanup jobs. Defaults to a read-only dry run."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", help="Report queued jobs without writing or contacting Storage.")
        mode.add_argument("--apply", action="store_true", help="Retry eligible jobs in the configured environment.")
        parser.add_argument("--inventory", type=Path, help="Compare a local JSON array of object names from the same bucket.")
        parser.add_argument("--limit", type=int, default=100, help="Maximum number of eligible jobs to retry.")

    def handle(self, *args, **options):
        if options["limit"] < 1:
            raise CommandError("--limit must be positive.")
        pending = VaultStorageOperation.objects.filter(completed_at__isnull=True)
        ready = pending.filter(manual_review=False, ready_after__lte=timezone.now()).order_by("pk")
        totals = pending.values("kind", "manual_review").annotate(total=Count("pk")).order_by("kind")
        for row in totals:
            self.stdout.write(f"{row['kind']} manual_review={row['manual_review']}: {row['total']}")
        self.stdout.write(f"Eligible jobs: {ready.count()}")

        if options["inventory"] is not None:
            try:
                inventory = json.loads(options["inventory"].read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise CommandError("Could not read the inventory JSON.") from None
            if not isinstance(inventory, list) or any(not isinstance(name, str) for name in inventory):
                raise CommandError("Inventory must be a JSON array of object names.")
            objects = set(inventory)
            live = set(MedicalDocument.objects.filter(is_archived=False).values_list("storage_path", flat=True))
            referenced = set(MedicalDocument.objects.values_list("storage_path", flat=True))
            tracked = set(pending.values_list("storage_path", flat=True))
            untracked_archives = ((referenced - live) & objects) - tracked
            self.stdout.write(f"Active metadata entries missing objects: {len(live - objects)}")
            self.stdout.write(f"Objects without metadata or a pending job: {len(objects - referenced - tracked)}")
            self.stdout.write(f"Archived documents present in Storage without a pending job: {len(untracked_archives)}")
            self.stdout.write("Untracked findings require manual investigation.")

        if not options["apply"]:
            self.stdout.write("Dry run. No Storage calls or database writes.")
            return

        for operation_id in list(ready.values_list("pk", flat=True)[:options["limit"]]):
            complete = reconcile_storage_operation(operation_id)
            log_audit_event(
                action=AuditLog.Action.DOCUMENT_STORAGE_REMOVED if complete else AuditLog.Action.DOCUMENT_STORAGE_FAILED,
                target_model="VaultStorageOperation", target_id=operation_id,
                details={"outcome": "confirmed_absent" if complete else "pending"},
            )
            self.stdout.write(f"Operation {operation_id}: {'completed' if complete else 'pending'}")
