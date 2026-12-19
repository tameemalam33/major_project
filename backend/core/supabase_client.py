"""Verified HTTPS transport for server-side Supabase requests."""

import ssl
from functools import cache
from urllib.parse import urlsplit

import httpx
from supabase import ClientOptions, create_client
from .vault_upload_diagnostics import trace_provider_request, trace_provider_response


@cache
def supabase_tls_context() -> ssl.SSLContext:
    """Use trust roots installed by the operating system, including Windows ROOT."""
    return ssl.create_default_context()


def create_supabase_client(url: str, key: str):
    if urlsplit(url).scheme != "https":
        raise ValueError("Server-side Supabase connections require an HTTPS URL.")
    http_client = httpx.Client(
        verify=supabase_tls_context(),
        timeout=httpx.Timeout(ClientOptions.storage_client_timeout, connect=5),
        follow_redirects=False,
        event_hooks={"request": [trace_provider_request], "response": [trace_provider_response]},
    )
    try:
        return create_client(url, key, options=ClientOptions(httpx_client=http_client))
    except Exception:
        http_client.close()
        raise
