"""
Pydantic models for AuditPilot.

Defines the request/response contracts shared between the FastAPI layer,
the orchestrator, and the individual agents. No business logic here.
"""

from __future__ import annotations

import warnings
from collections import Counter
from datetime import datetime
from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, Field, HttpUrl

# `copy` is a category name in the public JSON contract, and BaseModel.copy()
# is a deprecated v1 method nobody here calls; renaming the field would break
# every client for a warning. Filter exactly that one.
warnings.filterwarnings(
    "ignore",
    message=r'Field name "copy" in "\w+" shadows an attribute in parent "BaseModel"',
    category=UserWarning,
)


class AuditCategory(str, Enum):
    ACCESSIBILITY = "accessibility"
    PERFORMANCE = "performance"
    SEO = "seo"
    COPY = "copy"
    VISUAL = "visual"


class AuditStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ScoreStatus(str, Enum):
    """Why a category has (or doesn't have) a score.

    A score of `None` used to be ambiguous — it could mean the agent crashed,
    the tool was unavailable, or the evidence was too poor to judge. Reports
    have to be able to say which, because "insufficient evidence" is a
    legitimate audit outcome and "the agent failed" is not the same claim.
    """

    SCORED = "scored"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    NOT_RUN = "not_run"


class DetectionMethod(str, Enum):
    """How a finding was produced — automated fact vs. model judgment.

    Keeping these apart is the difference between "LCP measured 4820ms" and
    "the hero feels unbalanced": both belong in a report, but they can't be
    presented with the same authority.
    """

    AUTOMATED = "automated"
    AI_GENERATED = "ai_generated"
    MANUAL = "manual"


class ImpactLevel(str, Enum):
    """User/business impact of a finding, independent of its severity."""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class EffortLevel(str, Enum):
    """Roughly how much work the fix is."""

    QUICK = "quick"
    MODERATE = "moderate"
    INVOLVED = "involved"


class TimingBand(str, Enum):
    """When the fix should be scheduled, derived from impact + effort + confidence."""

    IMMEDIATE = "immediate"
    NEXT_SPRINT = "next_sprint"
    BACKLOG = "backlog"


class CoverageMethod(str, Enum):
    """How a category was assessed."""

    AUTOMATED = "automated"
    AI_ASSISTED = "ai_assisted"
    NOT_RUN = "not_run"


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------

class AuditRequest(BaseModel):
    """Incoming request to audit a single URL."""

    url: HttpUrl
    categories: list[AuditCategory] = Field(
        default_factory=lambda: list(AuditCategory),
        description="Which audit categories to run. Defaults to all.",
    )


class ScrapeRequest(BaseModel):
    """Incoming request to audit a single URL (POST /report/jobs)."""

    url: HttpUrl


# ---------------------------------------------------------------------------
# Scraped page data (Playwright scraping)
# ---------------------------------------------------------------------------

class ImageData(BaseModel):
    """A single <img> element found on the page."""

    src: str
    alt: Optional[str] = None
    # Real, captured-off-the-live-DOM evidence (all optional, never fabricated
    # — None simply means the scraper couldn't determine it, e.g. the image
    # hadn't finished loading so naturalWidth/naturalHeight were 0).
    width: Optional[int] = None
    height: Optional[int] = None
    dom_excerpt: Optional[str] = Field(
        default=None,
        description="Truncated real outerHTML of this element — the short DOM excerpt a "
        "developer needs to recognize the element without trusting a fragile selector.",
    )
    selector: Optional[str] = Field(
        default=None,
        description="CSS selector computed from real DOM structure (id if present, else a "
        "positional nth-of-type path) — lets a finding point at exactly this element.",
    )
    section: Optional[str] = Field(
        default=None,
        description="Nearest real landmark ancestor (Header/Navigation/Footer/Main content), "
        "or None if the element isn't inside one.",
    )
    hidden_from_at: Optional[bool] = Field(
        default=None,
        description="True when the element is hidden from assistive technology at audit time "
        "(not rendered, visibility:hidden, or inside aria-hidden=\"true\"/inert), so a screen "
        "reader never encounters it. None means not computed (older payloads) and is treated "
        "as exposed.",
    )


