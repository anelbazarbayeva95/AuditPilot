"""Tests for JobManager. No network, Chrome or Gemini needed: all fakes."""

from __future__ import annotations

import asyncio

import pytest

import jobs
from jobs import JobManager, JobQueueFull
from report_signing import verify_report
from models.schemas import AuditCategory, AuditStatus, CategoryResult, ScoreStatus, ScrapedPageData, ScreenshotQuality
from scraper import ScraperError
from screenshot import PageScreenshots, ScreenshotError


class FakeAgent:
    def __init__(self, category: AuditCategory, score: float | None = 90.0, error: Exception | None = None, delay: float = 0.0):
        self.category = category
        self._score = score
        self._error = error
        self._delay = delay

    async def analyze(self, url: str, context: dict) -> CategoryResult:
        if self._delay:
            await asyncio.sleep(self._delay)
        if self._error is not None:
            raise self._error
        return CategoryResult(category=self.category, score=self._score, summary="ok")


async def fake_scrape_ok(url: str) -> ScrapedPageData:
    return ScrapedPageData(url=url, title="Example")


async def fake_scrape_fails(url: str) -> ScrapedPageData:
    raise ScraperError(f"could not load {url}")


async def fake_screenshot_ok(url: str, box_selectors=()) -> PageScreenshots:
    return PageScreenshots(full_page_png=b"full-page-bytes", viewport_png=b"viewport-bytes")


async def fake_screenshot_fails(url: str, box_selectors=()) -> PageScreenshots:
    raise ScreenshotError(f"could not screenshot {url}")


def make_manager(**agent_kwargs) -> JobManager:
    return JobManager(
        accessibility_agent=agent_kwargs.get("accessibility") or FakeAgent(AuditCategory.ACCESSIBILITY),
        seo_agent=agent_kwargs.get("seo") or FakeAgent(AuditCategory.SEO),
        copy_agent=agent_kwargs.get("copy") or FakeAgent(AuditCategory.COPY),
        performance_agent=agent_kwargs.get("performance") or FakeAgent(AuditCategory.PERFORMANCE),
        visual_agent=agent_kwargs.get("visual") or FakeAgent(AuditCategory.VISUAL),
        scrape_fn=agent_kwargs.get("scrape_fn", fake_scrape_ok),
        screenshot_fn=agent_kwargs.get("screenshot_fn", fake_screenshot_ok),
        max_concurrent=agent_kwargs.get("max_concurrent"),
        max_pending=agent_kwargs.get("max_pending"),
        job_ttl_seconds=agent_kwargs.get("job_ttl_seconds", 3600),
        max_jobs=agent_kwargs.get("max_jobs", 100),
    )


async def wait_for_completion(manager: JobManager, job_id: str, timeout: float = 2.0):
    async def poll():
        while True:
            job = manager.get_job(job_id)
            if job.status in (AuditStatus.COMPLETED, AuditStatus.FAILED):
                return job
            await asyncio.sleep(0.01)

    return await asyncio.wait_for(poll(), timeout=timeout)


