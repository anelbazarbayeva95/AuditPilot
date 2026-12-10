"""PDF audit report: an HTML template, printed by headless Chromium.

The structure is deliberate, and it is not the order the data happens to arrive
in: Cover, Executive summary (with the scorecard), Priority action plan,
Category findings, Methodology, Appendix. A reader who stops after page two
should still have the result, the risks, and the plan; a reader who wants to
check the work can keep going to the evidence and the conditions it was
gathered under.

Three rules run through the whole module:

- Nothing is printed twice. Findings live in their category section; the action
  plan is a ranked, de-duplicated synthesis, not a second copy of the list.
- Machine identifiers never reach prose. Everything user-visible goes through
  labels.humanize(); raw check ids and selectors live in the appendix.
- Measured facts and model judgments are visibly different things. Each finding
  carries a provenance tag (measured / AI judgment / withheld), because a
  report that presents "LCP is 4820 ms" and "the hero feels unbalanced" in the
  same voice is asking to be trusted on both equally.

Why HTML and Chromium rather than a PDF library: the earlier ReportLab renderer
could not produce a tagged PDF, which is an odd thing to hand over in a report
that grades other people on accessibility. Chromium writes a structure tree,
document language and outline from ordinary semantic HTML, and the same
headless browser is already in the image for scraping. The split is clean:
`build_report_context()` decides what the report says (pure, unit-tested),
`render_report_html()` lays it out (pure), and only
`build_pdf_report_from_structured()` touches a browser.

The page is rendered with JavaScript disabled, every network request refused,
and a Content-Security-Policy that admits only inline styles and data: URIs.
Its text comes from the audited site, so it is treated as hostile: Jinja's
autoescaping keeps quoted markup like `<title>` as text, and nothing in the
document can fetch or run anything even if escaping were somehow bypassed.
"""

from __future__ import annotations

import base64
import io
import logging
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

from jinja2 import Environment, FileSystemLoader, select_autoescape

from actions import build_action_plan
from labels import format_report_datetime, humanize, pluralize, round_half_up, score_band
from models.schemas import (
    ActionItem,
    CategoryResult,
    DetectionMethod,
    ElementBox,
    Recommendation,
    ReportSummary,
    RunContext,
    ScoreStatus,
    ScreenshotQuality,
    Severity,
    StructuredAuditReport,
    count_flagged,
    count_flagged_by_severity,
)

logger = logging.getLogger(__name__)

_TEMPLATE_DIR = Path(__file__).parent / "report_template"
_REPORT_TITLE = "Website Audit Report"
_MAX_ACTIONS = 10
_MAX_EXAMPLES_PER_FINDING = 3

_SEVERITY_RANK = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}
_TIMING_RANK = {"immediate": 0, "next_sprint": 1, "backlog": 2}
_IMPACT_RANK = {"high": 0, "medium": 1, "low": 2}

# Field-standard thresholds for each measured metric: (good at or below, poor
# above). Core Web Vitals use Google's published values; FCP, TBT and Speed
# Index use Lighthouse's. Mirrored in frontend/src/lib/metrics.ts.
_METRICS: tuple[tuple[str, str, str, str, float, float], ...] = (
    # key, label, short label, unit, good, poor
    ("lcp_ms", "Largest Contentful Paint", "LCP", "ms", 2500, 4000),
    ("cls", "Cumulative Layout Shift", "CLS", "", 0.1, 0.25),
    ("inp_ms", "Interaction to Next Paint", "INP", "ms", 200, 500),
    ("fcp_ms", "First Contentful Paint", "FCP", "ms", 1800, 3000),
    ("tbt_ms", "Total Blocking Time", "TBT", "ms", 200, 600),
    ("speed_index_ms", "Speed Index", "SI", "ms", 3400, 5800),
)


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------

async def build_pdf_report_from_structured(url: str, report: StructuredAuditReport) -> bytes:
    """Render a finished audit as a tagged, bookmarked, page-numbered PDF."""
    context = build_report_context(url, report)
    html = render_report_html(url, report, context=context)
    pdf = await _print_html(html)
    return _with_metadata(pdf, context)


def render_report_html(
    url: str, report: StructuredAuditReport, *, context: Optional[dict] = None
) -> str:
    """The complete, self-contained HTML document the PDF is printed from."""
    context = context or build_report_context(url, report)
    return _environment().get_template("report.html.j2").render(
        **context, css=_stylesheet()
    )


# ---------------------------------------------------------------------------
# View model: what the report says
# ---------------------------------------------------------------------------