class ButtonData(BaseModel):
    """A single clickable button-like element found on the page."""

    text: str
    # Real DOM attributes captured alongside `text` (all optional — plenty of
    # buttons have none of these) so a button with no accessible name can
    # still be pointed to by something concrete instead of just its position
    # in the list. Never fabricated: each is either the attribute's literal
    # value or None if the element didn't have it.
    id: Optional[str] = None
    class_name: Optional[str] = None
    button_type: Optional[str] = None
    accessible_name: Optional[str] = Field(
        default=None,
        description="Accessible name resolved in real precedence order (aria-labelledby > "
        "aria-label > text content > value > title). Empty string means the element genuinely "
        "has no accessible name; None means the scraper didn't compute one (older payloads).",
    )
    name_source: Optional[str] = Field(
        default=None,
        description="Which mechanism supplied `accessible_name` — 'aria-labelledby', "
        "'aria-label', 'content' (visible text, or an icon's alt, aria-label or SVG title), 'value', 'title', or 'none'.",
    )
    dom_excerpt: Optional[str] = Field(
        default=None, description="Truncated real outerHTML of this element."
    )
    selector: Optional[str] = Field(
        default=None,
        description="CSS selector computed from real DOM structure (id if present, else a "
        "positional nth-of-type path) — lets a finding point at exactly this element.",
    )
    section: Optional[str] = Field(
        default=None,
        description="Nearest real landmark ancestor (Header/Navigation/Footer/Main content), "
        "or None if the element isn't inside one.",
    )
    hidden_from_at: Optional[bool] = Field(
        default=None,
        description="True when the element is hidden from assistive technology at audit time "
        "(not rendered, visibility:hidden, or inside aria-hidden=\"true\"/inert), so a screen "
        "reader never encounters it. None means not computed (older payloads) and is treated "
        "as exposed.",
    )


class LinkData(BaseModel):
    """A single <a href> element found on the page."""

    text: Optional[str] = None
    href: str


class InputData(BaseModel):
    """A single form field (input/textarea/select) found on the page."""

    type: str
    id: Optional[str] = None
    name: Optional[str] = None
    has_label: bool = Field(
        description="Whether the field has an associated accessible name "
        "(label[for], wrapping <label>, aria-label, or aria-labelledby)."
    )
    placeholder: Optional[str] = Field(
        default=None,
        description="The field's placeholder attribute, if any. Browsers fall back to it for "
        "the accessible name when there's no label, but it vanishes once the user types.",
    )
    title: Optional[str] = Field(
        default=None,
        description="The field's title attribute, if any: the other fallback name source, "
        "shown only as a hover tooltip.",
    )
    selector: Optional[str] = Field(
        default=None,
        description="CSS selector computed from real DOM structure, as for images and buttons.",
    )
    section: Optional[str] = Field(
        default=None,
        description="Nearest real landmark ancestor (Header/Navigation/Footer/Main content), "
        "or None if the element isn't inside one.",
    )
    dom_excerpt: Optional[str] = Field(
        default=None, description="Truncated real outerHTML of this element."
    )
    hidden_from_at: Optional[bool] = Field(
        default=None,
        description="True when the element is hidden from assistive technology at audit time "
        "(not rendered, visibility:hidden, or inside aria-hidden=\"true\"/inert), so a screen "
        "reader never encounters it. None means not computed (older payloads) and is treated "
        "as exposed.",
    )


class ScrapedPageData(BaseModel):
    """Structured content extracted from a single rendered page."""

    url: str
    final_url: Optional[str] = Field(
        default=None, description="URL actually landed on after redirects, if known."
    )
    http_status: Optional[int] = Field(
        default=None, description="HTTP status of the main document response, if known."
    )
    title: Optional[str] = None
    meta_description: Optional[str] = None
    h1_tags: list[str] = Field(
        default_factory=list,
        description="Text of every <h1> in the HTML, hidden or not: what a crawler sees.",
    )
    hidden_h1_tags: list[str] = Field(
        default_factory=list,
        description="The subset of h1_tags hidden from assistive technology at audit time "
        "(e.g. inactive carousel slides). A screen reader encounters h1_tags minus these.",
    )
    h2_tags: list[str] = Field(default_factory=list)
    images: list[ImageData] = Field(default_factory=list)
    buttons: list[ButtonData] = Field(default_factory=list)
    links: list[LinkData] = Field(default_factory=list)
    inputs: list[InputData] = Field(default_factory=list)
    open_graph: dict[str, str] = Field(
        default_factory=dict,
        description="Open Graph meta tags keyed by lowercase property, e.g. 'og:title' -> content",
    )
    body_text: Optional[str] = Field(
        default=None,
        description="Visible text of the page's <main> (or <body>), whitespace-collapsed and "
        "truncated. innerText, so content hidden at audit time is excluded.",
    )
    axe: Optional["AxeRun"] = Field(
        default=None,
        description="axe-core's evaluation of this same rendered page. None when it didn't run "
        "(see axe_error); the Accessibility agent then reports that rather than a score.",
    )
    axe_error: Optional[str] = Field(
        default=None, description="Why axe-core couldn't run on the page, if it couldn't."
    )

    def exposed_h1_tags(self) -> list[str]:
        """h1_tags minus hidden_h1_tags: the headings a visitor or screen reader meets.

        A multiset difference, so two H1s with the same text where only one is
        hidden still leave one exposed.
        """
        hidden = Counter(self.hidden_h1_tags)
        exposed = []
        for text in self.h1_tags:
            if hidden[text]:
                hidden[text] -= 1
            else:
                exposed.append(text)
        return exposed


