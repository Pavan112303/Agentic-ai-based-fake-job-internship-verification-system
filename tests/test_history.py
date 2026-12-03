import os
import tempfile
import unittest

from touchstone.history import VerificationHistoryStore


def report(verdict="LIKELY_LEGIT"):
    return {
        "claims": {
            "company_name": "Acme Robotics",
            "claimed_role": "Software Engineer Intern",
            "sender_email": "recruiter@acme.example",
        },
        "verdict": {"verdict": verdict, "risk_score": 22},
        "domain": {"status": "MATCH"},
        "stats": {"live_searches": 2},
        "offer": "Email recruiter@acme.example; call +1 (555) 123-4567",
        "input_type": "pdf",
    }


class VerificationHistoryStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database = os.path.join(self.temp_dir.name, "hireguard.db")
        self.store = VerificationHistoryStore(self.database)
        self.addCleanup(self.temp_dir.cleanup)
        self.addCleanup(self.store.close)

    def test_request_reservation_and_completion_are_idempotent(self):
        first = self.store.reserve("session-a", "request-key-123456")
        duplicate = self.store.reserve("session-a", "request-key-123456")

        self.assertEqual(first.status, "new")
        self.assertEqual(duplicate.status, "processing")
        created_at = self.store.complete(
            "session-a",
            "request-key-123456",
            first.verification_id,
            report(),
        )
        replay = self.store.reserve("session-a", "request-key-123456")
        items, total = self.store.list("session-a", "", None, "newest", 0, 20)

        self.assertEqual(replay.status, "complete")
        self.assertEqual(replay.verification_id, first.verification_id)
        self.assertEqual(replay.report["created_at"], created_at)
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["input_type"], "pdf")

    def test_history_is_session_owned_and_searchable(self):
        reservation = self.store.reserve("session-a", "request-key-abcdef")
        self.store.complete("session-a", "request-key-abcdef", reservation.verification_id, report())

        self.assertIsNone(self.store.get("session-b", reservation.verification_id))
        items, total = self.store.list(
            "session-a", "software", "LIKELY_LEGIT", "oldest", 0, 10
        )
        self.assertEqual(total, 1)
        self.assertEqual(items[0]["company_name"], "Acme Robotics")

    def test_career_assistance_is_saved_and_cascades_on_delete(self):
        reservation = self.store.reserve("session-a", "request-key-zyxwvu")
        self.store.complete("session-a", "request-key-zyxwvu", reservation.verification_id, report())
        self.assertTrue(self.store.save_career_result(
            "session-a",
            reservation.verification_id,
            "career-chat",
            {"question": "What is the interview process?", "response": {"answer": "It varies."}},
        ))

        detail = self.store.get("session-a", reservation.verification_id)
        self.assertEqual(detail["career_assistance"][0]["module_type"], "career-chat")
        self.assertTrue(self.store.delete("session-a", reservation.verification_id))
        self.assertIsNone(self.store.get("session-a", reservation.verification_id))

    def test_database_survives_store_restart(self):
        reservation = self.store.reserve("session-a", "request-key-restart")
        self.store.complete("session-a", "request-key-restart", reservation.verification_id, report())
        self.store.close()
        restarted = VerificationHistoryStore(self.database)
        self.addCleanup(restarted.close)

        detail = restarted.get("session-a", reservation.verification_id)

        self.assertEqual(detail["verdict"], "LIKELY_LEGIT")
        self.assertEqual(detail["verification_result"]["stats"]["live_searches"], 2)

    def test_saved_offer_redacts_contact_details(self):
        reservation = self.store.reserve("session-a", "request-key-redact")
        self.store.complete("session-a", "request-key-redact", reservation.verification_id, report())
        detail = self.store.get("session-a", reservation.verification_id)

        self.assertEqual(
            detail["verification_result"]["offer"],
            "Email [email redacted]; call [phone redacted]",
        )
        self.assertEqual(detail["sender_email"], "recruiter@acme.example")


if __name__ == "__main__":
    unittest.main()
