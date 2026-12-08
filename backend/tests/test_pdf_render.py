"""The printed PDF itself: what only the file Chromium produces can show.

test_pdf_report.py covers what the report says. This prints it once with real
headless Chromium and checks the properties a PDF library could never be
trusted to have by accident — real metadata instead of the headless user
agent, a declared language, a structure tree (a tagged PDF), an outline, and
page numbers. Skipped when no Chromium can be launched, except in CI, which
installs one and sets REQUIRE_PDF_BROWSER so a broken renderer can't hide.
Set CHROMIUM_EXECUTABLE_PATH to point at a browser whose revision doesn't match
the installed playwright package.
"""

from __future__ import annotations

import asyncio
import io
import os

import pytest

pypdf = pytest.importorskip("pypdf")

from pdf_report import build_pdf_report_from_structured  # noqa: E402
from tests.test_pdf_report import TINY_PNG, make_structured_report  # noqa: E402


@pytest.fixture(scope="module")
def pdf() -> "pypdf.PdfReader":
    report = make_structured_report(screenshot_viewport_base64=TINY_PNG)
    try:
        data = asyncio.run(build_pdf_report_from_structured("https://example.com", report))
    except Exception as exc:  # noqa: BLE001 - no browser available here
        missing = "Executable doesn't exist" in str(exc) or "playwright install" in str(exc)
        if missing and not os.getenv("REQUIRE_PDF_BROWSER"):
            pytest.skip(f"Chromium not available: {exc.__class__.__name__}")
        raise
    assert data.startswith(b"%PDF")
    return pypdf.PdfReader(io.BytesIO(data))


def _outline_titles(entries) -> list[str]:
    titles = []
    for entry in entries:
        if isinstance(entry, list):
            titles += _outline_titles(entry)
        else:
            titles.append(entry.title)
    return titles


def test_metadata_is_the_reports_not_the_browsers(pdf):
    meta = pdf.metadata

    assert meta["/Title"] == "Website Audit Report — example.com"
    assert meta["/Author"] == "AuditPilot"
    assert meta["/Creator"] == "AuditPilot"  # not "HeadlessChrome/…"
    assert "https://example.com" in meta["/Subject"]
    assert "WCAG" in meta["/Keywords"]


def test_document_is_tagged_with_a_language(pdf):
    root = pdf.trailer["/Root"]

    assert root["/Lang"] == "en-US"
    assert "/StructTreeRoot" in root
    assert bool(root["/MarkInfo"]["/Marked"])  # a pypdf BooleanObject, not True


def test_outline_follows_the_section_headings(pdf):
    titles = _outline_titles(pdf.outline)

    for heading in ("Executive summary", "Priority action plan", "Category findings",
                    "Accessibility", "Methodology"):
        assert heading in titles


def test_pages_are_numbered_except_the_cover(pdf):
    texts = [page.extract_text() for page in pdf.pages]

    assert "Page " not in texts[0]
    assert f"Page 2 of {len(pdf.pages)}" in texts[1]


def test_text_layer_is_real_text(pdf):
    """Searchable, copyable text — not a picture of a report."""
    text = " ".join(page.extract_text() for page in pdf.pages)

    assert "7 occurrences" in text
    assert "Name every button" in text
