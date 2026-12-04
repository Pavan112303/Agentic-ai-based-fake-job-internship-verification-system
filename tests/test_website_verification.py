import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from touchstone import pipeline
from touchstone.schemas import ClaimCheck, ExtractedClaims, Verdict
from touchstone.tools import domain_report


def _verdict(label="LIKELY_LEGIT"):
    return Verdict(
        verdict=label,
        risk_score=15,
        one_line_summary="The role appears on an official careers page.",
        claim_checks=[
            ClaimCheck(
                claim="The company is hiring.",
                status="VERIFIED",
                evidence="A matching role was found.",
                sources=["https://careers.acme.com/jobs/1"],
            )
        ],
        verification_email="Please confirm this offer.",
        next_steps=["Confirm the offer through the official careers page."],
    )


class WebsiteVerificationPipelineTests(unittest.TestCase):
    def test_domain_check_records_absent_recruiter_email_without_assuming_a_mismatch(self):
        result = domain_report("", "https://careers.acme.co.in")

        self.assertEqual(result["status"], "UNKNOWN")
        self.assertEqual(result["sender_email_status"], "NOT_PROVIDED")

    def test_missing_email_does_not_demote_independently_verified_offer(self):
        verdict, notes = pipeline._apply_guardrails(
            _verdict(),
            pipeline.scan_text_flags(""),
            {"status": "UNKNOWN", "detail": "No sender email address to check."},
        )

        self.assertEqual(verdict.verdict, "LIKELY_LEGIT")
        self.assertEqual(notes, [])

    def test_current_threat_match_overrides_likely_legit_without_claiming_offer_is_scam(self):
        checked = datetime.now(timezone.utc)
        website = {
            "security_status": "THREAT_DETECTED",
            "security_checked_at": checked.isoformat(),
            "security_cache_expiry": (checked + timedelta(minutes=20)).isoformat(),
        }

        verdict, notes = pipeline._apply_guardrails(
            _verdict(),
            pipeline.scan_text_flags(""),
            {"status": "UNKNOWN", "detail": "No sender email address to check."},
            website,
        )

        self.assertEqual(verdict.verdict, "SUSPICIOUS")
        self.assertTrue(any("Advisory provided by Google." in flag for flag in verdict.red_flags))
        self.assertIn("does not by itself prove the recruitment offer is fraudulent", verdict.red_flags[-1])
        self.assertTrue(any("Safe Browsing threat match" in note for note in notes))
        self.assertEqual(verdict.risk_score, 45)

    def test_platform_and_listing_results_require_sourced_tool_output(self):
        job_url = "https://boards.greenhouse.io/acme/jobs/123"
        security = {
            "submitted_url": job_url,
            "registrable_domain": "boards.greenhouse.io",
            "url_validation_status": "VALID",
            "security_status": "NO_KNOWN_THREAT",
            "security_provider": "Google Safe Browsing API v5",
            "security_checked_at": "2026-01-15T00:00:00+00:00",
            "security_cache_expiry": "2026-01-16T00:00:00+00:00",
            "cache_hit": False,
            "api_request_count": 1,
            "threat_types": [],
            "limitations": [],
        }
        investigator = {
            "text": (
                "OFFICIAL_WEBSITE: https://acme.com/careers\n"
                "OFFICIAL_DOMAINS: acme.com\n"
                f"OFFICIAL_PLATFORM_URL: {job_url}\n"
                "PLATFORM_RELATION_SOURCE: https://acme.com/careers\n"
                "LISTING_VERIFICATION_STATUS: CONFIRMED\n"
                f"LISTING_EVIDENCE: A matching role is listed (source: {job_url})\n"
                f"WEBSITE_SUPPORTING_EVIDENCE: The company page links to this role (source: https://acme.com/careers)\n"
            ),
            "tool_outputs": [
                "[web_search] Official careers page: https://acme.com/careers "
                f"Apply: {job_url}",
                f"[google_jobs_search] Google Jobs listings: {job_url}",
            ],
        }

        result = pipeline._build_website_verification(job_url, security, investigator)

        self.assertEqual(result["affiliation_status"], "AUTHORISED_RECRUITMENT_PLATFORM")
        self.assertEqual(result["listing_verification_status"], "CONFIRMED")
        self.assertEqual(len(result["supporting_evidence"]), 1)
        self.assertIn(job_url, result["source_references"])
        self.assertEqual(result["safe_browsing_api_requests"], 1)

    def test_pipeline_calls_safe_browsing_once_and_emits_threat_verification(self):
        checked = datetime.now(timezone.utc)
        security = {
            "submitted_url": "https://careers.acme.com/jobs/1",
            "checked_url": "https://careers.acme.com/jobs/1",
            "registrable_domain": "acme.com",
            "url_validation_status": "VALID",
            "security_status": "THREAT_DETECTED",
            "security_provider": "Google Safe Browsing API v5",
            "security_checked_at": checked.isoformat(),
            "security_cache_expiry": (checked + timedelta(minutes=20)).isoformat(),
            "cache_hit": False,
            "request_made": True,
            "api_request_count": 1,
            "threat_types": ["MALWARE"],
            "limitations": [],
        }
        captured_judge_input = []

        class FakeStructured:
            def __init__(self, schema):
                self.schema = schema

            def invoke(self, messages):
                if self.schema is ExtractedClaims:
                    return ExtractedClaims(
                        company_name="Acme",
                        claimed_role="Analyst Intern",
                        checkable_claims=["Acme is hiring an Analyst Intern."],
                    )
                captured_judge_input.append(messages[1][1])
                return _verdict()

        def fake_run_agent(agent, user_msg, agent_name, recursion_limit, sink):
            sink["text"] = (
                "OFFICIAL_WEBSITE: unknown\n"
                "OFFICIAL_DOMAINS: unknown\n"
                "LISTING_VERIFICATION_STATUS: INCONCLUSIVE\n"
            ) if agent_name == "Investigator" else "No additional findings."
            sink["tool_outputs"] = []
            sink["tool_calls"] = []
            yield {"type": "agent_done", "agent": agent_name, "text": sink["text"]}

        with (
            patch.object(pipeline, "get_llm", return_value=object()),
            patch.object(pipeline, "structured", side_effect=lambda _llm, schema: FakeStructured(schema)),
            patch.object(pipeline, "create_agent", return_value=object()),
            patch.object(pipeline, "build_tools", return_value=[]),
            patch.object(pipeline, "build_skeptic_tools", return_value=[]),
            patch.object(pipeline, "_run_agent", side_effect=fake_run_agent),
            patch.object(pipeline.safe_browsing, "check_url", return_value=security) as check_url,
        ):
            events = list(pipeline.investigate(
                "Acme is offering an Analyst Intern role. Please review the details carefully.",
                website_url="https://careers.acme.com/jobs/1",
            ))

        check_url.assert_called_once_with("https://careers.acme.com/jobs/1")
        website_event = next(event for event in events if event["type"] == "website_verification")
        verdict_event = next(event for event in events if event["type"] == "verdict")
        stats_event = next(event for event in events if event["type"] == "stats")
        self.assertEqual(website_event["data"]["security_status"], "THREAT_DETECTED")
        self.assertEqual(verdict_event["data"]["verdict"], "SUSPICIOUS")
        self.assertEqual(stats_event["data"]["safe_browsing_requests"], 1)
        self.assertIn("THREAT_DETECTED", captured_judge_input[0])
        self.assertNotIn("https://careers.acme.com/jobs/1", verdict_event["data"]["claim_checks"][0]["sources"])


if __name__ == "__main__":
    unittest.main()
