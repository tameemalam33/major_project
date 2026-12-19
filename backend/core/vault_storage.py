from contextlib import contextmanager
from datetime import timedelta
from urllib.parse import quote

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from storage3.exceptions import StorageApiError

from .models import MedicalDocument, VaultStorageOperation
from .supabase_client import supabase_tls_context
from .vault_services import FILE_TYPES, HEALTH_VAULT_BUCKET, valid_vault_storage_path
from .vault_upload_diagnostics import provider_failure, upload_stage


RETRY_DELAY = timedelta(minutes=5)


class VaultStorageError(Exception):
    def __init__(self, code, *, phase=None, before_write=False):
        self.code = code
        self.phase = phase
        self.before_write = before_write
        super().__init__(code)


def storage_client():
    from .views import get_supabase_admin_client

    return get_supabase_admin_client().storage


@contextmanager
def private_storage_bucket():
    storage = storage_client()
    with storage:
        with upload_stage("storage_preflight"):
            profile = storage.get_bucket(HEALTH_VAULT_BUCKET)
            if getattr(profile, "id", None) != HEALTH_VAULT_BUCKET or getattr(profile, "public", None) is not False:
                raise VaultStorageError("bucket_not_private")
        yield storage.from_(HEALTH_VAULT_BUCKET)


def upload_vault_object(path, data, content_type):
    if not valid_vault_storage_path(path):
        raise VaultStorageError("invalid_path")
    phase = "storage_preflight"
    try:
        with private_storage_bucket() as bucket:
            phase = "storage_write"
            with upload_stage(phase):
                result = bucket.upload(
                    path, data, {"content-type": content_type, "x-upsert": "false", "cache-control": "0"}
                )
                if getattr(result, "full_path", None) != f"{HEALTH_VAULT_BUCKET}/{path}":
                    raise VaultStorageError("invalid_response")
    except StorageApiError as error:
        status = str(error.status)
        conflict = phase == "storage_write" and (
            status == "409" or str(error.code).lower() in {"duplicate", "keyalreadyexists"}
        )
        outcome = "conflict" if conflict else provider_failure(error, int(status) if status.isdecimal() and len(status) == 3 else None)
        raise VaultStorageError(outcome, phase=phase, before_write=phase == "storage_preflight") from None
    except httpx.TransportError as error:
        unsent = isinstance(error, (httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ConnectError))
        raise VaultStorageError(
            provider_failure(error), phase=phase, before_write=phase == "storage_preflight" or unsent,
        ) from None
    except VaultStorageError as error:
        raise VaultStorageError(error.code, phase=phase, before_write=phase == "storage_preflight") from None
    except ValueError:
        raise VaultStorageError("invalid_response", phase=phase, before_write=phase == "storage_preflight") from None
    except Exception:
        raise VaultStorageError("application_error", phase=phase, before_write=phase == "storage_preflight") from None


def remove_vault_object(path, *, retry_missing=False):
    if not valid_vault_storage_path(path):
        raise VaultStorageError("invalid_path")
    try:
        storage = storage_client()
        with storage:
            bucket = storage.from_(HEALTH_VAULT_BUCKET)
            result = bucket.remove([path])
            if isinstance(result, list) and len(result) == 1 and isinstance(result[0], dict):
                if result[0].get("name") == path:
                    return
            if result == []:
                # An empty delete response alone does not establish object absence.
                try:
                    bucket.info(path)
                except StorageApiError as error:
                    if str(error.status) == "404" or str(error.code) in {"NoSuchKey", "NotFound"}:
                        if retry_missing:
                            raise VaultStorageError("pending") from None
                        return
                    raise
            raise VaultStorageError("invalid_response")
    except VaultStorageError:
        raise
    except Exception:
        raise VaultStorageError("unavailable") from None


def mark_storage_failure(operation_id, code, *, before_write=False):
    fields = {"last_error": code, "manual_review": code in {"conflict", "invalid_path"}}
    if before_write:
        fields["completed_at"] = timezone.now()
    VaultStorageOperation.objects.filter(pk=operation_id, completed_at__isnull=True).update(
        **fields,
    )


