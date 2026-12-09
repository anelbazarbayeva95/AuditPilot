"""
Turns findings into an implementation plan.

A findings list and a plan are different documents. The findings list is
organized by *how the audit is structured* — one category per agent — but the
work isn't: adding an alt attribute to the hero image resolves an accessibility
finding and an SEO finding at once, and listing it twice makes one edit look
like two tickets. Worse, it makes the audit look like it doesn't understand its
own output.

So the plan is built by consolidating on the *fix*, not the finding:

- Findings whose remedy is the same edit collapse into one action, which names
  every category it benefits and how many findings it closes.
- Outcome metrics never become actions. "Lighthouse performance score is
  25/100" is a symptom of the render-blocking JavaScript below it; putting
  "improve the Lighthouse score" on a work list tells nobody what to do. The
  score is the KPI you re-measure afterwards, and the concrete interventions —
  named files, measured savings — are the work.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from agents.wcag import cite
from labels import humanize, pluralize
from models.schemas import (
    ActionItem,
    CategoryResult,
    ConfidenceLevel,
    DetectionMethod,
    EffortLevel,
    ImpactLevel,
    Recommendation,
    Severity,
    TimingBand,
    count_flagged,
)

_SEVERITY_RANK = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}
_TIMING_RANK = {TimingBand.IMMEDIATE: 0, TimingBand.NEXT_SPRINT: 1, TimingBand.BACKLOG: 2}
_IMPACT_RANK = {ImpactLevel.HIGH: 0, ImpactLevel.MEDIUM: 1, ImpactLevel.LOW: 2}
_EFFORT_RANK = {EffortLevel.QUICK: 0, EffortLevel.MODERATE: 1, EffortLevel.INVOLVED: 2}
# Between two otherwise equal actions, the measured one ranks first: a
# Lighthouse opportunity with a measured saving is better grounded than a
# model's suggestion, and a ten-item plan shouldn't cut the former on
# insertion order.
_DETECTION_RANK = {DetectionMethod.AUTOMATED: 0, DetectionMethod.MANUAL: 1,
                   DetectionMethod.AI_GENERATED: 2}


@dataclass(frozen=True)
class _ActionSpec:
    """The canonical fix a set of rules all point at."""

    key: str
    title: str
    # None: the finding's own description is the fix (the model-written
    # recommendations and the measured performance findings, which already
    # name the specific change).
    description: Optional[str] = None
    standard: Optional[str] = None


# Rules that describe the same edit, keyed to the one action that resolves
# them. Anything not listed here becomes its own action keyed by rule id, so a
# new check is never silently merged into an unrelated fix.
_ACTION_BY_RULE: dict[str, _ActionSpec] = {}


def _register(spec: _ActionSpec, *rule_ids: str) -> None:
    for rule_id in rule_ids:
        _ACTION_BY_RULE[rule_id] = spec


_register(
    _ActionSpec(
        key="alt-text",
        title="Add alternative text to images",
        description=(
            "Give each flagged image a descriptive alt attribute, or alt=\"\" if it is purely "
            "decorative. One edit per image closes both the accessibility barrier and the "
            "image-search gap."
        ),
        standard="WCAG 1.1.1 — Non-text Content (Level A)",
    ),
    "missing_alt_text",
    "missing_image_alt_text",
    "image-alt",
    "input-image-alt",
    "area-alt",
    "role-img-alt",
    "svg-img-alt",
    "object-alt",
)
_register(
    _ActionSpec(
        key="page-title",
        title="Add a page title",
        description=(
            "Add a unique, descriptive <title>. It names the page for screen reader users, "
            "browser tabs, search results, and shared links."
        ),
        standard="WCAG 2.4.2 — Page Titled (Level A)",
    ),
    "missing_page_title",
    "missing_title",
    "document-title",
)
_register(
    _ActionSpec(
        key="heading-structure",
        title="Fix the page heading structure",
        description=(
            "Give the page exactly one <h1> naming its main topic and demote the rest, so "
            "assistive technology and search engines get one clear signal."
        ),
        standard="WCAG 1.3.1 — Info and Relationships (Level A)",
    ),
    "multiple_h1",
    "missing_h1",
)

_register(
    _ActionSpec(
        key="button-names",
        title="Name every button",
        description=(
            "Give each flagged button a name: visible text, or an aria-label for a button that "
            "shows only an icon. Without one, a screen reader announces just \"button\"."
        ),
        standard="WCAG 4.1.2 — Name, Role, Value (Level A)",
    ),
    "empty_button",
    "button-name",
    "input-button-name",
    "aria-command-name",
)
_register(
    _ActionSpec(
        key="field-labels",
        title="Label every form field",
        description=(
            "Give each flagged field a visible <label for=\"…\">, or aria-labelledby pointing at "
            "visible text. A placeholder isn't a label: it disappears as soon as the user types."
        ),
        standard="WCAG 3.3.2 — Labels or Instructions (Level A)",
    ),
    "missing_label",
    "label",
    "select-name",
    "aria-input-field-name",
    "aria-toggle-field-name",
)
_register(
    _ActionSpec(
        key="color-contrast",
        title="Raise the contrast of low-contrast text",
        description=(
            "Darken the text or lighten its background until each flagged element reaches the "
            "ratio shown: 4.5:1 for body text, 3:1 for large text. The failures usually share a "
            "few colour values, so fixing those tokens fixes most of them at once."
        ),
        standard=cite("1.4.3"),
    ),
    "color-contrast",
)
_register(
    _ActionSpec(
        key="link-names",
        title="Give every link a name",
        description=(
            "Give each flagged link text that says where it goes, or an aria-label for a link "
            "that shows only an icon or image. Without one, a screen reader announces just "
            "\"link\" or reads out the URL."
        ),
        standard=cite("2.4.4"),
    ),
    "link-name",
)
_register(
    _ActionSpec(
        key="page-language",
        title="Declare the page language",
        description=(
            "Set a valid lang attribute on <html> (for example lang=\"en\"). Screen readers use "
            "it to pick the voice and pronunciation."
        ),
        standard=cite("3.1.1"),
    ),
    "html-has-lang",
    "html-lang-valid",
    "html-xml-lang-mismatch",
)
_register(
    _ActionSpec(
        key="aria-validity",
        title="Correct invalid ARIA roles and attributes",
        description=(
            "Fix each flagged role or aria-* attribute: it must exist, be allowed on that element, "
            "have a valid value, and include any attributes its role requires. Invalid ARIA can "
            "make a working control unusable with a screen reader."
        ),
        standard=cite("4.1.2"),
    ),
    "aria-allowed-attr",
    "aria-prohibited-attr",
    "aria-required-attr",
    "aria-roles",
    "aria-valid-attr",
    "aria-valid-attr-value",
    "aria-deprecated-role",
)
_register(
    _ActionSpec(
        key="aria-structure",
        title="Make ARIA roles match the page structure",
        description=(
            "Some roles only make sense inside, or around, particular other roles: a treeitem "
            "belongs in a tree, a menuitem in a menu, and a tree must contain treeitems. For each "
            "flagged element, either complete the pattern or remove the role and let the native "
            "HTML element speak for itself. Plain navigation lists rarely need widget roles such "
            "as tree or menubar, so removing them is usually the smaller fix."
        ),
        standard=cite("1.3.1"),
    ),
    "aria-required-parent",
    "aria-required-children",
)
_register(
    _ActionSpec(
        key="list-structure",
        title="Fix the list markup",
        description=(
            "Keep each <ul> and <ol> to <li> children (plus <script> or <template>), and each "
            "<li> inside a <ul> or <ol>; the same for <dl>, <dt> and <dd>. An ARIA role on a "
            "list or its items is a common cause: the role replaces the list semantics that "
            "screen readers announce, such as \"list, 6 items\"."
        ),
        standard=cite("1.3.1"),
    ),
    "list",
    "listitem",
    "definition-list",
    "dlitem",
)
_register(
    _ActionSpec(
        key="frame-titles",
        title="Title every frame",
        description=(
            "Give each flagged <iframe> a title attribute describing its content, so screen "
            "reader users know what it is before entering it."
        ),
        standard=cite("4.1.2"),
    ),
    "frame-title",
)
_register(
    _ActionSpec(
        key="target-size",
        title="Enlarge small tap targets",
        description=(
            "Make each flagged control at least 24 by 24 CSS pixels, or space it so a 24-pixel "
            "circle around it doesn't overlap a neighbouring target."
        ),
        standard=cite("2.5.8"),
    ),
    "target-size",
)
_register(
    _ActionSpec(
        key="allow-zoom",
        title="Allow the page to be zoomed",
        description=(
            "Remove user-scalable=no and any maximum-scale below 2 from the viewport meta tag, "
            "so people can enlarge text on mobile."
        ),
        standard=cite("1.4.4"),
    ),
    "meta-viewport",
)
_register(
    _ActionSpec(
        key="meta-description",
        title="Write a meta description",
        description=(
            "Add a <meta name=\"description\"> of roughly 150 characters that says what the page "
            "offers. Without one, search engines pick their own snippet for the result."
        ),
    ),
    "missing_meta_description",
)
_register(
    _ActionSpec(
        key="open-graph",
        title="Add Open Graph tags",
        description=(
            "Add og:title, og:description and og:image so links to this page show a proper "
            "preview when shared on social platforms and in messaging apps."
        ),
    ),
    "missing_open_graph_tags",
)

# Measured performance findings and model-written recommendations: the
# finding's own text already names the change, so only the title is set here,
# phrased as the thing to do rather than the problem observed.
for _rule_id, _key, _title in [
    ("slow_lcp", "lcp", "Make the main content appear sooner (LCP)"),
    ("high_cls", "cls", "Stop the layout shifting while it loads (CLS)"),
    ("slow_inp", "inp", "Make interactions respond faster (INP)"),
    ("value_proposition_clarity", "copy-value-proposition", "Say plainly what you offer and for whom"),
    ("readability", "copy-readability", "Make the copy easier to scan"),
    ("cta_quality", "copy-cta", "Make call-to-action text specific"),
    ("jargon", "copy-jargon", "Replace jargon with plain language"),
    ("trust_signals", "copy-trust", "Back claims with concrete evidence"),
    ("visual_hierarchy", "visual-hierarchy", "Give the page one clear focal point"),
    ("cta_visibility", "visual-cta", "Make the main call to action stand out"),
    ("layout_issues", "visual-layout", "Fix the layout problems"),
    ("contrast_problems", "visual-contrast", "Raise the contrast of hard-to-read text"),
]:
    _register(_ActionSpec(key=_key, title=_title), _rule_id)


def build_action_plan(
    categories: dict[str, CategoryResult], limit: int = 10
) -> tuple[list[ActionItem], list[str]]:
    """Consolidate findings into ranked actions.

    Returns the actions plus the KPI notes — the outcome metrics deliberately
    kept out of the plan, so their absence reads as a decision rather than an
    omission.
    """
    actions: dict[str, ActionItem] = {}
    closed: dict[str, list[Recommendation]] = {}
    kpis: list[str] = []

    for name, result in categories.items():
        if result is None:
            continue
        for rec in result.recommendations:
            if _is_outcome_metric(rec):
                kpis.append(_kpi_note(rec, result))
                continue
            closed.setdefault(_merge(actions, rec, name), []).append(rec)

    for key, recs in closed.items():
        action = actions[key]
        action.findings_resolved = count_flagged(recs)
        axe_rules = [r for r in dict.fromkeys(rec.rule_id for rec in recs if _is_axe(rec)) if r]
        if axe_rules:
            # The findings' own validation is about one element; an action
            # covers every element its rules flagged.
            action.validation = (
                "Re-run this audit, or axe DevTools on the page, and confirm "
                + ("this rule no longer reports any element."
                   if len(axe_rules) == 1 else
                   "none of these rules reports an element any more.")
            )

    # Performance work comes from the measured opportunities rather than from
    # the threshold findings: "Eliminate render-blocking resources: main.css,
    # vendor.js (~1240 ms)" is a task, where "Slow LCP" is a symptom.
    performance = categories.get("performance")
    if performance is not None:
        for action in _performance_opportunity_actions(performance):
            existing = actions.get(action.key)
            if existing is None:
                actions[action.key] = action

    ordered = sorted(actions.values(), key=_sort_key)
    return ordered[:limit], kpis


def _is_outcome_metric(rec: Recommendation) -> bool:
    """True for findings that report a score rather than a fixable defect."""
    return rec.rule_id == "low_performance_score"


def _kpi_note(rec: Recommendation, result: CategoryResult) -> str:
    measured = rec.evidence.measured_value if rec.evidence else None
    value = measured or (f"{result.score:.0f}/100" if result.score is not None else "not measured")
    return (
        f"Lighthouse performance score ({value}) is the measure of success for the performance "
        "actions in this plan, not a task in itself — re-run the audit to confirm it moves."
    )


def _is_axe(rec: Recommendation) -> bool:
    return bool(rec.help_url) and rec.category.value == "accessibility"


def _merge(actions: dict[str, ActionItem], rec: Recommendation, category: str) -> str:
    """Fold one finding into its action and return the action's key.
    `findings_resolved` is set afterwards, from every finding merged."""
    spec = _ACTION_BY_RULE.get(rec.rule_id or "")
    key = spec.key if spec else (rec.rule_id or rec.title)

    existing = actions.get(key)
    if existing is None:
        actions[key] = ActionItem(
            key=key,
            title=spec.title if spec else rec.title,
            description=_action_description(spec, rec),
            categories=[category],
            rule_ids=[rec.rule_id] if rec.rule_id else [],
            findings_resolved=1,
            severity=rec.severity,
            impact=rec.impact,
            effort=rec.effort,
            timing=rec.timing,
            confidence=rec.confidence,
            detection=rec.detection,
            # An axe-core finding cites the criteria its rule is tagged with;
            # the action cites the same, so plan and finding can't disagree.
            primary_standard=(rec.wcag_criterion if rec.help_url and rec.wcag_criterion
                              else spec.standard if spec else rec.wcag_criterion),
            validation=rec.validation,
            owner=rec.owner,
        )
        return key

    if category not in existing.categories:
        existing.categories.append(category)
    if rec.rule_id and rec.rule_id not in existing.rule_ids:
        existing.rule_ids.append(rec.rule_id)
    # The merged action inherits the most urgent characterization of any
    # finding it closes — merging must never quietly downgrade a problem.
    if _SEVERITY_RANK.get(rec.severity, 9) < _SEVERITY_RANK.get(existing.severity, 9):
        existing.severity = rec.severity
    if _IMPACT_RANK.get(rec.impact, 9) < _IMPACT_RANK.get(existing.impact, 9):
        existing.impact = rec.impact
    if _TIMING_RANK.get(rec.timing, 9) < _TIMING_RANK.get(existing.timing, 9):
        existing.timing = rec.timing
    if _EFFORT_RANK.get(rec.effort, 9) > _EFFORT_RANK.get(existing.effort, 9):
        existing.effort = rec.effort  # the harder of the two is the real cost
    if existing.primary_standard is None:
        existing.primary_standard = rec.wcag_criterion
    if existing.validation is None:
        existing.validation = rec.validation
    return key


def _action_description(spec: Optional[_ActionSpec], rec: Recommendation) -> str:
    """The action's text. Falls back to the finding's own text, except for an
    axe-core rule with no spec: its findings describe one element each ("Text
    contrast is 2.84:1"), which would misdescribe a fix covering several."""
    if spec and spec.description:
        return spec.description
    if _is_axe(rec):
        return (
            "Fix each element listed under this rule in the accessibility findings. The rule's "
            "reference page lists the accepted ways to pass it."
        )
    return rec.description


def _performance_opportunity_actions(performance: CategoryResult) -> list[ActionItem]:
    """Concrete interventions from Lighthouse's own measured opportunities."""
    raw = performance.raw_data or {}
    opportunities = raw.get("opportunities") or []

    items: list[ActionItem] = []
    for opportunity in opportunities[:4]:
        audit_id = opportunity.get("audit_id")
        if not audit_id:
            continue
        savings = []
        if opportunity.get("savings_ms"):
            savings.append(f"~{opportunity['savings_ms']:,.0f} ms")
        if opportunity.get("savings_bytes"):
            savings.append(f"{opportunity['savings_bytes'] / 1024:,.0f} KB")
        resources = opportunity.get("resources") or []

        # Lighthouse titles are imperative fragments with no terminal
        # punctuation ("Eliminate render-blocking resources"), so they need a
        # sentence break before the measured detail runs on into them.
        description = opportunity.get("title", audit_id).rstrip(".") + "."
        if resources:
            description += f" Measured on this page: {', '.join(resources[:3])}."
        if savings:
            description += f" Estimated saving {', '.join(savings)}."

        items.append(ActionItem(
            key=f"perf-{audit_id}",
            title=opportunity.get("title") or humanize(audit_id),
            description=description,
            categories=["performance"],
            rule_ids=[audit_id],
            findings_resolved=1,
            severity=Severity.HIGH if (opportunity.get("savings_ms") or 0) >= 500 else Severity.MEDIUM,
            impact=ImpactLevel.HIGH if (opportunity.get("savings_ms") or 0) >= 500 else ImpactLevel.MEDIUM,
            effort=EffortLevel.MODERATE,
            timing=TimingBand.NEXT_SPRINT,
            confidence=ConfidenceLevel.HIGH,
            detection=DetectionMethod.AUTOMATED,
            estimated_saving=", ".join(savings) or None,
            validation=(
                "Re-run Lighthouse under the conditions recorded in Methodology and confirm the "
                "opportunity's estimated saving is realized."
            ),
        ))
    return items


def _sort_key(action: ActionItem) -> tuple:
    return (
        _TIMING_RANK.get(action.timing, 3),
        _IMPACT_RANK.get(action.impact, 3),
        _SEVERITY_RANK.get(action.severity, 9),
        _DETECTION_RANK.get(action.detection, 3),
        _EFFORT_RANK.get(action.effort, 3),
        -action.findings_resolved,
    )


def describe_benefit(action: ActionItem) -> str:
    """'Accessibility, SEO — closes 2 findings' for the plan's benefit column."""
    categories = ", ".join(humanize(c) for c in action.categories)
    if action.findings_resolved > 1:
        return f"{categories} — closes {pluralize(action.findings_resolved, 'finding')}"
    return categories
