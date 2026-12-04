"""Validation and domain helpers for user-supplied job posting URLs."""

from __future__ import annotations

import ipaddress
import re
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

import idna
import tldextract

MAX_WEBSITE_URL_LENGTH = 2_048
_EXTRACT_DOMAIN = tldextract.TLDExtract(
    suffix_list_urls=(),
    cache_dir=None,
    include_psl_private_domains=True,
)
_CONTROL_OR_SPACE = re.compile(r"[\x00-\x20\x7f]")
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_PHONE = re.compile(r"(?<!\w)\+?\d[\d ().-]{7,}\d(?!\w)")
_PATH_CONTACT = re.compile(r"(?:phone|mobile|telephone|contact)[^/]{0,20}\d{8,}", re.I)
_TOKEN_VALUE = re.compile(r"^[A-Za-z0-9_~+/=-]{32,}$")
_SENSITIVE_QUERY_KEY = re.compile(
    r"(?:token|auth|session|sid|password|passwd|secret|credential|jwt|signature|"
    r"email|phone|mobile|candidate|applicant|user(?:name|id)?|invite|accesskey|"
    r"authorization|code|state|api[-_]?key|contact|telephone)",
    re.I,
)
_LOCAL_SUFFIXES = {
    "example",
    "invalid",
    "test",
    "localhost",
    "local",
    "internal",
    "onion",
    "lan",
    "home",
}
_RECRUITMENT_PLATFORMS = {
    "ashbyhq.com",
    "bamboohr.com",
    "breezy.hr",
    "greenhouse.io",
    "icims.com",
    "indeed.com",
    "internshala.com",
    "jobscore.com",
    "jobvite.com",
    "lever.co",
    "linkedin.com",
    "myworkdayjobs.com",
    "naukri.com",
    "myworkdaysite.com",
    "personio.com",
    "personio.de",
    "pinpointhq.com",
    "recruitee.com",
    "smartrecruiters.com",
    "successfactors.com",
    "taleo.net",
    "ultipro.com",
    "workable.com",
    "workday.com",
}


def registrable_domain(host: str) -> str | None:
    """Return the PSL registrable domain, including private suffix rules."""
    host = host.strip().strip(".").lower()
    if not host:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        extracted = _EXTRACT_DOMAIN(host)
        if not extracted.domain or not extracted.suffix:
            return None
        return f"{extracted.domain}.{extracted.suffix}".lower()
    return address.compressed.lower() if address.is_global else None


def _contains_sensitive_data(parsed) -> bool:
    path = unquote(parsed.path)
    fragment = unquote(parsed.fragment)
    path_segments = path.split("/")
    path_without_numeric_ids = re.sub(r"/\d{8,12}(?=/|$)", "", path)
    if (
        _EMAIL.search(path_without_numeric_ids)
        or _PHONE.search(path_without_numeric_ids)
        or _PATH_CONTACT.search(path)
        or any(_TOKEN_VALUE.fullmatch(segment) for segment in path_segments)
    ):
        return True
    try:
        query_items = parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=100)
    except ValueError:
        return True
    for key, value in query_items:
        compact_key = re.sub(r"[^a-z0-9_-]", "", key.lower())
        if _SENSITIVE_QUERY_KEY.search(compact_key):
            return True
        numeric_job_id = (
            re.fullmatch(r"\d{8,12}", value)
            and (
                compact_key in {"id", "jobid", "listingid", "postingid", "currentjobid"}
                or re.search(r"(?:^|[_-])(?:id|job|listing|posting)(?:$|[_-])", compact_key)
            )
        )
        if (
            _EMAIL.search(value)
            or (_PHONE.search(value) and not numeric_job_id)
            or _TOKEN_VALUE.fullmatch(value)
        ):
            return True
    return bool(
        _EMAIL.search(fragment)
        or _PHONE.search(fragment)
        or re.search(r"(?:token|auth|session|password|secret|jwt|email|phone)", fragment, re.I)
    )