# ---------------------------------------------------------------------------
# Accessibility agent (axe-core)
# ---------------------------------------------------------------------------

class AxeCheck(BaseModel):
    """One of the checks axe-core ran on an element, with its own message."""

    id: str
    message: str = ""
    data: Optional[dict] = Field(
        default=None,
        description="Scalar measurements axe recorded for the check, e.g. a colour-contrast "
        "check's contrastRatio, fgColor, bgColor, fontSize, expectedContrastRatio.",
    )


class AxeNode(BaseModel):
    """One element a rule flagged, as axe-core reported it, plus AuditPilot's own locators."""

    target: Optional[str] = Field(
        default=None, description="axe-core's own selector for the element (iframe/shadow paths joined)."
    )
    html: Optional[str] = Field(default=None, description="axe-core's excerpt of the element's markup.")
    impact: Optional[str] = None
    failure_summary: Optional[str] = None
    any: list[AxeCheck] = Field(default_factory=list)
    all: list[AxeCheck] = Field(default_factory=list)
    none: list[AxeCheck] = Field(default_factory=list)
    selector: Optional[str] = Field(
        default=None,
        description="AuditPilot's computed selector for the same element, so findings, element "
        "boxes and the rest of the report use one locator scheme. None for elements inside "
        "iframes or shadow roots, which a single document selector can't reach.",
    )
    section: Optional[str] = Field(default=None, description="Nearest landmark, as for other findings.")
    dom_excerpt: Optional[str] = None
    context: Optional[str] = Field(
        default=None, description="Distinguishing value: an image src, a field name, or the element's text."
    )


class AxeRuleResult(BaseModel):
    """One axe-core rule's outcome on the page."""

    id: str
    impact: Optional[str] = Field(default=None, description="axe impact: minor, moderate, serious, critical.")
    help: str
    description: str = ""
    help_url: Optional[str] = None
    tags: list[str] = Field(default_factory=list)
    node_count: int = Field(default=0, description="Every element the rule flagged on the page.")
    nodes: list[AxeNode] = Field(
        default_factory=list,
        description="The first few of those elements, in document order. The rest are counted, "
        "not listed, and the report says so.",
    )


class AxeRun(BaseModel):
    """What axe-core found on the page, for the WCAG rule set the audit targets."""

    version: str
    tags: list[str] = Field(default_factory=list, description="The rule tags run, e.g. wcag2a, wcag22aa.")
    violations: list[AxeRuleResult] = Field(default_factory=list)
    incomplete: list[AxeRuleResult] = Field(
        default_factory=list,
        description="Rules axe-core could not decide automatically (e.g. text over an image): "
        "needs manual review, never scored as failures.",
    )
    rules_passed: int = 0
    rules_inapplicable: int = 0

    @property
    def rules_run(self) -> int:
        return len(self.violations) + len(self.incomplete) + self.rules_passed + self.rules_inapplicable

    @property
    def rules_applicable(self) -> int:
        """Rules that found at least one element of their kind on this page."""
        return len(self.violations) + len(self.incomplete) + self.rules_passed


class ManualReviewItem(BaseModel):
    """A rule the automated engine could not decide, for a person to check.

    Kept apart from findings on purpose: "this fails" and "we couldn't tell"
    are different claims, and only the first may cost points.
    """

    rule_id: str
    title: str
    description: str = ""
    wcag_criterion: Optional[str] = None
    help_url: Optional[str] = None
    element_count: int = 0
    examples: list[str] = Field(
        default_factory=list,
        description="A few of the elements concerned, as locators or text, with axe's reason.",
    )


ScrapedPageData.model_rebuild()


# ---------------------------------------------------------------------------
# SEO agent
# ---------------------------------------------------------------------------

class SEOCheck(str, Enum):
    """Identifiers for each rule the SEOAgent evaluates."""

    MISSING_TITLE = "missing_title"
    MISSING_META_DESCRIPTION = "missing_meta_description"
    MISSING_H1 = "missing_h1"
    MULTIPLE_H1 = "multiple_h1"
    MISSING_OPEN_GRAPH_TAGS = "missing_open_graph_tags"
    MISSING_IMAGE_ALT_TEXT = "missing_image_alt_text"