@transaction.atomic
def reconcile_storage_operation(operation_id, *, immediate=False):
    """Repair a known key while holding its operation row. Never remove a live document."""
    operation = VaultStorageOperation.objects.select_for_update().get(pk=operation_id)
    if operation.completed_at is not None:
        return True
    if operation.manual_review or (not immediate and operation.ready_after > timezone.now()):
        return False

    document = MedicalDocument.objects.filter(storage_path=operation.storage_path).select_related("patient").first()
    if operation.kind == VaultStorageOperation.Kind.DOCUMENT_DELETE:
        safe = (
            document is not None and document.pk == operation.document_id and document.is_archived
            and valid_vault_storage_path(operation.storage_path, document.patient)
        )
    else:
        safe = document is None and valid_vault_storage_path(operation.storage_path)
    if not safe:
        operation.manual_review = True
        operation.last_error = "invalid_path" if not valid_vault_storage_path(operation.storage_path) else "conflict"
        operation.save(update_fields=["manual_review", "last_error"])
        return False

    operation.attempts += 1
    try:
        remove_vault_object(
            operation.storage_path,
            retry_missing=immediate and operation.kind == VaultStorageOperation.Kind.UPLOAD_CLEANUP,
        )
    except VaultStorageError as error:
        operation.last_error = error.code
        operation.ready_after = timezone.now() + RETRY_DELAY
        operation.save(update_fields=["attempts", "last_error", "ready_after"])
        return False
    operation.completed_at = timezone.now()
    operation.last_error = ""
    operation.save(update_fields=["attempts", "completed_at", "last_error"])
    return True


class VaultObjectStream:
    """Read a bounded response body without buffering the object in Django."""
    def __init__(self, client, response, size):
        self.client = client
        self.response = response
        self.size = size

    def chunks(self):
        total = 0
        try:
            for chunk in self.response.iter_raw(chunk_size=64 * 1024):
                total += len(chunk)
                if total > self.size:
                    raise VaultStorageError("invalid_response")
                yield chunk
            if total != self.size:
                raise VaultStorageError("invalid_response")
        except httpx.HTTPError:
            raise VaultStorageError("interrupted") from None

    def close(self):
        try:
            self.response.close()
        finally:
            self.client.close()


def open_vault_object(document):
    path = document.storage_path
    allowed_type = FILE_TYPES.get("." + path.rpartition(".")[2], (None,))[0]
    if not valid_vault_storage_path(path, document.patient) or allowed_type != document.file_type:
        raise VaultStorageError("invalid_path")
    if not settings.SUPABASE_URL or not settings.SUPABASE_SECRET_KEY:
        raise VaultStorageError("unavailable")
    client = httpx.Client(
        verify=supabase_tls_context(), timeout=httpx.Timeout(15, connect=5),
        follow_redirects=False, trust_env=False,
    )
    response = None
    try:
        with private_storage_bucket():
            # Finish the bucket check and release the SDK connection before streaming.
            pass
        base_url = settings.SUPABASE_URL.rstrip("/")
        key = settings.SUPABASE_SECRET_KEY
        url = f"{base_url}/storage/v1/object/authenticated/{HEALTH_VAULT_BUCKET}/{quote(path, safe='/')}"
        request = client.build_request("GET", url, headers={
            "apikey": key, "Authorization": f"Bearer {key}", "Accept-Encoding": "identity",
            "Cache-Control": "no-cache",
        })
        response = client.send(request, stream=True)
        if response.status_code == 404:
            raise VaultStorageError("missing")
        if response.status_code != 200:
            raise VaultStorageError("unavailable")
        content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        length = response.headers.get("Content-Length")
        if (
            content_type not in {document.file_type, "application/octet-stream"}
            or response.headers.get("Content-Encoding", "identity").lower() != "identity"
            or (length is not None and (not length.isascii() or not length.isdigit() or length != str(document.file_size)))
            or not document.file_size
        ):
            raise VaultStorageError("invalid_response")
        return VaultObjectStream(client, response, document.file_size)
    except Exception as error:
        if response is not None:
            response.close()
        client.close()
        if isinstance(error, VaultStorageError):
            raise
        raise VaultStorageError("unavailable") from None
