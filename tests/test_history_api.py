import json
import os
import tempfile
import unittest
from collections import defaultdict
from unittest.mock import patch

from fastapi.testclient import TestClient

import server
from test_preprocessing import make_png
from touchstone.history import VerificationHistoryStore


def events():
    return iter([
        {
            "type": "claims",
            "data": {
                "company_name": "Acme Robotics",
                "claimed_role": "Software Engineer Intern",
                "sender_email": "recruiter@acme.example",
                "checkable_claims": ["Intern position is available"],
            },
        },
        {"type": "domain", "data": {"status": "MATCH", "detail": "Official domain matched"}},
        {
            "type": "website_verification",
            "data": {
                "submitted_domain": "acme.org",
                "security_status": "NO_KNOWN_THREAT",
                "safe_browsing_api_requests": 1,
                "source_references": ["https://acme.org/careers"],
            },
        },
        {
            "type": "verdict",
            "data": {
                "verdict": "SUSPICIOUS",
                "risk_score": 55,
                "one_line_summary": "Some details need independent confirmation.",
                "claim_checks": [],
                "red_flags": ["Recruiter requested urgency"],
                "green_flags": [],
                "next_steps": ["Contact the company using its official website."],
            },
        },
        {
            "type": "agent_done",
            "agent": "Investigator",
            "text": "The official careers page lists this opening: https://acme.example/jobs.",
        },
        {
            "type": "agent_done",
            "agent": "Skeptic",
            "text": "The recruiter email recruiter@acme.example needs independent confirmation.",
        },
        {"type": "stats", "data": {
            "live_searches": 1, "cache_hits": 0, "budget": 4, "search_log": [],
            "safe_browsing_requests": 1,
        }},
    ])


class VerificationHistoryApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        history_store = VerificationHistoryStore(
            os.path.join(self.temp_dir.name, "hireguard.db")
        )
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(history_store.close)
        self.history_patcher = patch.object(server, "_verification_history", history_store)
        self.history_patcher.start()
        self.addCleanup(self.history_patcher.stop)
        self.client = TestClient(server.app)
        response = self.client.get("/api/config")
        self.assertEqual(response.status_code, 200)

    def _create_report(self):
        body = {
            "offer": "A software internship offer with enough content to verify.",
            "sender": "",
            "website_url": "https://careers.acme.org/jobs/intern",
            "budget": 4,
            "input_type": "image",
            "request_id": "idempotency-key-123456",
        }
        with patch("server.investigate", side_effect=lambda *args, **kwargs: events()) as investigate:
            response = self.client.post("/api/investigate", json=body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(investigate.call_args.kwargs["website_url"], body["website_url"])
        event = next(
            json.loads(line[6:])
            for line in response.text.splitlines()
            if line.startswith("data: ") and '"history_saved"' in line
        )
        return event["data"]["verification_id"], investigate

    def test_completed_results_are_saved_and_duplicate_request_replays(self):
        verification_id, investigate = self._create_report()
        second = self.client.post(
            "/api/investigate",
            json={
                "offer": "A software internship offer with enough content to verify.",
                "sender": "",
                "budget": 4,
                "input_type": "image",
                "request_id": "idempotency-key-123456",
            },
        )

        self.assertEqual(second.status_code, 200)
        self.assertEqual(investigate.call_count, 1)
        self.assertIn('"history_saved"', second.text)
        self.assertIn('"type": "website_verification"', second.text)
        detail = self.client.get(f"/api/history/{verification_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["verdict"], "SUSPICIOUS")
        self.assertEqual(detail.json()["input_type"], "image")
        self.assertEqual(
            detail.json()["verification_result"]["website_verification"]["security_status"],
            "NO_KNOWN_THREAT",
        )
        findings = detail.json()["verification_result"]["agent_findings"]
        self.assertEqual([finding["agent"] for finding in findings], ["Investigator", "Skeptic"])
        self.assertIn("https://acme.example/jobs", findings[0]["summary"])
        self.assertNotIn("recruiter@acme.example", findings[1]["summary"])
        self.assertEqual(
            self.client.get("/api/history").json()["total"],
            1,
        )

    def test_combined_image_review_runs_once_and_produces_report(self):
        with patch("touchstone.preprocessing._ocr_image", side_effect=[
            "Synthetic offer for a robotics software internship.",
            "Recruiter requests an interview before an offer is signed.",
        ]):
            extraction = self.client.post("/api/extract/images", files=[
                ("files", ("offer.png", make_png(), "image/png")),
                ("files", ("conversation.png", make_png(), "image/png")),
            ])
        offer = extraction.json()["text"] + "\nReviewed by the candidate."
        with patch("server.investigate", side_effect=lambda *args, **kwargs: events()) as investigate:
            response = self.client.post("/api/investigate", json={
                "offer": offer, "sender": "recruiting@acme.org",
                "website_url": "https://acme.org/careers", "input_type": "image", "budget": 4,
            })
        self.assertEqual(response.status_code, 200)
        investigate.assert_called_once()
        self.assertEqual(investigate.call_args.args[0], offer)
        record = self.client.get("/api/history").json()["items"][0]
        self.assertEqual(record["input_type"], "image")
        report = self.client.get(f"/api/history/{record['id']}/download")
        self.assertEqual(report.status_code, 200)
        self.assertTrue(report.content.startswith(b"%PDF"))

    def test_text_investigation_preserves_public_limits(self):
        body = {"offer": "Synthetic internship offer with enough detail to verify.", "budget": 16}
        with patch.multiple(server, PUBLIC=True, DAILY_LIMIT=1, MAX_BUDGET=10, _runs=defaultdict(list)):
            with patch("server.investigate", side_effect=lambda *args, **kwargs: events()) as investigate:
                self.assertEqual(self.client.post("/api/investigate", json=body).status_code, 200)
                response = self.client.post("/api/investigate", json=body)
        self.assertEqual(response.status_code, 429)
        self.assertIn("Demo limit reached", response.json()["error"])
        investigate.assert_called_once()
        self.assertEqual(investigate.call_args.kwargs["budget"], 10)
        self.assertEqual(self.client.get("/api/history").json()["items"][0]["input_type"], "text")

    def test_history_is_private_to_the_owning_session(self):
        verification_id, _ = self._create_report()
        other_client = TestClient(server.app)
        other_client.get("/api/config")

        self.assertEqual(other_client.get("/api/history").status_code, 200)
        self.assertEqual(
            other_client.get(f"/api/history/{verification_id}").status_code,
            404,
        )

    def test_history_search_verdict_sort_and_delete(self):
        verification_id, _ = self._create_report()
        response = self.client.get(
            "/api/history",
            params={"search": "software", "verdict": "SUSPICIOUS", "sort": "oldest"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 1)

        deleted = self.client.delete(
            f"/api/history/{verification_id}",
            headers={"Origin": "http://localhost:5173"},
        )
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/history").json()["total"], 0)

    def test_pdf_download_uses_saved_report_without_another_investigation(self):
        verification_id, investigate = self._create_report()
        response = self.client.get(f"/api/history/{verification_id}/download")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertIn("attachment; filename=", response.headers["content-disposition"])
        self.assertEqual(investigate.call_count, 1)

    def test_history_rejects_untrusted_delete_origins(self):
        response = self.client.delete(
            "/api/history",
            headers={"Origin": "https://attacker.example"},
        )
        self.assertEqual(response.status_code, 403)

    def test_history_storage_failure_does_not_hide_completed_verdict(self):
        body = {
            "offer": "A software internship offer with enough content to verify.",
            "request_id": "idempotency-key-storage-failure",
        }
        with patch("server._verification_history.reserve", side_effect=OSError("database unavailable")):
            with patch("server.investigate", side_effect=lambda *args, **kwargs: events()):
                response = self.client.post("/api/investigate", json=body)

        self.assertEqual(response.status_code, 200)
        self.assertIn('"type": "verdict"', response.text)
        self.assertIn('"type": "history_save_failed"', response.text)
        self.assertNotIn('"type": "history_saved"', response.text)

    def test_incomplete_investigation_is_not_saved(self):
        def broken_events(*args, **kwargs):
            yield {"type": "claims", "data": {"company_name": "Acme Robotics"}}
            raise RuntimeError("investigation failed")

        with patch("server.investigate", side_effect=broken_events):
            response = self.client.post(
                "/api/investigate",
                json={
                    "offer": "A second software internship offer with sufficient content.",
                    "request_id": "idempotency-key-incomplete-2",
                },
            )
        self.assertNotIn('"type": "history_saved"', response.text)
        self.assertEqual(self.client.get("/api/history").json()["total"], 0)


if __name__ == "__main__":
    unittest.main()