class SEOFinding(BaseModel):
    """A single SEO issue detected on the page."""

    check: SEOCheck
    severity: Severity
    message: str
    context: Optional[str] = Field(
        default=None, description="Offending element/value, e.g. an og: tag name or image src"
    )
    selector: Optional[str] = Field(
        default=None, description="Real CSS selector for the offending element, if this check is element-level."
    )
    section: Optional[str] = Field(
        default=None, description="Nearest real landmark (Header/Navigation/Footer/Main content), if known."
    )
    ai_suggestion: Optional[str] = Field(
        default=None,
        description="Gemini-generated suggested replacement (e.g. a suggested <title>), filled "
        "in by a best-effort enrichment pass — always a suggestion, never asserted as a "
        "detected fact. None if generation wasn't attempted or failed.",
    )


class SEOResult(BaseModel):
    """Output of the SEOAgent: {score, findings}."""

    score: float = Field(ge=0, le=100)
    findings: list[SEOFinding] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Copy agent (Gemini-powered)
# ---------------------------------------------------------------------------

class CopyDimension(str, Enum):
    """The five dimensions the CopyAgent asks Gemini to evaluate."""

    VALUE_PROPOSITION_CLARITY = "value_proposition_clarity"
    READABILITY = "readability"
    CTA_QUALITY = "cta_quality"
    JARGON = "jargon"
    TRUST_SIGNALS = "trust_signals"


class ConfidenceLevel(str, Enum):
    """How certain Gemini is in a single subjective insight (Copy/Visual only).

    Rule-based agents (Accessibility/SEO/Performance) don't get a confidence
    field — their findings are deterministic checks against fixed thresholds,
    not judgment calls, so a confidence score would be meaningless there.
    """

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class CopyInsight(BaseModel):
    """A single strength/weakness/recommendation tied to one copy dimension."""

    dimension: CopyDimension
    point: str
    confidence: Optional[ConfidenceLevel] = Field(
        default=None,
        description="Gemini's self-reported certainty in this specific observation, if provided.",
    )


class CopyResult(BaseModel):
    """Output of the CopyAgent: strengths, weaknesses, recommendations."""

    strengths: list[CopyInsight] = Field(default_factory=list)
    weaknesses: list[CopyInsight] = Field(default_factory=list)
    recommendations: list[CopyInsight] = Field(default_factory=list)
    score: Optional[float] = Field(
        default=None,
        ge=0,
        le=100,
        description="Gemini's holistic 0-100 copy quality score, if provided.",
    )


# ---------------------------------------------------------------------------
# Performance agent (Lighthouse)
# ---------------------------------------------------------------------------

class PerformanceCheck(str, Enum):
    LOW_PERFORMANCE_SCORE = "low_performance_score"
    SLOW_LCP = "slow_lcp"
    HIGH_CLS = "high_cls"
    SLOW_INP = "slow_inp"


class PerformanceMetrics(BaseModel):
    """Raw Core Web Vitals extracted from a Lighthouse report."""

    performance_score: Optional[float] = Field(default=None, ge=0, le=100)
    lcp_ms: Optional[float] = None
    cls: Optional[float] = None
    inp_ms: Optional[float] = None
    fcp_ms: Optional[float] = None
    tbt_ms: Optional[float] = None
    speed_index_ms: Optional[float] = None


class PerformanceRunConfig(BaseModel):
    """The conditions a performance score was measured under.

    A Lighthouse number is meaningless without this: the same page scores very
    differently on mobile-emulated 4G than on an unthrottled desktop run, so a
    report that prints the score without the conditions isn't reproducible.
    Every field is read back out of the Lighthouse report itself.
    """

    lighthouse_version: Optional[str] = None
    form_factor: Optional[str] = Field(default=None, description="'mobile' or 'desktop'")
    screen_emulation: Optional[str] = Field(default=None, description="e.g. '1350x940 @1x'")
    throttling: Optional[str] = Field(
        default=None, description="Human-readable throttling summary, e.g. 'simulated 10240kbps down, 4x CPU'"
    )
    runs: int = Field(default=1, description="How many Lighthouse runs the reported metrics come from.")
    fetch_time: Optional[str] = None
    final_url: Optional[str] = None
    user_agent: Optional[str] = None


class PerformanceOpportunity(BaseModel):
    """One Lighthouse opportunity/diagnostic, with the real resources behind it.

    This is what turns "audit render-blocking resources" into "defer
    main.css (48 KB, ~320 ms)" — every value comes from the Lighthouse audit's
    own `details.items`, never estimated here.
    """

    audit_id: str
    title: str
    savings_ms: Optional[float] = None
    savings_bytes: Optional[int] = None
    resources: list[str] = Field(
        default_factory=list, description="Real resource URLs named by the audit, largest first."
    )


class PerformanceFinding(BaseModel):
    check: PerformanceCheck
    severity: Severity
    message: str
    context: Optional[str] = None
    measured_value: Optional[str] = Field(default=None, description="e.g. '4820 ms'")
    threshold: Optional[str] = Field(default=None, description="e.g. 'good is <= 2500 ms'")