@dataclass
class _ReportView:
    url: str
    overall_score: Optional[float]
    categories: list[tuple[str, Optional[CategoryResult]]]
    screenshot_b64: Optional[str] = None
    screenshot_quality: Optional[ScreenshotQuality] = None
    run_context: Optional[RunContext] = None
    summary: Optional[ReportSummary] = None
    action_plan: list[ActionItem] = field(default_factory=list)
    kpi_notes: list[str] = field(default_factory=list)
    element_boxes: dict[str, ElementBox] = field(default_factory=dict)

    @property
    def host(self) -> str:
        parsed = urlparse(self.url)
        return (parsed.netloc or self.url).replace("www.", "")

    @property
    def generated_at(self) -> datetime:
        if self.run_context and self.run_context.finished_at:
            return self.run_context.finished_at
        return datetime.now(timezone.utc)

    def all_recommendations(self) -> list[Recommendation]:
        return [
            rec for _, cat in self.categories if cat is not None for rec in cat.recommendations
        ]


@dataclass
class _Group:
    """One finding, with every element it was observed on.

    Eight buttons with no accessible name are eight real problems and one
    decision, so they're counted honestly and presented once, with examples —
    rather than as eight near-identical cards a reader learns to skim.
    """

    title: str
    lead: Recommendation
    members: list[Recommendation] = field(default_factory=list)

    @property
    def listed(self) -> int:
        """Occurrences the report carries, one finding each."""
        return len(self.members)

    @property
    def occurrences(self) -> int:
        """Every element observed. axe-core lists a bounded number per rule and
        counts the rest in `Recommendation.occurrences`."""
        return max([self.listed] + [m.occurrences or 0 for m in self.members])


def build_report_context(url: str, report: StructuredAuditReport) -> dict[str, Any]:
    """Everything the template prints, already worded and ranked.

    The template only lays this out; every decision about what is claimed, and
    how strongly, is made here where it can be tested without a browser.
    """
    categories = [
        ("Accessibility", report.accessibility),
        ("SEO", report.seo),
        ("Copy", report.copy),
        ("Performance", report.performance),
        ("Visual", report.visual),
    ]
    # combine_report() populates the plan, but a report built before that field
    # existed won't carry one, and an empty plan would read as "nothing to do"
    # rather than "not computed". Derive it from the findings instead.
    action_plan, kpi_notes = list(report.action_plan), list(report.kpi_notes)
    if not action_plan:
        action_plan, kpi_notes = build_action_plan(
            {name.lower(): cat for name, cat in categories if cat is not None}
        )

    view = _ReportView(
        url=url,
        overall_score=report.summary.overall_score,
        categories=categories,
        screenshot_b64=report.screenshot_viewport_base64,
        screenshot_quality=report.screenshot_quality,
        run_context=report.run_context,
        summary=report.summary,
        action_plan=action_plan,
        kpi_notes=kpi_notes,
        element_boxes={box.selector: box for box in report.element_boxes},
    )
    ctx = view.run_context
    overall = _score_view(view.overall_score)

    return {
        "title": f"{_REPORT_TITLE} — {view.host}",
        "report_title": _REPORT_TITLE,
        "host": view.host,
        "url": view.url,
        "subject": (
            f"Automated accessibility, SEO, performance, copy, and visual audit of {view.url}"
        ),
        "keywords": ", ".join(
            ["website audit", "accessibility", "WCAG", "SEO", "performance", view.host]
        ),
        "generated": format_report_datetime(view.generated_at),
        "overall": overall,
        "ring": _ring(view.overall_score),
        "verdict": _overall_verdict(view),
        "cover_rows": _cover_rows(view),
        "key_messages": _key_messages(view),
        "score_explanation": view.summary.score_explanation if view.summary else None,
        "scorecard": [_scorecard_row(name, cat) for name, cat in view.categories],
        "actions": [_action_view(a) for a in view.action_plan[:_MAX_ACTIONS]],
        "actions_total": len(view.action_plan),
        "kpi_notes": view.kpi_notes,
        "sections": [_category_view(view, name, cat) for name, cat in view.categories],
        "methodology": _methodology(view),
        "appendix": _appendix_rows(view),
        "cover_screenshot": (
            None if view.screenshot_quality and view.screenshot_quality.is_degraded
            else _data_uri(view.screenshot_b64)
        ),
        "viewport": ctx.viewport if ctx and ctx.viewport else None,
        "fonts": _font_faces(),
    }


def _score_view(score: Optional[float]) -> dict[str, Any]:
    return {
        "value": None if score is None else round_half_up(score),
        "text": _fmt_score(score),
        "band": score_band(score),
        "tone": _band_tone(score),
    }


def _band_tone(score: Optional[float]) -> str:
    """CSS modifier for a score band — mirrors getScoreBand() in the dashboard."""
    if score is None:
        return "unknown"
    score = round_half_up(score)  # banded as printed, like score_band()
    if score >= 90:
        return "excellent"
    if score >= 70:
        return "good"
    if score >= 40:
        return "needs-work"
    return "poor"


