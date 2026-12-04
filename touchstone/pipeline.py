"""Touchstone multi-agent pipeline.

    Offer text
       │
       ▼
  1. Claim Extractor   (LLM, structured output, no search)
       │
  2. Deterministic checks (fee / pressure regex)         ← no LLM, no API
       │
  3. Investigator agent  (tool-calling: web, news, maps, YouTube, Google Jobs, domain compare)
       │
  4. Domain check vs official site the Investigator found ← deterministic
       │
  5. Skeptic agent       (tool-calling: hunts for proof the offer is LEGIT)
       │
  6. Verdict agent       (structured output) + guardrails
       │
       ▼
  Verdict, claim-by-claim evidence ledger, verification email, next steps

`investigate()` is a generator that yields UI events, so the web server (or the
CLI) can show every tool call live.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Iterator
from urllib.parse import urlsplit

from langchain.agents import create_agent

from . import prompts
from .llm import get_llm, structured
from .schemas import ClaimCheck, ExtractedClaims, Verdict
from .safe_browsing import safe_browsing
from .serp_client import CachedBudgetClient
from .tools import build_skeptic_tools, build_tools, domain_report, scan_text_flags
from .website import compare_website_affiliation, registrable_domain, validate_public_url

Event = dict[str, Any]


def _text(content: Any) -> str:
    """LLM message content can be a str or a list of parts (Gemini)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, str):
                out.append(part)
            elif isinstance(part, dict) and part.get("type") == "text":
                out.append(part.get("text", ""))
        return "\n".join(out)
    return str(content or "")


def _run_agent(agent, user_msg: str, agent_name: str, recursion_limit: int,
               sink: dict) -> Iterator[Event]:
    """Stream one tool-calling agent, yielding tool calls/results as UI events.
    The agent's final text lands in sink['text']; raw tool outputs in sink['tool_outputs']."""
    sink.setdefault("tool_outputs", [])
    sink["text"] = ""
    for attempt in range(2):
        try:
            for chunk in agent.stream(
                {"messages": [{"role": "user", "content": user_msg}]},
                config={"recursion_limit": recursion_limit},
                stream_mode="updates",
            ):
                for _node, update in chunk.items():
                    if not isinstance(update, dict):
                        continue
                    for msg in update.get("messages") or []:
                        msg_type = getattr(msg, "type", "")
                        tool_calls = getattr(msg, "tool_calls", None) or []
                        if msg_type == "ai" and tool_calls:
                            sink.setdefault("tool_calls", []).extend(tool_calls)
                            for tc in tool_calls:
                                yield {"type": "tool_call", "agent": agent_name,
                                       "tool": tc.get("name"), "args": tc.get("args", {})}
                        elif msg_type == "tool":
                            content = _text(msg.content)
                            sink["tool_outputs"].append(f"[{msg.name}] {content[:1500]}")
                            yield {"type": "tool_result", "agent": agent_name,
                                   "tool": msg.name, "preview": content[:300]}
                        elif msg_type == "ai":
                            text = _text(msg.content).strip()
                            if text:
                                sink["text"] = text
            break
        except Exception as exc:  # rate limits, recursion limit, provider hiccups
            if attempt == 0 and "tool_use_failed" in str(exc):
                # Free models sometimes emit a malformed tool call. Retry once; searches
                # already made come back from the cache at no cost.
                yield {"type": "warning", "agent": agent_name,
                       "message": f"{agent_name} sent a malformed tool call, retrying once…"}
                continue
            yield {"type": "warning", "agent": agent_name,
                   "message": f"{agent_name} stopped early: {type(exc).__name__}: {str(exc)[:200]}"}
            break
    if not sink["text"]:
        # Fall back to raw tool outputs so the Verdict agent still has evidence.
        sink["text"] = "RAW SEARCH OUTPUTS (agent did not finish):\n" + "\n".join(
            sink["tool_outputs"])[:12000]
    yield {"type": "agent_done", "agent": agent_name, "text": sink["text"]}


def _field_value(text: str, field: str) -> str | None:
    match = re.search(rf"(?im)^\s*{re.escape(field)}\s*:\s*(.*?)\s*$", text)
    if not match:
        return None
    value = match.group(1).strip().strip("<>()[]")
    return None if value.lower() in {"unknown", "none", "n/a"} else value


