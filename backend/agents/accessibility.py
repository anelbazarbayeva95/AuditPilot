"""
Accessibility agent: axe-core's WCAG A/AA results, turned into findings.

The scraper runs axe-core in the page it has already loaded (`axe_runner.py`)
and stores the result on `ScrapedPageData.axe`. This agent doesn't test
anything itself; it turns that result into the report's own terms:

  - each element a failing rule flagged becomes a `Recommendation`, with the
    rule's WCAG criterion, axe's reason, and AuditPilot's selector, landmark
    and markup excerpt for that element
  - each rule axe-core couldn't decide (`incomplete`) becomes a
    `ManualReviewItem`: listed for a person to check, never scored
  - the score deducts once per failing rule, by impact, and prints the
    arithmetic (`scoring.score_rules_with_explanation`)

Previously this agent ran five hand-written checks. axe-core covers those
five plus contrast, ARIA validity, link names, language and the rest of what
can be tested automatically, it is the engine behind Lighthouse's
accessibility score, and its rules are documented and versioned, so a finding
can cite exactly which rule produced it.

If axe-core didn't run, the agent raises, and the category reads "Analysis
failed" rather than a clean score nobody measured.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional, Union

from agents.base import BaseAgent
from agents.prioritization import prioritize
from agents.scoring import score_rules_with_explanation
from agents.wcag import cite_tags
from labels import pluralize
from models.schemas import (
    AuditCategory,
    AxeNode,
    AxeRuleResult,
    AxeRun,
    CategoryCoverage,
    CategoryResult,
    ConfidenceLevel,
    CoverageMethod,
    DetectionMethod,
    Evidence,
    ManualReviewItem,
    Recommendation,
    ScrapedPageData,
    Severity,
)

# axe-core's impact scale onto the report's severity scale. Same order, same
# number of steps; the names differ only because the report predates axe.
SEVERITY_BY_IMPACT: dict[str, Severity] = {
    "critical": Severity.CRITICAL,
    "serious": Severity.HIGH,
    "moderate": Severity.MEDIUM,
    "minor": Severity.LOW,
}

# What automated testing can't establish, whichever engine runs it: published
# estimates put automated coverage at somewhere between a third and just over
# half of WCAG issues. These are the main areas left for a person.
ACCESSIBILITY_NOT_COVERED = [
    "Keyboard operability, focus order and focus visibility",
    "Keyboard traps",
    "Screen reader announcements and reading order",
    "Whether alt text and labels are accurate, not just present",
    "Motion, animation and time limits",
    "Media captions, transcripts and audio description",
    "Zoom, reflow and text spacing",
    "Error identification and recovery in forms",
    "Pages other than the one audited, and states behind interaction",
]

# Examples listed per manual-review item; the rest are counted.
MANUAL_REVIEW_EXAMPLES = 5


class AccessibilityAgent(BaseAgent):
    category = AuditCategory.ACCESSIBILITY

    async def analyze(self, url: str, context: dict[str, Any]) -> CategoryResult:
        """BaseAgent entrypoint. Expects `context["page_data"]` with an axe-core run attached."""
        page_data = _coerce_page_data(context.get("page_data"))
        axe = page_data.axe
        if axe is None:
            reason = page_data.axe_error or "no result was recorded"
            raise RuntimeError(f"axe-core could not run on this page ({reason}).")
        return build_result(axe)


def build_result(axe: AxeRun) -> CategoryResult:
    """The Accessibility category from an axe-core run (pure; no browser)."""
    rules = [_ScoredRule.of(rule) for rule in axe.violations]
    score, explanation = score_rules_with_explanation(rules)
    recommendations = [rec for rule in axe.violations for rec in rule_recommendations(rule)]
    manual = [manual_review_item(rule) for rule in axe.incomplete]

    return CategoryResult(
        category=AuditCategory.ACCESSIBILITY,
        score=score,
        score_explanation=explanation,
        coverage=coverage(axe),
        summary=_summarize(axe, manual),
        recommendations=recommendations,
        manual_review=manual,
        raw_data={
            "engine": "axe-core",
            "version": axe.version,
            "tags": list(axe.tags),
            "rules_run": axe.rules_run,
            "rules_applicable": axe.rules_applicable,
            "rules_passed": axe.rules_passed,
            "rules_failed": [
                {"id": rule.id, "impact": rule.impact, "elements": rule.node_count}
                for rule in axe.violations
            ],
            "rules_needing_review": [
                {"id": rule.id, "elements": rule.node_count} for rule in axe.incomplete
            ],
        },
    )


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _ScoredRule:
    """What the scorer needs from a failing rule."""

    label: str
    severity: Severity
    element_count: int

    @classmethod
    def of(cls, rule: AxeRuleResult) -> "_ScoredRule":
        return cls(label=_rule_label(rule), severity=severity_of(rule.impact), element_count=rule.node_count)


def severity_of(impact: Optional[str]) -> Severity:
    """axe impact to report severity. A rule axe didn't rate counts as moderate."""
    return SEVERITY_BY_IMPACT.get(impact or "", Severity.MEDIUM)


