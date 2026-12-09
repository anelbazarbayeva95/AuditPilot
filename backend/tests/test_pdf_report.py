"""What the PDF report says, asserted on the HTML it is printed from.

The document is rendered by build_report_context() + render_report_html() and
only then printed by Chromium, so nearly everything a reader sees can be
checked here without a browser: these tests read the visible text back out of
the rendered HTML (tags and styles stripped) and assert on that, rather than on
the presence of bytes. test_pdf_render.py prints a real PDF and checks what only
the printed file can show — metadata, /Lang, tagging, outline, page numbers.
"""

from __future__ import annotations

import base64
import re
from datetime import datetime, timezone
from html.parser import HTMLParser

import pytest

from pdf_report import _css_string, build_report_context, render_report_html
from models.schemas import (
    ActionItem,
    AuditCategory,
    CategoryCoverage,
    CategoryResult,
    ConfidenceLevel,
    CoverageMethod,
    DetectionMethod,
    ElementBox,
    EffortLevel,
    Evidence,
    ImpactLevel,
    PerformanceRunConfig,
    Recommendation,
    ReportSummary,
    RunContext,
    ScoreStatus,
    ScreenshotQuality,
    Severity,
    StructuredAuditReport,
    TimingBand,
)

TINY_PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="


class _TextExtractor(HTMLParser):
    """Visible text only: no <style>, <title> or attribute values."""

    _SKIP = {"style", "title", "head"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skipping += 1

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skipping:
            self._skipping -= 1

    def handle_data(self, data):
        if not self._skipping:
            self.parts.append(data)


def visible_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    return re.sub(r"\s+", " ", " ".join(parser.parts)).strip()


def render(report: StructuredAuditReport | None = None) -> str:
    return render_report_html("https://example.com", report or make_structured_report())


def text_of(report: StructuredAuditReport | None = None) -> str:
    return visible_text(render(report))


def section(html: str, start: str, end: str | None = None) -> str:
    """Visible text of one part of the document, by a marker in its markup."""
    begin = html.index(start)
    stop = html.find(end, begin + len(start)) if end else -1
    return visible_text(html[begin:stop if stop != -1 else None])


def plan_text(report: StructuredAuditReport | None = None) -> str:
    return section(render(report), 'id="actions"', 'id="findings"')


def category_text(report: StructuredAuditReport, name: str) -> str:
    return section(render(report), f'id="cat-{name}"', '<section class="category"')


def make_structured_report(**overrides) -> StructuredAuditReport:
    def a11y_rec(index: int) -> Recommendation:
        return Recommendation(
            title="Button with no accessible name",
            description="The button has no accessible name.",
            severity=Severity.HIGH, category=AuditCategory.ACCESSIBILITY,
            selector=f"section > div:nth-of-type({index}) > button", section="Main content",
            rule_id="empty_button", detection=DetectionMethod.AUTOMATED,
            confidence=ConfidenceLevel.HIGH, impact=ImpactLevel.HIGH, effort=EffortLevel.QUICK,
            timing=TimingBand.IMMEDIATE, wcag_criterion="WCAG 4.1.2 — Name, Role, Value (Level A)",
            validation="Re-run this audit and confirm the finding is gone.",
            evidence=Evidence(dom_excerpt=f'<button class="b{index}"><svg/></button>'),
        )

    defaults = dict(
        summary=ReportSummary(
            overall_score=61.3,
            category_scores={"accessibility": 70.0, "seo": 100.0, "performance": 25.0,
                             "copy": 75.0, "visual": None},
            issue_counts={"high": 7},
            weights={"accessibility": 0.29, "seo": 0.24, "performance": 0.29, "copy": 0.18},
            excluded_categories={"visual": "insufficient evidence"},
            score_explanation="Weighted average: Accessibility 70 x 29% ... = 61.",
        ),
        accessibility=CategoryResult(
            category=AuditCategory.ACCESSIBILITY, score=70.0,
            score_explanation="100 - [7 x button with no accessible name = -70 (capped at -30)] = 70.",
            coverage=CategoryCoverage(
                checks_run=["Missing alt text", "Button with no accessible name"],
                checks_not_covered=["Color contrast ratios"], method=CoverageMethod.AUTOMATED,
            ),
            summary="7 accessibility issues found across the 5 automated checks performed.",
            recommendations=[a11y_rec(i) for i in range(1, 8)],
        ),
        seo=CategoryResult(category=AuditCategory.SEO, score=100.0,
                           summary="No issues found across the 6 on-page checks performed."),
        performance=CategoryResult(
            category=AuditCategory.PERFORMANCE, score=25.0,
            recommendations=[Recommendation(
                title="Slow LCP (Largest Contentful Paint)",
                description="Optimize the largest above-the-fold element.",
                severity=Severity.HIGH, category=AuditCategory.PERFORMANCE, rule_id="slow_lcp",
                detection=DetectionMethod.AUTOMATED, impact=ImpactLevel.HIGH,
                effort=EffortLevel.INVOLVED, timing=TimingBand.NEXT_SPRINT,
                evidence=Evidence(measured_value="6480 ms", threshold="good is <= 2500 ms"),
            )],
            raw_data={"metrics": {"lcp_ms": 6480.0, "cls": 0.31, "inp_ms": 420.0},
                      "opportunities": [{"audit_id": "render-blocking-resources",
                                         "title": "Eliminate render-blocking resources",
                                         "savings_ms": 1240.0, "savings_bytes": 98304,
                                         "resources": ["https://example.com/main.css"]}]},
        ),
        copy=CategoryResult(
            category=AuditCategory.COPY, score=75.0,
            coverage=CategoryCoverage(checks_run=["CTA quality"], checks_not_covered=[],
                                      method=CoverageMethod.AI_ASSISTED),
            recommendations=[Recommendation(
                title="CTA quality", description="Use a specific CTA label.",
                severity=Severity.MEDIUM, category=AuditCategory.COPY, rule_id="cta_quality",
                detection=DetectionMethod.AI_GENERATED, confidence=ConfidenceLevel.MEDIUM,
                impact=ImpactLevel.MEDIUM, effort=EffortLevel.QUICK, timing=TimingBand.NEXT_SPRINT,
            )],
            raw_data={"strengths": [{"dimension": "readability", "point": "Concise.",
                                     "confidence": "medium"}],
                      "weaknesses": [{"dimension": "cta_quality", "point": "Generic label.",
                                      "confidence": "high"}]},
        ),
        visual=CategoryResult(
            category=AuditCategory.VISUAL, score=None,
            score_status=ScoreStatus.INSUFFICIENT_EVIDENCE,
            summary="Visual analysis was not performed. The page did not finish rendering.",
        ),
        run_context=RunContext(
            started_at=datetime(2026, 8, 17, 4, 9, tzinfo=timezone.utc),
            finished_at=datetime(2026, 8, 17, 4, 11, tzinfo=timezone.utc),
            requested_url="https://example.com", final_url="https://example.com",
            http_status=200, viewport="1280x900", user_agent="Mozilla/5.0",
            scraper_wait_until="domcontentloaded",
            performance_run=PerformanceRunConfig(
                lighthouse_version="12.2.1", form_factor="desktop",
                throttling="simulated, 10240 kbps down", runs=1,
            ),
            scope_limitations=["A single URL was audited."],
        ),
    )
    defaults.update(overrides)
    report = StructuredAuditReport(**defaults)
    report.recommendations = [
        r for cat in (report.accessibility, report.seo, report.performance, report.copy,
                      report.visual)
        for r in cat.recommendations
    ]
    return report


class TestDocumentStructure:
    def test_document_declares_title_language_and_metadata(self):
        html = render()

        assert '<html lang="en-US">' in html
        assert "<title>Website Audit Report — example.com</title>" in html
        assert '<meta name="author" content="AuditPilot">' in html

    def test_metadata_fields_for_the_printed_file(self):
        context = build_report_context("https://example.com", make_structured_report())

        assert context["title"] == "Website Audit Report — example.com"
        assert "https://example.com" in context["subject"]
        assert "WCAG" in context["keywords"]

    def test_sections_appear_in_decision_order(self):
        html = render()
        order = [html.index(f'id="{s}"') for s in
                 ("summary", "actions", "findings", "methodology", "appendix")]

        assert order == sorted(order)

    def test_headings_drive_the_outline(self):
        """Chromium builds the PDF outline from h1/h2 — section titles must be h1s."""
        html = render()

        for title in ("Executive summary", "Priority action plan", "Category findings",
                      "Methodology"):
            assert f"<h1>{title}</h1>" in html


class TestUntrustedContent:
    """Page text is attacker-controlled; it must stay inert text in the document."""

    def test_markup_in_findings_is_shown_as_text(self):
        report = make_structured_report()
        report.seo.recommendations = [Recommendation(
            title="Missing page title", description="Page is missing a <title> element.",
            severity=Severity.HIGH, category=AuditCategory.SEO, rule_id="missing_title",
        )]
        html = render(report)

        assert "Page is missing a &lt;title&gt; element." in html
        assert "Page is missing a <title> element." in visible_text(html)

    def test_script_in_page_content_is_escaped(self):
        report = make_structured_report()
        report.copy.recommendations[0].description = '<script>alert(1)</script><img src=x onerror=alert(2)>'
        html = render(report)

        assert "<script" not in html
        assert "<img src=x" not in html

    def test_document_cannot_fetch_anything(self):
        """Only data: URIs: no remote image, font or stylesheet can be requested."""
        report = make_structured_report(screenshot_viewport_base64=TINY_PNG)
        html = render(report)

        assert "Content-Security-Policy" in html and "default-src 'none'" in html
        assert not re.search(r'src="(?!data:)', html)
        assert not re.search(r'url\("(?!data:)', html)

    def test_footer_text_is_escaped_for_css(self):
        escaped = _css_string('evil"; } </style><script>')

        assert '"' not in escaped and "<" not in escaped and "}" not in escaped

    def test_undecodable_screenshot_is_left_out_not_shown_broken(self):
        report = make_structured_report(screenshot_viewport_base64="not-valid-base64!!!")

        assert "not-valid-base64" not in render(report)

    def test_non_png_payload_is_not_embedded(self):
        report = make_structured_report(
            screenshot_viewport_base64=base64.b64encode(b"<svg onload=alert(1)>").decode()
        )

        assert "data:image/png" not in render(report)


class TestEditorialQuality:
    def test_no_machine_identifiers_in_the_body(self):
        """Raw enum values belong in the appendix, never in prose."""
        html = render()
        body = visible_text(html[:html.index('id="appendix"')])

        for machine_name in ("cta_quality", "slow_lcp", "empty_button", "visual_hierarchy",
                             "ai_generated", "next_sprint"):
            assert machine_name not in body

    def test_appendix_does_carry_the_machine_identifiers(self):
        html = render()

        assert "empty_button" in section(html, 'id="appendix"')

    def test_no_unedited_pluralization(self):
        assert "(s)" not in text_of()


class TestNoDuplication:
    def test_findings_are_not_printed_twice(self):
        assert text_of().count("The button has no accessible name.") == 1

    def test_repeated_occurrences_are_grouped_with_a_count(self):
        assert "7 occurrences" in text_of()

    def test_evidence_starts_with_the_element_the_description_names(self):
        report = make_structured_report()
        lead = Recommendation(
            title="Button with no accessible name", description="The cart button has no name.",
            severity=Severity.CRITICAL, category=AuditCategory.ACCESSIBILITY,
            rule_id="empty_button", evidence=Evidence(dom_excerpt='<button class="cart">'),
        )
        report.accessibility.recommendations.append(lead)
        text = category_text(report, "accessibility")

        assert text.index('<button class="cart">') < text.index('<button class="b1">')


class TestEvidenceAndMethodology:
    def test_performance_metrics_are_printed_with_their_rating(self):
        """The reviewed report showed 25/100 with no LCP value anywhere."""
        text = category_text(make_structured_report(), "performance")

        assert "Largest Contentful Paint" in text
        assert "6,480 ms" in text
        assert "Poor Good ≤ 2,500 ms" in text           # LCP 6480 ms
        assert "Needs improvement Good ≤ 200 ms" in text  # INP 420 ms

    def test_performance_opportunities_name_real_resources(self):
        text = text_of()

        assert "Eliminate render-blocking resources" in text
        assert "https://example.com/main.css" in text

    def test_methodology_records_the_run_conditions(self):
        text = section(render(), 'id="methodology"', 'id="appendix"')

        assert "12.2.1" in text          # Lighthouse version
        assert "desktop" in text          # form factor
        assert "1280x900" in text         # viewport

    def test_coverage_states_what_was_not_tested(self):
        text = text_of()

        assert "Not tested: Color contrast ratios" in text

    def test_wcag_criteria_are_cited(self):
        assert "WCAG 4.1.2" in text_of()

    def test_scores_carry_their_derivation(self):
        text = text_of()

        assert "Score derivation:" in text
        assert "capped at -30" in text

    def test_measured_and_judged_findings_are_labelled_differently(self):
        report = make_structured_report()

        assert "Measured" in category_text(report, "accessibility")
        assert "AI judgment" in category_text(report, "copy")
        assert "AI judgment" not in category_text(report, "accessibility")


class TestDegradedScreenshotDisclosure:
    def degraded_report(self) -> StructuredAuditReport:
        return make_structured_report(
            screenshot_quality=ScreenshotQuality(
                status="degraded", dominant_color_pct=71.3, uniform_row_pct=64.3,
                content_top_pct=82.0,
                reason="The page did not finish rendering before capture.",
            ),
            screenshot_viewport_base64=TINY_PNG,
        )

    def test_incomplete_render_is_labelled_as_a_failed_capture(self):
        text = category_text(self.degraded_report(), "visual")

        assert "Incomplete render — not used for assessment." in text
        assert "Visual analysis was skipped" in text
        assert "CAPTURE FAILED — NOT ANALYSED" in text
        # The measurements that produced the verdict travel with the figure.
        assert "71% single flat color" in text
        # And it says the defect is in the capture, not in this document.
        assert "not a rendering fault in this report" in text

    def test_failed_capture_is_kept_off_the_cover(self):
        html = render(self.degraded_report())
        cover = html[:html.index('id="summary"')]

        assert "data:image/png" not in cover

    def test_healthy_capture_is_on_the_cover(self):
        html = render(make_structured_report(screenshot_viewport_base64=TINY_PNG))
        cover = html[:html.index('id="summary"')]

        assert "data:image/png" in cover

    def test_insufficient_evidence_shows_in_the_scorecard(self):
        assert "Insufficient evidence" in section(render(), 'id="summary"', 'id="actions"')


class TestActionPlan:
    def test_action_plan_is_ranked_and_deduplicated(self):
        # Seven identical button findings become one ranked action, not seven
        # rows — the plan is a work list, not a copy of the findings.
        assert plan_text().count("Name every button") == 1

    def test_related_findings_across_categories_become_one_action(self):
        """One alt-attribute edit closes an Accessibility and an SEO finding."""
        report = make_structured_report()
        report.accessibility.recommendations.append(Recommendation(
            title="Missing alt text", description="Image has no alt attribute.",
            severity=Severity.HIGH, category=AuditCategory.ACCESSIBILITY,
            rule_id="missing_alt_text", context="https://example.com/hero.png",
        ))
        report.seo.recommendations.append(Recommendation(
            title="Missing image alt text", description="Image is missing alt text.",
            severity=Severity.LOW, category=AuditCategory.SEO,
            rule_id="missing_image_alt_text", context="https://example.com/hero.png",
        ))
        report.action_plan = []  # force the plan to be rebuilt from the findings
        text = plan_text(report)

        assert text.count("Add alternative text to images") == 1
        assert "Closes 2 findings" in text
        assert "Accessibility, SEO" in text

    def test_outcome_metrics_are_kpis_not_actions(self):
        """"Improve the Lighthouse score" is not a task anyone can act on."""
        report = make_structured_report()
        report.performance.recommendations.append(Recommendation(
            title="Low Lighthouse performance score",
            description="Lighthouse performance score is 25/100.",
            severity=Severity.HIGH, category=AuditCategory.PERFORMANCE,
            rule_id="low_performance_score",
        ))
        report.action_plan = []
        text = plan_text(report)

        assert "Low Lighthouse performance score" not in text
        assert "Success measure" in text
        # The concrete intervention takes its place.
        assert "render-blocking" in text.lower()

    def test_owner_is_never_invented(self):
        """No 'Unassigned' in every row: an owner appears only when supplied."""
        text = plan_text()

        assert "Unassigned" not in text and "Owner " not in text
        assert "does not infer who maintains a component" in text

    def test_supplied_owner_is_printed(self):
        report = make_structured_report()
        report.action_plan = [ActionItem(
            key="button-names", title="Name every button", description="Give each a name.",
            severity=Severity.HIGH, owner="Design systems team",
        )]

        assert "Owner Design systems team" in plan_text(report)

    def test_clean_audit_says_so(self):
        report = make_structured_report()
        for cat in (report.accessibility, report.performance, report.copy):
            cat.recommendations = []
        report.performance.raw_data = None
        report.action_plan, report.kpi_notes = [], []

        assert "No actions arise from the checks performed." in plan_text(report)


class TestNoContradictions:
    """A section must not say the opposite of what the report prints elsewhere."""

    def test_no_clean_result_language_under_insufficient_evidence(self):
        text = category_text(make_structured_report(), "visual")

        assert "No issues found in this category's checks." not in text
        assert "did not meet the quality threshold" in text
        assert "This is not a clean result." in text

    def test_no_empty_strength_headings_when_not_assessed(self):
        """"Strengths: none noted" implies the model looked. It didn't."""
        report = make_structured_report()
        report.visual.raw_data = {"strengths": [], "weaknesses": []}

        assert "None noted" not in category_text(report, "visual")

    def test_clean_scored_category_still_says_no_issues(self):
        # SEO scored 100 with no findings — that IS a clean result.
        text = category_text(make_structured_report(), "seo")

        assert "No issues found across the 6 on-page checks performed." in text
        assert "No issues found in this category's checks." in text

    def test_performance_with_measured_opportunities_is_not_called_clean(self):
        """The plan acts on Lighthouse's opportunities; 'no issues' would deny them."""
        report = make_structured_report()
        report.performance.recommendations = []
        text = category_text(report, "performance")

        assert "No issues found" not in text
        assert "No metric crossed its threshold" in text


class TestScorePresentation:
    def test_score_carries_a_band_label_and_the_scale(self):
        """61/100 alone doesn't tell the reader whether that's bad."""
        text = section(render(), 'id="summary"', 'id="actions"')

        assert "Needs attention" in text
        assert "0–39 Critical" in text

    def test_scores_round_half_up(self):
        report = make_structured_report()
        report.summary.overall_score = 62.5

        assert build_report_context("https://example.com", report)["overall"]["value"] == 63

    def test_severity_wording_matches_what_is_present(self):
        """Don't say "high or critical" when nothing is critical."""
        text = text_of()

        assert "high or critical" not in text
        assert "high-priority finding" in text

    def test_executive_summary_leads_with_business_messages(self):
        text = section(render(), 'id="summary"', 'id="actions"')

        assert "Primary risk" in text
        assert "Audit confidence" in text
        assert "Largest measured opportunity" in text
        assert "Roughly 1.2 s of load time" in text

    def test_withheld_category_is_named_on_the_cover(self):
        html = render()
        cover = visible_text(html[:html.index('id="summary"')])

        assert "Visual Withheld" in cover


class TestElementLocation:
    """A finding is outlined on the capture only where its element was measured."""

    def located_report(self, **overrides) -> StructuredAuditReport:
        report = make_structured_report(screenshot_viewport_base64=TINY_PNG, **overrides)
        report.element_boxes = [ElementBox(
            selector="section > div:nth-of-type(1) > button",
            left=0.9, top=0.02, width=0.03, height=0.04,
        )]
        return report

    def test_finding_with_a_measured_box_gets_a_locator(self):
        text = category_text(self.located_report(), "accessibility")

        assert "Shown on the captured page" in text

    def test_findings_without_a_box_get_none(self):
        assert "captured page" not in category_text(self.located_report(), "copy")
        assert "captured page" not in category_text(make_structured_report(
            screenshot_viewport_base64=TINY_PNG), "accessibility")

    def test_degraded_capture_is_never_drawn_on(self):
        report = self.located_report(screenshot_quality=ScreenshotQuality(
            status="degraded", reason="The page did not finish rendering before capture."))

        assert "Shown on the captured page" not in render(report)

    def test_locator_window_stays_inside_the_capture(self):
        context = build_report_context("https://example.com", self.located_report())
        finding = next(f for f in context["sections"][0]["findings"] if f["location"])
        loc = finding["location"]

        # Clamped at the right-hand edge rather than centred past it.
        assert loc["image_x"] == -(loc["image_w"] - 150.0)
        assert 0 <= loc["mark_x"] <= 150.0


class TestAxeFindings:
    """An Accessibility category built by the real agent from an axe-core run."""

    def report(self, violations=(), incomplete=()):
        from agents.accessibility import build_result
        from tests.test_accessibility_agent import run_of

        accessibility = build_result(run_of(list(violations), list(incomplete)))
        base = make_structured_report()
        return base.model_copy(update={
            "accessibility": accessibility,
            "run_context": base.run_context.model_copy(update={
                "accessibility_engine": "axe-core 4.14.1 (WCAG 2.0, 2.1 and 2.2 rules, Levels A and AA)",
            }),
            "action_plan": [],
        })

    def test_contrast_measurement_names_the_element(self):
        from tests.test_accessibility_agent import contrast_rule

        text = category_text(self.report([contrast_rule()]), "accessibility")
        assert "Measured 2.84:1 (#999999 text on #ffffff, 12.0pt (16px), normal weight) (at least 4.5:1)" in text
        assert "Element: “Home”" in text
        assert "WCAG 1.4.3 — Contrast (Minimum) (Level AA)" in text

    def test_rule_reference_is_a_link(self):
        from tests.test_accessibility_agent import image_rule

        html = render(self.report([image_rule()]))
        assert '<a href="https://dequeuniversity.com/rules/axe/4.14/image-alt">' in html
        assert "Rule reference: dequeuniversity.com/rules/axe/4.14/image-alt" in visible_text(html)

    def test_elements_past_the_listed_ones_are_counted(self):
        from tests.test_accessibility_agent import contrast_node, contrast_rule

        nodes = [contrast_node(selector=f"p:nth-of-type({i})") for i in range(20)]
        text = category_text(self.report([contrast_rule(*nodes, node_count=45)]), "accessibility")
        assert "45 occurrences" in text
        assert "17 further occurrences listed in the Appendix." in text
        assert "25 more elements flagged by the same rule are counted but not listed" in text

    def test_every_count_includes_unlisted_elements(self):
        """The category summary said 102 elements while the scorecard said 60
        and the plan "Closes 20 findings": they counted only listed elements."""
        from tests.test_accessibility_agent import contrast_node, contrast_rule

        nodes = [contrast_node(selector=f"p:nth-of-type({i})") for i in range(20)]
        html = render(self.report([contrast_rule(*nodes, node_count=45)]))
        summary = section(html, 'id="summary"', 'id="actions"')
        plan = section(html, 'id="actions"', 'id="findings"')

        assert "Accessibility 90/100 Excellent 45 Measured" in summary
        assert "47 findings across 3 categories, including 46 high-priority findings." in summary
        assert "Closes 45 findings" in plan
        assert "Closes 20 findings" not in plan

    def test_manual_review_heading_stays_with_its_first_item(self):
        from models.schemas import AxeCheck, AxeNode
        from tests.test_accessibility_agent import contrast_rule

        undecided = contrast_rule(AxeNode(target="div > p", context="Over image", any=[AxeCheck(
            id="color-contrast", message="Element's background color could not be determined")]))
        html = render(self.report(incomplete=[undecided]))
        start = html.index('<div class="keep-together">')
        first_item = html.index('class="review-item"', start)
        # Nothing closes between the wrapper opening and the first item, so the
        # heading and that item sit in the same unbreakable block.
        assert "Needs manual review" in html[start:first_item]
        assert "</div>" not in html[start:first_item]

    def test_manual_review_is_listed_apart_and_unscored(self):
        from models.schemas import AxeCheck, AxeNode
        from tests.test_accessibility_agent import contrast_rule

        undecided = contrast_rule(AxeNode(target="div > p", context="Over image", any=[AxeCheck(
            id="color-contrast", message="Element's background color could not be determined")]))
        report = self.report(incomplete=[undecided])
        text = category_text(report, "accessibility")

        assert "Needs manual review" in text
        assert "Not decided" in text
        assert "Over image: Element's background color could not be determined" in text
        assert "do not affect the score" in text
        assert "No issues found" not in text
        assert "No rule failed" in text
        assert report.accessibility.score == 100

    def test_methodology_names_the_engine_and_scoring_rule(self):
        text = section(render(self.report()), 'id="methodology"', 'id="appendix"')
        assert "Accessibility engine axe-core 4.14.1" in text
        assert "deducting once per failing rule by its impact" in text

    def test_axe_rule_ids_stay_in_the_appendix(self):
        from tests.test_accessibility_agent import contrast_rule, image_rule

        html = render(self.report([contrast_rule(), image_rule()]))
        body = visible_text(html[:html.index('id="appendix"')])
        body = re.sub(r"dequeuniversity\.com/\S+", "", body)  # the reference links
        assert "image-alt" not in body and "color-contrast" not in body
        assert "image-alt" in section(html, 'id="appendix"')
