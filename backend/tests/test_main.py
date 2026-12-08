"""
Unit tests for the FastAPI routes in main.py.

`/audit` (scraping) and `/audit/full` (multi-agent) both depend on Playwright
and/or Gemini reaching the network, so these tests monkeypatch the module-
level scraper/orchestrator hooks with fakes — no browser or API key needed.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

import main


@pytest.fixture
def client() -> TestClient:
    return TestClient(main.app)


def test_health_check(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


class TestCors:
    def test_allowed_origin_gets_cors_header(self, client):
        response = client.get("/health", headers={"Origin": "http://localhost:5173"})
        assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"

    def test_disallowed_origin_gets_no_cors_header(self, client):
        response = client.get("/health", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in response.headers

    def test_credentials_not_allowed(self, client):
        response = client.options(
            "/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert "access-control-allow-credentials" not in response.headers


class TestAuditLimits:
    def test_rate_limit_per_client(self, client, monkeypatch):
        created = []
        monkeypatch.setattr(main._job_manager, "create_job", lambda url: created.append(url) or "id")
        monkeypatch.setattr(main, "_AUDITS_PER_WINDOW", 2)
        main._recent_audits.clear()
        headers = {"X-Forwarded-For": "203.0.113.7, 10.0.0.1"}
        codes = [
            client.post("/report/jobs", json={"url": "https://example.com"}, headers=headers).status_code
            for _ in range(3)
        ]
        assert codes == [202, 202, 429]
        # A different client is unaffected.
        other = client.post("/report/jobs", json={"url": "https://example.com"},
                            headers={"X-Forwarded-For": "198.51.100.2"})
        assert other.status_code == 202
        main._recent_audits.clear()

    def test_full_queue_returns_503(self, client, monkeypatch):
        from jobs import JobQueueFull

        def full(url):
            raise JobQueueFull("busy")

        monkeypatch.setattr(main._job_manager, "create_job", full)
        main._recent_audits.clear()
        response = client.post("/report/jobs", json={"url": "https://example.com"})
        assert response.status_code == 503
        main._recent_audits.clear()

    def test_oversized_body_is_refused(self, client, monkeypatch):
        monkeypatch.setattr(main, "_MAX_BODY_BYTES", 100)
        response = client.post("/report/pdf/full", content=b"x" * 200,
                               headers={"content-type": "application/json"})
        assert response.status_code == 413
