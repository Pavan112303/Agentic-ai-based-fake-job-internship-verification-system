import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

from touchstone import career


def verified_inputs(verdict: str = "LIKELY_LEGIT") -> tuple[dict, dict]:
    claims = {
        "company_name": "Acme Robotics",
        "claimed_role": "Software Engineer Intern",
        "office_address": "Bengaluru",
        "stipend_or_salary": "INR 25,000 per month",
        "website_mentioned": "https://acme.example",
        "sender_email": "private@example.test",
        "phone_or_whatsapp": ["9876543210"],
    }
    result = {
        "verdict": verdict,
        "official_website": "https://acme.example",
        "claim_checks": [{
            "claim": "Acme is hiring software interns",
            "evidence": "The official careers page lists an internship opportunity; candidate PAN ABCDE1234F.",
            "sources": ["https://acme.example/careers"],
        }],
    }
    return claims, result


def make_context() -> career.VerificationContext:
    store = career.VerificationContextStore()
    try:
        session_id = "session-a"
        generation = store.start_run(session_id)
        claims, verdict = verified_inputs()
        context = store.complete_run(session_id, generation, claims, verdict)
    finally:
        store.close()
    assert context is not None
    return context


class VerificationContextStoreTests(unittest.TestCase):
    def test_context_is_session_bound_and_contains_only_relevant_offer_data(self) -> None:
        store = career.VerificationContextStore()
        self.addCleanup(store.close)
        generation = store.start_run("browser-a")
        claims, verdict = verified_inputs()

        context = store.complete_run("browser-a", generation, claims, verdict)

        self.assertIsNotNone(context)
        assert context is not None
        self.assertEqual(context.company_name, "Acme Robotics")
        self.assertEqual(context.job_role, "Software Engineer Intern")
        self.assertEqual(context.job_location, "Bengaluru")
        self.assertEqual(context.official_website, "https://acme.example")
        self.assertNotIn("private@example.test", repr(context))
        self.assertNotIn("ABCDE1234F", repr(context))
        with self.assertRaisesRegex(career.CareerError, "unavailable or expired"):
            store.get("browser-b", context.verification_id)
        self.assertEqual(store.get("browser-a", context.verification_id), context)

    def test_new_verification_invalidates_previous_and_stale_runs(self) -> None:
        store = career.VerificationContextStore()
        self.addCleanup(store.close)
        claims, verdict = verified_inputs()
        old_generation = store.start_run("browser-a")
        old_context = store.complete_run("browser-a", old_generation, claims, verdict)
        self.assertIsNotNone(old_context)

        new_generation = store.start_run("browser-a")
        self.assertIsNone(store.complete_run("browser-a", old_generation, claims, verdict))
        assert old_context is not None
        with self.assertRaises(career.CareerError):
            store.get("browser-a", old_context.verification_id)

        new_context = store.complete_run("browser-a", new_generation, claims, verdict)
        self.assertIsNotNone(new_context)

    def test_only_favourable_verdict_with_company_and_role_creates_context(self) -> None:
        store = career.VerificationContextStore()
        self.addCleanup(store.close)
        generation = store.start_run("browser-a")
        claims, verdict = verified_inputs("SUSPICIOUS")
        self.assertIsNone(store.complete_run("browser-a", generation, claims, verdict))

        next_generation = store.start_run("browser-a")
        claims["claimed_role"] = None
        _, favourable = verified_inputs()
        self.assertIsNone(store.complete_run("browser-a", next_generation, claims, favourable))

    def test_context_recovers_missing_details_from_verdict_summary(self) -> None:
        store = career.VerificationContextStore()
        self.addCleanup(store.close)
        generation = store.start_run("browser-a")
        claims, verdict = verified_inputs()
        claims["company_name"] = None
        claims["claimed_role"] = None
        verdict["one_line_summary"] = (
            "This job description for a Custom Software Engineer is sent from "
            "Accenture's verified official campus subdomain infrastructure and matches real job listings."
        )

        context = store.complete_run("browser-a", generation, claims, verdict)

        self.assertIsNotNone(context)
        assert context is not None
        self.assertEqual(context.company_name, "Accenture")
        self.assertEqual(context.job_role, "Custom Software Engineer")

    def test_expired_context_is_rejected(self) -> None:
        store = career.VerificationContextStore(ttl_seconds=0)
        self.addCleanup(store.close)
        generation = store.start_run("browser-a")
        claims, verdict = verified_inputs()
        context = store.complete_run("browser-a", generation, claims, verdict)

        assert context is not None
        with self.assertRaisesRegex(career.CareerError, "unavailable or expired"):
            store.get("browser-a", context.verification_id)

    def test_context_survives_store_restart_but_new_run_still_invalidates_it(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database = os.path.join(temp_dir, "career-contexts.sqlite3")
            store = career.VerificationContextStore(db_path=database)
            try:
                generation = store.start_run("browser-a")
                claims, verdict = verified_inputs()
                context = store.complete_run("browser-a", generation, claims, verdict)
            finally:
                store.close()
            assert context is not None

            restarted_store = career.VerificationContextStore(db_path=database)
            try:
                self.assertEqual(
                    restarted_store.get("browser-a", context.verification_id),
                    context,
                )
                restarted_store.start_run("browser-a")
                with self.assertRaisesRegex(career.CareerError, "unavailable or expired"):
                    restarted_store.get("browser-a", context.verification_id)
            finally:
                restarted_store.close()

    def test_context_expiry_is_preserved_across_store_restart(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            database = os.path.join(temp_dir, "career-contexts.sqlite3")
            with patch("touchstone.career.time.time", return_value=1_000):
                store = career.VerificationContextStore(
                    ttl_seconds=60,
                    db_path=database,
                )
                try:
                    generation = store.start_run("browser-a")
                    claims, verdict = verified_inputs()
                    context = store.complete_run("browser-a", generation, claims, verdict)
                finally:
                    store.close()
            assert context is not None

            with patch("touchstone.career.time.time", return_value=1_061):
                restarted_store = career.VerificationContextStore(
                    ttl_seconds=60,
                    db_path=database,
                )
                try:
                    with self.assertRaisesRegex(career.CareerError, "unavailable or expired"):
                        restarted_store.get("browser-a", context.verification_id)
                finally:
                    restarted_store.close()


class CareerServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        with career._CACHE_LOCK:
            career._MODULE_CACHE.clear()
            career._SEARCH_CACHE.clear()
            career._RESEARCH_CACHE.clear()
            career._MODULE_LOCKS.clear()
            career._RESEARCH_LOCKS.clear()

    def test_career_keys_never_fall_back_to_verification_keys(self) -> None:
        env = {
            "CAREER_LLM_PROVIDER": "gemini",
            "CAREER_LLM_MODEL": "test-model",
            "CAREER_GEMINI_API_KEY": "",
            "CAREER_GROQ_API_KEY": "",
            "CAREER_SERPAPI_API_KEY": "",
            "GOOGLE_API_KEY": "verification-only",
        }
        with patch.dict(os.environ, env, clear=False):
            with self.assertRaisesRegex(career.CareerConfigError, "CAREER_GEMINI_API_KEY"):
                career._career_settings()

    def test_career_chat_uses_cited_sources_and_conversation_history(self) -> None:
        context = make_context()
        source = {
            "id": "S1",
            "title": "Acme careers",
            "url": "https://acme.example/careers",
            "snippet": "The company describes its interview process.",
            "published_date": "",
            "reliability": "official",
        }
        settings = {
            "provider": "gemini",
            "model": "test-model",
            "search_budget": 1,
            "cache_ttl": 60,
            "serpapi_api_key": "",
            "llm_api_key": "test-key",
        }
        draft = career.CareerChatDraft(
            answer="The official careers page describes the process. [S1]",
            answer_type="evidence_based",
            source_ids=["S1"],
        )
        history = [{"role": "user", "content": "What does this company do?"}]
        with (
            patch.object(career, "_career_settings", return_value=settings),
            patch.object(career, "_collect_chat_sources", return_value=([source], [], 0)),
            patch.object(career, "_invoke_structured", return_value=draft) as invoke,
        ):
            result = career.generate_career_chat(
                context,
                "How does the interview process work?",
                history,
            )

        self.assertEqual(result["answer"], draft.answer)
        self.assertEqual(result["answer_type"], "evidence_based")
        self.assertEqual(result["sources"], [source])
        payload = invoke.call_args.args[3]
        self.assertEqual(payload["current_question"], "How does the interview process work?")
        self.assertEqual(payload["conversation_history"], history)

    def test_career_chat_uses_the_llm_when_no_search_sources_are_available(self) -> None:
        context = make_context()
        settings = {
            "provider": "gemini",
            "model": "test-model",
            "search_budget": 0,
            "cache_ttl": 60,
            "serpapi_api_key": "",
            "llm_api_key": "test-key",
        }
        draft = career.CareerChatDraft(
            answer="Based on my general knowledge, TCS hiring can include an online assessment and interviews, but the stages vary by role and year.",
            answer_type="model_knowledge",
            source_ids=[],
        )
        with (
            patch.object(career, "_career_settings", return_value=settings),
            patch.object(
                career,
                "_collect_chat_sources",
                return_value=([], ["Career search is not configured."], 0),
            ),
            patch.object(career, "_invoke_structured", return_value=draft) as invoke,
        ):
            result = career.generate_career_chat(context, "Explain TCS hiring process.")

        self.assertEqual(invoke.call_count, 1)
        self.assertEqual(result["answer"], draft.answer)
        self.assertEqual(result["answer_type"], "model_knowledge")
        self.assertEqual(result["sources"], [])
        self.assertTrue(any("not verified current sources" in warning for warning in result["warnings"]))

    def test_career_chat_rejects_unknown_source_ids_and_uncited_factual_answers(self) -> None:
        context = make_context()
        source = {
            "id": "S1",
            "title": "Acme careers",
            "url": "https://acme.example/careers",
            "snippet": "The company describes its interview process.",
            "published_date": "",
            "reliability": "official",
        }
        settings = {
            "provider": "gemini",
            "model": "test-model",
            "search_budget": 0,
            "cache_ttl": 60,
            "serpapi_api_key": "",
            "llm_api_key": "test-key",
        }
        drafts = [
            career.CareerChatDraft(
                answer="The company has five interview rounds.",
                answer_type="evidence_based",
                source_ids=["S9"],
            ),
            career.CareerChatDraft(
                answer="The official site describes the interview process.",
                answer_type="evidence_based",
                source_ids=["S1"],
            ),
        ]
        with (
            patch.object(career, "_career_settings", return_value=settings),
            patch.object(career, "_collect_chat_sources", return_value=([source], [], 0)),
            patch.object(career, "_invoke_structured", side_effect=drafts),
        ):
            with self.assertRaisesRegex(career.CareerError, "invalid source reference"):
                career.generate_career_chat(context, "How many rounds are there?")
            with self.assertRaisesRegex(career.CareerError, "unsupported factual answer"):
                career.generate_career_chat(context, "How does the interview work?")

    def test_serp_search_preserves_result_date_and_discards_unsafe_urls(self) -> None:
        class FakeClient:
            def __init__(self, **kwargs):
                self.api_key = kwargs["api_key"]

            def search(self, params):
                assert self.api_key == "test-key"
                assert params["engine"] == "google"
                return SimpleNamespace(as_dict=lambda: {
                    "organic_results": [
                        {
                            "title": "Interview experience",
                            "link": "https://www.geeksforgeeks.org/interview",
                            "snippet": "Role-specific candidate report.",
                            "date": "2 weeks ago",
                        },
                        {
                            "title": "Unsafe result",
                            "link": "javascript:alert(1)",
                            "snippet": "Not accepted.",
                        },
                    ]
                })

        with patch.dict(sys.modules, {"serpapi": SimpleNamespace(Client=FakeClient)}):
            results = career._serp_search("Acme interview experience", "test-key")

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["published_date"], "2 weeks ago")
        self.assertEqual(results[0]["url"], "https://www.geeksforgeeks.org/interview")

    def test_serp_search_provider_errors_are_not_reported_as_empty_success(self) -> None:
        class FakeClient:
            def __init__(self, **kwargs):
                self.api_key = kwargs["api_key"]

            def search(self, params):
                assert self.api_key == "test-key"
                assert params["engine"] == "google"
                return SimpleNamespace(as_dict=lambda: {"error": "temporarily unavailable"})

        with patch.dict(sys.modules, {"serpapi": SimpleNamespace(Client=FakeClient)}):
            with self.assertRaisesRegex(career.CareerError, "returned an error") as caught:
                career._serp_search("Acme interview experience", "test-key")

        self.assertEqual(caught.exception.status_code, 503)

    def test_serp_search_no_results_is_not_treated_as_provider_failure(self) -> None:
        class FakeClient:
            def __init__(self, **kwargs):
                self.api_key = kwargs["api_key"]

            def search(self, params):
                assert self.api_key == "test-key"
                assert params["engine"] == "google"
                return SimpleNamespace(as_dict=lambda: {
                    "error": "Google hasn't returned any results for this query."
                })

        with patch.dict(sys.modules, {"serpapi": SimpleNamespace(Client=FakeClient)}):
            results = career._serp_search("Acme interview experience", "test-key")

        self.assertEqual(results, [])

    def test_serp_search_rejected_credentials_have_actionable_safe_error(self) -> None:
        class FakeClient:
            def __init__(self, **kwargs):
                self.api_key = kwargs["api_key"]

            def search(self, params):
                assert self.api_key == "private-test-key"
                assert params["engine"] == "google"
                return SimpleNamespace(as_dict=lambda: {"error": "Invalid API key: private-test-key"})

        with patch.dict(sys.modules, {"serpapi": SimpleNamespace(Client=FakeClient)}):
            with self.assertRaisesRegex(career.CareerConfigError, "CAREER_SERPAPI_API_KEY") as caught:
                career._serp_search("Acme interview experience", "private-test-key")

        self.assertNotIn("private-test-key", str(caught.exception))

    def test_search_provider_failure_falls_back_to_available_evidence(self) -> None:
        context = replace(make_context(), evidence=())
        settings = {"serpapi_api_key": "career-search-only", "search_budget": 3, "cache_ttl": 60}
        with patch.object(
            career,
            "_serp_search",
            side_effect=career.CareerError("Career search returned an error.", 503),
        ) as search:
            sources, warnings, searches_used = career._collect_research("exam-pattern", context, settings)

        self.assertEqual(sources, [])
        self.assertEqual(searches_used, 0)
        self.assertEqual(search.call_count, 1)
        self.assertTrue(any("continuing with cached and verification evidence" in item for item in warnings))

    def test_llm_failures_log_only_safe_diagnostics(self) -> None:
        settings = {"provider": "gemini"}
        with patch.object(career, "_make_llm", side_effect=RuntimeError("private-api-token")):
            with self.assertLogs("touchstone.career", level="WARNING") as captured:
                with self.assertRaisesRegex(career.CareerError, "Check backend logs"):
                    career._invoke_structured(
                        settings,
                        career.CompanyInsightsDraft,
                        "prompt",
                        {},
                    )

        self.assertIn("provider=gemini", captured.output[0])
        self.assertIn("exception=RuntimeError", captured.output[0])
        self.assertNotIn("private-api-token", captured.output[0])

    def test_llm_retries_once_after_transient_provider_unavailability(self) -> None:
        class FlakyStructuredLLM:
            def __init__(self):
                self.calls = 0

            def with_structured_output(self, schema, **options):
                self.schema = schema
                return self

            def invoke(self, messages):
                self.calls += 1
                if self.calls == 1:
                    raise career.CareerError("temporary provider error", 503)
                return self.schema()

        llm = FlakyStructuredLLM()
        with (
            patch.object(career, "_make_llm", return_value=llm),
            patch.object(career.time, "sleep") as sleep,
        ):
            result = career._invoke_structured(
                {"provider": "gemini"},
                career.CompanyInsightsDraft,
                "prompt",
                {},
            )

        self.assertIsInstance(result, career.CompanyInsightsDraft)
        self.assertEqual(llm.calls, 2)
        sleep.assert_called_once_with(1)

    def test_persistent_provider_503_returns_actionable_temporary_error(self) -> None:
        class UnavailableLLM:
            def with_structured_output(self, schema, **options):
                return self

            def invoke(self, messages):
                raise career.CareerError("provider unavailable", 503)

        with (
            patch.object(career, "_make_llm", return_value=UnavailableLLM()),
            patch.object(career.time, "sleep"),
        ):
            with self.assertRaisesRegex(career.CareerError, "temporarily unavailable") as caught:
                career._invoke_structured(
                    {"provider": "gemini"},
                    career.CompanyInsightsDraft,
                    "prompt",
                    {},
                )

        self.assertEqual(caught.exception.status_code, 503)

    def test_missing_gemini_model_returns_actionable_configuration_error(self) -> None:
        class GoogleModelNotFoundError(Exception):
            pass

        with patch.object(career, "_make_llm", side_effect=GoogleModelNotFoundError("missing")):
            with self.assertRaisesRegex(career.CareerConfigError, "CAREER_LLM_MODEL"):
                career._invoke_structured(
                    {"provider": "gemini"},
                    career.CompanyInsightsDraft,
                    "prompt",
                    {},
                )

    def test_google_invalid_request_exposes_schema_guidance_and_http_status(self) -> None:
        class GoogleInvalidRequestError(Exception):
            code = 400

        with patch.object(career, "_make_llm", side_effect=GoogleInvalidRequestError("invalid")):
            with self.assertLogs("touchstone.career", level="WARNING") as captured:
                with self.assertRaisesRegex(career.CareerError, "response schema"):
                    career._invoke_structured(
                        {"provider": "gemini"},
                        career.CompanyInsightsDraft,
                        "prompt",
                        {},
                    )

        self.assertIn("status=400", captured.output[0])

    def test_search_budget_caps_company_research_at_three_calls(self) -> None:
        context = replace(make_context(), evidence=())
        settings = {
            "serpapi_api_key": "career-search-only",
            "search_budget": 3,
            "cache_ttl": 60,
        }
        with patch.object(career, "_serp_search", return_value=[]) as search:
            _, warnings, calls = career._collect_research("company-insights", context, settings)

        self.assertEqual(calls, 3)
        self.assertEqual(search.call_count, 3)
        self.assertTrue(all("returned no results" in warning for warning in warnings))

    def test_company_research_is_shared_with_exam_pattern(self) -> None:
        context = replace(make_context(), evidence=())
        settings = {
            "serpapi_api_key": "career-search-only",
            "search_budget": 3,
            "cache_ttl": 60,
        }
        result = [{
            "title": "Acme Robotics Software Engineer Intern recruitment assessment and interview",
            "url": "https://careers.example.org/acme",
            "snippet": "Acme Robotics software engineer intern recruitment assessment and interview process.",
        }]
        with patch.object(career, "_serp_search", return_value=result) as search:
            career._collect_research("company-insights", context, settings)
            _, _, exam_calls = career._collect_research("exam-pattern", context, settings)

        self.assertEqual(search.call_count, 3)
        self.assertEqual(exam_calls, 0)

    def test_role_specific_queries_normalize_legal_company_names(self) -> None:
        context = replace(
            make_context(),
            company_name="Razorpay Software Private Limited",
            job_role="Software Engineering Intern",
            hiring_program="Campus Hiring",
            hiring_year="2026",
            job_location="Bengaluru",
            evidence=(),
        )

        exam_queries = career._exam_queries(context, [])
        interview_queries = career._interview_queries(context, [])

        self.assertTrue(all("Razorpay" in query for query in exam_queries + interview_queries))
        self.assertTrue(any('"Software Engineer Intern"' in query for query in exam_queries + interview_queries))
        self.assertTrue(any("SDE Intern" in query for query in interview_queries))
        self.assertTrue(any("Campus Hiring" in query and "2026" in query for query in exam_queries))
        self.assertTrue(any("site:geeksforgeeks.org" in query for query in interview_queries))
        self.assertTrue(any("site:glassdoor.co.in" in query for query in interview_queries))

    def test_generic_company_evidence_does_not_suppress_role_specific_exam_search(self) -> None:
        context = make_context()
        generic_company_evidence = [{
            "title": "Acme Robotics software internship interview experience",
            "url": "https://acme.example/careers",
            "snippet": "Candidate interview experience for software internships across multiple teams.",
        }]

        queries = career._exam_queries(context, generic_company_evidence)

        self.assertTrue(queries)
        self.assertTrue(any("Software Engineer Intern" in query for query in queries))

    def test_exam_research_is_shared_with_interview_question_search(self) -> None:
        context = replace(make_context(), evidence=())
        settings = {
            "serpapi_api_key": "career-search-only",
            "search_budget": 3,
            "cache_ttl": 60,
        }
        result = [{
            "title": "Acme Robotics Software Engineer Intern interview experience",
            "url": "https://www.geeksforgeeks.org/acme-interview-experience",
            "snippet": "Candidate interview experience for Acme Robotics Software Engineer Intern.",
        }]
        with patch.object(career, "_serp_search", return_value=result) as search:
            career._collect_research("exam-pattern", context, settings)
            _, _, question_calls = career._collect_research("interview-questions", context, settings)

        self.assertEqual(search.call_count, 3)
        self.assertEqual(question_calls, 0)

    def test_cached_search_results_are_reused_without_a_search_api_key(self) -> None:
        context = replace(make_context(), evidence=())
        queries = career._exam_queries(context, [])
        cached_result = [{
            "title": "Acme Robotics role-specific exam pattern",
            "url": "https://www.geeksforgeeks.org/acme-assessment",
            "snippet": "Software Engineer Intern online assessment and exam pattern.",
        }]
        for query in queries[:3]:
            career._cache_put(
                career._SEARCH_CACHE,
                career._fingerprint(query.strip().casefold()),
                cached_result,
                60,
            )
        settings = {"serpapi_api_key": "", "search_budget": 3, "cache_ttl": 60}

        with patch.object(career, "_serp_search") as search:
            sources, _, calls = career._collect_research("exam-pattern", context, settings)

        self.assertEqual(calls, 0)
        search.assert_not_called()
        self.assertTrue(sources)

    def test_invalid_source_ids_are_rejected(self) -> None:
        fact = career.CareerFactDraft(
            section="Company overview",
            title="Company overview",
            detail="An unsupported statement.",
            reliability="officially_confirmed",
            source_ids=["S999"],
        )
        with self.assertRaisesRegex(career.CareerError, "invalid source reference"):
            career._validate_source_ids(fact, {}, allow_guidance=False)

    def test_gemini_schemas_omit_nested_array_and_string_bounds(self) -> None:
        for schema_type in (
            career.CompanyInsightsDraft,
            career.ExamPatternDraft,
            career.InterviewQuestionsDraft,
        ):
            schema = json.dumps(schema_type.model_json_schema())
            for constraint in ("maxItems", "minItems", "maxLength", "minLength"):
                self.assertNotIn(constraint, schema)

    def test_excessive_source_references_are_rejected_after_generation(self) -> None:
        fact = career.CareerFactDraft(
            section="Company overview",
            title="Company overview",
            detail="The company information is supported.",
            reliability="officially_confirmed",
            source_ids=[f"S{index}" for index in range(1, 10)],
        )
        source_map = {
            f"S{index}": {"reliability": "official"}
            for index in range(1, 10)
        }

        with self.assertRaisesRegex(career.CareerError, "too many source references"):
            career._validate_source_ids(fact, source_map, allow_guidance=False)

    def test_source_urls_in_generated_titles_are_rejected(self) -> None:
        fact = career.CareerFactDraft(
            section="Company overview",
            title="https://unverified.example",
            detail="An unsupported statement.",
            reliability="officially_confirmed",
            source_ids=["S1"],
        )
        with self.assertRaisesRegex(career.CareerError, "unverified source link"):
            career._validate_source_ids(fact, {"S1": {"url": "https://acme.example"}}, allow_guidance=False)

    def test_company_insights_cites_only_backend_supplied_sources(self) -> None:
        context = make_context()
        settings = {"search_budget": 0, "cache_ttl": 60, "serpapi_api_key": ""}
        draft = career.CompanyInsightsDraft(facts=[career.CareerFactDraft(
            section="Company overview",
            title="Official careers information",
            detail="The company lists an internship opportunity.",
            reliability="officially_confirmed",
            source_ids=["S1"],
        )])
        with patch.object(career, "_invoke_structured", return_value=draft):
            result = career._generate_uncached("company-insights", context, settings)

        self.assertEqual(result["status"], "available")
        self.assertEqual(result["sources"][0]["url"], "https://acme.example/careers")
        self.assertEqual(result["content"]["facts"][0]["source_ids"], ["S1"])

    def test_company_insights_rejects_too_many_facts(self) -> None:
        context = make_context()
        settings = {"search_budget": 0, "cache_ttl": 60, "serpapi_api_key": ""}
        fact = career.CareerFactDraft(
            section="Company overview",
            title="Company overview",
            detail="The company information is supported.",
            reliability="officially_confirmed",
            source_ids=["S1"],
        )
        draft = career.CompanyInsightsDraft(facts=[fact] * 31)
        with patch.object(career, "_invoke_structured", return_value=draft):
            with self.assertRaisesRegex(career.CareerError, "too many facts"):
                career._generate_uncached("company-insights", context, settings)

    def test_exam_pattern_without_company_evidence_is_labeled_as_guidance(self) -> None:
        context = replace(make_context(), evidence=())
        settings = {"search_budget": 0, "cache_ttl": 60, "serpapi_api_key": ""}
        draft = career.ExamPatternDraft(
            company_name=context.company_name,
            job_role=context.job_role,
            reliability_status="insufficient_evidence",
            suggested_preparation=["Review programming fundamentals and data structures."]
        )
        with patch.object(career, "_invoke_structured", return_value=draft):
            result = career._generate_uncached("exam-pattern", context, settings)

        self.assertEqual(result["status"], "available")
        self.assertEqual(result["sources"], [])
        self.assertEqual(
            result["content"]["guidance_banner"],
            "Suggested Preparation Pattern – AI-generated guidance. The company's actual recruitment process has not been confirmed.",
        )

    def test_exam_pattern_uses_guidance_after_transient_search_failure(self) -> None:
        context = replace(make_context(), evidence=())
        settings = {"search_budget": 3, "cache_ttl": 60, "serpapi_api_key": "career-search-only"}
        draft = career.ExamPatternDraft(
            company_name=context.company_name,
            job_role=context.job_role,
            reliability_status="insufficient_evidence",
            suggested_preparation=["Review role-relevant fundamentals."],
        )
        with patch.object(
            career,
            "_serp_search",
            side_effect=career.CareerError("Career search returned an error.", 503),
        ), patch.object(career, "_invoke_structured", return_value=draft):
            result = career._generate_uncached("exam-pattern", context, settings)

        self.assertEqual(result["status"], "available")
        self.assertTrue(any("search is unavailable" in item for item in result["warnings"]))
        self.assertEqual(result["sources"], [])

    def test_exam_pattern_returns_structured_candidate_reported_rounds(self) -> None:
        context = replace(make_context(), evidence=({
            "title": "Acme Robotics internship interview experience",
            "url": "https://www.geeksforgeeks.org/acme-intern-interview",
            "snippet": "Acme Robotics Software Engineer Intern online assessment and interview.",
        },))
        settings = {"search_budget": 0, "cache_ttl": 60, "serpapi_api_key": ""}
        draft = career.ExamPatternDraft(
            company_name=context.company_name,
            job_role=context.job_role,
            reliability_status="candidate_reported",
            total_rounds=2,
            total_questions=20,
            summary_source_ids=["S1"],
            selection_rounds=[career.ExamRoundDraft(
                round_number=1,
                round_name="Online assessment",
                description="A timed assessment with coding and aptitude sections.",
                duration_minutes=90,
                question_count=20,
                topics=["Data structures", "Aptitude"],
                source_ids=["S1"],
            )],
            assessment_sections=[career.AssessmentSectionDraft(
                section_name="Coding",
                question_count=2,
                duration_minutes=60,
                topics=["Arrays", "Graphs"],
                source_ids=["S1"],
            )],
            syllabus_topics=[career.SyllabusTopicDraft(
                category="Coding",
                topic="Data structures",
                source_ids=["S1"],
            )],
        )
        with patch.object(career, "_invoke_structured", return_value=draft):
            result = career._generate_uncached("exam-pattern", context, settings)

        self.assertEqual(result["content"]["reliability_status"], "candidate_reported")
        self.assertEqual(result["content"]["selection_rounds"][0]["round_name"], "Online assessment")
        self.assertEqual(result["content"]["assessment_sections"][0]["question_count"], 2)
        self.assertEqual(result["content"]["syllabus_topics"][0]["topic"], "Data structures")
        self.assertEqual(result["sources"][0]["reliability"], "candidate_reported")

    def test_exam_pattern_rejects_uncited_summary_statistics(self) -> None:
        draft = career.ExamPatternDraft(
            company_name="Acme Robotics",
            job_role="Software Engineer Intern",
            reliability_status="candidate_reported",
            total_rounds=3,
        )
        with self.assertRaisesRegex(career.CareerError, "unsupported factual claim"):
            career._validate_exam_pattern(draft, {})

    def test_interview_questions_deduplicate_and_bound_report_counts_to_sources(self) -> None:
        context = replace(make_context(), evidence=(
            {
                "title": "Acme Robotics interview experience",
                "url": "https://www.geeksforgeeks.org/acme-report-one",
                "snippet": "Candidate report about the software internship interview.",
            },
            {
                "title": "Acme Robotics interview experience round 2",
                "url": "https://www.glassdoor.co.in/acme-report-two",
                "snippet": "Another report about the software internship interview.",
            },
        ))
        source_map = {
            source["id"]: source
            for source in career._merge_sources(context, [])
        }
        question = "How would you find a pair of numbers that sum to a target?"
        draft = career.InterviewQuestionsDraft(
            reliability_status="candidate_reported",
            reported_questions=[
                career.InterviewQuestionDraft(
                    question=question,
                    category="coding",
                    suggested_answer="Use a hash map to look up each value's complement.",
                    solution_approach="Scan once while storing prior values; expected O(n) time and O(n) space.",
                    source_ids=["S1"],
                    observed_report_count=40,
                ),
                career.InterviewQuestionDraft(
                    question=question,
                    category="coding",
                    suggested_answer="Track complements in a hash map.",
                    source_ids=["S2"],
                    observed_report_count=1,
                ),
            ],
        )

        content, used_ids = career._validate_interview_questions(draft, source_map)

        self.assertEqual(len(content["reported_questions"]), 1)
        self.assertEqual(content["reported_questions"][0]["observed_report_count"], 2)
        self.assertEqual(content["reported_questions"][0]["question_origin"], "repeatedly_reported")
        self.assertEqual(content["total_independent_reports"], 2)
        self.assertEqual(used_ids, {"S1", "S2"})

    def test_interview_module_returns_cited_questions_and_separate_practice(self) -> None:
        context = replace(make_context(), evidence=({
            "title": "Acme Robotics Software Engineer Intern interview experience",
            "url": "https://www.geeksforgeeks.org/acme-interview-report",
            "snippet": "Candidate report about the Acme Robotics Software Engineer Intern interview.",
        },))
        settings = {"search_budget": 0, "cache_ttl": 60, "serpapi_api_key": ""}
        draft = career.InterviewQuestionsDraft(
            reliability_status="candidate_reported",
            reported_questions=[career.InterviewQuestionDraft(
                question="How would you reverse a linked list?",
                category="coding",
                suggested_answer="Reverse the links iteratively while tracking the previous node.",
                solution_approach="Use three pointers; O(n) time and O(1) extra space.",
                source_ids=["S1"],
            )],
            generated_practice_questions=[career.InterviewQuestionDraft(
                question="Describe a project trade-off you made.",
                category="project_resume",
                suggested_answer="Explain the context, options, decision and outcome.",
            )],
        )
        with patch.object(career, "_invoke_structured", return_value=draft) as invoke:
            result = career._generate_uncached("interview-questions", context, settings)

        self.assertEqual(invoke.call_count, 1)
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["content"]["reported_questions"][0]["source_ids"], ["S1"])
        self.assertEqual(result["content"]["generated_practice_questions"][0]["question_origin"], "ai_generated_practice")
        self.assertEqual(result["sources"][0]["reliability"], "candidate_reported")

    def test_module_results_are_cached_without_crossing_context_keys(self) -> None:
        context = make_context()
        env = {
            "CAREER_LLM_PROVIDER": "gemini",
            "CAREER_LLM_MODEL": "test-model",
            "CAREER_GEMINI_API_KEY": "test-career-key",
            "CAREER_SERPAPI_API_KEY": "",
            "CAREER_SEARCH_BUDGET": "0",
            "CAREER_CACHE_TTL_SECONDS": "60",
        }
        result = {
            "module": "company-insights",
            "company_name": context.company_name,
            "job_role": context.job_role,
            "cached": False,
            "cache_status": "miss",
        }
        with patch.dict(os.environ, env, clear=False):
            with patch.object(career, "_generate_uncached", return_value=result) as generate:
                first = career.generate_career_module("company-insights", context)
                second = career.generate_career_module("company-insights", context)

        self.assertEqual(generate.call_count, 1)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(second["cache_status"], "hit")

    def test_module_cache_is_separated_by_configured_model(self) -> None:
        context = make_context()
        env = {
            "CAREER_LLM_PROVIDER": "gemini",
            "CAREER_GEMINI_API_KEY": "test-career-key",
            "CAREER_SERPAPI_API_KEY": "",
            "CAREER_SEARCH_BUDGET": "0",
            "CAREER_CACHE_TTL_SECONDS": "60",
        }
        result = {"module": "company-insights", "cached": False}
        with patch.dict(os.environ, {**env, "CAREER_LLM_MODEL": "model-one"}, clear=False):
            with patch.object(career, "_generate_uncached", return_value=result) as generate:
                career.generate_career_module("company-insights", context)
                with patch.dict(os.environ, {"CAREER_LLM_MODEL": "model-two"}, clear=False):
                    second = career.generate_career_module("company-insights", context)

        self.assertEqual(generate.call_count, 2)
        self.assertFalse(second["cached"])


if __name__ == "__main__":
    unittest.main()