def _ring(score: Optional[float]) -> dict[str, float]:
    radius = 52.0
    circumference = 2 * math.pi * radius
    filled = 0.0 if score is None else circumference * max(0.0, min(score, 100.0)) / 100
    return {
        "r": radius,
        "circumference": round(circumference, 2),
        "filled": round(filled, 2),
        "gap": round(circumference - filled, 2),
    }


def _cover_rows(view: _ReportView) -> list[tuple[str, str]]:
    ctx = view.run_context
    rows = [
        ("Audited URL", view.url),
        ("Generated", format_report_datetime(view.generated_at)),
        ("Environment", f"Production, {ctx.viewport} desktop viewport" if ctx and ctx.viewport
         else "Production"),
        ("Accessibility target", ctx.wcag_target if ctx else "WCAG 2.2 AA"),
        ("Report version", ctx.report_version if ctx else "1.0"),
        ("Status", "Automated audit — findings not manually verified"),
    ]
    if ctx and ctx.final_url and ctx.final_url != view.url:
        rows.insert(1, ("Resolved to", ctx.final_url))
    return rows


def _key_messages(view: _ReportView) -> list[dict[str, str]]:
    """Primary risk, largest opportunity, audit confidence.

    The report's job isn't to report what the scanner found — it's to tell the
    reader what they now know and what to do about it. These three lines are
    the decision; everything after them is the evidence for it. Each is built
    only from measured values, and any message without support is omitted
    rather than padded out.
    """
    messages: list[dict[str, str]] = []

    top_action = view.action_plan[0] if view.action_plan else None
    if top_action:
        detail = top_action.description
        if top_action.findings_resolved > 1:
            detail = (
                f"{pluralize(top_action.findings_resolved, 'finding')} across "
                f"{', '.join(humanize(c) for c in top_action.categories)} resolve with this one fix."
            )
        messages.append({"label": "Primary risk", "headline": top_action.title, "detail": detail})

    saving = _largest_measured_saving(view)
    if saving:
        messages.append({
            "label": "Largest measured opportunity", "headline": saving[0], "detail": saving[1],
        })

    scored = [name for name, cat in view.categories
              if cat is not None and cat.score_status is ScoreStatus.SCORED]
    excluded = (view.summary.excluded_categories if view.summary else {}) or {}
    detail = (
        " ".join(f"{humanize(name)} was withheld ({why})." for name, why in excluded.items())
        if excluded else "Every category produced evidence that met the quality threshold."
    )
    messages.append({
        "label": "Audit confidence",
        "headline": f"{len(scored)} of {len(view.categories)} categories produced reliable evidence",
        "detail": detail,
    })
    return messages


def _largest_measured_saving(view: _ReportView) -> Optional[tuple[str, str]]:
    """Total the performance savings Lighthouse actually measured, or say nothing.

    Only quantified savings are claimed — an unquantified "big opportunity" is
    the kind of line that gets an audit disbelieved.
    """
    for name, cat in view.categories:
        if name != "Performance" or cat is None:
            continue
        opportunities = (cat.raw_data or {}).get("opportunities") or []
        total_ms = sum(o.get("savings_ms") or 0 for o in opportunities)
        if not total_ms:
            return None
        named = ", ".join(o.get("title", "") for o in opportunities[:2] if o.get("title"))
        return (
            f"Roughly {total_ms / 1000:.1f} s of load time",
            "Measured by Lighthouse on this page" + (f", led by: {named}." if named else "."),
        )
    return None


def _overall_verdict(view: _ReportView) -> str:
    """One sentence a reader can act on, built only from what was measured."""
    recs = view.all_recommendations()
    by_severity = count_flagged_by_severity(recs)
    critical = by_severity.get(Severity.CRITICAL.value, 0)
    high = by_severity.get(Severity.HIGH.value, 0)
    excluded = list(((view.summary.excluded_categories if view.summary else {}) or {}).items())

    if not recs:
        sentence = "No issues were found in the checks performed."
    else:
        # Only name the severities actually present — "high or critical" when
        # every one of them is high describes a document the reader isn't
        # holding.
        if critical and high:
            urgency = (f"{pluralize(critical, 'critical')} and "
                       f"{pluralize(high, 'high-severity finding')}")
        elif critical:
            urgency = pluralize(critical, "critical finding")
        elif high:
            urgency = pluralize(high, "high-priority finding")
        else:
            urgency = "no high or critical findings"
        sentence = (
            f"{pluralize(count_flagged(recs), 'finding')} across "
            f"{pluralize(len({r.category for r in recs}), 'category', 'categories')}, "
            f"including {urgency}."
        )
    if excluded:
        names = ", ".join(f"{humanize(name)} ({why})" for name, why in excluded)
        sentence += f" Not included in the score: {names}."
    return sentence