def validate_public_url(value: str | None) -> dict:
    """Validate and normalize a public HTTP(S) URL without making a network request.

    Sensitive URLs retain only safe host metadata and must not be sent to a provider
    or included in persisted reports.
    """
    if value is None or not value.strip():
        return {
            "url_validation_status": "NOT_PROVIDED",
            "normalized_url": None,
            "hostname": None,
            "registrable_domain": None,
            "is_idn": False,
            "privacy_sensitive": False,
            "reason": None,
        }

    raw = value.strip()
    invalid = {
        "url_validation_status": "INVALID_URL",
        "normalized_url": None,
        "hostname": None,
        "registrable_domain": None,
        "is_idn": False,
        "privacy_sensitive": False,
        "reason": "Enter a public HTTP or HTTPS website URL.",
    }
    if (
        len(raw) > MAX_WEBSITE_URL_LENGTH
        or _CONTROL_OR_SPACE.search(raw)
        or "\\" in raw
    ):
        return invalid

    try:
        parsed = urlsplit(raw)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            return invalid
        if parsed.username is not None or parsed.password is not None:
            return invalid
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return invalid
    if not host or "%" in host:
        return invalid

    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
        is_idn = not host.isascii() or "xn--" in host.lower()
        try:
            ascii_host = idna.encode(host, uts46=True, std3_rules=True).decode("ascii").lower().rstrip(".")
        except idna.IDNAError:
            return invalid
    else:
        is_idn = False
        ascii_host = address.compressed.lower()
    if not ascii_host or ascii_host.endswith(".") or ascii_host.startswith("."):
        return invalid

    if address is None:
        if (
            ascii_host == "localhost"
            or any(ascii_host.endswith(f".{suffix}") for suffix in _LOCAL_SUFFIXES)
            or ascii_host in _LOCAL_SUFFIXES
        ):
            return invalid
        if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", ascii_host, re.I):
            return invalid
        if len(ascii_host) > 253 or any(
            not label or len(label) > 63 or label.startswith("-") or label.endswith("-")
            or not re.fullmatch(r"[a-z0-9-]+", label)
            for label in ascii_host.split(".")
        ):
            return invalid
        extracted = _EXTRACT_DOMAIN(ascii_host)
        if not extracted.domain or not extracted.suffix:
            return invalid
        root_domain = f"{extracted.domain}.{extracted.suffix}".lower()
    else:
        if not address.is_global or address.is_multicast or address.is_reserved:
            return invalid
        ascii_host = address.compressed.lower()
        root_domain = ascii_host

    if address is not None and address.version == 6:
        authority_host = f"[{ascii_host}]"
    else:
        authority_host = ascii_host
    default_port = (parsed.scheme.lower() == "http" and port == 80) or (
        parsed.scheme.lower() == "https" and port == 443
    )
    authority = authority_host if port is None or default_port else f"{authority_host}:{port}"
    normalized_url = urlunsplit((
        parsed.scheme.lower(),
        authority,
        parsed.path,
        parsed.query,
        parsed.fragment,
    ))
    sensitive = _contains_sensitive_data(parsed)
    return {
        "url_validation_status": "VALID",
        "normalized_url": None if sensitive else normalized_url,
        "hostname": ascii_host,
        "registrable_domain": root_domain,
        "is_idn": is_idn,
        "privacy_sensitive": sensitive,
        "reason": (
            "This URL contains credentials or sensitive personal data and will not be sent to Google."
            if sensitive else None
        ),
    }


def _domain_candidate(value: str) -> str | None:
    candidate = value.strip().rstrip(".,;)")
    if not candidate:
        return None
    if "://" not in candidate:
        candidate = "https://" + candidate
    result = validate_public_url(candidate)
    if result["url_validation_status"] != "VALID":
        return None
    return result["registrable_domain"]


def compare_website_affiliation(
    submitted_url: str | None,
    official_domains: list[str] | None,
    authorised_platform_domains: list[str] | None = None,
) -> dict:
    """Compare registrable domains; domain resemblance is only a risk indicator."""
    submitted = validate_public_url(submitted_url)
    submitted_domain = submitted["registrable_domain"]
    official = sorted({
        domain
        for value in (official_domains or [])
        if isinstance(value, str)
        if (domain := _domain_candidate(value))
    })
    authorised = {
        domain
        for value in (authorised_platform_domains or [])
        if isinstance(value, str)
        if (domain := _domain_candidate(value))
    }
    submitted_host = submitted.get("hostname") or ""

    def is_at_or_below(domain: str) -> bool:
        return submitted_host == domain or submitted_host.endswith(f".{domain}")

    indicators: list[str] = []
    if submitted["url_validation_status"] == "NOT_PROVIDED":
        status = "NOT_PROVIDED"
    elif submitted["url_validation_status"] != "VALID":
        status = "AFFILIATION_UNCONFIRMED"
    elif not submitted_domain or not official:
        status = "AFFILIATION_UNCONFIRMED"
    elif submitted_domain in official:
        status = "OFFICIAL_DOMAIN_MATCH"
    elif any(is_at_or_below(domain) for domain in _RECRUITMENT_PLATFORMS):
        status = (
            "AUTHORISED_RECRUITMENT_PLATFORM"
            if any(is_at_or_below(domain) for domain in authorised)
            else "THIRD_PARTY_PLATFORM_UNVERIFIED"
        )
    else:
        submitted_label = submitted_domain.split(".", 1)[0].replace("-", "")
        for official_domain in official:
            official_label = official_domain.split(".", 1)[0].replace("-", "")
            similarity = SequenceMatcher(None, submitted_label, official_label).ratio()
            if official_label and (
                official_label in submitted["hostname"]
                or submitted_label in official_label
                or similarity >= 0.75
            ):
                indicators.append(
                    f"The submitted domain resembles {official_domain}; resemblance alone does not establish impersonation."
                )
        status = "LOOKALIKE_DOMAIN_SUSPECTED" if indicators else "DOMAIN_MISMATCH"

    if submitted.get("is_idn") and submitted["url_validation_status"] == "VALID":
        indicators.append(
            "The URL uses an internationalized domain name; visually similar characters may be difficult to distinguish."
        )
    return {
        "affiliation_status": status,
        "submitted_domain": submitted_domain,
        "official_domains": official,
        "lookalike_indicators": indicators,
    }