class PerformanceResult(BaseModel):
    """Output of the PerformanceAgent: {score, findings, metrics, run_config, opportunities}."""

    score: Optional[float] = Field(default=None, ge=0, le=100)
    findings: list[PerformanceFinding] = Field(default_factory=list)
    metrics: PerformanceMetrics
    run_config: Optional[PerformanceRunConfig] = None
    opportunities: list[PerformanceOpportunity] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Visual agent (Gemini vision analysis of screenshots)
# ---------------------------------------------------------------------------

class VisualDimension(str, Enum):
    """The four dimensions the VisualAgent asks Gemini to evaluate from screenshots."""

    VISUAL_HIERARCHY = "visual_hierarchy"
    CTA_VISIBILITY = "cta_visibility"
    LAYOUT_ISSUES = "layout_issues"
    CONTRAST_PROBLEMS = "contrast_problems"


class VisualInsight(BaseModel):
    """A single strength/weakness/recommendation tied to one visual dimension."""

    dimension: VisualDimension
    point: str
    confidence: Optional[ConfidenceLevel] = Field(
        default=None,
        description="Gemini's self-reported certainty in this specific observation, if provided.",
    )


class ElementBox(BaseModel):
    """Where one flagged element sat in the viewport screenshot.

    Measured in the browser at capture time, keyed by the same computed
    selector the scraper attaches to findings, so the dashboard and the PDF can
    outline the element on the real capture instead of describing its location.
    Coordinates are fractions (0-1) of the viewport, so they hold at any display
    size. Only elements actually visible above the fold get one: a finding
    without a box is simply not drawn, never placed approximately.
    """

    selector: str
    left: float = Field(ge=0, le=1)
    top: float = Field(ge=0, le=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)


class ScreenshotQuality(BaseModel):
    """Whether a captured screenshot is actually usable as visual evidence.

    A headless capture can succeed at the protocol level and still be a mostly
    blank page — lazy-loaded hero media that never fired, fonts that never
    resolved, a consent overlay that swallowed the layout. Evaluating such a
    render as if it were the real page is how a report ends up describing a
    headline that isn't in its own screenshot, so the pipeline measures the
    render and refuses to judge it when it doesn't hold up.
    """

    status: str = Field(description="'ok', 'degraded', or 'unknown' (couldn't be measured).")
    dominant_color_pct: Optional[float] = Field(
        default=None, description="Share of pixels that are the single most common color, 0-100."
    )
    uniform_row_pct: Optional[float] = Field(
        default=None, description="Share of rows that are >99% a single color, 0-100."
    )
    content_top_pct: Optional[float] = Field(
        default=None,
        description="How far down the image the first content-bearing row appears, 0-100. A high "
        "value means the top of the page rendered empty.",
    )
    reason: Optional[str] = Field(
        default=None, description="Why the render was judged degraded, in plain language."
    )

    @property
    def is_degraded(self) -> bool:
        return self.status == "degraded"


class VisualResult(BaseModel):
    """Output of the VisualAgent: strengths, weaknesses, recommendations from the screenshots."""

    strengths: list[VisualInsight] = Field(default_factory=list)
    weaknesses: list[VisualInsight] = Field(default_factory=list)
    recommendations: list[VisualInsight] = Field(default_factory=list)
    score: Optional[float] = Field(
        default=None,
        ge=0,
        le=100,
        description="Gemini's holistic 0-100 visual design quality score, if provided.",
    )


# ---------------------------------------------------------------------------
# Shared building blocks
# ---------------------------------------------------------------------------

class CategoryCoverage(BaseModel):
    """What a category actually tested — and, just as importantly, what it didn't.

    A score is only interpretable next to its scope: "100/100" across six
    automated checks is a different claim from "100/100, SEO is fine". Every
    category publishes this so the report can state its own limits instead of
    implying completeness it never had.
    """

    checks_run: list[str] = Field(default_factory=list)
    checks_not_covered: list[str] = Field(default_factory=list)
    method: CoverageMethod = CoverageMethod.AUTOMATED
    notes: Optional[str] = None


class Evidence(BaseModel):
    """The raw observation behind a finding, so a reader can check the work."""

    dom_excerpt: Optional[str] = None
    accessible_name_computation: Optional[str] = None
    measured_value: Optional[str] = Field(default=None, description="e.g. '4820 ms', '0.31'")
    threshold: Optional[str] = Field(default=None, description="e.g. 'good is <= 2500 ms'")


