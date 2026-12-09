"""Tests for the Accessibility agent: axe-core results in, report findings out.

No browser here: the axe runs are synthetic, shaped like axe-core 4.14's real
output as `axe_runner` reduces it. `tests/test_axe_runner.py` runs the real
engine in Chromium.
"""

from __future__ import annotations

import pytest

from agents.accessibility import (
    ACCESSIBILITY_NOT_COVERED,
    AccessibilityAgent,
    build_result,
    severity_of,
)
from agents.scoring import CRITICAL_FAILURE_SCORE_CAP
from agents.wcag import cite, cite_tags, criteria_from_tags
from models.schemas import (
    AuditCategory,
    AxeCheck,
    AxeNode,
    AxeRuleResult,
    AxeRun,
    ConfidenceLevel,
    DetectionMethod,
    EffortLevel,
    Recommendation,
    ScrapedPageData,
    Severity,
    count_flagged,
    count_flagged_by_severity,
)


def contrast_node(ratio=2.84, fg="#999999", bg="#ffffff", text="Home", selector="html > body > header > a"):
    message = (
        f"Element has insufficient color contrast of {ratio} (foreground color: {fg}, background "
        f"color: {bg}, font size: 12.0pt (16px), font weight: normal). Expected contrast ratio of 4.5:1"
    )
    return AxeNode(
        target="header > a",
        html=f'<a href="/">{text}</a>',
        impact="serious",
        failure_summary="Fix any of the following:\n  " + message,
        any=[AxeCheck(id="color-contrast", message=message, data={
            "fgColor": fg, "bgColor": bg, "contrastRatio": ratio,
            "fontSize": "12.0pt (16px)", "fontWeight": "normal", "expectedContrastRatio": "4.5:1",
        })],
        selector=selector,
        section="Header",
        dom_excerpt=f'<a href="/">{text}</a>',
        context=text,
    )


def image_node(src="https://example.com/hero.png", selector="html > body > main > img"):
    return AxeNode(
        target="img",
        html=f'<img src="{src}">',
        impact="critical",
        any=[
            AxeCheck(id="has-alt", message="Element does not have an alt attribute"),
            AxeCheck(id="aria-label", message="aria-label attribute does not exist or is empty"),
            AxeCheck(id="non-empty-title", message="Element has no title attribute", data={"messageKey": "noAttr"}),
        ],
        selector=selector,
        section="Main content",
        dom_excerpt=f'<img src="{src}">',
        context=src,
    )


def contrast_rule(*nodes, node_count=None):
    nodes = list(nodes) or [contrast_node()]
    return AxeRuleResult(
        id="color-contrast",
        impact="serious",
        help="Elements must meet minimum color contrast ratio thresholds",
        description="Ensure the contrast between foreground and background colors meets WCAG 2 AA "
        "minimum contrast ratio thresholds",
        help_url="https://dequeuniversity.com/rules/axe/4.14/color-contrast",
        tags=["cat.color", "wcag2aa", "wcag143", "TTv5", "EN-9.1.4.3"],
        node_count=node_count if node_count is not None else len(nodes),
        nodes=nodes,
    )


def image_rule(*nodes):
    nodes = list(nodes) or [image_node()]
    return AxeRuleResult(
        id="image-alt",
        impact="critical",
        help="Images must have alternative text",
        description="Ensure <img> elements have alternative text or a role of none or presentation",
        help_url="https://dequeuniversity.com/rules/axe/4.14/image-alt",
        tags=["cat.text-alternatives", "wcag2a", "wcag111", "section508"],
        node_count=len(nodes),
        nodes=nodes,
    )


def title_rule():
    return AxeRuleResult(
        id="document-title",
        impact="serious",
        help="Documents must have <title> element to aid in navigation",
        description="Ensure each HTML document contains a non-empty <title> element",
        help_url="https://dequeuniversity.com/rules/axe/4.14/document-title",
        tags=["cat.text-alternatives", "wcag2a", "wcag242"],
        node_count=1,
        # The page itself: axe targets <html>, which has no element to point at.
        nodes=[AxeNode(target="html", html="<html lang=\"en\">", impact="serious", any=[
            AxeCheck(id="doc-has-title", message="Document does not have a non-empty <title> element"),
        ])],
    )


