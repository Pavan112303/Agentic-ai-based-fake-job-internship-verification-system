import json
import os
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import server


def claims() -> dict:
    return {
        "company_name": "Acme Robotics",
        "claimed_role": "Software Engineer Intern",
        "office_address": "Bengaluru",
        "stipend_or_salary": "INR 25,000 per month",
        "website_mentioned": "https://acme.example",
        "sender_email": "private@example.test",
        "phone_or_whatsapp": ["9876543210"],
    }


def verdict(name: str = "LIKELY_LEGIT") -> dict:
    return {
        "verdict": name,
        "official_website": "https://acme.example",
        "claim_checks": [{
            "claim": "Company role listing",
            "evidence": "The company careers page lists the role.",
            "sources": ["https://acme.example/careers"],
        }],
    }


class CareerApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(server.app)
        config = self.client.get("/api/config")
        self.assertEqual(config.status_code, 200)
        self.session_id = self.client.cookies.get(server._SESSION_COOKIE)
        self.assertTrue(self.session_id)
        generation = server._career_contexts.start_run(self.session_id)
        self.context = server._career_contexts.complete_run(
            self.session_id,
            generation,
            claims(),
            verdict(),
        )
        self.assertIsNotNone(self.context)

    def test_career_context_endpoint_restores_the_latest_session_context(self) -> None:
        response = self.client.get("/api/career/context")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "verification_id": self.context.verification_id,
                "verdict": "LIKELY_LEGIT",
                "company_name": "Acme Robotics",
                "claimed_role": "Software Engineer Intern",
                "expires_at": self.context.expires_at,
            },
        )

    def test_career_context_endpoint_requires_the_session_cookie(self) -> None:
        response = TestClient(server.app).get("/api/career/context")

        self.assertEqual(response.status_code, 401)

    def test_career_context_endpoint_does_not_restore_another_session(self) -> None:
        other_client = TestClient(server.app)
        other_client.get("/api/config")

        response = other_client.get("/api/career/context")

        self.assertEqual(response.status_code, 404)

    def test_module_request_uses_server_context_not_browser_verdict(self) -> None:
        result = {
            "module": "company-insights",
            "company_name": "Acme Robotics",
            "job_role": "Software Engineer Intern",
            "status": "available",
        }
        with patch("server.generate_career_module", return_value=result) as generate:
            response = self.client.post(
                "/api/career/company-insights",
                json={"verification_id": self.context.verification_id, "verdict": "LIKELY_LEGIT"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        self.assertEqual(generate.call_args.args[0], "company-insights")
        self.assertEqual(generate.call_args.args[1], self.context)

    def test_interview_questions_endpoint_uses_shared_eligible_context(self) -> None:
        result = {
            "module": "interview-questions",
            "company_name": "Acme Robotics",
            "job_role": "Software Engineer Intern",
            "status": "available",
        }
        with patch("server.generate_career_module", return_value=result) as generate:
            response = self.client.post(
                "/api/career/interview-questions",
                json={"verification_id": self.context.verification_id},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        self.assertEqual(generate.call_args.args[0], "interview-questions")
        self.assertEqual(generate.call_args.args[1], self.context)

    def test_general_chat_works_without_cookie_and_after_failed_verification(self):
        answer = {"answer": "Practice describing a project.", "answer_type": "general_guidance"}
        body = {"question": "How should I prepare for interviews?"}
        with patch("server.generate_career_chat", return_value=answer) as generate:
            response = TestClient(server.app).post("/api/career/chat", json=body)
            self.assertEqual(response.status_code, 200)
            server._career_contexts.start_run(self.session_id)
            response = self.client.post("/api/career/chat", json=body)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), answer)
        self.assertEqual(generate.call_count, 2)
        self.assertTrue(all(call.args[0] is None for call in generate.call_args_list))

    def test_general_chat_uses_no_research_or_verified_context(self):
        from touchstone import career

        draft = career.CareerChatDraft(answer="Practice describing a project.",
                                       answer_type="general_guidance", source_ids=[])
        with patch.object(career, "_career_settings", return_value={}), \
             patch.object(career, "_collect_chat_sources") as search, \
             patch.object(career, "_invoke_structured", return_value=draft) as invoke:
            reply = career.generate_career_chat(None, "How should I prepare?")
        search.assert_not_called()
        self.assertEqual(reply["searches_used"], 0)
        self.assertEqual(reply["sources"], [])
        self.assertNotIn("verified_opportunity", invoke.call_args.args[3])

    def test_chat_endpoint_uses_the_verified_context_and_returns_chat_response(self) -> None:
        result = {
            "answer": "The verification found this official company careers page.",
            "answer_type": "evidence_based",
            "sources": [{
                "id": "S1",
                "title": "Acme careers",
                "url": "https://acme.example/careers",
                "reliability": "official",
            }],
            "warnings": [],
            "generated_at": "2026-01-01T00:00:00+00:00",
            "searches_used": 0,
        }
        history = [{"role": "user", "content": "What does this company do?"}]
        with patch("server.generate_career_chat", return_value=result) as generate:
            response = self.client.post(
                "/api/career/chat",
                json={
                    "verification_id": self.context.verification_id,
                    "question": "Can you explain the hiring page?",
                    "history": history,
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), result)
        self.assertEqual(generate.call_args.args[0], self.context)
        self.assertEqual(generate.call_args.args[1], "Can you explain the hiring page?")
        self.assertEqual(generate.call_args.args[2], history)

    def test_chat_endpoint_rejects_oversized_conversation_history(self) -> None:
        history = [{"role": "user", "content": f"Question {index}"} for index in range(9)]
        response = self.client.post(
            "/api/career/chat",
            json={
                "verification_id": self.context.verification_id,
                "question": "What should I ask the recruiter?",
                "history": history,
            },
        )

        self.assertEqual(response.status_code, 422)

    def test_chat_endpoint_requires_the_verification_session_cookie(self) -> None:
        response = TestClient(server.app).post(
            "/api/career/chat",
            json={
                "verification_id": self.context.verification_id,
                "question": "What should I ask the recruiter?",
            },
        )

        self.assertEqual(response.status_code, 401)

    def test_new_verification_during_chat_discards_the_stale_reply(self) -> None:
        def finish_after_new_run(context, question, history):
            server._career_contexts.start_run(self.session_id)
            return {"answer": "stale", "sources": []}

        with patch("server.generate_career_chat", side_effect=finish_after_new_run):
            response = self.client.post(
                "/api/career/chat",
                json={
                    "verification_id": self.context.verification_id,
                    "question": "What should I ask the recruiter?",
                },
            )

        self.assertEqual(response.status_code, 409)

    def test_session_without_verification_cookie_is_rejected(self) -> None:
        response = TestClient(server.app).post(
            "/api/career/company-insights",
            json={"verification_id": self.context.verification_id},
        )

        self.assertEqual(response.status_code, 401)

    def test_another_browser_session_cannot_access_verification_context(self) -> None:
        other_client = TestClient(server.app)
        other_client.get("/api/config")
        response = other_client.post(
            "/api/career/exam-pattern",
            json={"verification_id": self.context.verification_id},
        )

        self.assertEqual(response.status_code, 404)

    def test_missing_career_key_returns_configuration_error_without_fallback(self) -> None:
        env = {
            "CAREER_LLM_PROVIDER": "gemini",
            "CAREER_LLM_MODEL": "test-model",
            "CAREER_GEMINI_API_KEY": "",
            "CAREER_GROQ_API_KEY": "",
            "CAREER_SERPAPI_API_KEY": "",
            "GOOGLE_API_KEY": "verification-only",
        }
        with patch.dict(os.environ, env, clear=False):
            response = self.client.post(
                "/api/career/company-insights",
                json={"verification_id": self.context.verification_id},
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("CAREER_GEMINI_API_KEY", response.json()["error"])
        self.assertNotIn("verification-only", response.text)

    def test_invalid_career_configuration_does_not_break_verification_config(self) -> None:
        with patch.dict(
            os.environ,
            {"CAREER_LLM_PROVIDER": "unsupported", "CAREER_LLM_MODEL": "", "CAREER_GEMINI_API_KEY": ""},
            clear=False,
        ):
            response = self.client.get("/api/config")

        self.assertEqual(response.status_code, 200)
        self.assertIn("ready", response.json())
        self.assertNotIn("CAREER_LLM_PROVIDER", response.json())

    def test_investigation_stream_issues_context_only_after_eligible_verdict(self) -> None:
        extracted_claims = claims()
        extracted_claims["company_name"] = None
        extracted_claims["claimed_role"] = None
        final_verdict = verdict()
        final_verdict["one_line_summary"] = (
            "This job description for a Custom Software Engineer is sent from "
            "Accenture's verified official campus subdomain infrastructure and matches real job listings."
        )
        events = [
            {"type": "claims", "data": extracted_claims},
            {"type": "verdict", "data": final_verdict},
            {"type": "stats", "data": {"live_searches": 1}},
        ]
        with patch("server.investigate", return_value=iter(events)):
            response = self.client.post(
                "/api/investigate",
                json={"offer": "A verified software internship offer with sufficient details.", "sender": "", "budget": 4},
            )

        self.assertEqual(response.status_code, 200)
        context_event = next(
            json.loads(line[6:])
            for line in response.text.splitlines()
            if line.startswith("data: ") and '"verification_context"' in line
        )
        verification_id = context_event["data"]["verification_id"]
        self.assertEqual(context_event["data"]["company_name"], "Accenture")
        self.assertEqual(context_event["data"]["claimed_role"], "Custom Software Engineer")
        self.assertGreater(context_event["data"]["expires_at"], time.time())
        stored = server._career_contexts.get(self.session_id, verification_id)
        self.assertEqual(stored.company_name, "Accenture")

    def test_ineligible_investigation_does_not_issue_career_context(self) -> None:
        events = [
            {"type": "claims", "data": claims()},
            {"type": "verdict", "data": verdict("SUSPICIOUS")},
            {"type": "stats", "data": {"live_searches": 1}},
        ]
        with patch("server.investigate", return_value=iter(events)):
            response = self.client.post(
                "/api/investigate",
                json={"offer": "A suspicious internship offer with sufficient details.", "sender": "", "budget": 4},
            )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn('"verification_context"', response.text)

    def test_new_verification_clears_previous_context(self) -> None:
        server._career_contexts.start_run(self.session_id)
        response = self.client.post(
            "/api/career/company-insights",
            json={"verification_id": self.context.verification_id},
        )

        self.assertEqual(response.status_code, 404)

    def test_new_verification_during_generation_discards_stale_result(self) -> None:
        def finish_after_new_run(module, context):
            server._career_contexts.start_run(self.session_id)
            return {"module": module, "company_name": context.company_name}

        with patch("server.generate_career_module", side_effect=finish_after_new_run):
            response = self.client.post(
                "/api/career/company-insights",
                json={"verification_id": self.context.verification_id},
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("new verification started", response.json()["error"])


if __name__ == "__main__":
    unittest.main()