def _scorecard_row(name: str, cat: Optional[CategoryResult]) -> dict[str, Any]:
    if cat is None:
        return {"name": name, "score": _score_view(None), "score_text": "Not run",
                "short": "Not run", "findings": "—", "provenance": None, "priority": "Re-run"}
    score = _score_view(cat.score if cat.score_status is ScoreStatus.SCORED else None)
    return {
        "name": name,
        "score": score,
        "score_text": _score_cell(cat),
        "short": (score["value"] if score["value"] is not None
                  else "Withheld" if cat.score_status is ScoreStatus.INSUFFICIENT_EVIDENCE
                  else "Not run"),
        "findings": (str(count_flagged(cat.recommendations))
                     if cat.score_status is ScoreStatus.SCORED else "—"),
        "provenance": _category_provenance(cat),
        "priority": _priority_cell(cat),
    }


def _score_cell(cat: CategoryResult) -> str:
    if cat.score_status is ScoreStatus.INSUFFICIENT_EVIDENCE:
        return "Insufficient evidence"
    if cat.score_status is ScoreStatus.NOT_RUN or cat.score is None:
        return "Not run"
    return _fmt_score(cat.score)


def _category_provenance(cat: CategoryResult) -> dict[str, str]:
    """How the category was assessed, as a provenance tag."""
    if cat.score_status is ScoreStatus.INSUFFICIENT_EVIDENCE:
        return _provenance("withheld")
    if cat.score_status is not ScoreStatus.SCORED:
        return {"kind": "withheld", "label": "Not run"}
    method = cat.coverage.method.value if cat.coverage else None
    if method == "ai_assisted":
        return _provenance("judgment")
    if method == "automated":
        return _provenance("measured")
    detections = {r.detection for r in cat.recommendations if r.detection}
    if detections == {DetectionMethod.AI_GENERATED}:
        return _provenance("judgment")
    return _provenance("measured")


def _provenance(kind: str) -> dict[str, str]:
    return {
        "kind": kind,
        "label": {"measured": "Measured", "judgment": "AI judgment",
                  "withheld": "Evidence withheld"}[kind],
    }


def _finding_provenance(rec: Recommendation) -> dict[str, str]:
    # Mirrors provenanceOf() in the dashboard: only a model's output is judgment.
    return _provenance("judgment" if rec.detection is DetectionMethod.AI_GENERATED else "measured")


def _priority_cell(cat: CategoryResult) -> str:
    if cat.score_status is ScoreStatus.INSUFFICIENT_EVIDENCE:
        return "Re-audit before acting"
    if cat.score_status is ScoreStatus.NOT_RUN:
        return "Re-run"
    if any(r.severity in (Severity.CRITICAL, Severity.HIGH) for r in cat.recommendations):
        return "Immediate"
    if cat.recommendations:
        return "Next sprint"
    return "Maintain"


def _action_view(action: ActionItem) -> dict[str, Any]:
    facts = [
        ("Impact", humanize(action.impact)) if action.impact else None,
        ("Effort", humanize(action.effort)) if action.effort else None,
        ("When", humanize(action.timing)) if action.timing else None,
    ]
    return {
        "title": action.title,
        "description": action.description,
        "severity": action.severity.value,
        "severity_label": humanize(action.severity),
        "categories": ", ".join(humanize(c) for c in action.categories),
        "closes": (f"Closes {pluralize(action.findings_resolved, 'finding')}"
                   if action.findings_resolved > 1 else None),
        "saving": f"Saves {action.estimated_saving}" if action.estimated_saving else None,
        "standard": action.primary_standard,
        "validation": action.validation,
        "owner": action.owner,
        "facts": [f for f in facts if f],
        "provenance": _provenance(
            "judgment" if action.detection is DetectionMethod.AI_GENERATED else "measured"
        ),
    }


def _category_view(view: _ReportView, name: str, cat: Optional[CategoryResult]) -> dict[str, Any]:
    if cat is None:
        return {"name": name, "anchor": name.lower(), "missing": True}

    scored = cat.score_status is ScoreStatus.SCORED
    section: dict[str, Any] = {
        "name": name,
        "anchor": name.lower(),
        "missing": False,
        "score": _score_view(cat.score if scored else None),
        "score_text": _score_cell(cat),
        "provenance": _category_provenance(cat),
        "method": humanize(cat.coverage.method) if cat.coverage else None,
        "summary": cat.summary,
        "score_explanation": cat.score_explanation,
        "findings": [_finding_view(g, _locate(view, g)) for g in
                     sorted(_group_recommendations(cat.recommendations), key=_finding_sort_key)],
        "empty_message": _empty_message(cat, name),
        "manual_review": _manual_review_view(cat),
        "insights": _insights(cat) if name in ("Copy", "Visual") else None,
        "metrics": _metrics(cat) if name == "Performance" else None,
        "opportunities": _opportunities(cat) if name == "Performance" else None,
        "screenshot": _screenshot_view(view) if name == "Visual" else None,
    }
    return section


