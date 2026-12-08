"""Failure isolation for the audit agents (used by jobs.py)."""

from __future__ import annotations

import logging
import time

from agents.base import BaseAgent
from models.schemas import CategoryResult

logger = logging.getLogger(__name__)


async def run_agent_safely(agent: BaseAgent, url: str, context: dict) -> CategoryResult:
    """Run one agent, isolating its failure so it can't take down the whole audit.

    A failing agent (Gemini unreachable, Lighthouse unable to launch Chrome)
    yields CategoryResult(score=None, summary="Analysis failed: ..."), and the
    report drops that category from the overall score and says so. jobs.py
    keys its per-step "failed" progress off that summary prefix.
    """
    category = agent.category.value
    started = time.perf_counter()
    logger.info("agent.start category=%s url=%s", category, url)

    try:
        result = await agent.analyze(url, context)
    except Exception as exc:  # noqa: BLE001 - deliberately broad: isolate any agent failure
        duration = time.perf_counter() - started
        logger.warning(
            "agent.failed category=%s url=%s duration=%.2fs error=%s", category, url, duration, exc
        )
        return CategoryResult(
            category=agent.category,
            score=None,
            summary=f"Analysis failed: {exc}",
            recommendations=[],
            raw_data=None,
        )

    duration = time.perf_counter() - started
    logger.info(
        "agent.done category=%s url=%s duration=%.2fs score=%s recommendations=%d",
        category, url, duration, result.score, len(result.recommendations),
    )
    return result