def run_of(violations=(), incomplete=(), passed=20, inapplicable=40):
    return AxeRun(
        version="4.14.1",
        tags=["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
        violations=list(violations),
        incomplete=list(incomplete),
        rules_passed=passed,
        rules_inapplicable=inapplicable,
    )


class TestFindings:
    def test_one_finding_per_flagged_element(self):
        result = build_result(run_of([contrast_rule(contrast_node(), contrast_node(text="About",
                                                    selector="html > body > header > a:nth-of-type(2)"))]))
        assert [r.context for r in result.recommendations] == ["Home", "About"]
        assert {r.rule_id for r in result.recommendations} == {"color-contrast"}

    def test_finding_carries_axe_and_auditpilot_evidence(self):
        [rec] = build_result(run_of([image_rule()])).recommendations
        assert rec.title == "Images must have alternative text"
        assert rec.category is AuditCategory.ACCESSIBILITY
        assert rec.severity is Severity.CRITICAL
        assert rec.selector == "html > body > main > img"
        assert rec.section == "Main content"
        assert rec.context == "https://example.com/hero.png"
        assert rec.help_url == "https://dequeuniversity.com/rules/axe/4.14/image-alt"
        assert rec.wcag_criterion == "WCAG 1.1.1 — Non-text Content (Level A)"
        assert rec.evidence.dom_excerpt == '<img src="https://example.com/hero.png">'
        assert rec.detection is DetectionMethod.AUTOMATED
        assert rec.confidence is ConfidenceLevel.HIGH

    def test_description_states_the_requirement_and_axes_reasons(self):
        [rec] = build_result(run_of([image_rule()])).recommendations
        assert rec.description.startswith(
            "Ensure <img> elements have alternative text or a role of none or presentation."
        )
        assert rec.description.endswith(
            "No accepted way to pass is present: no alt attribute; no aria-label; no title attribute."
        )

    def test_unknown_checks_keep_axes_own_message(self):
        node = image_node().model_copy(update={"any": [AxeCheck(id="new-check", message="Something specific.")]})
        [rec] = build_result(run_of([image_rule(node)])).recommendations
        assert rec.description.endswith("Found: something specific.")

    def test_contrast_finding_prints_the_measured_ratio_and_threshold(self):
        [rec] = build_result(run_of([contrast_rule()])).recommendations
        assert rec.evidence.measured_value == (
            "2.84:1 (#999999 text on #ffffff, 12.0pt (16px), normal weight)"
        )
        assert rec.evidence.threshold == "at least 4.5:1"
        assert "2.84:1" in rec.description and "4.5:1" in rec.description

    def test_page_level_rule_has_no_selector(self):
        [rec] = build_result(run_of([title_rule()])).recommendations
        assert rec.selector is None and rec.section is None
        # Something to show in the "Detected" block all the same: axe's own target.
        assert rec.context == "html"

    def test_findings_get_prioritization(self):
        [rec] = build_result(run_of([image_rule()])).recommendations
        assert rec.effort is EffortLevel.QUICK
        assert rec.impact is not None and rec.timing is not None
        assert "axe DevTools" in rec.validation and "image-alt" not in rec.validation

    @pytest.mark.parametrize("impact, severity", [
        ("critical", Severity.CRITICAL), ("serious", Severity.HIGH),
        ("moderate", Severity.MEDIUM), ("minor", Severity.LOW), (None, Severity.MEDIUM),
    ])
    def test_impact_maps_to_severity(self, impact, severity):
        assert severity_of(impact) is severity


class TestScoring:
    def test_clean_run_scores_100(self):
        result = build_result(run_of())
        assert result.score == 100
        assert result.score_explanation == "No rule failed: 100 - 0 = 100."

    def test_deducts_once_per_rule_not_per_element(self):
        many = [contrast_node(selector=f"p:nth-of-type({i})") for i in range(12)]
        result = build_result(run_of([contrast_rule(*many)]))
        assert len(result.recommendations) == 12
        assert result.score == 90
        assert "(high, 12 elements) = -10" in result.score_explanation

    def test_critical_rule_caps_the_score(self):
        result = build_result(run_of([image_rule()]))
        assert result.score == CRITICAL_FAILURE_SCORE_CAP
        assert "Capped at 50" in result.score_explanation

    def test_explanation_adds_up(self):
        result = build_result(run_of([contrast_rule(), title_rule()]))
        assert result.score == 80
        assert result.score_explanation.endswith("= 80.")


class TestManualReview:
    def incomplete_contrast(self):
        node = AxeNode(target="div > p", impact="serious", selector="html > body > div > p",
                       context="Over image", any=[AxeCheck(
                           id="color-contrast",
                           message="Element's background color could not be determined due to a "
                           "background image")])
        return contrast_rule(node).model_copy(update={"node_count": 3})

    def test_incomplete_rules_become_manual_review_not_findings(self):
        result = build_result(run_of(incomplete=[self.incomplete_contrast()]))
        assert result.recommendations == []
        assert result.score == 100
        [item] = result.manual_review
        assert item.rule_id == "color-contrast"
        assert item.element_count == 3
        assert item.wcag_criterion == cite("1.4.3")
        assert item.help_url.endswith("/color-contrast")
        assert item.examples == [
            "Over image: Element's background color could not be determined due to a background image"
        ]

    def test_summary_mentions_manual_review(self):
        result = build_result(run_of(incomplete=[self.incomplete_contrast()]))
        assert "1 rule could not be decided automatically and needs a manual check" in result.summary


class TestSummaryAndCoverage:
    def test_summary_counts_rules_and_elements(self):
        result = build_result(run_of([contrast_rule(contrast_node(), contrast_node()), image_rule()]))
        assert result.summary.startswith(
            "2 rules failed, on 3 elements, out of the 22 axe-core rules that applied to this page."
        )

    def test_clean_summary_points_to_methodology(self):
        result = build_result(run_of())
        assert result.summary.startswith("No failures across the 20 axe-core rules")
        assert "Methodology" in result.summary

    def test_summary_says_when_elements_were_not_all_listed(self):
        result = build_result(run_of([contrast_rule(contrast_node(), node_count=45)]))
        assert "the element count includes every one axe-core flagged" in result.summary

    def test_coverage_states_engine_rules_and_limits(self):
        coverage = build_result(run_of()).coverage
        [line] = coverage.checks_run
        assert "60 axe-core 4.14.1 rules" in line
        assert "20 applied" in line
        assert coverage.checks_not_covered == ACCESSIBILITY_NOT_COVERED
        assert not any("contrast" in item.lower() for item in coverage.checks_not_covered)

    def test_raw_data_holds_counts_not_the_whole_run(self):
        raw = build_result(run_of([image_rule()])).raw_data
        assert raw["engine"] == "axe-core" and raw["version"] == "4.14.1"
        assert raw["rules_failed"] == [{"id": "image-alt", "impact": "critical", "elements": 1}]
        assert "violations" not in raw


class TestAgent:
    async def test_analyze_reads_the_run_from_page_data(self):
        page = ScrapedPageData(url="https://example.com", axe=run_of([image_rule()]))
        result = await AccessibilityAgent().analyze(page.url, {"page_data": page})
        assert result.category is AuditCategory.ACCESSIBILITY
        assert [r.rule_id for r in result.recommendations] == ["image-alt"]

    async def test_accepts_a_dict_payload(self):
        page = ScrapedPageData(url="https://example.com", axe=run_of())
        result = await AccessibilityAgent().analyze(page.url, {"page_data": page.model_dump()})
        assert result.score == 100

    async def test_no_axe_run_is_a_failure_not_a_clean_score(self):
        page = ScrapedPageData(url="https://example.com", axe_error="Evaluation failed: boom")
        with pytest.raises(RuntimeError, match="axe-core could not run on this page"):
            await AccessibilityAgent().analyze(page.url, {"page_data": page})


class TestWcag:
    def test_parses_criterion_tags_and_ignores_level_tags(self):
        assert criteria_from_tags(["wcag2aa", "wcag143", "wcag1410", "wcag21aa", "wcag412"]) == [
            "1.4.3", "1.4.10", "4.1.2",
        ]

    def test_cites_name_and_level(self):
        assert cite("2.5.8") == "WCAG 2.5.8 — Target Size (Minimum) (Level AA)"
        assert cite("9.9.9") == "WCAG 9.9.9"

    def test_several_criteria_are_joined(self):
        assert cite_tags(["wcag244", "wcag412"]) == (
            "WCAG 2.4.4 — Link Purpose (In Context) (Level A); WCAG 4.1.2 — Name, Role, Value (Level A)"
        )
        assert cite_tags(["best-practice"]) is None


class TestActionPlan:
    def test_axe_rules_join_the_existing_fixes_and_cite_the_findings_criterion(self):
        from actions import build_action_plan

        label = AxeRuleResult(
            id="label", impact="critical", help="Form elements must have labels",
            help_url="https://dequeuniversity.com/rules/axe/4.14/label",
            tags=["wcag2a", "wcag412"], node_count=1,
            nodes=[AxeNode(target="input", selector="form > input", context="zip")],
        )
        actions, _ = build_action_plan({"accessibility": build_result(run_of([label, image_rule()]))})
        by_key = {a.key: a for a in actions}

        assert by_key["field-labels"].primary_standard == cite("4.1.2")
        assert by_key["alt-text"].rule_ids == ["image-alt"]

    def test_unmapped_axe_rule_gets_a_rule_level_description(self):
        from actions import build_action_plan

        rule = AxeRuleResult(
            id="scrollable-region-focusable", impact="serious",
            help="Scrollable region must have keyboard access",
            help_url="https://dequeuniversity.com/rules/axe/4.14/scrollable-region-focusable",
            tags=["wcag2a", "wcag211"], node_count=1,
            nodes=[AxeNode(target="div", selector="main > div")],
        )
        [action], _ = build_action_plan({"accessibility": build_result(run_of([rule]))})
        assert action.description.startswith("Fix each element listed under this rule")

    def test_an_action_counts_every_element_its_rule_flagged(self):
        """python.org: 57 elements flagged, 20 listed. "Closes 20 findings"
        beside a category summary saying 57 was a contradiction."""
        from actions import build_action_plan

        nodes = [contrast_node(selector=f"li:nth-of-type({i})") for i in range(20)]
        result = build_result(run_of([contrast_rule(*nodes, node_count=57)]))
        [action], _ = build_action_plan({"accessibility": result})

        assert len(result.recommendations) == 20
        assert action.findings_resolved == 57
        assert count_flagged(result.recommendations) == 57
        assert count_flagged_by_severity(result.recommendations) == {"high": 57}

    def test_findings_without_a_rule_total_count_once_each(self):
        seo = [Recommendation(title="Missing alt", description="d", severity=Severity.MEDIUM,
                              category=AuditCategory.SEO, rule_id="missing_image_alt_text")
               for _ in range(3)]
        listed = build_result(run_of([contrast_rule(contrast_node(), node_count=9)])).recommendations
        assert count_flagged(seo) == 3
        assert count_flagged(seo + listed) == 12

    def test_aria_structure_rules_are_one_fix(self):
        from actions import build_action_plan

        def rule(rule_id, n):
            return AxeRuleResult(
                id=rule_id, impact="critical", help=rule_id,
                help_url=f"https://dequeuniversity.com/rules/axe/4.14/{rule_id}",
                tags=["wcag2a", "wcag131"], node_count=n,
                nodes=[AxeNode(target="li", selector=f"#{rule_id}-{i}") for i in range(min(n, 20))],
            )

        actions, _ = build_action_plan({"accessibility": build_result(run_of(
            [rule("aria-required-parent", 57), rule("aria-required-children", 4),
             rule("list", 8), rule("listitem", 25)]))})
        by_key = {a.key: a for a in actions}

        assert set(by_key) == {"aria-structure", "list-structure"}
        assert by_key["aria-structure"].findings_resolved == 61
        assert by_key["list-structure"].findings_resolved == 33
        assert "Fix each element listed" not in by_key["aria-structure"].description
        assert by_key["aria-structure"].validation.endswith(
            "none of these rules reports an element any more.")

    def test_action_validation_covers_every_element(self):
        from actions import build_action_plan

        [action], _ = build_action_plan({"accessibility": build_result(run_of([contrast_rule()]))})
        assert action.validation == ("Re-run this audit, or axe DevTools on the page, and confirm "
                                     "this rule no longer reports any element.")
        assert "this element" not in action.validation

    def test_measured_action_outranks_an_equal_model_suggestion(self):
        """python.org: the plan's ten slots went to model suggestions and the
        Lighthouse opportunities the summary called the largest were cut, on
        insertion order alone."""
        from actions import build_action_plan
        from models.schemas import (CategoryResult, ConfidenceLevel, DetectionMethod, EffortLevel,
                                    ImpactLevel, TimingBand)

        def rec(rule_id, detection, category):
            return Recommendation(
                title=rule_id, description="d", severity=Severity.MEDIUM, category=category,
                rule_id=rule_id, detection=detection, impact=ImpactLevel.MEDIUM,
                effort=EffortLevel.MODERATE, timing=TimingBand.NEXT_SPRINT,
                confidence=ConfidenceLevel.HIGH,
            )

        copy = CategoryResult(category=AuditCategory.COPY, score=75, summary="s", recommendations=[
            rec("cta_quality", DetectionMethod.AI_GENERATED, AuditCategory.COPY)])
        seo = CategoryResult(category=AuditCategory.SEO, score=95, summary="s", recommendations=[
            rec("missing_meta_description", DetectionMethod.AUTOMATED, AuditCategory.SEO)])
        actions, _ = build_action_plan({"copy": copy, "seo": seo})
        assert [a.key for a in actions] == ["meta-description", "copy-cta"]