def _empty_message(cat: CategoryResult, name: str = "") -> Optional[str]:
    if cat.recommendations:
        return None
    # "No issues found" is a *result*, and a category that was never assessed
    # doesn't have one. Printing it under a category marked "insufficient
    # evidence" contradicts the disclosure above it and reads as a clean pass.
    if cat.score_status is ScoreStatus.INSUFFICIENT_EVIDENCE:
        return ("No findings were generated because the evidence did not meet the quality "
                "threshold for this category. This is not a clean result.")
    if cat.score_status is ScoreStatus.NOT_RUN:
        return "No findings were generated because this category did not run."
    # Performance findings are threshold breaches; Lighthouse's opportunities
    # are separate measurements and do feed the action plan. "No issues found"
    # beneath a list of measured savings would contradict both.
    if cat.manual_review:
        return ("No rule failed. The items under Needs manual review could not be decided "
                "automatically, so this is not yet a clean result.")
    if name == "Performance" and (cat.raw_data or {}).get("opportunities"):
        return ("No metric crossed its threshold. The opportunities above are measured "
                "improvements, and the action plan draws on them.")
    return "No issues found in this category's checks."


def _finding_sort_key(group: _Group) -> tuple:
    lead = group.lead
    return (
        _TIMING_RANK.get(lead.timing.value if lead.timing else "", 3),
        _IMPACT_RANK.get(lead.impact.value if lead.impact else "", 3),
        _SEVERITY_RANK.get(lead.severity, 9),
        -group.occurrences,
    )


# The location thumbnail: a window onto the viewport capture at 2x, centred on
# the element. Whole-viewport thumbnails made a 36 px icon button a speck.
_LOCATOR_WIDTH_PT = 150.0
_LOCATOR_HEIGHT_PT = 96.0
_LOCATOR_ZOOM = 2.0
_LOCATOR_MIN_MARK_PT = 12.0


def _locate(view: _ReportView, group: _Group) -> Optional[dict[str, Any]]:
    """Where the finding's element is on the captured page, if it was visible.

    Uses only a box measured for the exact selector (see screenshot.py); a
    finding with none gets no thumbnail rather than an approximate one.
    """
    src = _data_uri(view.screenshot_b64)
    aspect = _png_aspect(view.screenshot_b64)
    if not src or not aspect or (view.screenshot_quality and view.screenshot_quality.is_degraded):
        return None
    members = [group.lead] + [m for m in group.members if m is not group.lead]
    visible = [view.element_boxes[m.selector] for m in members
               if m.selector and m.selector in view.element_boxes]
    if not visible:
        return None
    box = visible[0]

    image_w = _LOCATOR_WIDTH_PT * _LOCATOR_ZOOM
    image_h = image_w / aspect
    centre_x = (box.left + box.width / 2) * image_w
    centre_y = (box.top + box.height / 2) * image_h
    offset_x = min(max(centre_x - _LOCATOR_WIDTH_PT / 2, 0), image_w - _LOCATOR_WIDTH_PT)
    offset_y = min(max(centre_y - _LOCATOR_HEIGHT_PT / 2, 0), max(image_h - _LOCATOR_HEIGHT_PT, 0))

    mark_w = max(box.width * image_w, _LOCATOR_MIN_MARK_PT)
    mark_h = max(box.height * image_h, _LOCATOR_MIN_MARK_PT)
    return {
        "src": src,
        "image_w": round(image_w, 2),
        "image_x": round(-offset_x, 2),
        "image_y": round(-offset_y, 2),
        "mark_x": round(centre_x - offset_x - mark_w / 2, 2),
        "mark_y": round(centre_y - offset_y - mark_h / 2, 2),
        "mark_w": round(mark_w, 2),
        "mark_h": round(mark_h, 2),
        "caption": ("Shown on the captured page" if len(visible) == 1 else
                    f"First of {len(visible)} visible on the captured page"),
    }


def _png_aspect(b64_png: Optional[str]) -> Optional[float]:
    """Width / height from the PNG header, without decoding the image."""
    if not b64_png:
        return None
    try:
        head = base64.b64decode(b64_png[:44])
    except (ValueError, TypeError):
        return None
    if not head.startswith(_PNG_SIGNATURE) or len(head) < 24:
        return None
    width, height = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return width / height if width and height else None


