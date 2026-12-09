"""axe-core run for real in headless Chromium, on a page with known problems.

The agent tests use synthetic runs; this checks the part they can't: that the
vendored engine injects under a strict Content-Security-Policy, that its
results are resolved to AuditPilot's own selectors and landmarks, and that
measurements survive the trip back to Python. Skipped when no Chromium can be
launched, except in CI, which sets REQUIRE_PDF_BROWSER (the same browser
prints the PDF) so a broken engine can't hide behind a skip. Set
CHROMIUM_EXECUTABLE_PATH to use a browser whose revision doesn't match the
installed playwright package.
"""

from __future__ import annotations

import os
import re

import pytest

import hashlib

from axe_runner import AXE_PATH, AXE_SHA256, AXE_VERSION, axe_source, run_axe
from models.schemas import AxeRun
from scraper import _ELEMENT_HELPERS_SCRIPT

# script-src 'none' would stop a <script> tag; axe goes in over the DevTools
# protocol, so it has to run anyway.
PAGE = """<!doctype html>
<html lang="en"><head>
<meta http-equiv="Content-Security-Policy" content="script-src 'none'">
</head><body>
<header><a href="/" style="color:#999999;background:#ffffff">Home</a></header>
<main>
  <h1>Known problems</h1>
  <img src="https://example.com/hero.png">
  <img src="https://example.com/decorative.png" alt="">
  <div aria-hidden="true"><img src="https://example.com/hidden.png"></div>
  <button class="icon"></button>
  <form><input type="text" name="email"></form>
</main>
</body></html>"""


def test_vendored_engine_is_unmodified():
    assert hashlib.sha256(AXE_PATH.read_bytes()).hexdigest() == AXE_SHA256


def test_vendored_engine_is_the_pinned_version():
    assert re.search(r'version="' + re.escape(AXE_VERSION) + '"', axe_source())


@pytest.fixture(scope="module")
def run() -> AxeRun:
    import asyncio

    from playwright.async_api import async_playwright

    async def go() -> AxeRun:
        launch = {}
        if os.getenv("CHROMIUM_EXECUTABLE_PATH"):
            launch["executable_path"] = os.environ["CHROMIUM_EXECUTABLE_PATH"]
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(**launch)
            try:
                page = await browser.new_page()
                await page.set_content(PAGE)
                await page.evaluate(_ELEMENT_HELPERS_SCRIPT)
                return await run_axe(page)
            finally:
                await browser.close()

    try:
        return asyncio.run(go())
    except Exception as exc:  # noqa: BLE001 - no browser available here
        missing = "Executable doesn't exist" in str(exc) or "playwright install" in str(exc)
        if missing and not os.getenv("REQUIRE_PDF_BROWSER"):
            pytest.skip(f"Chromium not available: {exc.__class__.__name__}")
        raise


def _rule(run: AxeRun, rule_id: str):
    return next((r for r in run.violations if r.id == rule_id), None)


def test_runs_the_pinned_engine_with_the_wcag_rule_set(run):
    assert run.version == AXE_VERSION
    assert "wcag22aa" in run.tags
    assert run.rules_run > 50
    assert 0 < run.rules_applicable <= run.rules_run


def test_flags_the_known_problems(run):
    failing = {r.id for r in run.violations}
    assert {"image-alt", "button-name", "label", "document-title", "color-contrast"} <= failing


def test_hidden_and_decorative_images_are_not_flagged(run):
    image_alt = _rule(run, "image-alt")
    assert image_alt.node_count == 1
    assert image_alt.nodes[0].context == "https://example.com/hero.png"


def test_nodes_carry_auditpilot_locators(run):
    [node] = _rule(run, "image-alt").nodes
    assert node.selector and node.selector.startswith("html > body")
    assert node.section == "Main content"
    assert node.dom_excerpt.startswith("<img")
    assert _rule(run, "label").nodes[0].context == "email"


def test_page_level_rule_points_at_no_element(run):
    [node] = _rule(run, "document-title").nodes
    assert node.selector is None and node.context is None


def test_contrast_measurements_survive(run):
    [node] = _rule(run, "color-contrast").nodes
    data = next(c.data for c in node.any if c.data and "contrastRatio" in c.data)
    assert data["contrastRatio"] == pytest.approx(2.84, abs=0.01)
    assert data["fgColor"] == "#999999" and data["bgColor"] == "#ffffff"
    assert data["expectedContrastRatio"] == "4.5:1"
    assert node.section == "Header"


def test_help_urls_have_no_tracking_query(run):
    for rule in run.violations:
        assert rule.help_url.startswith("https://dequeuniversity.com/rules/axe/")
        assert "?" not in rule.help_url