def rule_recommendations(rule: AxeRuleResult) -> list[Recommendation]:
    """One finding per element the rule flagged (as many as axe-core listed)."""
    criterion = cite_tags(rule.tags)
    # The rule id stays out of the prose (it's in the appendix and the
    # reference link); the rule's own title says which check to look for.
    validation = (
        "Re-run this audit, or axe DevTools on the page, and confirm this element is no longer "
        "reported under this rule."
    )
    findings = []
    for node in rule.nodes:
        measured, threshold = _measurement(rule.id, node)
        evidence = None
        if node.dom_excerpt or node.html or measured:
            evidence = Evidence(
                dom_excerpt=node.dom_excerpt or node.html,
                measured_value=measured,
                threshold=threshold,
            )
        findings.append(
            prioritize(
                Recommendation(
                    title=rule.help,
                    description=_node_description(rule, node, measured, threshold),
                    severity=severity_of(node.impact or rule.impact),
                    category=AuditCategory.ACCESSIBILITY,
                    context=node.context or node.selector or node.target,
                    selector=node.selector,
                    section=node.section,
                    wcag_criterion=criterion,
                    help_url=rule.help_url,
                    rule_id=rule.id,
                    # axe-core's violations are deterministic results on the
                    # rendered DOM; undecidable cases went to manual review.
                    detection=DetectionMethod.AUTOMATED,
                    confidence=ConfidenceLevel.HIGH,
                    validation=validation,
                    # Every element the rule flagged, including any past
                    # the listed ones, so a renderer can say "20 of 45".
                    occurrences=rule.node_count,
                    evidence=evidence,
                )
            )
        )
    return findings


def manual_review_item(rule: AxeRuleResult) -> ManualReviewItem:
    """A rule axe-core couldn't decide, with a few of the elements and its reason for each."""
    examples = []
    for node in rule.nodes[:MANUAL_REVIEW_EXAMPLES]:
        where = node.context or node.selector or node.target or "an element"
        reason = _first_message(node)
        examples.append(f"{where}: {reason}" if reason else where)
    return ManualReviewItem(
        rule_id=rule.id,
        title=rule.help,
        description=_sentence(rule.description),
        wcag_criterion=cite_tags(rule.tags),
        help_url=rule.help_url,
        element_count=rule.node_count,
        examples=examples,
    )


def _node_description(
    rule: AxeRuleResult, node: AxeNode, measured: Optional[str], threshold: Optional[str]
) -> str:
    """What's wrong with this element, from axe-core's own result for it."""
    if measured and threshold:
        return f"Text contrast is {measured}; WCAG requires {threshold} for text of this size and weight."
    reasons = _reasons(node)
    requirement = _sentence(rule.description)
    if not reasons:
        return requirement
    return f"{requirement} {reasons}"


# axe-core's own check messages are full sentences ("aria-labelledby attribute
# does not exist, references elements that do not exist or references elements
# that are empty"); listing five of them makes a paragraph nobody reads. The
# common name-and-label checks get a short phrase instead. Any other check
# keeps axe's message.
_SHORT_CHECK = {
    "has-alt": "no alt attribute",
    "alt-space-value": "alt is only whitespace",
    "aria-label": "no aria-label",
    "aria-labelledby": "no aria-labelledby",
    "non-empty-title": "no title attribute",
    "non-empty-alt": "no non-empty alt",
    "non-empty-value": "no value",
    "non-empty-placeholder": "no placeholder",
    "presentational-role": 'not marked decorative (role="none" or "presentation")',
    "has-visible-text": "no text a screen reader can read",
    "button-has-visible-text": "no text a screen reader can read",
    "implicit-label": "no wrapping <label>",
    "explicit-label": "no <label for>",
    "doc-has-title": "no non-empty <title>",
    "has-lang": "no lang attribute",
    "focusable-no-name": "focusable but has no accessible name",
}


def _check_text(check) -> str:
    return _SHORT_CHECK.get(check.id) or _lower_first(check.message.rstrip("."))


