"""Tests for POST /report/pdf/full: renders only server-signed reports."""

from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient

import main
from models.schemas import AuditCategory, CategoryResult, ReportSummary, StructuredAuditReport
from report_signing import sign_report


@pytest.fixture
def rendered(monkeypatch) -> list:
    """Stand in for the browser: these tests are about what the endpoint accepts."""
    calls: list = []

    async def fake_render(url, report):
        calls.append((url, report))
        return b"%PDF-1.7 fake"

    monkeypatch.setattr(main, "build_pdf_report_from_structured", fake_render)
    return calls


@pytest.fixture
def client(rendered) -> TestClient:
    return TestClient(main.app)


def make_structured_report() -> StructuredAuditReport:
    return StructuredAuditReport(
        summary=ReportSummary(
            overall_score=86.0,
            category_scores={
                "accessibility": 90.0,
                "seo": 85.0,
                "performance": 80.0,
                "copy": 88.0,
                "visual": 87.0,
            },
            issue_counts={"medium": 2},
        ),
        accessibility=CategoryResult(category=AuditCategory.ACCESSIBILITY, score=90.0, recommendations=[]),
        seo=CategoryResult(category=AuditCategory.SEO, score=85.0, recommendations=[]),
        performance=CategoryResult(category=AuditCategory.PERFORMANCE, score=80.0, recommendations=[]),
        copy=CategoryResult(category=AuditCategory.COPY, score=88.0, recommendations=[]),
        visual=CategoryResult(category=AuditCategory.VISUAL, score=87.0, recommendations=[]),
        recommendations=[],
    )


def make_report_payload() -> dict:
    return {"url": "https://example.com", "report": sign_report(make_structured_report()).model_dump(mode="json")}


def test_report_pdf_full_returns_pdf(client, rendered):
    response = client.post("/report/pdf/full", json=make_report_payload())

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "attachment" in response.headers["content-disposition"]
    assert response.content.startswith(b"%PDF")
    url, report = rendered[0]
    assert url == "https://example.com/"
    assert report.summary.overall_score == 86.0


def test_report_pdf_full_malformed_body_returns_422(client):
    response = client.post("/report/pdf/full", json={"url": "https://example.com"})
    assert response.status_code == 422


def test_screenshot_reaches_the_renderer(client, rendered):
    payload = make_report_payload()
    report = StructuredAuditReport.model_validate(payload["report"]).model_copy(update={
        "screenshot_viewport_base64": (
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        ),
    })
    payload["report"] = sign_report(report).model_dump(mode="json")

    response = client.post("/report/pdf/full", json=payload)

    assert response.status_code == 200
    assert rendered[0][1].screenshot_viewport_base64.startswith("iVBOR")


def test_renderer_failure_is_a_generic_500(client, monkeypatch):
    async def broken(url, report):
        raise RuntimeError("chromium exploded at /internal/path")

    monkeypatch.setattr(main, "build_pdf_report_from_structured", broken)
    response = client.post("/report/pdf/full", json=make_report_payload())

    assert response.status_code == 500
    assert "internal/path" not in response.text


def test_unsigned_report_is_refused(client, rendered):
    payload = make_report_payload()
    payload["report"]["signature"] = None
    response = client.post("/report/pdf/full", json=payload)
    assert response.status_code == 403
    assert rendered == []  # refused before any browser is launched


def test_report_changed_after_signing_is_refused(client):
    payload = make_report_payload()
    payload["report"]["summary"]["overall_score"] = 100.0
    response = client.post("/report/pdf/full", json=payload)
    assert response.status_code == 403


def _through_a_browser(payload: dict) -> dict:
    """What JSON.parse then JSON.stringify does to a report: one number type,
    so 48.0 comes back as 48, and integer-like keys move to the front."""

    def js(value):
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, dict):
            items = [(k, js(v)) for k, v in value.items()]
            numeric = sorted((kv for kv in items if kv[0].isdigit()), key=lambda kv: int(kv[0]))
            return dict(numeric + [kv for kv in items if not kv[0].isdigit()])
        if isinstance(value, list):
            return [js(v) for v in value]
        return value

    return json.loads(json.dumps(js(payload)))


def test_report_that_went_through_a_browser_still_verifies(client, rendered):
    # The live failure: raw_data is a free-form dict, so a score of 48.0 came
    # back from the browser as 48, stayed an int, and the signature failed
    # for a report nobody had changed.
    report = make_structured_report()
    report.accessibility.raw_data = {"score": 48.0, "by_rule": {"10": 1.0, "2": 0.5, "name": "x"}}
    report.summary.overall_score = 86.0
    payload = {"url": "https://example.com", "report": sign_report(report).model_dump(mode="json")}

    response = client.post("/report/pdf/full", json=_through_a_browser(payload))

    assert response.status_code == 200
    assert len(rendered) == 1


def test_browser_round_trip_does_not_hide_a_real_change(client):
    report = make_structured_report()
    report.accessibility.raw_data = {"score": 48.0}
    payload = {"url": "https://example.com", "report": sign_report(report).model_dump(mode="json")}
    payload = _through_a_browser(payload)
    payload["report"]["accessibility"]["raw_data"]["score"] = 49

    assert client.post("/report/pdf/full", json=payload).status_code == 403
