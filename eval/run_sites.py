"""Run AuditPilot's accessibility pipeline on real pages and report what it found.

The Accessibility category is axe-core's WCAG A/AA result, so there is no
second engine to compare it with. What this checks instead is the part
AuditPilot adds, on pages nobody wrote for the test:

  - axe-core actually runs: it is injected over the DevTools protocol, so a
    site's Content-Security-Policy shouldn't stop it, and this confirms that
  - each flagged element is resolved back to AuditPilot's own selector and
    landmark, which is what lets a finding be outlined on the screenshot and
    located in the appendix. Elements inside iframes or shadow roots can't be,
    and the summary says how many there were
  - what a typical page fails, as rules and as elements, and how many rules
    axe-core couldn't decide (listed for manual review in the report)

Each page is read with `scraper.read_loaded_page`, the exact sequence the
production scraper runs after navigation (settle, DOM extraction, axe-core),
in a browser with the production identity (`browser_defaults`).

Usage, from the repo root, with the backend's dependencies installed:

    python eval/run_sites.py                 # eval/sites.txt -> eval/results/
    python eval/run_sites.py --self-test     # checks the pipeline on fixtures/known_issues.html

The SSRF guard is not involved: this drives Playwright directly and never goes
through scrape_website(), so only point it at public sites.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

from playwright.async_api import async_playwright  # noqa: E402

from agents.accessibility import build_result  # noqa: E402
from axe_runner import AXE_VERSION, MAX_NODES_PER_RULE  # noqa: E402
from browser_defaults import DESKTOP_LOCALE, DESKTOP_USER_AGENT, DESKTOP_VIEWPORT  # noqa: E402
from models.schemas import AxeRun  # noqa: E402
from scraper import DEFAULT_TIMEOUT_MS, read_loaded_page  # noqa: E402

# Rule -> elements axe-core must flag on fixtures/known_issues.html, and no
# other rule may fail. The fixture comments say why for each element.
SELF_TEST_EXPECTED = {
    "document-title": 1,
    "image-alt": 3,
    "button-name": 2,
    "aria-command-name": 1,
    "input-button-name": 1,
    "label": 1,
    "select-name": 1,
    "aria-hidden-focus": 1,
    "target-size": 2,
}
# Elements the fixture marks as passing or hidden: none may be flagged.
SELF_TEST_NOT_FLAGGED = ["b.png", "c.png", "d.png", "e.png", "honeypot", "placeholder_only", "Search"]


@dataclass
class SiteResult:
    url: str
    status: str  # "ok", "error", or "axe_failed"
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    error: Optional[str] = None
    seconds: Optional[float] = None
    score: Optional[float] = None
    rules_run: Optional[int] = None
    rules_applicable: Optional[int] = None
    failed: list[dict] = field(default_factory=list)       # {id, impact, elements}
    needs_review: list[dict] = field(default_factory=list)  # {id, elements}
    # Listed elements, by how they resolved to AuditPilot's locators.
    nodes_with_selector: int = 0
    nodes_page_level: int = 0
    nodes_unresolved: int = 0
    unresolved_examples: list[str] = field(default_factory=list)
    nodes: list[dict] = field(default_factory=list)  # every listed element, for --self-test and debugging


def _locator_counts(axe: AxeRun, result: SiteResult) -> None:
    for rule in axe.violations:
        for node in rule.nodes:
            result.nodes.append({"rule": rule.id, "selector": node.selector, "target": node.target,
                                 "context": node.context, "section": node.section})
            if node.selector:
                result.nodes_with_selector += 1
            elif (node.target or "").strip() in ("html", "body"):
                result.nodes_page_level += 1  # the page itself, e.g. a missing <title>
            else:
                result.nodes_unresolved += 1  # inside an iframe or shadow root
                if len(result.unresolved_examples) < 5:
                    result.unresolved_examples.append(f"{rule.id}: {node.target}")


async def audit_one(browser, url: str, timeout_ms: int) -> SiteResult:
    context = await browser.new_context(
        user_agent=DESKTOP_USER_AGENT, locale=DESKTOP_LOCALE, viewport=DESKTOP_VIEWPORT
    )
    try:
        page = await context.new_page()
        page.set_default_timeout(timeout_ms)
        response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        status = response.status if response is not None else None
        if status is not None and status >= 400:
            return SiteResult(url=url, status="error", http_status=status, error=f"HTTP {status}")

        started = time.monotonic()
        page_data = await read_loaded_page(page, url, response)
        result = SiteResult(url=url, status="ok", final_url=page_data.final_url, http_status=status,
                            seconds=round(time.monotonic() - started, 1))
        if page_data.axe is None:
            result.status = "axe_failed"
            result.error = page_data.axe_error
            return result

        axe = page_data.axe
        category = build_result(axe)
        result.score = category.score
        result.rules_run = axe.rules_run
        result.rules_applicable = axe.rules_applicable
        result.failed = [{"id": r.id, "impact": r.impact, "elements": r.node_count} for r in axe.violations]
        result.needs_review = [{"id": r.id, "elements": r.node_count} for r in axe.incomplete]
        _locator_counts(axe, result)
        return result
    except Exception as exc:  # noqa: BLE001 - one bad site must not stop the run
        first_line = (str(exc).strip().splitlines() or [""])[0]
        return SiteResult(url=url, status="error", error=f"{type(exc).__name__}: {first_line}"[:300])
    finally:
        await context.close()


async def run(urls: list[str], timeout_ms: int, chromium: Optional[str] = None) -> list[SiteResult]:
    results = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, executable_path=chromium)
        try:
            for url in urls:
                res = await audit_one(browser, url, timeout_ms)
                print(f"{res.status:10} {url} {res.error or ''}", flush=True)
                results.append(res)
        finally:
            await browser.close()
    return results


def summarize(results: list[SiteResult]) -> dict:
    ok = [r for r in results if r.status == "ok"]
    rule_sites: Counter = Counter()
    rule_elements: Counter = Counter()
    rule_impact: dict[str, str] = {}
    review_sites: Counter = Counter()
    for r in ok:
        for f in r.failed:
            rule_sites[f["id"]] += 1
            rule_elements[f["id"]] += f["elements"]
            rule_impact[f["id"]] = f["impact"]
        for m in r.needs_review:
            review_sites[m["id"]] += 1
    listed = sum(r.nodes_with_selector + r.nodes_page_level + r.nodes_unresolved for r in ok)
    located = sum(r.nodes_with_selector + r.nodes_page_level for r in ok)
    scores = sorted(r.score for r in ok if r.score is not None)
    return {
        "sites_attempted": len(results),
        "sites_loaded": len(ok) + sum(1 for r in results if r.status == "axe_failed"),
        "sites_axe_ran": len(ok),
        "sites_axe_failed": [r.url for r in results if r.status == "axe_failed"],
        "median_score": scores[len(scores) // 2] if scores else None,
        "sites_with_no_failures": sum(1 for r in ok if not r.failed),
        "rules": [
            {"id": rule, "impact": rule_impact[rule], "sites": rule_sites[rule], "elements": rule_elements[rule]}
            for rule, _ in rule_sites.most_common()
        ],
        "needs_review": [{"id": rule, "sites": n} for rule, n in review_sites.most_common()],
        "listed_nodes": listed,
        "located_nodes": located,
        "unresolved_nodes": listed - located,
    }


def write_markdown(summary: dict, results: list[SiteResult], generated_at: str) -> str:
    ok = [r for r in results if r.status == "ok"]
    located = summary["located_nodes"]
    listed = summary["listed_nodes"]
    md = [
        "# Accessibility pipeline on real pages",
        "",
        f"Generated {generated_at} with axe-core {AXE_VERSION}, WCAG 2.0/2.1/2.2 A and AA rules. "
        f"{summary['sites_loaded']} of {summary['sites_attempted']} sites loaded; axe-core ran on "
        f"{summary['sites_axe_ran']} of them.",
        "",
        f"- Flagged elements resolved to an AuditPilot selector or to the page itself: "
        f"**{located} of {listed}**" + (f" ({located / listed:.0%})" if listed else "") + "."
        + (" The rest sit inside iframes or shadow roots, which one document selector can't reach; "
           "the findings still list them, by axe-core's own target." if listed > located else ""),
        f"- Sites with no failing rule: {summary['sites_with_no_failures']} of {summary['sites_axe_ran']}. "
        f"Median Accessibility score: {summary['median_score'] if summary['median_score'] is not None else 'n/a'}.",
        f"- Elements listed per rule are capped at {MAX_NODES_PER_RULE}; element counts below are axe-core's full counts.",
        "",
        "## Rules failed, by number of sites",
        "",
        "| Rule | Impact | Sites | Elements |",
        "|---|---|---|---|",
    ]
    md += [f"| `{r['id']}` | {r['impact']} | {r['sites']} | {r['elements']} |" for r in summary["rules"]]
    if summary["needs_review"]:
        md += ["", "## Rules axe-core could not decide (manual review)", "", "| Rule | Sites |", "|---|---|"]
        md += [f"| `{r['id']}` | {r['sites']} |" for r in summary["needs_review"]]
    md += ["", "## Per site", "", "| Site | Score | Rules failed | Elements | Needs review | Located | Seconds |",
           "|---|---|---|---|---|---|---|"]
    for r in ok:
        listed_here = r.nodes_with_selector + r.nodes_page_level + r.nodes_unresolved
        md.append(
            f"| {r.url} | {r.score:g} | {len(r.failed)} | {sum(f['elements'] for f in r.failed)} "
            f"| {len(r.needs_review)} | {r.nodes_with_selector + r.nodes_page_level}/{listed_here} | {r.seconds} |"
        )
    failed = [r for r in results if r.status != "ok"]
    if failed:
        md += ["", "## Sites that did not load, or where axe-core did not run", ""]
        md += [f"- {r.url}: {r.status} — {r.error}" for r in failed]
    return "\n".join(md) + "\n"


def self_test(timeout_ms: int, chromium: Optional[str]) -> int:
    url = (REPO / "eval" / "fixtures" / "known_issues.html").as_uri()
    [res] = asyncio.run(run([url], timeout_ms, chromium))
    if res.status != "ok":
        print(f"FAIL: fixture did not run: {res.status} {res.error}")
        return 1
    failures = 0
    got = {f["id"]: f["elements"] for f in res.failed}
    for rule in sorted(set(SELF_TEST_EXPECTED) | set(got)):
        want = SELF_TEST_EXPECTED.get(rule, 0)
        ok = got.get(rule, 0) == want
        failures += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {rule}: {got.get(rule, 0)} (expected {want})")
    flagged = " ".join(str(n["context"] or "") + " " + str(n["target"] or "") for n in res.nodes)
    wrongly = [name for name in SELF_TEST_NOT_FLAGGED if name in flagged]
    print(f"{'ok  ' if not wrongly else 'FAIL'} passing or hidden elements flagged: {wrongly} (expected none)")
    failures += bool(wrongly)
    print(f"{'ok  ' if res.nodes_unresolved == 0 else 'FAIL'} unresolved elements: {res.nodes_unresolved} (expected 0)")
    failures += res.nodes_unresolved != 0
    sections = {n["section"] for n in res.nodes if n["selector"]}
    print(f"{'ok  ' if sections == {'Main content'} else 'FAIL'} landmarks: {sorted(map(str, sections))} (expected Main content)")
    failures += sections != {"Main content"}
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sites", type=Path, default=REPO / "eval" / "sites.txt")
    parser.add_argument("--out", type=Path, default=REPO / "eval" / "results")
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    parser.add_argument("--chromium", help="path to a Chromium binary, if not Playwright's own")
    parser.add_argument("--self-test", action="store_true", help="check the pipeline on a local fixture")
    args = parser.parse_args()

    if args.self_test:
        return self_test(args.timeout_ms, args.chromium)

    urls = [line.strip() for line in args.sites.read_text().splitlines()
            if line.strip() and not line.startswith("#")]
    results = asyncio.run(run(urls, args.timeout_ms, args.chromium))
    summary = summarize(results)
    generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    args.out.mkdir(parents=True, exist_ok=True)
    payload = {"generated_at": generated_at, "axe_core_version": AXE_VERSION, "summary": summary,
               "sites": [{k: v for k, v in asdict(r).items() if k != "nodes"} for r in results]}
    (args.out / "results.json").write_text(json.dumps(payload, indent=2) + "\n")
    md = write_markdown(summary, results, generated_at)
    (args.out / "summary.md").write_text(md)
    print("\n" + md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