def _source_urls(text: str) -> list[str]:
    urls: list[str] = []
    for raw_url in re.findall(r"https?://[^\s<>'\"`]+", text, re.I):
        candidate = raw_url.rstrip(".,;:!?)]}")
        validation = validate_public_url(candidate)
        if validation["url_validation_status"] == "VALID" and validation["normalized_url"]:
            urls.append(validation["normalized_url"])
    return list(dict.fromkeys(urls))


def _source_domain(url: str) -> str | None:
    hostname = urlsplit(url).hostname
    return registrable_domain(hostname) if hostname else None


def _is_current_threat(website: dict | None) -> bool:
    if not website or website.get("security_status") != "THREAT_DETECTED":
        return False
    try:
        checked_at = datetime.fromisoformat(website["security_checked_at"])
        cache_expiry = datetime.fromisoformat(website["security_cache_expiry"])
    except (KeyError, TypeError, ValueError):
        return False
    now = datetime.now(timezone.utc)
    if checked_at.tzinfo is None:
        checked_at = checked_at.replace(tzinfo=timezone.utc)
    if cache_expiry.tzinfo is None:
        cache_expiry = cache_expiry.replace(tzinfo=timezone.utc)
    age = (now - checked_at).total_seconds()
    return 0 <= age <= 30 * 60 and cache_expiry > now


def _remove_threat_domain_links(verdict: Verdict, website: dict | None) -> None:
    if not _is_current_threat(website):
        return
    blocked_domain = website.get("submitted_domain")
    if not blocked_domain:
        return
    if verdict.official_website and _source_domain(verdict.official_website) == blocked_domain:
        verdict.official_website = None
    for check in verdict.claim_checks:
        check.sources = [
            source for source in check.sources
            if not source.startswith(("http://", "https://"))
            or _source_domain(source) != blocked_domain
        ]


