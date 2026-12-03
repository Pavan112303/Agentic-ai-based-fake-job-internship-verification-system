import unittest

from touchstone.reports import build_verification_pdf


class VerificationPdfTests(unittest.TestCase):
    def test_builds_report_with_unicode_sources_and_saved_career_results(self):
        record = {
            "id": "test-verification-id-12345678901234567890",
            "company_name": "Acme Robotics",
            "job_role": "Software Engineer Intern",
            "created_at": "2026-12-03T08:00:00+00:00",
            "career_assistance": [{
                "module_type": "career-chat",
                "generated_result": {
                    "question": "What is the stipend?",
                    "response": {"answer": "The offer lists ₹25,000 per month."},
                },
            }],
            "verification_result": {
                "claims": {
                    "company_name": "Acme Robotics",
                    "claimed_role": "Software Engineer Intern",
                    "stipend_or_salary": "₹25,000 per month",
                    "checkable_claims": ["The role is listed on the company site."],
                },
                "verdict": {
                    "verdict": "LIKELY_LEGIT",
                    "risk_score": 23,
                    "one_line_summary": "The evidence is consistent with the offer.",
                    "claim_checks": [{
                        "claim": "Current internship listing",
                        "status": "VERIFIED",
                        "evidence": "The official careers page contains this role.",
                        "sources": ["https://example.com/careers/" + "a" * 250],
                    }],
                    "red_flags": [],
                    "green_flags": ["The sender domain matches the official website."],
                    "next_steps": ["Confirm any remaining details with the official recruiter."],
                    "official_website": "https://example.com",
                },
                "domain": {"status": "MATCH", "detail": "Verified official domain"},
                "stats": {"live_searches": 2},
                "offer": "Role details with contact details redacted.",
                "input_type": "pdf",
                "agent_activity": ["Investigator agent completed its investigation stage."],
            },
        }

        pdf, filename = build_verification_pdf(record)

        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertIn(b"Acme_Robotics_Software_Engineer_Intern_2026-12-03.pdf", filename.encode())
        self.assertGreater(len(pdf), 2_000)

    def test_filename_removes_unsupported_characters(self):
        record = {
            "id": "report-id-123456789012345678901234",
            "company_name": "A/B: Company",
            "job_role": "Role * With ? chars",
            "created_at": "2026-12-03T08:00:00+00:00",
            "career_assistance": [],
            "verification_result": {
                "claims": {},
                "verdict": {"verdict": "LIKELY_SCAM", "risk_score": 91},
            },
        }

        _, filename = build_verification_pdf(record)

        self.assertEqual(filename, "HireGuard_A_B_Company_Role_With_chars_2026-12-03.pdf")


if __name__ == "__main__":
    unittest.main()