class Recommendation(BaseModel):
    """A single actionable recommendation produced by an agent."""

    title: str
    description: str
    severity: Severity
    category: AuditCategory
    context: Optional[str] = Field(
        default=None,
        description="Distinguishing evidence for this specific occurrence (e.g. an element "
        "selector, image src, or form field name) — lets the frontend tell apart multiple "
        "findings that share the same title/description, e.g. several empty buttons.",
    )
    selector: Optional[str] = Field(
        default=None, description="Real CSS selector for the offending element, if this check is element-level."
    )
    section: Optional[str] = Field(
        default=None, description="Nearest real landmark (Header/Navigation/Footer/Main content), if known."
    )
    ai_suggestion: Optional[str] = Field(
        default=None,
        description="Gemini-generated suggested replacement (e.g. a suggested <title> or alt "
        "text) — always a suggestion, never asserted as a detected fact. None if generation "
        "wasn't attempted or failed.",
    )
    # -- provenance and planning fields -------------------------------------
    # All optional and None-by-default, like every other evidence field here:
    # absent means "not determined for this finding", never a plausible guess.
    wcag_criterion: Optional[str] = Field(
        default=None, description="WCAG success criterion, for accessibility findings."
    )
    help_url: Optional[str] = Field(
        default=None,
        description="Reference documentation for the rule that produced this finding (for axe-core "
        "rules, Deque University's page for that rule and version).",
    )
    rule_id: Optional[str] = Field(
        default=None, description="Stable identifier of the check that produced this finding."
    )
    detection: Optional[DetectionMethod] = Field(
        default=None, description="Automated measurement, model judgment, or manual observation."
    )
    confidence: Optional[ConfidenceLevel] = Field(
        default=None, description="How certain this finding is. Deterministic checks are 'high'."
    )
    impact: Optional[ImpactLevel] = None
    effort: Optional[EffortLevel] = None
    timing: Optional[TimingBand] = None
    occurrences: Optional[int] = Field(
        default=None, description="How many distinct elements this finding covers, once grouped."
    )
    validation: Optional[str] = Field(
        default=None, description="How to verify the fix actually landed."
    )
    owner: Optional[str] = Field(
        default=None,
        description="Team/person responsible. Only ever set from caller-supplied configuration — "
        "AuditPilot has no way to know who owns a component and will not guess one.",
    )
    evidence: Optional[Evidence] = None


def _flagged_groups(recs) -> list[list[Recommendation]]:
    """Findings grouped so each group is counted once at its full size.

    axe-core lists at most `MAX_NODES_PER_RULE` elements per rule and every
    listed finding carries the rule's full count in `occurrences`; those group
    by category and rule. Every other finding is its own group of one.
    """
    groups: dict[tuple, list[Recommendation]] = {}
    for rec in recs:
        key = ((rec.category, rec.rule_id or rec.title) if rec.occurrences
               else ("single", id(rec)))
        groups.setdefault(key, []).append(rec)
    return list(groups.values())


def _group_size(group: list[Recommendation]) -> int:
    return max([len(group)] + [rec.occurrences or 0 for rec in group])


def count_flagged(recs) -> int:
    """How many findings these are, counting the elements a rule flagged but
    didn't list. Every count a report prints goes through this, so the
    scorecard, the headline and the action plan agree with the category
    summary ("5 rules failed, on 102 elements") instead of counting the 20
    listed per rule."""
    return sum(_group_size(group) for group in _flagged_groups(recs))


def count_flagged_by_severity(recs) -> dict[str, int]:
    """`count_flagged`, keyed by severity value."""
    counts: dict[str, int] = {}
    for group in _flagged_groups(recs):
        severity = group[0].severity.value
        counts[severity] = counts.get(severity, 0) + _group_size(group)
    return counts


class ActionItem(BaseModel):
    """One unit of work in the priority action plan.

    Distinct from `Recommendation`: a recommendation is a finding, an action is
    a fix. Several findings across several categories can share one action —
    adding an alt attribute closes an accessibility finding and an SEO finding
    with a single edit — so this carries `categories` and `findings_resolved`
    rather than a single category.
    """

    key: str = Field(description="Stable identifier for this action, used for de-duplication.")
    title: str
    description: str
    categories: list[str] = Field(
        default_factory=list, description="Every category this one fix benefits."
    )
    rule_ids: list[str] = Field(default_factory=list)
    findings_resolved: int = Field(
        default=1,
        description="Findings this fix closes, counted with `count_flagged`: an axe-core rule "
        "counts every element it flagged, not only the ones listed.",
    )
    severity: Severity
    impact: Optional[ImpactLevel] = None
    effort: Optional[EffortLevel] = None
    timing: Optional[TimingBand] = None
    confidence: Optional[ConfidenceLevel] = None
    detection: Optional[DetectionMethod] = None
    primary_standard: Optional[str] = Field(
        default=None, description="The standard this fix satisfies, e.g. a WCAG criterion."
    )
    estimated_saving: Optional[str] = Field(
        default=None, description="Measured saving, for performance work — never estimated here."
    )
    validation: Optional[str] = None
    owner: Optional[str] = Field(
        default=None, description="Caller-supplied only; never inferred."
    )


