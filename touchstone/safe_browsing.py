"""Google Safe Browsing API v5 lookups for explicitly supplied public URLs."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import httpx

from .website import validate_public_url

ENDPOINT = "https://safebrowsing.googleapis.com/v5/urls:search"
PROVIDER = "Google Safe Browsing API v5"
_DURATION = re.compile(r"^(?P<seconds>\d+)(?:\.(?P<fraction>\d{1,9}))?s$")
_MAX_CACHE_ENTRIES = 1_024
_MAX_NEGATIVE_CACHE_SECONDS = 24 * 60 * 60
_MAX_THREAT_CACHE_SECONDS = 30 * 60
_MAX_RETRY_AFTER_SECONDS = 60 * 60
_TIMEOUT = httpx.Timeout(connect=1.5, read=3, write=1.5, pool=1)
_TRANSIENT_HTTP_STATUS = {500, 502, 503, 504}


def _iso_utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")


def _parse_duration(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    match = _DURATION.fullmatch(value)
    if not match:
        return None
    return float(value[:-1])


def _retry_after_seconds(value: str | None, now: float) -> float:
    if not value:
        return 0.0
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return max(0.0, retry_at.timestamp() - now)
        except (TypeError, ValueError, OverflowError):
            return 0.0


class SafeBrowsingService:
    def __init__(
        self,
        api_key: str | None = None,
        *,
        client_factory: Callable[..., Any] | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self._api_key = api_key
        self._client_factory = client_factory or httpx.Client
        self._clock = clock
        self._sleep = sleep
        self._guard = threading.Lock()
        self._cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._url_locks: dict[str, threading.Lock] = {}
        self._cooldown_until = 0.0

    def clear_cache(self) -> None:
        with self._guard:
            self._cache.clear()
            self._cooldown_until = 0.0

    def check_url(self, value: str | None) -> dict[str, Any]:
        validation = validate_public_url(value)
        validation_status = validation["url_validation_status"]
        base: dict[str, Any] = {
            "submitted_url": validation["normalized_url"],
            "checked_url": None,
            "registrable_domain": validation["registrable_domain"],
            "url_validation_status": validation_status,
            "security_status": validation_status,
            "threat_types": [],
            "security_provider": None,
            "security_checked_at": None,
            "security_cache_expiry": None,
            "cache_hit": False,
            "request_made": False,
            "api_request_count": 0,
            "limitations": [],
            "lookalike_indicators": [],
        }

        if validation_status == "NOT_PROVIDED":
            base["limitations"].append("No website URL was provided.")
            return base
        if validation_status != "VALID":
            base["limitations"].append(validation["reason"])
            return base
        if validation["privacy_sensitive"]:
            base["security_status"] = "CHECK_SKIPPED_PRIVACY"
            base["limitations"].append(validation["reason"])
            return base

        url = validation["normalized_url"]
        base["security_provider"] = PROVIDER
        api_key = self._api_key if self._api_key is not None else os.getenv("GOOGLE_SAFE_BROWSING_API_KEY", "")
        if not api_key:
            base["security_status"] = "CHECK_UNAVAILABLE"
            base["limitations"].append("Google Safe Browsing is not configured.")
            return base

        cache_key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        with self._guard:
            url_lock = self._url_locks.setdefault(cache_key, threading.Lock())
            if len(self._url_locks) > _MAX_CACHE_ENTRIES:
                self._url_locks = {
                    key: lock for key, lock in self._url_locks.items()
                    if lock.locked() or key == cache_key
                }

        with url_lock:
            now = self._clock()
            cached = self._get_cached(cache_key, now)
            if cached is not None:
                return {
                    **base,
                    **cached,
                    "submitted_url": url,
                    "cache_hit": True,
                    "request_made": False,
                    "api_request_count": 0,
                }

            with self._guard:
                cooling_down = self._cooldown_until > now
            if cooling_down:
                base["security_status"] = "CHECK_UNAVAILABLE"
                base["limitations"].append("Google Safe Browsing is temporarily rate-limited.")
                return base

            result = self._lookup(api_key, url)
            base.update(result)
            if result["security_status"] in {"NO_KNOWN_THREAT", "THREAT_DETECTED"}:
                expiry = result["cache_expiry_epoch"]
                cached_result = {
                    key: value for key, value in result.items()
                    if key != "cache_expiry_epoch"
                }
                self._put_cached(cache_key, expiry, cached_result)
            base.pop("cache_expiry_epoch", None)
            return base

    def _lookup(self, api_key: str, url: str) -> dict[str, Any]:
        checked_at = self._clock()
        response = None
        request_count = 0
        try:
            with self._client_factory(timeout=_TIMEOUT, follow_redirects=False) as client:
                for attempt in range(2):
                    request_count += 1
                    response = client.get(
                        ENDPOINT,
                        params=[("key", api_key), ("urls[]", url)],
                    )
                    if response.status_code not in _TRANSIENT_HTTP_STATUS or attempt:
                        break
                    retry_after = _retry_after_seconds(
                        response.headers.get("Retry-After"),
                        self._clock(),
                    )
                    if retry_after > 2:
                        break
                    self._sleep(retry_after or 0.2)
        except (httpx.TimeoutException, httpx.RequestError, OSError):
            return self._unavailable(checked_at, request_count=request_count)

        if response is None:
            return self._unavailable(checked_at, request_count=request_count)
        if response.status_code == 429:
            retry_after = _retry_after_seconds(
                response.headers.get("Retry-After"),
                self._clock(),
            )
            with self._guard:
                self._cooldown_until = max(
                    self._cooldown_until,
                    self._clock() + min(retry_after or 1.0, _MAX_RETRY_AFTER_SECONDS),
                )
            return self._unavailable(
                checked_at,
                "Google Safe Browsing is temporarily rate-limited.",
                request_count=request_count,
            )
        if response.status_code != 200:
            return self._unavailable(checked_at, request_count=request_count)

        try:
            payload = response.json()
        except (ValueError, TypeError):
            return self._unavailable(checked_at, request_count=request_count)
        if not isinstance(payload, dict):
            return self._unavailable(checked_at, request_count=request_count)
        threats = payload.get("threats", [])
        if not isinstance(threats, list):
            return self._unavailable(checked_at, request_count=request_count)

        threat_types: set[str] = set()
        for threat in threats:
            if not isinstance(threat, dict):
                return self._unavailable(checked_at, request_count=request_count)
            categories = threat.get("threatTypes")
            if not isinstance(categories, list) or not categories or not all(
                isinstance(category, str) and category for category in categories
            ):
                return self._unavailable(checked_at, request_count=request_count)
            threat_types.update(categories)

        duration = _parse_duration(payload.get("cacheDuration"))
        if duration is None:
            return self._unavailable(checked_at, request_count=request_count)
        status = "THREAT_DETECTED" if threats else "NO_KNOWN_THREAT"
        max_duration = _MAX_THREAT_CACHE_SECONDS if threats else _MAX_NEGATIVE_CACHE_SECONDS
        expiry = checked_at + min(duration, max_duration)
        return {
            "checked_url": url,
            "security_status": status,
            "threat_types": sorted(threat_types),
            "security_checked_at": _iso_utc(checked_at),
            "security_cache_expiry": _iso_utc(expiry),
            "cache_expiry_epoch": expiry,
            "cache_hit": False,
            "request_made": True,
            "api_request_count": request_count,
            "limitations": [],
        }

    @staticmethod
    def _unavailable(
        checked_at: float,
        limitation: str = "Google Safe Browsing could not complete the check.",
        *,
        request_count: int,
    ) -> dict[str, Any]:
        return {
            "checked_url": None,
            "security_status": "CHECK_UNAVAILABLE",
            "threat_types": [],
            "security_checked_at": _iso_utc(checked_at),
            "security_cache_expiry": None,
            "cache_hit": False,
            "request_made": request_count > 0,
            "api_request_count": request_count,
            "limitations": [limitation],
        }

    def _get_cached(self, cache_key: str, now: float) -> dict[str, Any] | None:
        with self._guard:
            cached = self._cache.get(cache_key)
            if cached is None:
                return None
            expiry, result = cached
            if expiry <= now:
                del self._cache[cache_key]
                return None
            self._cache.move_to_end(cache_key)
            return dict(result)

    def _put_cached(self, cache_key: str, expiry: float, result: dict[str, Any]) -> None:
        if expiry <= self._clock():
            return
        with self._guard:
            self._cache[cache_key] = (expiry, dict(result))
            self._cache.move_to_end(cache_key)
            while len(self._cache) > _MAX_CACHE_ENTRIES:
                self._cache.popitem(last=False)


safe_browsing = SafeBrowsingService()
