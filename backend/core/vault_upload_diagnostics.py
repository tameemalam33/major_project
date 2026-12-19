"""Allowlisted diagnostics scoped to a single Vault upload response."""

import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from functools import wraps
from secrets import token_hex
from time import perf_counter
from uuid import uuid4

import httpx


logger = logging.getLogger("core.vault_upload")
active_upload = ContextVar("active_vault_upload", default=None)
provider_stages = {"auth", "storage_preflight", "storage_write", "cleanup"}
provider_id = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


class UploadTrace:
    def __init__(self):
        self.request_id = uuid4().hex
        self.stage = "request"
        self.timings = {}
        self.provider_calls = []
        self.failure = None


@contextmanager
def upload_stage(stage):
    trace = active_upload.get()
    if trace is None:
        yield
        return
    previous, trace.stage = trace.stage, stage
    started = perf_counter()
    try:
        yield
    except Exception:
        if trace.failure is None:
            trace.failure = (stage, "application_error")
        raise
    finally:
        elapsed = (perf_counter() - started) * 1000
        trace.timings[stage] = round(trace.timings.get(stage, 0) + elapsed, 2)
        trace.stage = previous


def note_upload_failure(stage, failure):
    trace = active_upload.get()
    if trace is not None:
        trace.failure = (stage, failure)


def provider_failure(error, status=None):
    """Classify the transport response without recording exception text."""
    for error_type, category in (
        (httpx.ConnectTimeout, "connect_timeout"), (httpx.PoolTimeout, "pool_timeout"),
        (httpx.ReadTimeout, "read_timeout"), (httpx.WriteTimeout, "write_timeout"),
        (httpx.TimeoutException, "timeout"), (httpx.ConnectError, "connection_failed"),
        (httpx.TransportError, "transport_error"),
    ):
        if isinstance(error, error_type):
            return category
    if status == 429:
        return "provider_rate_limited"
    if status in (408, 504):
        return "provider_timeout"
    if type(status) is int and status >= 500:
        return "provider_unavailable"
    if type(status) is int and status >= 400:
        return "provider_rejected"
    return "invalid_response"


def trace_provider_request(request):
    trace = active_upload.get()
    if trace is not None and trace.stage in provider_stages:
        request.headers["traceparent"] = f"00-{trace.request_id}-{token_hex(8)}-00"
        call = {"stage": trace.stage}
        trace.provider_calls.append(call)
        request.extensions["mediqo_vault_call"] = (call, perf_counter())


def trace_provider_response(response):
    context = response.request.extensions.get("mediqo_vault_call")
    if context is None:
        return
    call, started = context
    call.update(status=response.status_code, headers_ms=round((perf_counter() - started) * 1000, 2))
    upstream_id = response.headers.get("sb-request-id", "")
    if provider_id.fullmatch(upstream_id):
        call["provider_request_id"] = upstream_id.lower()


def trace_vault_upload(view):
    @wraps(view)
    def traced(request, *args, **kwargs):
        if request.method != "POST":
            return view(request, *args, **kwargs)
        trace = UploadTrace()
        token = active_upload.set(trace)
        started = perf_counter()
        status = 500
        try:
            response = view(request, *args, **kwargs)
            status = response.status_code
            response["X-Vault-Request-ID"] = trace.request_id
            return response
        finally:
            active_upload.reset(token)
            if trace.failure:
                stage, failure = trace.failure
            elif status in (401, 403):
                stage, failure = "auth", "access_denied"
            elif status >= 500:
                stage, failure = "request", "application_error"
            else:
                stage, failure = "request", {200: "replayed", 201: "created", 409: "pending"}.get(status, "rejected")
            logger.log(logging.WARNING if status >= 500 else logging.INFO, "vault_upload %s", json.dumps({
                "timestamp": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "request_id": trace.request_id,
                "status": status,
                "stage": stage,
                "outcome": failure,
                "duration_ms": round((perf_counter() - started) * 1000, 2),
                "stage_ms": trace.timings,
                "provider": trace.provider_calls,
            }, separators=(",", ":")))
    return traced