class CategoryResult(BaseModel):
    """Result produced by a single agent for one audit category."""

    category: AuditCategory
    score: Optional[float] = Field(
        default=None, ge=0, le=100, description="0-100 score for this category"
    )
    score_status: ScoreStatus = Field(
        default=ScoreStatus.SCORED,
        description="Whether `score` is a real score, or absent because the evidence was "
        "insufficient / the category never ran.",
    )
    score_explanation: Optional[str] = Field(
        default=None,
        description="The arithmetic behind `score`, in one line — e.g. '100 - (7 x 10 for empty "
        "buttons, capped at 30) = 70'. Lets a reader reproduce the number instead of trusting it.",
    )
    coverage: Optional[CategoryCoverage] = None
    summary: Optional[str] = None
    recommendations: list[Recommendation] = Field(default_factory=list)
    manual_review: list[ManualReviewItem] = Field(
        default_factory=list,
        description="What the automated checks couldn't decide, for a person to verify. Never scored.",
    )
    raw_data: Optional[dict] = Field(
        default=None, description="Unprocessed data from the underlying tool (e.g. Lighthouse JSON)"
    )


# ---------------------------------------------------------------------------
# Rule-based and copy results, combined
# ---------------------------------------------------------------------------

class AuditResult(BaseModel):
    """The rule-based and copy results for one page, before Performance and Visual join them.

    The `copy` field shadows BaseModel's deprecated v1 `.copy()` (superseded by
    `.model_copy()`); field access resolves to the field, and the warning that
    Pydantic raises about it is filtered at the top of this module.
    """

    overall_score: Optional[float] = Field(
        default=None, ge=0, le=100, description="Mean of the available per-category scores."
    )
    accessibility: CategoryResult
    seo: CategoryResult
    copy: CategoryResult


# ---------------------------------------------------------------------------
# Structured report (combines all five agents)
# ---------------------------------------------------------------------------

class RunContext(BaseModel):
    """How this audit was produced — rendered as the report's Methodology section.

    Without this, a score is an assertion. With it, a reader can reproduce the
    run or explain the number away: a mobile-emulated, throttled Lighthouse
    score sitting next to a desktop screenshot is a very different result from
    what it looks like undisclosed.
    """

    started_at: datetime
    finished_at: Optional[datetime] = None
    requested_url: str
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    viewport: Optional[str] = Field(default=None, description="e.g. '1280x900'")
    user_agent: Optional[str] = None
    scraper_wait_until: Optional[str] = None
    wcag_target: str = "WCAG 2.2 AA"
    accessibility_engine: Optional[str] = Field(
        default=None, description="e.g. 'axe-core 4.14.1 (WCAG 2.0, 2.1, 2.2; A and AA rules)'"
    )
    report_version: str = "1.0"
    performance_run: Optional[PerformanceRunConfig] = None
    scope_limitations: list[str] = Field(
        default_factory=list,
        description="Plain-language limits of this audit (single URL, single run, no "
        "authenticated states, automated checks only, ...).",
    )


class ReportSummary(BaseModel):
    """Top-level rollup: overall score, per-category scores, issue counts by severity."""

    overall_score: Optional[float] = Field(default=None, ge=0, le=100)
    category_scores: dict[str, Optional[float]] = Field(default_factory=dict)
    issue_counts: dict[str, int] = Field(
        default_factory=dict, description="Recommendation count keyed by severity, e.g. {'high': 3}"
    )
    weights: dict[str, float] = Field(
        default_factory=dict,
        description="Weight each category contributed to `overall_score`, renormalized over the "
        "categories that actually produced one.",
    )
    excluded_categories: dict[str, str] = Field(
        default_factory=dict,
        description="Categories left out of `overall_score`, mapped to why — so an incomplete "
        "audit reads as incomplete instead of quietly averaging over a smaller set.",
    )
    score_explanation: Optional[str] = Field(
        default=None, description="How `overall_score` was computed, in one line."
    )


