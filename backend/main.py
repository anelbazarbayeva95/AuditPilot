"""
AuditPilot FastAPI application entrypoint.

Four routes: GET /health, POST /report/jobs (start an audit), GET
/report/jobs/{id} (poll it), and POST /report/pdf/full (render a finished,
server-signed report as a PDF). No audit logic lives here: routes delegate to
JobManager (jobs.py) and pdf_report.py.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil

from dotenv import find_dotenv, load_dotenv

# Stage-level pipeline logging (agent start/done/failed, Gemini/Lighthouse/
# screenshot-capture timing) is emitted via `logging.getLogger(__name__)` in
# report.py, jobs.py, orchestrator.py, gemini_client.py, lighthouse_runner.py,
# and screenshot.py. Configure this *before* anything below logs, so startup
# diagnostics (dotenv resolution, key presence) aren't lost to the default
# "last resort" handler. Override with LOG_LEVEL if needed.
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
_logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Environment/config resolution diagnostics.
#
# GEMINI_API_KEY can reach this process two ways: (1) already present in the
# process environment when it starts (shell export, IDE run/debug config
# "env" field, systemd/deployment env, etc.), or (2) loaded here from a .env
# file via python-dotenv. These are NOT equally weighted: load_dotenv()'s
# default `override=False` means a key already present in the environment
# always wins — a value in backend/.env (even a blank one) is silently
# ignored if the process already inherited a real key from elsewhere. So
# backend/.env is not necessarily "the" config source; it's only a fallback
# for whatever isn't already set. Do not assume the file is authoritative —
# log what was actually found/used instead of guessing.
#
# Also note python-dotenv's search (find_dotenv, no explicit path) walks up
# from *this file's* directory by default — except when running under a
# debugger/interactively/frozen, where it falls back to searching from the
# current working directory instead (see python-dotenv's find_dotenv()).
# That means the same codebase can load a different (or no) .env file
# depending on whether it's launched via a debugger and what the process's
# cwd is at that moment — worth knowing before concluding a given .env is
# "the" active one.
# ---------------------------------------------------------------------------
_dotenv_path = find_dotenv(usecwd=False)
_logger.info("startup.cwd=%s", os.getcwd())
_logger.info("startup.dotenv_path=%s", _dotenv_path or "<none found>")
_logger.info(
    "startup.dotenv_disabled=%s",
    os.environ.get("PYTHON_DOTENV_DISABLED", "false"),
)

_key_before_dotenv = os.environ.get("GEMINI_API_KEY")
load_dotenv()  # override=False by default: never clobbers an already-set env var
_key_after_dotenv = os.environ.get("GEMINI_API_KEY")
if _key_before_dotenv and _key_before_dotenv == _key_after_dotenv:
    _logger.info("startup.gemini_key_source=process_environment (already set before load_dotenv() ran)")
elif _key_after_dotenv and _key_after_dotenv != _key_before_dotenv:
    _logger.info("startup.gemini_key_source=dotenv_file path=%s", _dotenv_path or "<unknown>")
elif not _key_after_dotenv:
    _logger.info("startup.gemini_key_source=none (not found in process environment or dotenv file)")

import time
from collections import defaultdict, deque

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from gemini_client import DEFAULT_MODEL_NAME
from models.schemas import (
    HealthResponse,
    ReportChatRequest,
    ReportChatResponse,
    ReportJob,
    ScrapeRequest,
    StructuredPdfReportRequest,
)
from jobs import JobManager, JobQueueFull
from pdf_report import build_pdf_report_from_structured
import report_chat
from report_signing import sign_text, verify_report, verify_text

_pdf_slots = asyncio.Semaphore(int(os.getenv("MAX_CONCURRENT_PDFS", "2")))


def _log_gemini_config() -> None:
    """Logs only presence/length/masked-suffix of the key actually resolved — never the key itself."""
    key = os.environ.get("GEMINI_API_KEY")
    if key:
        suffix = key[-4:] if len(key) >= 4 else key
        _logger.info(
            "gemini_config.present=true gemini_config.length=%d gemini_config.suffix=****%s",
            len(key), suffix,
        )
    else:
        _logger.warning(
            "gemini_config.present=false gemini_config.length=0 gemini_config.suffix=n/a — "
            "Copy Review and Visual Review will fail for every audit until this is set."
        )
    _logger.info("gemini_config.model=%s", DEFAULT_MODEL_NAME)


def _log_lighthouse_config() -> None:
    """Logs whether Node/npx is even on PATH at startup.

    The Performance agent shells out to `npx lighthouse` at runtime — a
    dependency separate from `pip install` that's easy to miss on a
    deployment host provisioned for Python only. Without this check, a
    missing Node install only shows up as a per-audit Lighthouse failure;
    logging it once at startup makes a Node-less deployment obvious
    immediately instead of being discovered one failed audit at a time.
    """
    npx_path = shutil.which("npx")
    if npx_path:
        _logger.info("lighthouse_config.npx_present=true lighthouse_config.npx_path=%s", npx_path)
    else:
        _logger.warning(
            "lighthouse_config.npx_present=false — Performance Review will fail for every "
            "audit until Node.js/npx is installed and on PATH."
        )


_log_gemini_config()
_log_lighthouse_config()

# Constructed once at import time. GeminiClient reads GEMINI_API_KEY when it's
# constructed, so a changed key needs a process restart to take effect.
#
# MAX_CONCURRENT_AUDITS caps simultaneous audits (unset or 0: no cap); the
# Cloud Run deployment sets it to 1, since it runs exactly one instance.
# MAX_PENDING_AUDITS caps how many more may wait behind those.
_job_manager = JobManager(
    max_concurrent=int(os.environ.get("MAX_CONCURRENT_AUDITS") or 0) or None,
    max_pending=int(os.environ.get("MAX_PENDING_AUDITS") or 10),
)

# Per-client limit on starting audits: each one runs three Chromium processes
# and spends Gemini quota. Keyed by the first X-Forwarded-For address, which
# is the client on Cloud Run (its front end sets the header), else the peer.
_AUDITS_PER_WINDOW = int(os.environ.get("AUDITS_PER_IP_PER_HOUR") or 10)
_RATE_WINDOW_SECONDS = 3600
_recent_audits: dict[str, deque[float]] = defaultdict(deque)

# Report chat questions each cost one Gemini call; the limit keeps one client
# from spending the whole quota.
_CHATS_PER_WINDOW = int(os.environ.get("CHAT_MESSAGES_PER_IP_PER_HOUR") or 40)
_recent_chats: dict[str, deque[float]] = defaultdict(deque)

# A finished report with full-page screenshots runs to a few MB; anything far
# past that isn't a report this server produced.
_MAX_BODY_BYTES = int(os.environ.get("MAX_REQUEST_BYTES") or 30 * 1024 * 1024)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _take_slot(windows: dict[str, deque[float]], ip: str, limit: int) -> bool:
    """Sliding one-hour window: record this request and say whether it fits under `limit`."""
    now = time.monotonic()
    window = windows[ip]
    while window and now - window[0] > _RATE_WINDOW_SECONDS:
        window.popleft()
    if len(window) >= limit:
        return False
    window.append(now)
    return True


def _allow_audit(ip: str) -> bool:
    return _take_slot(_recent_audits, ip, _AUDITS_PER_WINDOW)


def _allow_chat(ip: str) -> bool:
    return _take_slot(_recent_chats, ip, _CHATS_PER_WINDOW)


app = FastAPI(
    title="AuditPilot API",
    description="Website audits where every score traces back to a measurement: accessibility, "
    "SEO, performance, copy and visual design.",
    version="0.1.0",
)

# Comma-separated list of allowed frontend origins, e.g.
# "http://localhost:5173,https://audit-pilot-ten.vercel.app". Defaults to the
# local Vite dev server only — production deployments must set this
# explicitly. The frontend never sends cookies/credentials (plain fetch, see
# frontend/src/lib/api.ts), so allow_credentials stays off.
_allowed_origins = [
    origin.strip()
    for origin in os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173").split(",")
    if origin.strip()
]
_logger.info("startup.allowed_origins=%s", _allowed_origins)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _limit_body_size(request: Request, call_next):
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > _MAX_BODY_BYTES:
        return JSONResponse(status_code=413, content={"detail": "Request body too large"})
    return await call_next(request)


@app.get("/health", response_model=HealthResponse, tags=["system"])
async def health() -> HealthResponse:
    """Simple liveness check."""
    return HealthResponse()


@app.post("/report/jobs", status_code=status.HTTP_202_ACCEPTED, tags=["audit"])
async def create_report_job(request: ScrapeRequest, http_request: Request) -> dict:
    """Start an audit in the background and return its job id immediately.

    Poll GET /report/jobs/{job_id} for per-agent progress and the result.
    429 when this client has started too many audits in the last hour; 503
    when too many audits are already queued.
    """
    if not _allow_audit(_client_ip(http_request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Limit of {_AUDITS_PER_WINDOW} audits per hour reached. Try again later.",
        )
    try:
        job_id = _job_manager.create_job(str(request.url))
    except JobQueueFull:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AuditPilot is busy with other audits. Try again in a few minutes.",
        ) from None
    return {"job_id": job_id, "status": "pending"}


@app.get("/report/jobs/{job_id}", response_model=ReportJob, tags=["audit"])
async def get_report_job(job_id: str) -> ReportJob:
    """Current state of a background report job: status, per-step progress, and the result once completed."""
    job = _job_manager.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such audit. Finished audits are kept for an hour.",
        )
    return job


@app.post("/report/pdf/full", tags=["audit"])
async def report_pdf_full(request: StructuredPdfReportRequest) -> Response:
    """Render a finished report, exactly as GET /report/jobs/{id} returned it, as a PDF.

    The browser sends the report back rather than the server looking the job
    up, so export still works after the job has expired or the instance has
    restarted. The report must carry a valid server signature
    (report_signing.py): this endpoint won't put AuditPilot's name on scores
    it didn't produce.
    """
    if not verify_report(request.report):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This report wasn't produced by this AuditPilot server, or was changed "
            "after it finished. Run the audit again to export it.",
        )
    try:
        # Each export launches a browser; on a single small instance that's
        # shared with running audits, so exports queue rather than pile up.
        async with _pdf_slots:
            pdf_bytes = await build_pdf_report_from_structured(str(request.url), request.report)
    except Exception as exc:  # noqa: BLE001
        _logger.exception("pdf.failed error=%s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate the PDF.",
        ) from exc

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="auditpilot-report.pdf"'},
    )


_CHAT_REFUSED = (
    "This report wasn't produced by this AuditPilot server, or was changed after it "
    "finished. Run the audit again to ask about it."
)


@app.post("/report/chat", response_model=ReportChatResponse, tags=["audit"])
async def report_chat_endpoint(request: ReportChatRequest, http_request: Request) -> ReportChatResponse:
    """Answer a question about a finished report, from that report only (report_chat.py).

    The first question sends the signed report; the answer comes back with a
    signed digest that follow-ups send instead. 403 for a report or digest
    this server didn't sign, 429 past the per-client hourly limit, 503 when
    Gemini can't answer.
    """
    if request.messages[-1].role != "user":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="The last message must be a question.")
    if len(request.messages[-1].content) > report_chat.MAX_QUESTION_CHARS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Keep questions under {report_chat.MAX_QUESTION_CHARS} characters.",
        )

    if request.report is not None:
        if not verify_report(request.report):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_CHAT_REFUSED)
        digest = report_chat.build_digest(request.report)
        context = report_chat.serialize_digest(digest)
        signature = sign_text(context, report_chat.CONTEXT_PURPOSE)
    elif request.context is not None:
        if not verify_text(request.context, request.context_signature, report_chat.CONTEXT_PURPOSE):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_CHAT_REFUSED)
        context, signature = request.context, request.context_signature or ""
        digest = json.loads(context)
    else:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Send the report or its chat context."
        )

    # Counted only once the request is known to be about a real report.
    if not _allow_chat(_client_ip(http_request)):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Limit of {_CHATS_PER_WINDOW} questions per hour reached. Try again later.",
        )

    try:
        answer, citations, answerable = await report_chat.answer(digest, request.messages)
    except report_chat.ChatUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The report assistant couldn't answer just now. Try again in a moment.",
        ) from None

    return ReportChatResponse(
        answer=answer,
        citations=citations,
        answerable=answerable,
        context=context,
        context_signature=signature,
    )