def _finding_view(group: _Group, location: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """One finding as a self-contained card: what, where, why, fix, proof."""
    lead = group.lead
    facts = [
        ("Impact", humanize(lead.impact)) if lead.impact else None,
        ("Effort", humanize(lead.effort)) if lead.effort else None,
        ("When", humanize(lead.timing)) if lead.timing else None,
        ("Confidence", humanize(lead.confidence)) if lead.confidence else None,
    ]
    evidence = _evidence_rows(group)
    return {
        "title": group.title,
        "severity": lead.severity.value,
        "severity_label": humanize(lead.severity),
        "occurrences": (pluralize(group.occurrences, "occurrence")
                        if group.occurrences > 1 else None),
        "description": lead.description,
        "provenance": _finding_provenance(lead),
        "standard": lead.wcag_criterion,
        "reference": _reference(lead.help_url),
        "facts": [f for f in facts if f],
        "evidence": evidence,
        "more": _more_text(group, len(evidence)) if evidence else None,
        "ai_suggestion": lead.ai_suggestion,
        "validation": lead.validation,
        "location": location,
    }


def _more_text(group: _Group, shown: int) -> Optional[str]:
    """What the examples above leave out, and where to find it."""
    parts = []
    in_appendix = group.listed - shown
    if in_appendix > 0:
        parts.append(f"{pluralize(in_appendix, 'further occurrence')} listed in the Appendix.")
    unlisted = group.occurrences - group.listed
    if unlisted > 0:
        parts.append(
            f"{pluralize(unlisted, 'more element')} flagged by the same rule "
            f"{'is' if unlisted == 1 else 'are'} counted but not listed; fixing the pattern above "
            "usually fixes them too."
        )
    return " ".join(parts) or None


def _reference(help_url: Optional[str]) -> Optional[dict[str, str]]:
    """The rule's documentation, as a link with a readable label."""
    if not help_url or not help_url.startswith("https://"):
        return None
    return {"href": help_url, "label": help_url.removeprefix("https://")}


def _manual_review_view(cat: CategoryResult) -> list[dict[str, Any]]:
    return [
        {
            "title": item.title,
            "description": item.description,
            "standard": item.wcag_criterion,
            "count": pluralize(item.element_count, "element") if item.element_count else None,
            "examples": item.examples,
            "more": (f"and {item.element_count - len(item.examples)} more"
                     if item.element_count > len(item.examples) and item.examples else None),
            "reference": _reference(item.help_url),
        }
        for item in cat.manual_review
    ]


def _evidence_rows(group: _Group) -> list[dict[str, Optional[str]]]:
    """Up to a few real observed values — DOM excerpt preferred, then location."""
    rows: list[dict[str, Optional[str]]] = []
    # The lead's own element first, so the description and the first piece of
    # evidence beneath it are about the same thing.
    members = [group.lead] + [m for m in group.members if m is not group.lead]
    for member in members[:_MAX_EXAMPLES_PER_FINDING]:
        ev = member.evidence
        if ev and ev.measured_value:
            rows.append({"code": f"Measured {ev.measured_value}"
                         + (f" ({ev.threshold})" if ev.threshold else ""),
                         "where": member.section,
                         # A measurement on an element says which one.
                         "element": str(member.context) if member.context and member.selector else None})
            continue
        code = (ev.dom_excerpt if ev and ev.dom_excerpt else None) \
            or (str(member.context) if member.context else None) \
            or member.selector
        if code:
            rows.append({"code": code, "where": member.section,
                         "name": ev.accessible_name_computation if ev else None})
    return rows


def _metrics(cat: CategoryResult) -> list[dict[str, Any]]:
    """The measured numbers behind the performance score, each against its band.

    These were once collected and never printed, which is how a report could
    show 25/100 with no LCP, no CLS, and no conditions anywhere on the page.
    """
    metrics = (cat.raw_data or {}).get("metrics") or {}
    tiles = []
    for key, label, short, unit, good, poor in _METRICS:
        value = metrics.get(key)
        if value is None:
            continue
        if value <= good:
            rating, rating_label = "good", "Good"
        elif value <= poor:
            rating, rating_label = "needs-work", "Needs improvement"
        else:
            rating, rating_label = "poor", "Poor"
        tiles.append({
            "label": label,
            "short": short,
            "value": f"{value:.2f}" if unit == "" else f"{value:,.0f}",
            "unit": unit,
            "rating": rating,
            "rating_label": rating_label,
            "threshold": (f"Good ≤ {good:g}" if unit == "" else f"Good ≤ {good:,.0f} {unit}"),
            # Position of the value on a 0..(2 × poor) track, for the marker.
            "position": round(min(value / (poor * 1.5), 1.0) * 100, 1),
            "good_pct": round(good / (poor * 1.5) * 100, 1),
            "poor_pct": round(poor / (poor * 1.5) * 100, 1),
        })
    return tiles


def _opportunities(cat: CategoryResult) -> list[dict[str, Any]]:
    out = []
    for opportunity in ((cat.raw_data or {}).get("opportunities") or [])[:5]:
        savings = []
        if opportunity.get("savings_ms"):
            savings.append(f"{opportunity['savings_ms']:,.0f} ms")
        if opportunity.get("savings_bytes"):
            savings.append(f"{opportunity['savings_bytes'] / 1024:,.0f} KB")
        out.append({
            "title": opportunity.get("title", ""),
            "savings": " · ".join(savings),
            "resources": opportunity.get("resources") or [],
        })
    return out


def _insights(cat: CategoryResult) -> Optional[list[dict[str, Any]]]:
    """Strengths and weaknesses from an AI-assisted category.

    Labelled as model observations with their stated confidence: "excellent
    contrast" is an opinion, and printing it in the same voice as a measurement
    is how a report overstates what it knows.
    """
    # Empty "Strengths / None noted" headings under a category that was never
    # assessed imply the model looked and found nothing. It didn't look.
    if cat.score_status is not ScoreStatus.SCORED:
        return None
    raw = cat.raw_data or {}
    columns = []
    for label, key in (("Strengths", "strengths"), ("Weaknesses", "weaknesses")):
        columns.append({
            "label": label,
            "entries": [
                {
                    "dimension": humanize(insight.get("dimension", "")),
                    "point": insight.get("point", ""),
                    "confidence": (f"{humanize(insight['confidence'])} confidence"
                                   if insight.get("confidence") else None),
                }
                for insight in raw.get(key) or []
            ],
        })
    return columns


def _screenshot_view(view: _ReportView) -> Optional[dict[str, Any]]:
    """The captured render, with a caption — and a disclosure when it failed.

    A *broken* screenshot presented as if it were the page is worse than none
    at all: it contradicts the analysis printed beside it and takes the rest of
    the report's credibility with it. So a degraded capture is labelled as
    evidence of a failed capture, not evidence about the page.
    """
    quality = view.screenshot_quality
    degraded = quality is not None and quality.is_degraded
    src = _data_uri(view.screenshot_b64)
    if not src and not degraded:
        return None

    ctx = view.run_context
    caption = [
        f"Viewport {ctx.viewport}" if ctx and ctx.viewport else "Above-the-fold viewport",
        view.url,
        format_report_datetime(view.generated_at),
    ]
    if quality is not None:
        caption.append(f"Render check: {quality.status}")

    measurements = []
    if degraded:
        if quality.dominant_color_pct is not None:
            measurements.append(f"{quality.dominant_color_pct:.0f}% single flat color")
        if quality.uniform_row_pct is not None:
            measurements.append(f"{quality.uniform_row_pct:.0f}% rows without variation")
        if quality.content_top_pct is not None:
            measurements.append(f"first content at {quality.content_top_pct:.0f}% down")

    return {
        "src": src,
        "degraded": degraded,
        "reason": (quality.reason if degraded and quality.reason
                   else "The page did not finish rendering before capture."),
        "measurements": "; ".join(measurements),
        "caption": " · ".join(caption),
    }


def _methodology(view: _ReportView) -> dict[str, Any]:
    """How the audit ran, what it covered, and what it explicitly did not."""
    ctx = view.run_context
    rows: list[tuple[str, str]] = [("Audited URL", view.url)]
    if ctx:
        rows += [
            ("Resolved URL", ctx.final_url or "Same as requested"),
            ("HTTP status", str(ctx.http_status) if ctx.http_status else "Not recorded"),
            ("Audit started", format_report_datetime(ctx.started_at)),
            ("Audit finished", format_report_datetime(ctx.finished_at) if ctx.finished_at else "—"),
            ("Rendering engine", "Playwright headless Chromium"),
            ("Viewport", ctx.viewport or "Not recorded"),
            ("User agent", ctx.user_agent or "Not recorded"),
            ("Page-load condition", ctx.scraper_wait_until or "Not recorded"),
            ("Accessibility target", ctx.wcag_target),
            ("Accessibility engine", ctx.accessibility_engine or "Not recorded"),
            ("Report version", ctx.report_version),
        ]
        perf = ctx.performance_run
        if perf:
            rows += [
                ("Lighthouse version", perf.lighthouse_version or "Not recorded"),
                ("Performance form factor", perf.form_factor or "Not recorded"),
                ("Performance throttling", perf.throttling or "Not recorded"),
                ("Screen emulation", perf.screen_emulation or "Not recorded"),
                ("Performance runs", str(perf.runs)),
                ("Measured at", perf.fetch_time or "Not recorded"),
            ]
    else:
        rows.append((
            "Run conditions",
            "Not recorded — this report was generated from a previously computed result without "
            "run context.",
        ))

    weights = None
    if view.summary and view.summary.weights:
        weights = ", ".join(
            f"{humanize(name)} {weight:.0%}" for name, weight in view.summary.weights.items()
        )

    coverage = []
    for name, cat in view.categories:
        if cat is None or cat.coverage is None:
            continue
        coverage.append({
            "name": name,
            "method": humanize(cat.coverage.method),
            "tested": ", ".join(cat.coverage.checks_run),
            "not_tested": ", ".join(cat.coverage.checks_not_covered),
            "notes": cat.coverage.notes,
        })

    return {
        "rows": rows,
        "weights": weights,
        "score_explanation": view.summary.score_explanation if view.summary else None,
        "coverage": coverage,
        "limitations": list(ctx.scope_limitations) if ctx and ctx.scope_limitations else [],
    }


def _appendix_rows(view: _ReportView) -> list[dict[str, str]]:
    """Raw selectors, rule identifiers, and every occurrence.

    These belong in the report — they're what makes a finding reproducible —
    but not in the body, where a string like
    `section > div > div:nth-of-type(2) > button:nth-of-type(1)` interrupts a
    reader who can't act on it.
    """
    return [
        {
            "rule": rec.rule_id or "—",
            "category": humanize(rec.category),
            "locator": str(rec.selector or rec.context or "—"),
            "region": rec.section or "—",
        }
        for rec in view.all_recommendations()
        if rec.selector or rec.rule_id
    ]


def _group_recommendations(recommendations: list[Recommendation]) -> list[_Group]:
    """Collapse repeats of the same finding within a category into one entry."""
    groups: dict[tuple, _Group] = {}
    for rec in recommendations:
        key = (rec.category, rec.rule_id or rec.title)
        group = groups.get(key)
        if group is None:
            groups[key] = _Group(title=rec.title, lead=rec, members=[rec])
            continue
        group.members.append(rec)
        # Keep the most severe instance as the one that speaks for the group.
        if _SEVERITY_RANK.get(rec.severity, 9) < _SEVERITY_RANK.get(group.lead.severity, 9):
            group.lead = rec
            group.title = rec.title
    return list(groups.values())


def _fmt_score(score: Optional[float]) -> str:
    return "N/A" if score is None else f"{round_half_up(score)}/100"


_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _data_uri(b64_png: Optional[str]) -> Optional[str]:
    """A PNG data URI, or None if the payload isn't actually a PNG.

    The screenshot arrives inside a report the browser sent back, so it's
    checked rather than trusted: a broken image icon in a client document reads
    as a defect in the report itself.
    """
    if not b64_png:
        return None
    try:
        head = base64.b64decode(b64_png[:24], validate=True)
        base64.b64decode(b64_png, validate=True)
    except (ValueError, TypeError):
        return None
    if not head.startswith(_PNG_SIGNATURE):
        return None
    return f"data:image/png;base64,{b64_png}"


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(_TEMPLATE_DIR),
        autoescape=select_autoescape(["html", "j2"], default_for_string=True),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["css_string"] = _css_string
    return env


def _css_string(value: object) -> str:
    """Escape text for a double-quoted CSS string inside a <style> element.

    HTML autoescaping is the wrong tool there (entities aren't decoded inside
    <style>), so anything beyond plain letters, digits and spaces becomes a CSS
    hex escape — which also rules out closing the string or the element.
    """
    return "".join(
        ch if ch.isascii() and (ch.isalnum() or ch in " .-") else f"\\{ord(ch):x} "
        for ch in str(value)
    )


@lru_cache(maxsize=1)
def _stylesheet() -> str:
    return (_TEMPLATE_DIR / "report.css").read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def _font_faces() -> dict[str, str]:
    """The two brand faces, inlined — the document may not fetch anything."""
    fonts = _TEMPLATE_DIR / "fonts"
    return {
        name: "data:font/woff2;base64," + base64.b64encode((fonts / file).read_bytes()).decode()
        for name, file in (
            ("sans", "instrument-sans-latin-wght-normal.woff2"),
            ("display", "syne-latin-wght-normal.woff2"),
        )
    }


async def _print_html(html: str) -> bytes:
    """Print the document with a browser that can neither run nor fetch anything."""
    from playwright.async_api import async_playwright

    launch_args: dict[str, Any] = {"args": ["--disable-dev-shm-usage"]}
    # Lets a development machine point at a Chromium whose revision doesn't
    # match the installed playwright package; unset in the container.
    if os.getenv("CHROMIUM_EXECUTABLE_PATH"):
        launch_args["executable_path"] = os.environ["CHROMIUM_EXECUTABLE_PATH"]

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(**launch_args)
        try:
            context = await browser.new_context(java_script_enabled=False, offline=True)
            await context.route(
                "**/*",
                lambda route: route.continue_() if route.request.url.startswith("data:")
                else route.abort("blockedbyclient"),
            )
            page = await context.new_page()
            await page.set_content(html, wait_until="load")
            return await page.pdf(
                print_background=True,
                prefer_css_page_size=True,
                tagged=True,
                outline=True,
            )
        finally:
            await browser.close()


def _with_metadata(pdf: bytes, context: dict[str, Any]) -> bytes:
    """Fill in the document-information fields Chromium leaves out.

    Chromium writes /Title from <title> but no author, subject or keywords, and
    puts its own headless user agent in /Creator. An anonymous PDF is awkward
    for document management and for assistive technology alike.
    """
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf)))
    writer.add_metadata({
        "/Title": context["title"],
        "/Author": "AuditPilot",
        "/Subject": context["subject"],
        "/Keywords": context["keywords"],
        "/Creator": "AuditPilot",
    })
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
