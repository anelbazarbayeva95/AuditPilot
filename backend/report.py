"""Combine the five agents' outputs into one structured audit report.

`combine_report()` is a pure function, unit-testable without running any
agent: weighted overall score, per-category results, the cross-category
action plan, and base64 screenshots.
"""

from __future__ import annotations

import base64
import logging
from typing import Optional

from actions import build_action_plan
from labels import humanize, round_half_up, round_tenth_half_up
from models.schemas import (
    AuditCategory,
    AuditResult,
    CategoryResult,
    ElementBox,
    Recommendation,
    ReportSummary,
    ScoreStatus,
    StructuredAuditReport,
)
from screenshot import PageScreenshots

_SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}

# An equal-weight mean is transparent but says that a broken form label and a
# weak headline matter equally, which isn't true for either users or the
# business. These weights are declared here, renormalized over whichever
# categories actually produced a score, and printed in the report — the point
# isn't that they're the only defensible split, it's that they're visible and
# arguable instead of implicit.
CATEGORY_WEIGHTS: dict[str, float] = {
    "accessibility": 0.25,
    "performance": 0.25,
    "seo": 0.20,
    "copy": 0.15,
    "visual": 0.15,
}

logger = logging.getLogger(__name__)


def combine_report(
    audit_result: AuditResult,
    performance: CategoryResult,
    visual: Optional[CategoryResult] = None,
    screenshots: Optional[PageScreenshots] = None,
) -> StructuredAuditReport:
    """Pure combining logic — unit testable without running any agent.

    `visual`/`screenshots` default to "not run", for callers that only have
    the rule-based results.
    """
    visual = visual or CategoryResult(
        category=AuditCategory.VISUAL,
        score=None,
        score_status=ScoreStatus.NOT_RUN,
        summary="Not run",
        recommendations=[],
        raw_data=None,
    )

    categories = {
        "accessibility": audit_result.accessibility,
        "seo": audit_result.seo,
        "performance": performance,
        "copy": audit_result.copy,
        "visual": visual,
    }
    category_scores = {name: result.score for name, result in categories.items()}
    overall_score, weights, excluded, explanation = _weighted_overall(categories)

    recommendations: list[Recommendation] = [
        *audit_result.accessibility.recommendations,
        *audit_result.seo.recommendations,
        *performance.recommendations,
        *audit_result.copy.recommendations,
        *visual.recommendations,
    ]
    recommendations.sort(key=lambda r: _SEVERITY_RANK.get(r.severity.value, 99))

    issue_counts: dict[str, int] = {}
    for rec in recommendations:
        issue_counts[rec.severity.value] = issue_counts.get(rec.severity.value, 0) + 1

    if excluded:
        logger.info("report.combine categories_excluded=%s", excluded)

    action_plan, kpi_notes = build_action_plan(categories)

    return StructuredAuditReport(
        summary=ReportSummary(
            overall_score=overall_score,
            category_scores=category_scores,
            issue_counts=issue_counts,
            weights=weights,
            excluded_categories=excluded,
            score_explanation=explanation,
        ),
        accessibility=audit_result.accessibility,
        seo=audit_result.seo,
        performance=performance,
        copy=audit_result.copy,
        visual=visual,
        recommendations=recommendations,
        action_plan=action_plan,
        kpi_notes=kpi_notes,
        screenshot_full_page_base64=_b64(screenshots.full_page_png) if screenshots else None,
        screenshot_viewport_base64=_b64(screenshots.viewport_png) if screenshots else None,
        screenshot_quality=screenshots.quality if screenshots else None,
        element_boxes=_boxes_for_findings(screenshots, recommendations),
    )


def _boxes_for_findings(
    screenshots: Optional[PageScreenshots], recommendations: list[Recommendation]
) -> list[ElementBox]:
    """Keep the measured boxes a finding actually refers to, one per selector.

    A degraded capture contributes none: outlining an element on a screenshot
    that doesn't show the page would be drawing on the wrong picture.
    """
    if screenshots is None or (screenshots.quality and screenshots.quality.is_degraded):
        return []
    wanted = {rec.selector for rec in recommendations if rec.selector}
    seen: set[str] = set()
    kept = []
    for box in screenshots.element_boxes:
        if box.selector in wanted and box.selector not in seen:
            seen.add(box.selector)
            kept.append(box)
    return kept


def _weighted_overall(
    categories: dict[str, CategoryResult],
) -> tuple[Optional[float], dict[str, float], dict[str, str], Optional[str]]:
    """Weighted overall score, plus the weights, the exclusions, and the arithmetic.

    A category with no score is dropped from the calculation and the weights
    renormalize over what's left — but the drop is *recorded* rather than
    silently absorbed. Averaging four categories and presenting the result as
    an audit of five is the quiet version of overstating coverage.
    """
    included: dict[str, float] = {}
    excluded: dict[str, str] = {}

    for name, result in categories.items():
        if result.score is not None and result.score_status is ScoreStatus.SCORED:
            included[name] = CATEGORY_WEIGHTS.get(name, 0.0)
        elif result.score_status is ScoreStatus.INSUFFICIENT_EVIDENCE:
            excluded[name] = "insufficient evidence"
        elif result.summary and result.summary.startswith("Analysis failed:"):
            excluded[name] = "analysis failed"
        else:
            excluded[name] = "not run"

    total_weight = sum(included.values())
    if not included or total_weight <= 0:
        return None, {}, excluded, "No category produced a score, so no overall score is reported."

    normalized = {name: weight / total_weight for name, weight in included.items()}
    # Rounded once, here, and everything shown derives from this value: the
    # stored score, the total printed below, and the headline number. Rounding
    # the raw 85.45 for the explanation (85) while the headline rounded the
    # stored 85.5 (86) made the report contradict itself on its first page.
    overall = round_tenth_half_up(
        sum(categories[name].score * weight for name, weight in normalized.items())
    )

    # The printed arithmetic has to reproduce the printed answer. Rounding the
    # weights to whole percents doesn't: 29% + 24% + 29% + 18% of those scores
    # sums to 61.7, not the 61.3 actually computed, so a reader checking the
    # maths finds it doesn't add up — in a report whose whole argument is that
    # its numbers are checkable. Weights are shown to one decimal, each
    # contribution is shown, and the total is stated before rounding.
    parts = [
        f"{humanize(name)} {round_half_up(categories[name].score):g} x "
        f"{round_tenth_half_up(weight * 100):.1f}% "
        f"({round_tenth_half_up(categories[name].score * weight):.1f})"
        for name, weight in normalized.items()
    ]
    explanation = (
        f"Weighted average: {' + '.join(parts)} = {overall:.1f}, "
        f"reported as {round_half_up(overall):g}/100."
    )
    if excluded:
        excluded_text = ", ".join(f"{humanize(name)} ({why})" for name, why in excluded.items())
        explanation += f" Excluded: {excluded_text}. Weights renormalized over the rest."

    return overall, normalized, excluded, explanation


def _b64(png_bytes: bytes) -> str:
    return base64.b64encode(png_bytes).decode("ascii")
