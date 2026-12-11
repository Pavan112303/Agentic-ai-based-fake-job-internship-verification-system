"""Touchstone web server: FastAPI backend + the built React frontend (frontend/dist).

Run locally:   uvicorn server:app --reload       (http://localhost:8000)
Frontend:      cd frontend && npm install && npm run build   (or `npm run dev` for hot reload)

POST /api/investigate streams the pipeline's events as Server-Sent Events, so the
frontend can show every agent step and SerpApi search live.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import queue
import re
import secrets
import threading
import time
from collections import defaultdict
from typing import Literal

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, HTTPException, Query, Request, Response  # noqa: E402
from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: E402
from starlette.datastructures import UploadFile as StarletteUploadFile  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from touchstone.pipeline import investigate  # noqa: E402
from touchstone.career import (  # noqa: E402
    CareerError,
    VerificationContextStore,
    generate_career_chat,
    generate_career_module,
)
from touchstone.preprocessing import (  # noqa: E402
    IMAGE_BATCH_MAX_FILES,
    IMAGE_BATCH_MAX_FILE_BYTES,
    IMAGE_BATCH_MAX_TOTAL_BYTES,
    IMAGE_BATCH_TIMEOUT_SECONDS,
    MAX_EXTRACTED_CHARS,
    MAX_PDF_PAGES,
    MAX_UPLOAD_BYTES,
    ExtractionError,
    extract_upload,
)
from touchstone.serp_client import CachedBudgetClient  # noqa: E402
from touchstone.history import (  # noqa: E402
    HistoryReservation,
    VerificationHistoryStore,
    sanitize_job_description,
)
from touchstone.reports import build_verification_pdf  # noqa: E402

ROOT = pathlib.Path(__file__).parent
WEB = ROOT / "frontend" / "dist"
SAMPLES = {"scam": ROOT / "samples" / "scam_impersonation.txt",
           "genuine": ROOT / "samples" / "genuine_offer.txt"}

# Public deployments (TOUCHSTONE_PUBLIC=1) protect the SerpApi quota: capped budget,
# cache always on, and a per-IP daily investigation limit.
PUBLIC = os.getenv("TOUCHSTONE_PUBLIC", "0") == "1"
MAX_BUDGET = int(os.getenv("TOUCHSTONE_MAX_BUDGET", "16"))
DAILY_LIMIT = int(os.getenv("TOUCHSTONE_DAILY_LIMIT", "3"))
CAREER_CHAT_DAILY_LIMIT = int(os.getenv("CAREER_CHAT_DAILY_LIMIT", "20"))
_runs: dict[str, list[float]] = defaultdict(list)
_runs_lock = threading.Lock()
_career_chat_runs: dict[str, list[float]] = defaultdict(list)
_extraction_slots = threading.BoundedSemaphore(2)
_career_contexts = VerificationContextStore(
    db_path=ROOT / "data" / "career_contexts.sqlite3",
)
_verification_history = VerificationHistoryStore(ROOT / "data" / "hireguard.db")
_logger = logging.getLogger("hireguard.history")
_SESSION_COOKIE = "hireguard_session"
_SESSION_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{40,64}$")
_HISTORY_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{30,64}$")
_HISTORY_VERDICTS = {
    "LIKELY_SCAM",
    "SUSPICIOUS",
    "LIKELY_LEGIT",
    "NOT_ENOUGH_EVIDENCE",
}


class UploadBodyLimitMiddleware:
    def __init__(self, app, request_limits: dict[str, int]):
        self.app = app
        self.request_limits = request_limits
        self.receive_slots = threading.BoundedSemaphore(4)

    async def __call__(self, scope, receive, send):
        max_request_bytes = self.request_limits.get(scope.get("path"))
        if scope["type"] != "http" or max_request_bytes is None or scope.get("method") != "POST":
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers", []))
        content_length = headers.get(b"content-length")
        if content_length:
            try:
                declared_length = int(content_length)
            except ValueError:
                declared_length = 0
            if declared_length > max_request_bytes:
                response = JSONResponse(
                    {"success": False, "error": "The upload request exceeds the configured size limit."},
                    status_code=413,
                )
                await response(scope, receive, send)
                return

        if not self.receive_slots.acquire(blocking=False):
            response = JSONResponse(
                {"success": False, "error": "Upload service is at capacity. Try again shortly."},
                status_code=503,
            )
            await response(scope, receive, send)
            return

        try:
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > max_request_bytes:
                    response = JSONResponse(
                        {"success": False, "error": "The upload request exceeds the configured size limit."},
                        status_code=413,
                    )
                    await response(scope, receive, send)
                    return
                body.extend(chunk)
                if not message.get("more_body", False):
                    break

            body_sent = False

            async def replay_body():
                nonlocal body_sent
                if body_sent:
                    return {"type": "http.request", "body": b"", "more_body": False}
                body_sent = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

            await self.app(scope, replay_body, send)
        finally:
            self.receive_slots.release()


app = FastAPI(title="Touchstone", docs_url=None, redoc_url=None)

# Allow requests from Vercel frontend (and localhost for local dev)
ALLOWED_ORIGINS = [
    "https://agentic-ai-based-fake-job-internshi-iota.vercel.app",
    "http://localhost:5173",
    "http://localhost:3000",
    "http://localhost:8000",
]
# Also support any Vercel preview URLs via regex-style wildcard
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN", "")
if FRONTEND_ORIGIN:
    ALLOWED_ORIGINS.append(FRONTEND_ORIGIN)

# Keep CORS outside the upload limiter so its error responses include CORS headers.
app.add_middleware(
    UploadBodyLimitMiddleware,
    request_limits={
        "/api/extract": MAX_UPLOAD_BYTES + 128 * 1024,
        "/api/extract/images": IMAGE_BATCH_MAX_TOTAL_BYTES + 128 * 1024,
    },
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class InvestigateRequest(BaseModel):
    offer: str = Field(min_length=20, max_length=8000)
    sender: str = Field("", max_length=200)
    website_url: str | None = None
    budget: int = Field(12, ge=4, le=16)
    input_type: Literal["text", "image", "pdf"] = "text"
    request_id: str = Field(default_factory=lambda: secrets.token_urlsafe(24), min_length=16, max_length=64)


class CareerRequest(BaseModel):
    verification_id: str = Field(min_length=30, max_length=100)


class CareerChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1_000)


class CareerChatRequest(BaseModel):
    verification_id: str | None = Field(default=None, min_length=30, max_length=100)
    question: str = Field(min_length=1, max_length=1_000)
    history: list[CareerChatTurn] = Field(default_factory=list, max_length=8)


def _session_for_request(request: Request) -> tuple[str, bool]:
    existing = request.cookies.get(_SESSION_COOKIE, "")
    if _SESSION_ID_PATTERN.fullmatch(existing):
        return existing, False
    return secrets.token_urlsafe(32), True


def _set_session_cookie(response: Response, request: Request, session_id: str) -> None:
    forwarded_proto = request.headers.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower()
    secure = request.url.scheme == "https" or forwarded_proto == "https"
    response.set_cookie(
        _SESSION_COOKIE,
        session_id,
        httponly=True,
        secure=secure,
        samesite="none" if secure else "lax",
        max_age=7 * 24 * 60 * 60,
        path="/",
    )


def _career_error_response(exc: CareerError) -> JSONResponse:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse(
        {"success": False, "error": str(exc)},
        status_code=exc.status_code,
        headers=headers,
    )


def _history_session_id(request: Request) -> str:
    session_id = request.cookies.get(_SESSION_COOKIE, "")
    if not _SESSION_ID_PATTERN.fullmatch(session_id):
        raise HTTPException(401, "A valid browser session is required to access verification history.")
    return session_id


def _check_history_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and origin not in ALLOWED_ORIGINS:
        raise HTTPException(403, "This request origin is not allowed.")


def _history_not_found() -> HTTPException:
    return HTTPException(404, "Verification history record was not found.")


def _history_replay_events(report: dict, verification_id: str, created_at: str):
    career_context = report.get("career_context")
    if career_context:
        yield {"type": "verification_context", "data": career_context}
    for event_type, key in (
        ("claims", "claims"),
        ("domain", "domain"),
        ("website_verification", "website_verification"),
        ("verdict", "verdict"),
        ("stats", "stats"),
    ):
        value = report.get(key)
        if value is not None:
            yield {"type": event_type, "data": value}
    yield {
        "type": "history_saved",
        "data": {"verification_id": verification_id, "created_at": created_at},
    }


def _fail_history_request(session_id: str, request_id: str) -> None:
    try:
        _verification_history.fail(session_id, request_id)
    except Exception:
        _logger.exception("Could not mark a verification history request as failed.")


def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "?")


def _take_run(ip: str) -> int | None:
    """Record a run for this IP. Returns runs left today, or None if over the limit."""
    return _take_daily_slot(_runs, ip, DAILY_LIMIT)


def _take_daily_slot(runs: dict[str, list[float]], ip: str, limit: int) -> int | None:
    now = time.time()
    with _runs_lock:
        recent = [t for t in runs.get(ip, []) if now - t < 86400]
        if len(recent) >= limit:
            runs[ip] = recent
            return None
        recent.append(now)
        runs[ip] = recent
        return limit - len(recent)


@app.get("/api/config")
def config(request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    session_id, is_new = _session_for_request(request)
    if is_new:
        _set_session_cookie(response, request, session_id)
    return {
        "public": PUBLIC,
        "max_budget": min(MAX_BUDGET, 16),
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "max_pdf_pages": MAX_PDF_PAGES,
        "image_limits": {
            "max_files": IMAGE_BATCH_MAX_FILES,
            "max_file_bytes": IMAGE_BATCH_MAX_FILE_BYTES,
            "max_total_bytes": IMAGE_BATCH_MAX_TOTAL_BYTES,
        },
        "max_extracted_chars": MAX_EXTRACTED_CHARS,
        "daily_limit": DAILY_LIMIT if PUBLIC else None,
        "llm": os.getenv("LLM_PROVIDER", "gemini"),
        "ready": bool((os.getenv("SERPAPI_API_KEY") or os.getenv("SERPAPI_KEY"))
                      and (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
                           or os.getenv("GROQ_API_KEY"))),
    }


@app.get("/api/samples/{name}")
def sample(name: str) -> dict:
    path = SAMPLES.get(name)
    if not path:
        raise HTTPException(404, "Unknown sample")
    return {"text": path.read_text(encoding="utf-8")}


async def _read_upload_limited(
    upload: StarletteUploadFile, max_bytes: int = MAX_UPLOAD_BYTES
) -> bytes:
    chunks = []
    total = 0
    while True:
        chunk = await upload.read(min(64 * 1024, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise ExtractionError(
                f"The file exceeds the {max_bytes / (1024 * 1024):g} MiB upload limit.",
                413,
            )
        chunks.append(chunk)
    return b"".join(chunks)


@app.post("/api/extract")
async def extract_document(request: Request) -> dict:
    form = await request.form(max_files=2, max_fields=4)
    slot_acquired = False
    try:
        uploads = [
            value for _, value in form.multi_items()
            if isinstance(value, StarletteUploadFile)
        ]
        if len(uploads) != 1:
            return JSONResponse(
                {"success": False, "error": "Upload exactly one JPG, JPEG, PNG or PDF file."},
                status_code=422,
            )

        if not _extraction_slots.acquire(blocking=False):
            return JSONResponse(
                {"success": False, "error": "Document extraction is busy. Try again shortly."},
                status_code=503,
            )
        slot_acquired = True
        upload = uploads[0]
        data = await _read_upload_limited(upload)
        result = await asyncio.to_thread(extract_upload, data, upload.filename or "")
        return {
            "success": True,
            "text": result.text,
            "file_type": result.file_type,
            "page_count": result.page_count,
            "method": result.method,
            "warnings": result.warnings,
        }
    except ExtractionError as exc:
        return JSONResponse(
            {"success": False, "error": str(exc)},
            status_code=exc.status_code,
        )
    finally:
        if slot_acquired:
            _extraction_slots.release()
        await form.close()


@app.post("/api/extract/images")
async def extract_images(request: Request) -> dict:
    count_error = f"Upload between 1 and {IMAGE_BATCH_MAX_FILES} JPG, JPEG or PNG images."
    try:
        form = await request.form(max_files=IMAGE_BATCH_MAX_FILES, max_fields=0)
    except StarletteHTTPException as exc:
        error = count_error if "Too many files" in str(exc.detail) else "Invalid multipart image upload."
        return JSONResponse({"success": False, "error": error}, status_code=422)

    slot_acquired = False
    try:
        uploads = [
            value for key, value in form.multi_items()
            if key == "files" and isinstance(value, StarletteUploadFile)
        ]
        if not uploads or len(uploads) != len(form.multi_items()):
            raise ExtractionError(count_error)

        sizes = [upload.size or 0 for upload in uploads]
        if any(size > IMAGE_BATCH_MAX_FILE_BYTES for size in sizes):
            limit = IMAGE_BATCH_MAX_FILE_BYTES / (1024 * 1024)
            raise ExtractionError(f"Each image must be {limit:g} MiB or smaller.", 413)
        if sum(sizes) > IMAGE_BATCH_MAX_TOTAL_BYTES:
            limit = IMAGE_BATCH_MAX_TOTAL_BYTES / (1024 * 1024)
            raise ExtractionError(f"The images together must be {limit:g} MiB or smaller.", 413)

        if not _extraction_slots.acquire(blocking=False):
            raise ExtractionError("Document extraction is busy. Try again shortly.", 503)
        slot_acquired = True
        deadline = time.monotonic() + IMAGE_BATCH_TIMEOUT_SECONDS
        results = []
        chunks = []
        warnings = []
        for index, upload in enumerate(uploads, start=1):
            item = {"index": index}
            try:
                if time.monotonic() >= deadline:
                    raise ExtractionError("The batch reached its time limit. Retry this image.")
                data = await _read_upload_limited(upload, IMAGE_BATCH_MAX_FILE_BYTES)
                result = await asyncio.to_thread(
                    extract_upload, data, upload.filename or "", image_deadline=deadline
                )
                item.update(success=True, text=result.text)
                chunks.append(f"Image {index}:\n{result.text}")
            except ExtractionError as exc:
                item.update(success=False, error=str(exc))
                warnings.append(f"Image {index}: {exc}")
            finally:
                await upload.close()
            results.append(item)
        return {"success": bool(chunks), "text": "\n\n".join(chunks),
                "results": results, "warnings": warnings}
    except ExtractionError as exc:
        return JSONResponse({"success": False, "error": str(exc)}, status_code=exc.status_code)
    finally:
        if slot_acquired:
            _extraction_slots.release()
        await form.close()


@app.get("/api/credits")
def credits() -> dict:
    return {"searches_left": CachedBudgetClient().searches_left()}


@app.post("/api/investigate")
async def run_investigation(body: InvestigateRequest, request: Request):
    session_id, is_new_session = _session_for_request(request)
    budget = min(body.budget, MAX_BUDGET)
    if PUBLIC and _take_run(_client_ip(request)) is None:
        return JSONResponse(
            {"error": f"Demo limit reached ({DAILY_LIMIT} investigations per day). "
                      "Run Touchstone locally for unlimited checks."}, status_code=429)

    history_available = True
    try:
        reservation = _verification_history.reserve(session_id, body.request_id)
    except Exception:
        _logger.exception("Could not reserve verification history storage.")
        history_available = False
        reservation = HistoryReservation(secrets.token_urlsafe(32), "new")
    if reservation.status == "processing":
        return JSONResponse(
            {"error": "This verification request is already being processed."},
            status_code=409,
        )
    if reservation.status == "complete" and reservation.report is not None:
        report = reservation.report["verification_result"]
        created_at = reservation.report["created_at"]

        async def replay():
            for event in _history_replay_events(report, reservation.verification_id, created_at):
                yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            yield "data: {\"type\": \"done\"}\n\n"

        response = StreamingResponse(
            replay(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
        if is_new_session:
            _set_session_cookie(response, request, session_id)
        return response
    run_generation = None
    try:
        run_generation = _career_contexts.start_run(session_id)
    except Exception:
        _logger.exception("Could not initialize the career context for this verification.")
    q: queue.Queue = queue.Queue()

    def worker() -> None:
        claims: dict = {}
        final_verdict: dict = {}
        domain: dict | None = None
        website_verification: dict | None = None
        stats: dict | None = None
        agent_activity: list[str] = []
        agent_findings: list[dict[str, str]] = []
        completed = False
        try:
            for ev in investigate(
                body.offer,
                body.sender,
                budget=budget,
                use_cache=True,
                website_url=body.website_url,
            ):
                if ev.get("type") == "claims" and isinstance(ev.get("data"), dict):
                    claims = ev["data"]
                elif ev.get("type") == "domain" and isinstance(ev.get("data"), dict):
                    domain = ev["data"]
                elif ev.get("type") == "website_verification" and isinstance(ev.get("data"), dict):
                    website_verification = ev["data"]
                elif ev.get("type") == "verdict" and isinstance(ev.get("data"), dict):
                    final_verdict = ev["data"]
                elif ev.get("type") == "stats" and isinstance(ev.get("data"), dict):
                    stats = ev["data"]
                elif ev.get("type") == "agent_done" and isinstance(ev.get("agent"), str):
                    agent_activity.append(f"{ev['agent']} agent completed its investigation stage.")
                    if isinstance(ev.get("text"), str) and ev["text"].strip():
                        agent_findings.append({
                            "agent": ev["agent"],
                            "summary": sanitize_job_description(ev["text"][:6_000]),
                        })
                q.put(ev)
            completed = True
            if final_verdict:
                context = None
                if run_generation:
                    try:
                        context = _career_contexts.complete_run(
                            session_id,
                            run_generation,
                            claims,
                            final_verdict,
                            verification_id=reservation.verification_id,
                        )
                    except Exception:
                        _logger.exception("Could not save career context for completed verification.")
                        q.put({
                            "type": "warning",
                            "agent": "system",
                            "message": "Career chat access could not be saved, but the verification result will be available.",
                        })
                report = {
                    "claims": claims,
                    "verdict": final_verdict,
                    "domain": domain,
                    "website_verification": website_verification,
                    "stats": stats,
                    "offer": sanitize_job_description(body.offer),
                    "input_type": body.input_type,
                    "agent_activity": agent_activity,
                    "agent_findings": agent_findings,
                }
                if context:
                    report["career_context"] = {
                        "verification_id": context.verification_id,
                        "company_name": context.company_name,
                        "claimed_role": context.job_role,
                        "expires_at": context.expires_at,
                    }
                try:
                    if not history_available:
                        raise RuntimeError("History storage could not be reserved.")
                    created_at = _verification_history.complete(
                        session_id,
                        body.request_id,
                        reservation.verification_id,
                        report,
                    )
                    q.put({
                        "type": "history_saved",
                        "data": {
                            "verification_id": reservation.verification_id,
                            "created_at": created_at,
                        },
                    })
                except Exception:
                    _logger.exception("Could not save completed verification history.")
                    if history_available:
                        _fail_history_request(session_id, body.request_id)
                    q.put({
                        "type": "history_save_failed",
                        "message": "Your verification completed, but it could not be saved to history. You can still review this result now.",
                    })
                if context:
                    q.put({
                        "type": "verification_context",
                        "data": {
                            "verification_id": context.verification_id,
                            "company_name": context.company_name,
                            "claimed_role": context.job_role,
                            "expires_at": context.expires_at,
                        },
                    })
        except Exception as exc:  # surface any pipeline crash to the UI instead of hanging
            if history_available:
                _fail_history_request(session_id, body.request_id)
            q.put({"type": "error", "message": f"{type(exc).__name__}: {str(exc)[:300]}"})
        finally:
            if history_available and (not completed or not final_verdict):
                _fail_history_request(session_id, body.request_id)
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    async def stream():
        while True:
            try:
                ev = await asyncio.to_thread(q.get, True, 10)
            except queue.Empty:
                yield ": keep-alive\n\n"  # stops proxies closing an idle stream during LLM calls
                continue
            if ev is None:
                yield "data: {\"type\": \"done\"}\n\n"
                return
            if ev.get("type") == "agent_done":
                continue  # internal, large, not needed by the UI
            yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"

    response = StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
    if is_new_session:
        _set_session_cookie(response, request, session_id)
    return response


@app.get("/api/history")
def list_verification_history(
    request: Request,
    response: Response,
    search: str = Query("", max_length=120),
    verdict: str | None = Query(None),
    sort: Literal["newest", "oldest"] = "newest",
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=50),
) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    session_id = _history_session_id(request)
    if verdict and verdict not in _HISTORY_VERDICTS:
        raise HTTPException(422, "Choose one of the supported verification verdicts.")
    items, total = _verification_history.list(
        session_id,
        search.strip(),
        verdict,
        sort,
        offset,
        limit,
    )
    return {
        "items": items,
        "total": total,
        "total_saved": _verification_history.count(session_id),
        "offset": offset,
        "limit": limit,
    }


@app.get("/api/history/{verification_id}")
def get_verification_history(verification_id: str, request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "private, no-store"
    session_id = _history_session_id(request)
    if not _HISTORY_ID_PATTERN.fullmatch(verification_id):
        raise _history_not_found()
    result = _verification_history.get(session_id, verification_id)
    if result is None:
        raise _history_not_found()
    return result


@app.get("/api/history/{verification_id}/download")
def download_verification_history(verification_id: str, request: Request) -> Response:
    session_id = _history_session_id(request)
    if not _HISTORY_ID_PATTERN.fullmatch(verification_id):
        raise _history_not_found()
    result = _verification_history.get(session_id, verification_id)
    if result is None:
        raise _history_not_found()
    pdf, filename = build_verification_pdf(result)
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )


@app.delete("/api/history/{verification_id}")
def delete_verification_history(verification_id: str, request: Request) -> dict:
    _check_history_origin(request)
    session_id = _history_session_id(request)
    if not _HISTORY_ID_PATTERN.fullmatch(verification_id):
        raise _history_not_found()
    if not _verification_history.delete(session_id, verification_id):
        raise _history_not_found()
    return {"success": True}


@app.delete("/api/history")
def clear_verification_history(request: Request) -> dict:
    _check_history_origin(request)
    session_id = _history_session_id(request)
    return {"success": True, "deleted": _verification_history.clear(session_id)}


@app.post("/api/career/company-insights", response_model=None)
@app.post("/api/career/exam-pattern", response_model=None)
@app.post("/api/career/interview-questions", response_model=None)
async def career_assistance(body: CareerRequest, request: Request) -> dict | JSONResponse:
    session_id = request.cookies.get(_SESSION_COOKIE, "")
    if not _SESSION_ID_PATTERN.fullmatch(session_id):
        return JSONResponse(
            {"success": False, "error": "Verify the opportunity in this browser session first."},
            status_code=401,
        )
    module = request.url.path.rsplit("/", 1)[-1]
    module_name = module
    try:
        context = _career_contexts.get(session_id, body.verification_id)
        result = await asyncio.to_thread(generate_career_module, module_name, context)
        try:
            _career_contexts.get(session_id, body.verification_id)
        except CareerError as exc:
            raise CareerError(
                "A new verification started while this request was running. Open career assistance for the latest result.",
                409,
            ) from exc
        _verification_history.save_career_result(
            session_id,
            body.verification_id,
            module_name,
            result,
        )
        return result
    except CareerError as exc:
        return _career_error_response(exc)


@app.get("/api/career/context", response_model=None)
def get_career_context(request: Request) -> dict | JSONResponse:
    session_id = request.cookies.get(_SESSION_COOKIE, "")
    if not _SESSION_ID_PATTERN.fullmatch(session_id):
        return JSONResponse(
            {"success": False, "error": "No eligible verification context is available."},
            status_code=401,
        )
    try:
        context = _career_contexts.get_latest(session_id)
        return {
            "verification_id": context.verification_id,
            "verdict": context.verdict,
            "company_name": context.company_name,
            "claimed_role": context.job_role,
            "expires_at": context.expires_at,
        }
    except CareerError as exc:
        return _career_error_response(exc)


@app.post("/api/career/chat", response_model=None)
async def career_chat(body: CareerChatRequest, request: Request) -> dict | JSONResponse:
    session_id = request.cookies.get(_SESSION_COOKIE, "")
    verification_id = body.verification_id
    if verification_id is not None and not _SESSION_ID_PATTERN.fullmatch(session_id):
        return JSONResponse(
            {"success": False, "error": "Verify the opportunity in this browser session first."},
            status_code=401,
        )
    try:
        context = _career_contexts.get(session_id, verification_id) if verification_id else None
        if PUBLIC and _take_daily_slot(_career_chat_runs, _client_ip(request), CAREER_CHAT_DAILY_LIMIT) is None:
            raise CareerError("Daily career chat limit reached. Try again later.", 429)
        history = [turn.model_dump() for turn in body.history]
        result = await asyncio.to_thread(generate_career_chat, context, body.question, history)
        if verification_id is None:
            return result
        try:
            _career_contexts.get(session_id, body.verification_id)
        except CareerError as exc:
            raise CareerError(
                "A new verification started while this request was running. Ask about the latest result.",
                409,
            ) from exc
        _verification_history.save_career_result(
            session_id,
            body.verification_id,
            "career-chat",
            {"question": body.question, "response": result},
        )
        return result
    except CareerError as exc:
        return _career_error_response(exc)


@app.get("/")
@app.get("/verify", include_in_schema=False)
@app.get("/history", include_in_schema=False)
def index() -> FileResponse:
    entrypoint = WEB / "index.html"
    if not entrypoint.is_file():
        raise HTTPException(404, "Frontend build is unavailable.")
    return FileResponse(entrypoint)


if WEB.is_dir():
    app.mount("/", StaticFiles(directory=WEB), name="web")
