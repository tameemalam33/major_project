import json
import ssl
from unittest.mock import patch

import httpx
from django.test import SimpleTestCase
from supabase_auth.errors import AuthApiError, AuthRetryableError

from .supabase_client import create_supabase_client, supabase_tls_context


class SupabaseTransportTests(SimpleTestCase):
    def test_sdk_uses_the_verified_system_tls_context(self):
        with (
            patch("core.supabase_client.httpx.Client") as http_client,
            patch("core.supabase_client.create_client") as sdk_factory,
        ):
            client = create_supabase_client("https://example.supabase.co", "synthetic-key")

        context = http_client.call_args.kwargs["verify"]
        self.assertIs(context, supabase_tls_context())
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertFalse(http_client.call_args.kwargs["follow_redirects"])
        self.assertIs(sdk_factory.call_args.kwargs["options"].httpx_client, http_client.return_value)
        self.assertIs(client, sdk_factory.return_value)

    def test_server_client_rejects_an_insecure_url(self):
        with patch("core.supabase_client.create_client") as sdk_factory:
            with self.assertRaisesRegex(ValueError, "HTTPS"):
                create_supabase_client("http://example.supabase.co", "synthetic-key")
        sdk_factory.assert_not_called()

    @patch("core.views.get_supabase_client")
    def test_session_rejection_and_provider_outage_are_distinguished(self, factory):
        headers = {"HTTP_AUTHORIZATION": "Bearer synthetic-session"}
        provider = factory.return_value.auth.get_user
        provider.side_effect = AuthApiError("Do not expose provider responses", 403, "session_not_found")
        self.assertEqual(self.client.post("/api/profile/sync/", **headers).status_code, 401)
        failure = AuthRetryableError("Do not expose provider responses", 0)
        failure.__cause__ = httpx.ConnectTimeout("private provider diagnostic")
        provider.side_effect = failure
        for endpoint in ("/api/patient/documents/upload/", "/api/profile/sync/"):
            with self.subTest(endpoint=endpoint):
                if endpoint.endswith("/upload/"):
                    with self.assertLogs("core.vault_upload", level="WARNING") as log:
                        response = self.client.post(endpoint, **headers)
                    event = json.loads(log.records[0].args[0])
                    self.assertEqual(event["request_id"], response["X-Vault-Request-ID"])
                    self.assertEqual((event["stage"], event["outcome"]), ("auth", "connect_timeout"))
                    self.assertNotIn("private provider diagnostic", log.output[0])
                else:
                    response = self.client.post(endpoint, **headers)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn("provider responses", response.content.decode())