class StructuredAuditReport(BaseModel):
    """Final combined report from all five agents: {summary, accessibility, seo, performance, copy, visual, recommendations}.

    `recommendations` is every agent's Recommendation list merged and sorted
    by severity (critical/high first) — this single list serves as both the
    prioritized issue list and the action-item list, since each entry already
    names the problem (title/description) and its fix.

    `screenshot_*_base64` are the raw PNGs VisualAgent analyzed,
    base64-encoded so the frontend can render them directly without a
    separate file-serving endpoint. Both are None if screenshot capture
    failed (VisualAgent's failure is isolated like every other agent's).
    """

    summary: ReportSummary
    accessibility: CategoryResult
    seo: CategoryResult
    performance: CategoryResult
    copy: CategoryResult
    visual: CategoryResult
    recommendations: list[Recommendation] = Field(default_factory=list)
    action_plan: list[ActionItem] = Field(
        default_factory=list,
        description="Findings consolidated into ranked units of work — one entry per fix, not "
        "per finding, so a single edit that resolves issues in two categories appears once.",
    )
    kpi_notes: list[str] = Field(
        default_factory=list,
        description="Outcome metrics deliberately excluded from the action plan (e.g. the "
        "Lighthouse score), stated so their absence reads as a decision, not an omission.",
    )
    screenshot_full_page_base64: Optional[str] = Field(
        default=None, description="Full-page screenshot PNG, base64-encoded."
    )
    screenshot_viewport_base64: Optional[str] = Field(
        default=None, description="Above-the-fold viewport screenshot PNG, base64-encoded."
    )
    element_boxes: list[ElementBox] = Field(
        default_factory=list,
        description="Viewport-screenshot positions of flagged elements that were visible above "
        "the fold, keyed by Recommendation.selector. Empty when the capture was degraded.",
    )
    screenshot_quality: Optional[ScreenshotQuality] = Field(
        default=None,
        description="Measured usability of the captured render. A 'degraded' result is disclosed "
        "wherever the screenshot appears, and suppresses visual scoring rather than being "
        "evaluated as a successful render.",
    )
    run_context: Optional[RunContext] = Field(
        default=None, description="Methodology: how, when, and under what conditions this ran."
    )
    signature: Optional[str] = Field(
        default=None,
        description="HMAC-SHA256 over the rest of the report, set by the server when the job "
        "finishes (report_signing.py). The PDF endpoint renders only reports that verify.",
    )


class StructuredPdfReportRequest(BaseModel):
    """Request body for POST /report/pdf/full — the current export path.

    Unlike PdfReportRequest (legacy, pre-job-based-flow), the frontend already
    holds one complete StructuredAuditReport for a finished job (all five
    agents + screenshots combined), so this just wraps that plus the audited
    URL — no separate performance/visual params needed.
    """

    url: HttpUrl
    report: StructuredAuditReport


class ChatMessage(BaseModel):
    """One turn of a report chat. The browser keeps the conversation; the server is stateless."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class ReportChatRequest(BaseModel):
    """Request body for POST /report/chat.

    The first question sends the signed `report`; the reply carries a signed
    digest of it (`context` + `context_signature`), which follow-ups send
    instead, so they don't re-upload screenshots. Exactly one of the two.
    """

    report: Optional[StructuredAuditReport] = None
    context: Optional[str] = Field(default=None, max_length=200_000)
    context_signature: Optional[str] = Field(default=None, max_length=128)
    messages: list[ChatMessage] = Field(min_length=1, max_length=20)


class ChatCitation(BaseModel):
    """A report item an answer relied on, resolved from the digest so the dashboard can link to it."""

    ref: str = Field(description="'A3' (action), 'F2' (finding), a category name, or 'methodology'.")
    kind: Literal["action", "finding", "category", "methodology"]
    label: str
    category: Optional[str] = Field(default=None, description="The category a finding or category ref belongs to.")


class ReportChatResponse(BaseModel):
    answer: str
    citations: list[ChatCitation] = Field(default_factory=list)
    answerable: bool = Field(
        default=True, description="False when the report doesn't contain what the question asked."
    )
    context: str = Field(description="Signed digest of the report, to send with follow-up questions.")
    context_signature: str


# ---------------------------------------------------------------------------
# Background report jobs (real polling-based progress)
# ---------------------------------------------------------------------------

class ReportJob(BaseModel):
    """State of one background /report/jobs run, polled by the frontend's Audit Progress page.

    `progress` keys are step names ("scrape", "accessibility", "seo", "copy",
    "performance"), each one of "pending" | "running" | "completed" | "failed".
    """

    id: str
    url: str
    status: AuditStatus
    progress: dict[str, str] = Field(default_factory=dict)
    result: Optional[StructuredAuditReport] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Responses
# ---------------------------------------------------------------------------

class AuditReport(BaseModel):
    """Full audit report for a URL, aggregating all category results."""

    id: str
    url: HttpUrl
    status: AuditStatus
    created_at: datetime
    completed_at: Optional[datetime] = None
    overall_score: Optional[float] = Field(default=None, ge=0, le=100)
    results: list[CategoryResult] = Field(default_factory=list)
    error: Optional[str] = None


class AuditJobResponse(BaseModel):
    """Response returned immediately after submitting an audit request."""

    id: str
    status: AuditStatus
    url: HttpUrl


class HealthResponse(BaseModel):
    status: str = "ok"
    service: str = "auditpilot-backend"
    version: str = "0.1.0"