class TestJobLifecycle:
    async def test_unknown_job_returns_none(self):
        manager = make_manager()
        assert manager.get_job("does-not-exist") is None

    async def test_job_starts_pending_with_all_steps_pending(self):
        manager = make_manager()
        job_id = manager.create_job("https://example.com")
        job = manager.get_job(job_id)
        assert job.id == job_id
        assert job.status in (AuditStatus.PENDING, AuditStatus.RUNNING)
        assert set(job.progress) == {"scrape", "accessibility", "seo", "copy", "performance", "visual"}
        await wait_for_completion(manager, job_id)  # drain the background task before the loop closes

    async def test_job_completes_with_all_steps_completed(self):
        manager = make_manager()
        job_id = manager.create_job("https://example.com")
        job = await wait_for_completion(manager, job_id)

        assert job.status == AuditStatus.COMPLETED
        assert all(v == "completed" for v in job.progress.values())
        assert job.result is not None
        assert job.result.summary.overall_score == 90.0
        assert job.result.visual.score == 90.0
        assert job.result.screenshot_full_page_base64 is not None
        assert job.result.screenshot_viewport_base64 is not None

    async def test_scrape_failure_marks_job_failed(self):
        manager = make_manager(scrape_fn=fake_scrape_fails)
        job_id = manager.create_job("https://example.com")
        job = await wait_for_completion(manager, job_id)

        assert job.status == AuditStatus.FAILED
        assert job.progress["scrape"] == "failed"
        assert "could not load" in job.error
        # Agent steps never started.
        assert job.progress["accessibility"] == "pending"
        assert job.progress["visual"] == "pending"

    async def test_one_agent_failure_is_isolated(self):
        manager = make_manager(copy=FakeAgent(AuditCategory.COPY, error=RuntimeError("gemini down")))
        job_id = manager.create_job("https://example.com")
        job = await wait_for_completion(manager, job_id)

        assert job.status == AuditStatus.COMPLETED
        assert job.progress["copy"] == "failed"
        assert job.progress["accessibility"] == "completed"
        assert job.result.copy.score is None
        assert job.result.accessibility.score == 90.0

    async def test_visual_agent_failure_is_isolated(self):
        manager = make_manager(visual=FakeAgent(AuditCategory.VISUAL, error=RuntimeError("gemini vision down")))
        job_id = manager.create_job("https://example.com")
        job = await wait_for_completion(manager, job_id)

        assert job.status == AuditStatus.COMPLETED
        assert job.progress["visual"] == "failed"
        assert job.result.visual.score is None
        assert "gemini vision down" in job.result.visual.summary
        # Screenshots were captured fine even though the Gemini call failed.
        assert job.result.screenshot_full_page_base64 is not None
        # Other steps still completed normally.
        assert job.progress["accessibility"] == "completed"

    async def test_screenshot_capture_failure_is_isolated(self):
        manager = make_manager(screenshot_fn=fake_screenshot_fails)
        job_id = manager.create_job("https://example.com")
        job = await wait_for_completion(manager, job_id)

        assert job.status == AuditStatus.COMPLETED
        assert job.progress["visual"] == "failed"
        assert job.result.visual.score is None
        assert "could not screenshot" in job.result.visual.summary
        assert job.result.screenshot_full_page_base64 is None
        # Screenshot capture failing doesn't touch the other, independent steps.
        assert job.progress["accessibility"] == "completed"

    async def test_faster_agent_reports_progress_before_slower_one_finishes(self):
        manager = make_manager(
            accessibility=FakeAgent(AuditCategory.ACCESSIBILITY, delay=0.01),
            copy=FakeAgent(AuditCategory.COPY, delay=0.2),
        )
        job_id = manager.create_job("https://example.com")

        # Poll early: accessibility (fast) should complete well before copy (slow).
        await asyncio.sleep(0.08)
        job = manager.get_job(job_id)
        assert job.progress["accessibility"] == "completed"
        assert job.progress["copy"] in ("running", "pending")

        await wait_for_completion(manager, job_id)


class TestConcurrencyLimit:
    async def test_jobs_past_the_limit_wait_pending_until_a_slot_frees(self):
        slow = FakeAgent(AuditCategory.PERFORMANCE, delay=0.2)
        manager = make_manager(performance=slow, max_concurrent=1)
        first = manager.create_job("https://example.com/one")
        second = manager.create_job("https://example.com/two")
        await asyncio.sleep(0.05)

        assert manager.get_job(first).status is AuditStatus.RUNNING
        assert manager.get_job(second).status is AuditStatus.PENDING
        assert all(state == "pending" for state in manager.get_job(second).progress.values())

        assert (await wait_for_completion(manager, first)).status is AuditStatus.COMPLETED
        assert (await wait_for_completion(manager, second)).status is AuditStatus.COMPLETED

    async def test_no_limit_by_default(self):
        manager = make_manager(performance=FakeAgent(AuditCategory.PERFORMANCE, delay=0.2))
        first = manager.create_job("https://example.com/one")
        second = manager.create_job("https://example.com/two")
        await asyncio.sleep(0.05)
        assert manager.get_job(first).status is AuditStatus.RUNNING
        assert manager.get_job(second).status is AuditStatus.RUNNING


def degraded_quality() -> ScreenshotQuality:
    return ScreenshotQuality(
        status="degraded", dominant_color_pct=71.3, uniform_row_pct=64.3, content_top_pct=82.0,
        reason="The page did not finish rendering before capture: 71% of the image is a single flat color.",
    )


