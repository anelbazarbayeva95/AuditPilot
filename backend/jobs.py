"""Background report jobs: the audit pipeline, run so the frontend can poll real progress.

JobManager starts each audit in a background asyncio task and exposes
incremental progress ("scrape", "accessibility", "seo", "copy",
"performance", "visual": pending -> running -> completed/failed) via an
in-memory job store, polled through GET /report/jobs/{id}.

The store is bounded: finished jobs expire after `job_ttl_seconds`, the
oldest finished jobs are dropped beyond `max_jobs`, and new jobs are refused
(JobQueueFull) once `max_pending` are waiting. Each finished report holds
full-page screenshots, so an unbounded store is a memory leak on the single
instance this runs on. A job always ends completed or failed: an unexpected
exception anywhere in the pipeline fails the job instead of leaving it
"running" for a client that would poll forever.

Each agent's progress flips to completed/failed the instant *that* agent's
own `await` resolves — since they all run concurrently under one
`asyncio.gather`, this reflects real completion order, not a simulated
countdown. "visual" covers both screenshot capture and the
Gemini vision call as one step, since a visitor only cares whether visual
analysis is done, not that it's internally a two-stage process.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from agents import AccessibilityAgent, CopyAgent, SEOAgent, VisualAgent
from agents.performance import PerformanceAgent
from agents.suggestions import enrich_with_ai_suggestions
from agents.visual import insufficient_evidence_result
from axe_runner import engine_label
from browser_defaults import DESKTOP_USER_AGENT, DESKTOP_VIEWPORT
from gemini_client import GeminiClient
from models.schemas import (
    AuditCategory,
    AuditResult,
    AuditStatus,
    CategoryResult,
    PerformanceRunConfig,
    ReportJob,
    RunContext,
    ScoreStatus,
    ScrapedPageData,
)
from orchestrator import run_agent_safely
from report import combine_report
from report_signing import sign_report
from scraper import SCRAPER_WAIT_UNTIL, ScraperError, scrape_website
from screenshot import PageScreenshots, capture_screenshots

# Stated in every report so its conclusions carry their own limits rather than
# implying a breadth the run never had.
SCOPE_LIMITATIONS = [
    "A single URL was audited; other pages and templates were not tested.",
    "One rendered desktop viewport; mobile and other breakpoints were not tested.",
    "Unauthenticated public page only; no logged-in or personalized states.",
    "Automated checks and model judgment only; no manual verification pass.",
    "Performance is a single lab run, not field data from real users.",
]

# 1.1: Accessibility findings come from axe-core (scored once per failing
# rule), with undecidable rules listed for manual review.
REPORT_VERSION = "1.1"

ScrapeFn = Callable[[str], Awaitable[ScrapedPageData]]
ScreenshotFn = Callable[[str], Awaitable[PageScreenshots]]

_STEPS = ("scrape", "accessibility", "seo", "copy", "performance", "visual")

logger = logging.getLogger(__name__)


class JobQueueFull(Exception):
    """Raised by create_job when too many audits are already waiting."""


def _build_run_context(
    url: str,
    started_at: datetime,
    page_data: ScrapedPageData,
    performance: CategoryResult,
) -> RunContext:
    """Record how this audit was actually produced.

    Everything here is read back from the run rather than assumed: the URL that
    was really landed on, the status it returned, and the conditions Lighthouse
    reported for itself. That's what makes the report's numbers reproducible
    instead of merely stated.
    """
    performance_run = None
    raw = performance.raw_data or {}
    if isinstance(raw.get("run_config"), dict):
        performance_run = PerformanceRunConfig(**raw["run_config"])

    return RunContext(
        started_at=started_at,
        finished_at=datetime.now(timezone.utc),
        requested_url=url,
        final_url=page_data.final_url,
        http_status=page_data.http_status,
        viewport=f"{DESKTOP_VIEWPORT['width']}x{DESKTOP_VIEWPORT['height']}",
        user_agent=DESKTOP_USER_AGENT,
        scraper_wait_until=SCRAPER_WAIT_UNTIL,
        accessibility_engine=engine_label(page_data.axe.version) if page_data.axe else None,
        performance_run=performance_run,
        scope_limitations=list(SCOPE_LIMITATIONS),
        report_version=REPORT_VERSION,
    )


def _axe_selectors(page_data: ScrapedPageData) -> list[str]:
    """Selectors of the elements axe-core flagged, for the screenshot outlines."""
    if page_data.axe is None:
        return []
    return [node.selector for rule in page_data.axe.violations for node in rule.nodes if node.selector]


class JobManager:
    """Creates and tracks background /report jobs. Agents/scrape_fn are injectable for tests."""

    def __init__(
        self,
        accessibility_agent: Optional[AccessibilityAgent] = None,
        seo_agent: Optional[SEOAgent] = None,
        copy_agent: Optional[CopyAgent] = None,
        performance_agent: Optional[PerformanceAgent] = None,
        visual_agent: Optional[VisualAgent] = None,
        scrape_fn: Optional[ScrapeFn] = None,
        screenshot_fn: Optional[ScreenshotFn] = None,
        gemini_client: Optional[GeminiClient] = None,
        max_concurrent: Optional[int] = None,
        max_pending: Optional[int] = None,
        job_ttl_seconds: float = 3600,
        max_jobs: int = 100,
    ) -> None:
        self._accessibility_agent = accessibility_agent or AccessibilityAgent()
        self._seo_agent = seo_agent or SEOAgent()
        self._copy_agent = copy_agent or CopyAgent()
        self._performance_agent = performance_agent or PerformanceAgent()
        self._visual_agent = visual_agent or VisualAgent()
        self._scrape_fn = scrape_fn or scrape_website
        self._screenshot_fn = screenshot_fn or capture_screenshots
        # Separate from any agent's own client — this one powers the
        # best-effort ai_suggestion enrichment pass (see agents/suggestions.py),
        # not a whole category's analysis, so a missing key/network failure
        # here should never affect accessibility/SEO scoring.
        self._gemini_client = gemini_client or GeminiClient()
        self._jobs: dict[str, ReportJob] = {}
        # Each audit runs up to three Chromium processes at once (scrape,
        # screenshots, Lighthouse). On a single small instance, such as the
        # one Cloud Run deployment that holds these in-memory jobs, too many
        # concurrent audits run it out of memory and every in-flight job is
        # lost. Jobs past the limit wait as "pending" until a slot frees.
        # None means no limit.
        self._slots = asyncio.Semaphore(max_concurrent) if max_concurrent else None
        self._max_pending = max_pending
        self._job_ttl_seconds = job_ttl_seconds
        self._max_jobs = max_jobs
        self._finished_at: dict[str, float] = {}
        # asyncio keeps only a weak reference to tasks; holding them here
        # stops a running audit from being garbage-collected mid-flight.
        self._tasks: set[asyncio.Task] = set()

    def create_job(self, url: str) -> str:
        """Registers a new job and kicks off its background run. Returns the job id.

        Raises JobQueueFull when `max_pending` jobs are already waiting.
        """
        self._evict_expired()
        if self._max_pending is not None:
            pending = sum(1 for j in self._jobs.values() if j.status == AuditStatus.PENDING)
            if pending >= self._max_pending:
                raise JobQueueFull(f"{pending} audits are already waiting")
        job_id = str(uuid.uuid4())
        self._jobs[job_id] = ReportJob(
            id=job_id,
            url=url,
            status=AuditStatus.PENDING,
            progress={step: "pending" for step in _STEPS},
        )
        task = asyncio.create_task(self._run_when_slot_free(job_id, url))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job_id

    async def _run_when_slot_free(self, job_id: str, url: str) -> None:
        try:
            if self._slots is None:
                await self._run(job_id, url)
            else:
                async with self._slots:
                    await self._run(job_id, url)
        except Exception as exc:  # noqa: BLE001 - a job must never stay "running"
            job = self._jobs.get(job_id)
            if job is not None:
                job.status = AuditStatus.FAILED
                job.error = "The audit hit an unexpected error while building the report."
                for step, state in job.progress.items():
                    if state in ("pending", "running"):
                        job.progress[step] = "failed"
            logger.exception("job.crashed job_id=%s url=%s error=%s", job_id, url, exc)
        finally:
            self._finished_at[job_id] = time.monotonic()

    def get_job(self, job_id: str) -> Optional[ReportJob]:
        self._evict_expired()
        return self._jobs.get(job_id)

    def _evict_expired(self) -> None:
        now = time.monotonic()
        for job_id, finished in list(self._finished_at.items()):
            if now - finished > self._job_ttl_seconds:
                self._drop(job_id)
        # Beyond the cap, drop the oldest finished jobs. Running and pending
        # jobs are never dropped: a client is waiting on them.
        overflow = len(self._jobs) - self._max_jobs
        if overflow > 0:
            for job_id, _ in sorted(self._finished_at.items(), key=lambda kv: kv[1])[:overflow]:
                self._drop(job_id)

    def _drop(self, job_id: str) -> None:
        self._jobs.pop(job_id, None)
        self._finished_at.pop(job_id, None)

    async def _run(self, job_id: str, url: str) -> None:
        job = self._jobs[job_id]
        job.status = AuditStatus.RUNNING
        job.progress["scrape"] = "running"
        job_started = time.perf_counter()
        started_at = datetime.now(timezone.utc)
        logger.info("job.start job_id=%s url=%s", job_id, url)

        scrape_started = time.perf_counter()
        try:
            page_data = await self._scrape_fn(url)
        except ScraperError as exc:
            job.progress["scrape"] = "failed"
            job.status = AuditStatus.FAILED
            job.error = str(exc)
            logger.warning(
                "job.failed job_id=%s url=%s stage=scrape duration=%.2fs error=%s",
                job_id, url, time.perf_counter() - scrape_started, exc,
            )
            return
        except Exception as exc:  # noqa: BLE001 - guard against unexpected scrape failures
            job.progress["scrape"] = "failed"
            job.status = AuditStatus.FAILED
            job.error = f"Unexpected error scraping '{url}': {exc}"
            logger.warning(
                "job.failed job_id=%s url=%s stage=scrape duration=%.2fs error=%s",
                job_id, url, time.perf_counter() - scrape_started, exc,
            )
            return

        job.progress["scrape"] = "completed"
        logger.info(
            "job.step_done job_id=%s step=scrape duration=%.2fs", job_id, time.perf_counter() - scrape_started
        )
        context = {"page_data": page_data}

        async def tracked(step: str, coro: Awaitable[CategoryResult]) -> tuple[str, CategoryResult]:
            job.progress[step] = "running"
            result = await coro
            # run_agent_safely() marks a real agent failure with this exact
            # summary prefix; a legitimate result with score=None (e.g. Gemini
            # omitting the optional `score` field) should still read "completed".
            failed = bool(result.summary) and result.summary.startswith("Analysis failed:")
            job.progress[step] = "failed" if failed else "completed"
            return step, result

        async def tracked_visual() -> tuple[CategoryResult, Optional[PageScreenshots]]:
            job.progress["visual"] = "running"
            result, screenshots = await self._run_visual_safely(url, _axe_selectors(page_data))
            failed = bool(result.summary) and result.summary.startswith("Analysis failed:")
            job.progress["visual"] = "failed" if failed else "completed"
            return result, screenshots

        accessibility_outcome, seo_outcome, copy_outcome, performance_outcome, (visual, screenshots) = (
            await asyncio.gather(
                tracked("accessibility", run_agent_safely(self._accessibility_agent, url, context)),
                tracked("seo", run_agent_safely(self._seo_agent, url, context)),
                tracked("copy", run_agent_safely(self._copy_agent, url, context)),
                tracked("performance", run_agent_safely(self._performance_agent, url, {})),
                tracked_visual(),
            )
        )
        outcomes = dict([accessibility_outcome, seo_outcome, copy_outcome, performance_outcome])

        try:
            outcomes["accessibility"], outcomes["seo"] = await enrich_with_ai_suggestions(
                page_data, outcomes["accessibility"], outcomes["seo"], self._gemini_client
            )
        except Exception as exc:  # noqa: BLE001 - enrichment is a bonus, never a reason to fail the job
            logger.warning("job.suggestion_enrichment_failed job_id=%s url=%s error=%s", job_id, url, exc)

        audit_result = AuditResult(
            accessibility=outcomes["accessibility"], seo=outcomes["seo"], copy=outcomes["copy"]
        )
        report = combine_report(audit_result, outcomes["performance"], visual, screenshots)
        report.run_context = _build_run_context(
            url, started_at, page_data, outcomes["performance"]
        )
        # Signed last, over the finished content, so the PDF endpoint can tell
        # a report this server produced from one a client made up.
        job.result = sign_report(report)
        job.status = AuditStatus.COMPLETED
        logger.info(
            "job.done job_id=%s url=%s duration=%.2fs overall_score=%s progress=%s",
            job_id, url, time.perf_counter() - job_started, job.result.summary.overall_score, job.progress,
        )

    async def _run_visual_safely(
        self, url: str, box_selectors: Sequence[str] = ()
    ) -> tuple[CategoryResult, Optional[PageScreenshots]]:
        """Capture screenshots, then run VisualAgent — each stage isolated on its own.

        A capture failure (e.g. Playwright unavailable) or a VisualAgent
        failure (e.g. Gemini unreachable) each yield a score=None
        CategoryResult rather than failing the whole job.
        """
        try:
            screenshots = await self._screenshot_fn(url, box_selectors=box_selectors)
        except Exception as exc:  # noqa: BLE001 - guard against unexpected capture failures
            return (
                CategoryResult(
                    category=AuditCategory.VISUAL,
                    score=None,
                    score_status=ScoreStatus.NOT_RUN,
                    summary=f"Analysis failed: {exc}",
                    recommendations=[],
                    raw_data=None,
                ),
                None,
            )

        # Same rule as report.py's builder: a render we can't verify is not
        # evidence, and a visual assessment written from a blank capture would
        # contradict the very screenshot printed beside it.
        if screenshots.quality is not None and screenshots.quality.is_degraded:
            logger.info(
                "job.visual_skipped url=%s reason=degraded_render detail=%s",
                url, screenshots.quality.reason,
            )
            return insufficient_evidence_result(screenshots.quality), screenshots

        result = await run_agent_safely(self._visual_agent, url, {"screenshots": screenshots})
        return result, screenshots
