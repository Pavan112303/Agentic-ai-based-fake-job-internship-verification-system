import unittest

import httpx

from touchstone.safe_browsing import ENDPOINT, SafeBrowsingService


class SafeBrowsingServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = [1_800_000_000.0]
        self.requests = []
        self.sleeps = []
        self.handler = lambda request: httpx.Response(
            200,
            json={"threats": [], "cacheDuration": "60s"},
        )
        self.service = self._service()

    def _service(self, handler=None, api_key="unit-test-key"):
        active_handler = handler or self.handler

        def transport_handler(request):
            self.requests.append(request)
            return active_handler(request)

        transport = httpx.MockTransport(transport_handler)
        return SafeBrowsingService(
            api_key=api_key,
            client_factory=lambda **kwargs: httpx.Client(transport=transport, **kwargs),
            clock=lambda: self.now[0],
            sleep=self.sleeps.append,
        )

    def test_clean_result_uses_v5_get_endpoint_and_cache_duration(self):
        result = self.service.check_url("https://careers.acme.org/jobs/123")

        self.assertEqual(result["security_status"], "NO_KNOWN_THREAT")
        self.assertEqual(result["security_provider"], "Google Safe Browsing API v5")
        self.assertEqual(result["checked_url"], "https://careers.acme.org/jobs/123")
        self.assertEqual(result["api_request_count"], 1)
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(str(request.url.copy_with(query=None)).split("?")[0], ENDPOINT)
        self.assertEqual(request.url.params.get("key"), "unit-test-key")
        self.assertEqual(request.url.params.get_list("urls[]"), ["https://careers.acme.org/jobs/123"])
        self.assertEqual(request.content, b"")
        self.assertNotIn("unit-test-key", str(result))

    def test_threat_categories_are_preserved_and_freshness_is_capped(self):
        self.handler = lambda request: httpx.Response(
            200,
            json={
                "threats": [
                    {"url": "https://careers.acme.org/jobs/123", "threatTypes": ["MALWARE"]},
                    {"url": "https://careers.acme.org/jobs/123", "threatTypes": ["SOCIAL_ENGINEERING", "FUTURE_TYPE"]},
                ],
                "cacheDuration": "7200s",
            },
        )
        self.service = self._service()

        result = self.service.check_url("https://careers.acme.org/jobs/123")

        self.assertEqual(result["security_status"], "THREAT_DETECTED")
        self.assertEqual(result["threat_types"], ["FUTURE_TYPE", "MALWARE", "SOCIAL_ENGINEERING"])
        self.assertEqual(result["security_cache_expiry"], "2027-01-15T08:30:00+00:00")

    def test_clean_and_threat_results_are_cached_until_expiry(self):
        first = self.service.check_url("https://careers.acme.org/jobs/123")
        self.now[0] += 59
        cached = self.service.check_url("https://careers.acme.org/jobs/123")
        self.now[0] += 2
        refreshed = self.service.check_url("https://careers.acme.org/jobs/123")

        self.assertEqual(first["security_status"], "NO_KNOWN_THREAT")
        self.assertTrue(cached["cache_hit"])
        self.assertFalse(cached["request_made"])
        self.assertEqual(cached["api_request_count"], 0)
        self.assertFalse(refreshed["cache_hit"])
        self.assertEqual(len(self.requests), 2)

    def test_no_api_call_for_missing_invalid_private_or_sensitive_urls(self):
        self.assertEqual(self.service.check_url(None)["security_status"], "NOT_PROVIDED")
        self.assertEqual(self.service.check_url("javascript:alert(1)")["security_status"], "INVALID_URL")
        self.assertEqual(self.service.check_url("http://127.0.0.1/")["security_status"], "INVALID_URL")
        skipped = self.service.check_url("https://jobs.acme.org/apply?access_token=secret")

        self.assertEqual(skipped["security_status"], "CHECK_SKIPPED_PRIVACY")
        self.assertIsNone(skipped["submitted_url"])
        self.assertEqual(self.requests, [])

    def test_missing_api_key_is_unavailable_without_a_request(self):
        service = self._service(api_key="")

        result = service.check_url("https://careers.acme.org/jobs/123")

        self.assertEqual(result["security_status"], "CHECK_UNAVAILABLE")
        self.assertIn("not configured", result["limitations"][0])
        self.assertEqual(self.requests, [])

    def test_http_auth_quota_timeout_and_invalid_json_fail_closed(self):
        handlers = (
            lambda request: httpx.Response(403, json={"error": {"message": "secret provider detail"}}),
            lambda request: httpx.Response(429, headers={"Retry-After": "30"}),
            lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("private request URL")),
            lambda request: httpx.Response(200, text="not-json"),
        )
        for handler in handlers:
            with self.subTest(handler=handler):
                self.requests.clear()
                self.service = self._service(handler=handler)
                result = self.service.check_url("https://careers.acme.org/jobs/123")
                self.assertEqual(result["security_status"], "CHECK_UNAVAILABLE")
                self.assertNotIn("secret provider detail", str(result))
                self.assertNotIn("private request URL", str(result))
                self.assertNotIn("unit-test-key", str(result))

    def test_rate_limit_retry_after_prevents_immediate_follow_up_call(self):
        self.service = self._service(
            handler=lambda request: httpx.Response(429, headers={"Retry-After": "30"})
        )
        first = self.service.check_url("https://careers.acme.org/jobs/123")
        second = self.service.check_url("https://careers.acme.org/jobs/456")

        self.assertEqual(first["security_status"], "CHECK_UNAVAILABLE")
        self.assertEqual(second["security_status"], "CHECK_UNAVAILABLE")
        self.assertFalse(second["request_made"])
        self.assertEqual(len(self.requests), 1)

    def test_temporary_server_failure_retries_once(self):
        attempts = [0]

        def handler(request):
            attempts[0] += 1
            if attempts[0] == 1:
                return httpx.Response(503, headers={"Retry-After": "0"})
            return httpx.Response(200, json={"threats": [], "cacheDuration": "30s"})

        self.service = self._service(handler=handler)
        result = self.service.check_url("https://careers.acme.org/jobs/123")

        self.assertEqual(result["security_status"], "NO_KNOWN_THREAT")
        self.assertEqual(attempts[0], 2)
        self.assertEqual(result["api_request_count"], 2)
        self.assertEqual(self.sleeps, [0.2])

    def test_invalid_response_is_not_cached(self):
        self.service = self._service(
            handler=lambda request: httpx.Response(200, json={"threats": [], "cacheDuration": "tomorrow"})
        )
        first = self.service.check_url("https://careers.acme.org/jobs/123")
        second = self.service.check_url("https://careers.acme.org/jobs/123")

        self.assertEqual(first["security_status"], "CHECK_UNAVAILABLE")
        self.assertEqual(second["security_status"], "CHECK_UNAVAILABLE")
        self.assertEqual(len(self.requests), 2)


if __name__ == "__main__":
    unittest.main()
