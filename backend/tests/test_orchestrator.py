"""Unit tests for run_agent_safely: one agent failing must not fail the audit."""

from __future__ import annotations

from models.schemas import AuditCategory, CategoryResult
from orchestrator import run_agent_safely


class FakeAgent:
    category = AuditCategory.SEO

    def __init__(self, result=None, error=None):
        self._result, self._error = result, error
        self.calls = []

    async def analyze(self, url, context):
        self.calls.append((url, context))
        if self._error:
            raise self._error
        return self._result


async def test_returns_the_agents_result_and_passes_context_through():
    result = CategoryResult(category=AuditCategory.SEO, score=90.0, summary="ok", recommendations=[])
    agent = FakeAgent(result=result)
    out = await run_agent_safely(agent, "https://example.com", {"page_data": "x"})
    assert out is result
    assert agent.calls == [("https://example.com", {"page_data": "x"})]


async def test_failure_becomes_an_unscored_result_instead_of_raising():
    agent = FakeAgent(error=RuntimeError("Gemini unreachable"))
    out = await run_agent_safely(agent, "https://example.com", {})
    assert out.score is None
    assert out.category == AuditCategory.SEO
    assert out.summary == "Analysis failed: Gemini unreachable"
    assert out.recommendations == []
