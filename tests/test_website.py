import unittest

from touchstone.website import (
    compare_website_affiliation,
    registrable_domain,
    validate_public_url,
)


class PublicWebsiteUrlTests(unittest.TestCase):
    def test_absent_url_is_optional(self):
        self.assertEqual(validate_public_url(None)["url_validation_status"], "NOT_PROVIDED")
        self.assertEqual(validate_public_url("  ")["url_validation_status"], "NOT_PROVIDED")

    def test_normalizes_public_url_and_preserves_listing_path(self):
        result = validate_public_url(" HTTPS://Careers.Acme.co.in:443/openings/123 ")

        self.assertEqual(result["url_validation_status"], "VALID")
        self.assertEqual(result["normalized_url"], "https://careers.acme.co.in/openings/123")
        self.assertEqual(result["registrable_domain"], "acme.co.in")

    def test_uses_public_suffix_list_for_multi_part_suffixes(self):
        self.assertEqual(registrable_domain("jobs.company.co.uk"), "company.co.uk")
        self.assertEqual(registrable_domain("careers.acme.co.in"), "acme.co.in")

    def test_normalizes_internationalized_domain_names(self):
        result = validate_public_url("https://münich.de/careers")

        self.assertEqual(result["url_validation_status"], "VALID")
        self.assertEqual(result["hostname"], "xn--mnich-kva.de")
        self.assertTrue(result["is_idn"])

    def test_rejects_non_http_schemes_and_ambiguous_urls(self):
        for value in (
            "javascript:alert(1)",
            "file:///etc/passwd",
            "ftp://example.com/job",
            "https://user:password@example.com/job",
            "https://example.com\\@127.0.0.1/",
            "https://bad host.example/jobs",
            "https://example.com:bad/jobs",
            "https://example.test/jobs",
            "https://2130706433/jobs",
        ):
            with self.subTest(value=value):
                self.assertEqual(validate_public_url(value)["url_validation_status"], "INVALID_URL")

    def test_rejects_local_private_reserved_and_link_local_addresses(self):
        for value in (
            "http://localhost/",
            "http://sub.localhost/",
            "http://127.0.0.1/",
            "http://10.2.3.4/",
            "http://172.16.0.1/",
            "http://192.168.1.1/",
            "http://169.254.1.1/",
            "http://192.0.2.1/",
            "http://[::1]/",
            "http://[fc00::1]/",
        ):
            with self.subTest(value=value):
                self.assertEqual(validate_public_url(value)["url_validation_status"], "INVALID_URL")

    def test_rejects_excessively_long_urls(self):
        result = validate_public_url("https://example.com/" + "a" * 2_100)
        self.assertEqual(result["url_validation_status"], "INVALID_URL")
        self.assertIsNone(result["normalized_url"])

    def test_sensitive_query_and_fragment_are_not_retained(self):
        for value in (
            "https://jobs.example.com/opening?access_token=secret",
            "https://jobs.example.com/opening?email=person%40example.org",
            "https://jobs.example.com/opening#session=secret",
            "https://jobs.example.com/apply/person@example.org",
            "https://jobs.example.com/apply/person%40example.org",
            "https://jobs.example.com/apply/phone-9876543210",
            "https://jobs.example.com/apply/AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",
        ):
            with self.subTest(value=value):
                result = validate_public_url(value)
                self.assertEqual(result["url_validation_status"], "VALID")
                self.assertTrue(result["privacy_sensitive"])
                self.assertIsNone(result["normalized_url"])

    def test_numeric_public_listing_ids_are_not_mistaken_for_phone_numbers(self):
        result = validate_public_url("https://jobs.example.com/opening/9876543210?jobId=9876543210")
        self.assertEqual(result["url_validation_status"], "VALID")
        self.assertFalse(result["privacy_sensitive"])

    def test_safe_job_query_parameters_remain_available(self):
        result = validate_public_url("https://jobs.acme.org/opening?id=intern-123")

        self.assertFalse(result["privacy_sensitive"])
        self.assertEqual(result["normalized_url"], "https://jobs.acme.org/opening?id=intern-123")

    def test_company_affiliation_uses_public_suffix_rules(self):
        result = compare_website_affiliation(
            "https://careers.acme.co.in/jobs/1",
            ["https://www.acme.co.in/careers"],
        )

        self.assertEqual(result["affiliation_status"], "OFFICIAL_DOMAIN_MATCH")
        self.assertEqual(result["submitted_domain"], "acme.co.in")

    def test_lookalike_is_an_indicator_not_a_fraud_conclusion(self):
        result = compare_website_affiliation(
            "https://acme-careers.net/jobs",
            ["acme.com"],
        )

        self.assertEqual(result["affiliation_status"], "LOOKALIKE_DOMAIN_SUSPECTED")
        self.assertIn("does not establish impersonation", result["lookalike_indicators"][0])

    def test_recruitment_platform_requires_official_link_evidence(self):
        url = "https://boards.greenhouse.io/acme/jobs/123"
        unverified = compare_website_affiliation(url, ["acme.com"])
        verified = compare_website_affiliation(
            url,
            ["acme.com"],
            ["boards.greenhouse.io"],
        )

        self.assertEqual(unverified["affiliation_status"], "THIRD_PARTY_PLATFORM_UNVERIFIED")
        self.assertEqual(verified["affiliation_status"], "AUTHORISED_RECRUITMENT_PLATFORM")

    def test_missing_website_is_not_negative_evidence(self):
        result = compare_website_affiliation(None, ["acme.com"])
        self.assertEqual(result["affiliation_status"], "NOT_PROVIDED")


if __name__ == "__main__":
    unittest.main()