def _reasons(node: AxeNode) -> str:
    """axe-core's failed checks for one element, as one sentence.

    `any` checks are alternatives (the element fails if none is satisfied),
    `all` and `none` checks must each pass, which is how axe-core words its
    own failure summary.
    """
    any_msgs = [_check_text(c) for c in node.any if c.message or c.id in _SHORT_CHECK]
    must_msgs = [_check_text(c) for c in node.all + node.none if c.message or c.id in _SHORT_CHECK]
    parts = []
    if any_msgs:
        lead = "Found" if len(any_msgs) == 1 else "No accepted way to pass is present"
        parts.append(f"{lead}: " + "; ".join(any_msgs) + ".")
    if must_msgs:
        parts.append("Found: " + "; ".join(must_msgs) + ".")
    return " ".join(parts)


# axe-core's colour-contrast data, kept by axe_runner as scalars.
_CONTRAST_RULES = {"color-contrast", "color-contrast-enhanced"}


def _measurement(rule_id: str, node: AxeNode) -> tuple[Optional[str], Optional[str]]:
    """(measured value, threshold) for rules that measure something, else (None, None)."""
    if rule_id not in _CONTRAST_RULES:
        return None, None
    for check in node.any + node.all + node.none:
        data = check.data or {}
        ratio, expected = data.get("contrastRatio"), data.get("expectedContrastRatio")
        if not isinstance(ratio, (int, float)) or not expected:
            continue
        detail = [f"{data['fgColor']} text on {data['bgColor']}"] if data.get("fgColor") and data.get("bgColor") else []
        if data.get("fontSize"):
            detail.append(str(data["fontSize"]))
        if data.get("fontWeight"):
            detail.append(f"{data['fontWeight']} weight")
        measured = f"{ratio:g}:1" + (f" ({', '.join(detail)})" if detail else "")
        return measured, f"at least {expected}"
    return None, None


def _first_message(node: AxeNode) -> Optional[str]:
    for check in node.any + node.all + node.none:
        if check.message:
            return check.message
    return None


def _rule_label(rule: AxeRuleResult) -> str:
    """How a rule is named in the score arithmetic: its help text, lower-cased."""
    return _lower_first(rule.help.rstrip("."))


def _sentence(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text.endswith((".", "!", "?")) else text + "."


_ACRONYM = re.compile(r"^[A-Z]{2,}")


def _lower_first(text: str) -> str:
    """'Element has no title' -> 'element has no title'; 'ARIA ...' stays."""
    text = text.strip()
    if not text or _ACRONYM.match(text):
        return text
    return text[0].lower() + text[1:]


# ---------------------------------------------------------------------------
# Coverage and summary
# ---------------------------------------------------------------------------

def coverage(axe: Optional[AxeRun] = None) -> CategoryCoverage:
    """What axe-core tested on this page, and what automated testing can't."""
    if axe is None:
        checks_run = ["axe-core WCAG 2.0, 2.1 and 2.2 Level A and AA rules"]
    else:
        checks_run = [
            f"{pluralize(axe.rules_run, 'axe-core ' + axe.version + ' rule')} for WCAG 2.0, 2.1 "
            f"and 2.2 Levels A and AA; {axe.rules_applicable} applied to elements on this page"
        ]
    return CategoryCoverage(
        checks_run=checks_run,
        checks_not_covered=list(ACCESSIBILITY_NOT_COVERED),
        method=CoverageMethod.AUTOMATED,
        notes=(
            "axe-core run on the rendered DOM of a single URL at one viewport. Rules it could not "
            "decide are listed for manual review and not scored. No assistive-technology testing."
        ),
    )


def _summarize(axe: AxeRun, manual: list[ManualReviewItem]) -> str:
    applied = f"the {pluralize(axe.rules_applicable, 'axe-core rule')} that applied to this page"
    if not axe.violations:
        summary = f"No failures across {applied}."
    else:
        elements = sum(rule.node_count for rule in axe.violations)
        summary = (
            f"{pluralize(len(axe.violations), 'rule')} failed, on "
            f"{pluralize(elements, 'element')}, out of {applied}."
        )
    listed = max((len(rule.nodes) for rule in axe.violations), default=0)
    if any(rule.node_count > len(rule.nodes) for rule in axe.violations):
        summary += (
            f" Findings list at most {listed} elements per rule; the element count includes "
            "every one axe-core flagged."
        )
    if manual:
        summary += f" {pluralize(len(manual), 'rule')} could not be decided automatically and "
        summary += "need" if len(manual) != 1 else "needs"
        summary += " a manual check."
    if not axe.violations:
        summary += " See Methodology for what automated testing does not cover."
    return summary


def _coerce_page_data(page_data: Union[ScrapedPageData, dict, None]) -> ScrapedPageData:
    if isinstance(page_data, ScrapedPageData):
        return page_data
    if isinstance(page_data, dict):
        return ScrapedPageData(**page_data)
    raise ValueError("AccessibilityAgent requires context['page_data'] (ScrapedPageData or dict)")