class TestDegradedScreenshot:
    async def test_visual_agent_is_not_run_on_a_degraded_render(self):
        """The failure this exists to prevent: judging a page from a blank capture."""
        calls = []

        class SpyVisualAgent:
            category = AuditCategory.VISUAL

            async def analyze(self, url, context):
                calls.append(url)
                raise AssertionError("VisualAgent must not run on a degraded capture")

        async def degraded_screenshots(url, box_selectors=()):
            return PageScreenshots(full_page_png=b"full", viewport_png=b"viewport", quality=degraded_quality())

        manager = make_manager(visual=SpyVisualAgent(), screenshot_fn=degraded_screenshots)
        job = await wait_for_completion(manager, manager.create_job("https://example.com"))

        assert calls == []
        assert job.result.visual.score is None
        assert job.result.visual.score_status is ScoreStatus.INSUFFICIENT_EVIDENCE
        # Disclosed, not hidden: the capture is kept as documentation of the failure.
        assert job.result.screenshot_quality.is_degraded
        assert job.result.screenshot_viewport_base64 is not None


class TestBoundedStore:
    async def test_queue_full_is_refused(self):
        manager = make_manager(
            max_concurrent=1,
            max_pending=1,
            accessibility=FakeAgent(AuditCategory.ACCESSIBILITY, delay=0.2),
        )
        manager.create_job("https://example.com/1")  # takes the slot
        await asyncio.sleep(0.01)
        manager.create_job("https://example.com/2")  # waits
        with pytest.raises(JobQueueFull):
            manager.create_job("https://example.com/3")

    async def test_finished_jobs_expire(self):
        manager = make_manager(job_ttl_seconds=0.05)
        job_id = manager.create_job("https://example.com")
        await wait_for_completion(manager, job_id)
        await asyncio.sleep(0.1)
        assert manager.get_job(job_id) is None

    async def test_oldest_finished_jobs_dropped_beyond_the_cap(self):
        manager = make_manager(max_jobs=2)
        ids = []
        for i in range(3):
            ids.append(manager.create_job(f"https://example.com/{i}"))
            await wait_for_completion(manager, ids[-1])
            await asyncio.sleep(0.01)
        latest = manager.create_job("https://example.com/next")  # triggers eviction
        assert manager.get_job(ids[0]) is None
        assert manager.get_job(ids[2]) is not None
        await wait_for_completion(manager, latest)  # don't leave it running past the test


class TestNeverStuckRunning:
    async def test_an_unexpected_error_after_the_scrape_fails_the_job(self, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("combine_report exploded")

        monkeypatch.setattr(jobs, "combine_report", boom)
        manager = make_manager()
        job = await wait_for_completion(manager, manager.create_job("https://example.com"))
        assert job.status is AuditStatus.FAILED
        assert "exploded" not in job.error  # internals stay in the logs
        assert all(state in ("completed", "failed") for state in job.progress.values())


async def test_finished_report_is_signed():
    manager = make_manager()
    job = await wait_for_completion(manager, manager.create_job("https://example.com"))
    assert job.result.signature
    assert verify_report(job.result)


async def test_axe_flagged_elements_are_measured_on_the_screenshot_and_the_engine_recorded():
    """The elements axe-core flagged are the ones the capture measures boxes for,
    and Methodology names the engine version that produced the findings."""
    from models.schemas import AxeNode, AxeRuleResult, AxeRun

    async def scrape_with_axe(url):
        rule = AxeRuleResult(id="image-alt", help="Images must have alternative text", node_count=2,
                             nodes=[AxeNode(selector="html > body > img"), AxeNode(target="iframe >>> img")])
        return ScrapedPageData(url=url, title="Example", axe=AxeRun(version="4.14.1", violations=[rule]))

    asked = []

    async def screenshot(url, box_selectors=()):
        asked.append(list(box_selectors))
        return await fake_screenshot_ok(url)

    manager = make_manager(scrape_fn=scrape_with_axe, screenshot_fn=screenshot)
    job = await wait_for_completion(manager, manager.create_job("https://example.com"))

    assert asked == [["html > body > img"]]  # an element in an iframe has no document selector
    assert job.result.run_context.accessibility_engine.startswith("axe-core 4.14.1")


async def test_no_axe_run_records_no_engine():
    manager = make_manager()
    job = await wait_for_completion(manager, manager.create_job("https://example.com"))
    assert job.result.run_context.accessibility_engine is None