def _build_website_verification(
    submitted_url: str | None,
    security_check: dict,
    investigator: dict,
) -> dict:
    tool_outputs = investigator.get("tool_outputs") or []
    raw_tool_text = "\n".join(str(output) for output in tool_outputs)
    urls = _source_urls(raw_tool_text)
    source_domains = {_source_domain(url) for url in urls}
    source_domains.discard(None)

    text = investigator.get("text") or ""
    domain_candidates: list[str] = []
    for field in ("OFFICIAL_WEBSITE", "OFFICIAL_DOMAINS"):
        value = _field_value(text, field)
        if value:
            domain_candidates.extend(_source_urls(value))
            domain_candidates.extend(re.split(r"[,;|\s]+", value))
    for call in investigator.get("tool_calls") or []:
        if call.get("name") == "compare_domains":
            value = call.get("args", {}).get("official_website")
            if isinstance(value, str):
                domain_candidates.extend(_source_urls(value))
                domain_candidates.append(value)

    official_domain_set: set[str] = set()
    for candidate in domain_candidates:
        if not isinstance(candidate, str):
            continue
        candidate = candidate.strip().rstrip(".,;)")
        domain = (
            _source_domain(candidate)
            if candidate.startswith(("http://", "https://"))
            else registrable_domain(candidate)
        )
        if domain and domain in source_domains:
            official_domain_set.add(domain)
    official_domains = sorted(official_domain_set)

    platform_value = _field_value(text, "OFFICIAL_PLATFORM_URL")
    platform_domain = None
    if platform_value:
        platform_url = _source_urls(platform_value)
        if platform_url:
            candidate_domain = _source_domain(platform_url[0])
            relation_source = _field_value(text, "PLATFORM_RELATION_SOURCE")
            relation_urls = _source_urls(relation_source or "")
            relation_domains = {_source_domain(url) for url in relation_urls}
            if (
                candidate_domain in source_domains
                and relation_domains.intersection(official_domains)
            ):
                platform_domain = candidate_domain

    affiliation = compare_website_affiliation(
        submitted_url,
        official_domains,
        [platform_domain] if platform_domain else [],
    )
    if security_check.get("security_status") == "THREAT_DETECTED":
        urls = [
            url for url in urls
            if _source_domain(url) != affiliation["submitted_domain"]
        ]

    listing_status = "NOT_CHECKED"
    listing_evidence = _field_value(text, "LISTING_EVIDENCE")
    listing_claim = (_field_value(text, "LISTING_VERIFICATION_STATUS") or "").upper()
    job_outputs = "\n".join(
        str(output) for output in tool_outputs
        if "[google_jobs_search]" in str(output)
    )
    job_urls = set(_source_urls(job_outputs))
    cited_job_urls = set(_source_urls(listing_evidence or ""))
    allowed_listing_domains = set(official_domains)
    if platform_domain:
        allowed_listing_domains.add(platform_domain)
    submitted_domain = security_check.get("registrable_domain")
    if submitted_domain:
        allowed_listing_domains.add(submitted_domain)
    cited_listing_domains = {
        _source_domain(url) for url in job_urls.intersection(cited_job_urls)
    }
    if (
        submitted_url
        and listing_claim in {"CONFIRMED", "LISTING_CONFIRMED"}
        and cited_listing_domains.intersection(allowed_listing_domains)
    ):
        listing_status = "CONFIRMED"
    elif (
        submitted_url
        and
        listing_claim in {"NOT_FOUND", "LISTING_NOT_FOUND"}
        and "No public Google Jobs listings found" in job_outputs
    ):
        listing_status = "NOT_FOUND"
    elif listing_claim or job_outputs:
        listing_status = "INCONCLUSIVE"

    def sourced_evidence(field: str) -> list[str]:
        value = _field_value(text, field)
        if not value:
            return []
        cited_urls = set(_source_urls(value))
        if not cited_urls.intersection(urls):
            return []
        return [value]

    supporting = sourced_evidence("WEBSITE_SUPPORTING_EVIDENCE")
    contradictory = sourced_evidence("WEBSITE_CONTRADICTORY_EVIDENCE")
    limitations = list(security_check.get("limitations") or [])
    if submitted_url and listing_status in {"NOT_CHECKED", "INCONCLUSIVE"}:
        limitations.append(
            "The submitted listing could not be independently confirmed from the available sourced search results."
        )
    if listing_status == "NOT_FOUND":
        limitations.append(
            "No matching public Google Jobs listing was found; this alone is not evidence that the offer is fraudulent."
        )
    if affiliation["affiliation_status"] == "THIRD_PARTY_PLATFORM_UNVERIFIED":
        limitations.append(
            "The submitted URL uses a known recruitment platform, but an official company link to it was not verified."
        )
    if security_check.get("security_status") == "THREAT_DETECTED":
        limitations.append(
            "A Safe Browsing warning concerns the submitted website and does not by itself establish that the recruitment offer is fraudulent."
        )

    return {
        "submitted_url": security_check.get("submitted_url"),
        "submitted_domain": affiliation["submitted_domain"],
        "url_validation_status": security_check.get("url_validation_status"),
        "security_status": security_check.get("security_status"),
        "security_provider": security_check.get("security_provider"),
        "security_checked_at": security_check.get("security_checked_at"),
        "security_cache_expiry": security_check.get("security_cache_expiry"),
        "security_cache_hit": bool(security_check.get("cache_hit")),
        "safe_browsing_api_requests": int(security_check.get("api_request_count") or 0),
        "threat_types": security_check.get("threat_types") or [],
        "warning_attribution": (
            "Advisory provided by Google."
            if security_check.get("security_status") == "THREAT_DETECTED"
            else None
        ),
        "affiliation_status": affiliation["affiliation_status"],
        "official_domains": official_domains,
        "lookalike_indicators": affiliation["lookalike_indicators"],
        "listing_verification_status": listing_status,
        "listing_evidence": listing_evidence if listing_status == "CONFIRMED" else None,
        "supporting_evidence": supporting,
        "contradictory_evidence": contradictory,
        "source_references": urls[:12],
        "limitations": list(dict.fromkeys(limitations)),
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _fallback_verdict(claims: ExtractedClaims, flags: dict, domain: dict) -> Verdict:
    red = []
    if flags["money_requested"]:
        red.append("The message asks the candidate to pay money: " + ", ".join(flags["money_requested"]))
    if domain["status"] in {"FREE_EMAIL_PROVIDER", "LOOKALIKE", "DIFFERENT"}:
        red.append(domain["detail"])
    if flags["pressure_tactics"]:
        red.append("Pressure tactics: " + ", ".join(flags["pressure_tactics"]))
    if flags.get("off_platform"):
        red.append("Moves recruitment into a WhatsApp or Telegram group: " + ", ".join(flags["off_platform"]))
    hard = bool(flags["money_requested"]) or domain["status"] in {"FREE_EMAIL_PROVIDER", "LOOKALIKE", "DIFFERENT"}
    green = []
    if domain["status"] == "MATCH":
        green.append(domain["detail"])
    risk = min(100, 30 + 25 * len(red))
    if len(red) >= 2 and hard:
        verdict = "LIKELY_SCAM"
    elif red:
        verdict = "SUSPICIOUS"
    elif green:
        verdict, risk = "LIKELY_LEGIT", 25
    else:
        verdict = "NOT_ENOUGH_EVIDENCE"
    return Verdict(
        verdict=verdict, risk_score=risk,
        one_line_summary="Verdict built from deterministic checks only (the AI judge was unavailable).",
        claim_checks=[ClaimCheck(claim=c, status="UNVERIFIED", evidence="Not assessed.")
                      for c in claims.checkable_claims],
        red_flags=red, green_flags=green,
        verification_email="Hello, I received an offer that claims to be from your company. "
                           "Could you please confirm whether it is genuine? I have attached it. Thank you.",
        next_steps=["Do not pay any money.", "Verify through the company's official careers page."],
    )


_RULE_SIGNALS = {
    "off_platform": ("a WhatsApp/Telegram group invite", "Moves recruitment into a WhatsApp or Telegram group"),
    "pressure_tactics": ("deadline pressure", "Pressure to act fast"),
    "vague_pay": ("vague pay", "Vague pay"),
    "generic_greeting": ("a generic greeting", "Generic greeting, not addressed to you by name"),
}


def _apply_guardrails(v: Verdict, flags: dict, domain: dict,
                      website_verification: dict | None = None) -> tuple[Verdict, list[str]]:
    """Deterministic safety net so the LLM can't wave through obvious scams."""
    notes = []
    hard_red = bool(flags["money_requested"]) and domain["status"] in {
        "FREE_EMAIL_PROVIDER", "LOOKALIKE", "DIFFERENT"}
    if hard_red and v.verdict in {"LIKELY_LEGIT", "NOT_ENOUGH_EVIDENCE"}:
        notes.append("Guardrail: money requested + non-official email domain -> raised to SUSPICIOUS.")
        v.verdict = "SUSPICIOUS"

    # A company that exists is not proof that this offer is genuine. Moving recruitment into a
    # WhatsApp/Telegram group, or several pressure signals from an unverified sender, is how
    # "pay later" internship funnels start, so it can never be rated legit.
    signals = [(short, f"{label}: {', '.join(flags[key])}")
               for key, (short, label) in _RULE_SIGNALS.items() if flags.get(key)]
    soft = sum(1 for key in ("pressure_tactics", "vague_pay", "generic_greeting") if flags.get(key))
    funnel = bool(flags.get("off_platform")) or (soft >= 2 and domain["status"] != "MATCH")
    if funnel and v.verdict in {"LIKELY_LEGIT", "NOT_ENOUGH_EVIDENCE"}:
        shorts = ", ".join(short for short, _ in signals)
        notes.append(f"Guardrail: {shorts} -> {v.verdict} raised to SUSPICIOUS.")
        v.verdict = "SUSPICIOUS"
        v.one_line_summary = (
            f"The company may exist, but this message follows a pattern often used before fees are asked for: "
            f"{shorts}. Verify it through the company's official website or email before you join any group, "
            "share documents or pay anything.")
        rule_flags = [flag for _, flag in signals]
        v.red_flags = rule_flags + [f for f in v.red_flags if f not in rule_flags]
        v.next_steps.insert(0, "Do not join the group, share documents or pay any fee until the company "
                               "confirms this offer through its official website or email.")
    elif v.verdict == "LIKELY_LEGIT" and domain["status"] in {
        "FREE_EMAIL_PROVIDER", "LOOKALIKE", "DIFFERENT"
    }:
        notes.append("Guardrail: the offer did not come from the company's official email domain "
                     "-> LIKELY_LEGIT lowered to NOT_ENOUGH_EVIDENCE.")
        v.verdict = "NOT_ENOUGH_EVIDENCE"
        v.one_line_summary = ("The company may be real, but nothing shows this message came from it: it was not "
                              "sent from the company's official email domain. Confirm it on the official careers page.")
        v.next_steps.insert(0, "Before you reply, confirm the offer through the company's official careers page "
                               "or HR email.")

    if _is_current_threat(website_verification):
        threat_note = (
            "Google Safe Browsing reported a potential security threat for the submitted website. "
            "This warning concerns the website and does not by itself prove the recruitment offer is fraudulent. "
            "Advisory provided by Google."
        )
        if threat_note not in v.red_flags:
            v.red_flags.append(threat_note)
        if v.verdict in {"LIKELY_LEGIT", "NOT_ENOUGH_EVIDENCE"}:
            notes.append(
                "Guardrail: a current Google Safe Browsing threat match for the submitted website "
                "prevents a LIKELY_LEGIT result."
            )
            v.verdict = "SUSPICIOUS"
            v.one_line_summary = (
                "A current Google Safe Browsing warning was returned for the submitted website. "
                "This is a potential website risk, not proof by itself that the recruitment offer is fraudulent. "
                "Advisory provided by Google."
            )
            v.next_steps.insert(
                0,
                "Avoid opening the submitted website or entering personal information until its safety is independently confirmed.",
            )
    bands = {"LIKELY_SCAM": (75, 100), "SUSPICIOUS": (45, 74),
             "NOT_ENOUGH_EVIDENCE": (30, 60), "LIKELY_LEGIT": (0, 30)}
    lo, hi = bands[v.verdict]
    v.risk_score = max(lo, min(hi, int(v.risk_score)))
    return v, notes


def investigate(offer_text: str, sender_email: str = "", budget: int = 12,
                use_cache: bool = True, website_url: str | None = None) -> Iterator[Event]:
    client = CachedBudgetClient(budget=budget, use_cache=use_cache)
    llm = get_llm()
    website_validation = validate_public_url(website_url)
    if website_validation["url_validation_status"] == "NOT_PROVIDED":
        yield {"type": "website_activity", "message": "Website security check skipped; no URL was provided."}
    elif website_validation["url_validation_status"] != "VALID":
        yield {"type": "website_activity", "message": "Website URL is invalid; external security checks were skipped."}
    elif website_validation["privacy_sensitive"]:
        yield {"type": "website_activity", "message": "Website security check skipped to protect the private URL."}
    else:
        yield {"type": "website_activity", "message": "Checking the submitted public URL with Google Safe Browsing."}
    security_check = safe_browsing.check_url(website_url)
    if security_check.get("security_status") == "CHECK_UNAVAILABLE":
        yield {"type": "website_activity", "message": "Google Safe Browsing could not complete the website check."}
    elif security_check.get("security_status") == "CHECK_SKIPPED_PRIVACY":
        yield {"type": "website_activity", "message": "Private website data was not sent to Google Safe Browsing."}
    elif security_check.get("security_status") in {"NO_KNOWN_THREAT", "THREAT_DETECTED"}:
        yield {"type": "website_activity", "message": "Google Safe Browsing website check completed."}

    # 1 ── Claim extraction ────────────────────────────────────────────────
    yield {"type": "phase", "name": "1/4 Extracting checkable claims"}
    extractor = structured(llm, ExtractedClaims)
    claims = None
    for attempt in range(2):  # free models occasionally emit malformed JSON; retry once
        try:
            claims = extractor.invoke([("system", prompts.EXTRACTOR), ("human", offer_text)])
            break
        except Exception as exc:
            if attempt == 1:
                yield {"type": "warning", "agent": "extractor",
                       "message": f"Extractor failed: {str(exc)[:200]}"}
    if claims is None:
        claims = ExtractedClaims(checkable_claims=[offer_text[:200]])
    if sender_email.strip():
        claims.sender_email = sender_email.strip()
    elif not claims.sender_email:
        # Deterministic backup if the LLM missed it. Requires a TLD, so UPI IDs
        # like name@okaxis are not mistaken for email addresses.
        m = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}", offer_text, re.IGNORECASE)
        if m:
            claims.sender_email = m.group(0)
    yield {"type": "claims", "data": claims.model_dump()}
    if not claims.sender_email:
        yield {"type": "website_activity", "message": "Recruiter email was not provided; email-domain comparison is unavailable."}

    # 2 ── Deterministic text checks ───────────────────────────────────────
    flags = scan_text_flags(offer_text)
    yield {"type": "flags", "data": flags}

    safe_website_context = {
        "url_validation_status": security_check.get("url_validation_status"),
        "submitted_domain": security_check.get("registrable_domain"),
        "security_status": security_check.get("security_status"),
        "threat_types": security_check.get("threat_types") or [],
        "limitations": security_check.get("limitations") or [],
    }
    if security_check.get("submitted_url"):
        safe_website_context["submitted_url"] = security_check["submitted_url"]
    case_file = (
        f"OFFER MESSAGE:\n{offer_text}\n\n"
        f"EXTRACTED CLAIMS:\n{claims.model_dump_json(indent=2)}\n\n"
        f"DETERMINISTIC TEXT FLAGS:\n{json.dumps(flags, ensure_ascii=False)}\n\n"
        f"OPTIONAL WEBSITE SECURITY CHECK:\n{json.dumps(safe_website_context, ensure_ascii=False)}"
    )

    # 3 ── Investigator ────────────────────────────────────────────────────
    yield {"type": "phase", "name": "2/4 Investigator agent searching live sources"}
    investigator = create_agent(llm, tools=build_tools(client), system_prompt=prompts.INVESTIGATOR)
    inv: dict = {}
    yield from _run_agent(investigator, case_file, "Investigator", recursion_limit=24, sink=inv)

    # 4 ── Domain check against a company domain found in sourced results ──
    website_verification = _build_website_verification(website_url, security_check, inv)
    official_site = next(
        (f"https://{domain}" for domain in website_verification["official_domains"]),
        "",
    )
    domain = domain_report(claims.sender_email or "", official_site)
    yield {"type": "domain", "data": domain}
    yield {"type": "website_verification", "data": website_verification}

    # 5 ── Skeptic ─────────────────────────────────────────────────────────
    yield {"type": "phase", "name": "3/4 Skeptic agent looking for proof the offer is genuine"}
    skeptic = create_agent(llm, tools=build_skeptic_tools(client), system_prompt=prompts.SKEPTIC)
    sk: dict = {}
    skeptic_msg = (
        f"{case_file}\n\nINVESTIGATOR FINDINGS:\n{inv['text']}\n\n"
        f"WEBSITE VERIFICATION:\n{json.dumps(website_verification, ensure_ascii=False)}"
    )
    yield from _run_agent(skeptic, skeptic_msg, "Skeptic", recursion_limit=12, sink=sk)

    # 6 ── Verdict ─────────────────────────────────────────────────────────
    yield {"type": "phase", "name": "4/4 Judge weighing the evidence"}
    judge_input = (
        f"{case_file}\n\nDOMAIN CHECK:\n{json.dumps(domain)}\n\n"
        f"WEBSITE VERIFICATION:\n{json.dumps(website_verification, ensure_ascii=False)}\n\n"
        f"INVESTIGATOR FINDINGS:\n{inv['text']}\n\nSKEPTIC COUNTER-FINDINGS:\n{sk['text']}"
    )
    judge = structured(llm, Verdict)
    verdict = None
    for attempt in range(3):
        try:
            verdict = judge.invoke([("system", prompts.VERDICT), ("human", judge_input)])
            break
        except Exception as exc:
            rate_limited = "429" in str(exc) or "RESOURCE_EXHAUSTED" in str(exc) or "rate" in str(exc).lower()
            daily_quota = "per day" in str(exc).lower() or "PerDay" in str(exc)
            if rate_limited and not daily_quota and attempt < 2:
                yield {"type": "warning", "agent": "judge",
                       "message": "LLM rate limit hit, waiting 30s before the Judge retries…"}
                time.sleep(30)
                continue
            yield {"type": "warning", "agent": "judge",
                   "message": f"Judge failed, using rule-based verdict: {str(exc)[:200]}"}
            break
    if verdict is None:
        verdict = _fallback_verdict(claims, flags, domain)

    _remove_threat_domain_links(verdict, website_verification)
    verdict, notes = _apply_guardrails(verdict, flags, domain, website_verification)
    for n in notes:
        yield {"type": "warning", "agent": "guardrail", "message": n}

    yield {"type": "verdict", "data": verdict.model_dump()}
    yield {"type": "stats", "data": {
        "live_searches": client.live_calls,
        "cache_hits": client.cache_hits,
        "budget": client.budget,
        "search_log": client.log,
        "safe_browsing_requests": website_verification["safe_browsing_api_requests"],
    }}
