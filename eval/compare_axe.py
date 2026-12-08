"""Compare AuditPilot's accessibility findings with axe-core on real pages.

For each URL, one Chromium page is loaded with the same browser identity and
wait condition the production scraper uses. AuditPilot's own DOM extraction
(`scraper._extract_page_data`) and its AccessibilityAgent run on that page,
and axe-core is then injected into the *same* page and run. Both tools
therefore judge the same DOM, and a disagreement cannot be explained away by
two loads seeing different ad slots or carousels.

Only the rules the two tools have in common are compared:

    AuditPilot check     axe-core rule(s)
    missing_alt_text     image-alt
    empty_button         button-name, input-button-name,
                         aria-command-name (role="button" nodes only)
    missing_label        label, select-name
    missing_page_title   document-title

AuditPilot's `multiple_h1` has no axe-core equivalent (axe's
page-has-heading-one only checks that at least one h1 exists), so it is
reported on its own and left out of the agreement figures.

Usage, from the repo root, with the backend's dependencies installed and
`npm install` run in eval/:

    python eval/compare_axe.py                      # eval/sites.txt -> eval/results/
    python eval/compare_axe.py --self-test          # harness check on a local fixture

The SSRF guard is not involved here: this script drives Playwright directly
and never goes through scrape_website().
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "backend"))

from playwright.async_api import async_playwright  # noqa: E402

from agents.accessibility import AccessibilityAgent  # noqa: E402
from browser_defaults import DESKTOP_LOCALE, DESKTOP_USER_AGENT, DESKTOP_VIEWPORT  # noqa: E402
from scraper import DEFAULT_TIMEOUT_MS, _extract_page_data  # noqa: E402

AXE_PATH = REPO / "eval" / "node_modules" / "axe-core" / "axe.min.js"

# AuditPilot rule_id -> axe-core rule ids counted as the same check.
RULE_MAP: dict[str, list[str]] = {
    "missing_alt_text": ["image-alt"],
    "empty_button": ["button-name", "input-button-name", "aria-command-name"],
    "missing_label": ["label", "select-name"],
    "missing_page_title": ["document-title"],
}
UNMAPPED_AUDITPILOT_RULES = ["multiple_h1"]
AXE_RULES = sorted({rule for rules in RULE_MAP.values() for rule in rules})

SELF_TEST_EXPECTED = {
    # rule: (AuditPilot count, axe count). See the comments in the fixture.
    "missing_alt_text": (4, 3),
    "empty_button": (3, 3),
    "missing_label": (3, 2),
    "missing_page_title": (1, 1),
}


@dataclass
class SiteResult:
    url: str
    status: str  # "ok" or "error"
    final_url: Optional[str] = None
    http_status: Optional[int] = None
    error: Optional[str] = None
    auditpilot: Optional[dict[str, int]] = None
    axe: Optional[dict[str, int]] = None
    axe_incomplete: Optional[dict[str, int]] = None
    auditpilot_unmapped: Optional[dict[str, int]] = None
    # Elements AuditPilot skipped as hidden from assistive technology.
    auditpilot_hidden_skipped: Optional[int] = None
    # Per rule, the elements each tool flagged, so disagreements can be
    # explained and not just counted.
    auditpilot_elements: Optional[dict[str, list[dict]]] = None
    axe_elements: Optional[dict[str, list[dict]]] = None


def _axe_nodes(entries: list[dict]) -> dict[str, list[dict]]:
    """Collapse axe results onto AuditPilot rule ids, one entry per node."""
    nodes_by_rule: dict[str, list[dict]] = {rule: [] for rule in RULE_MAP}
    for entry in entries:
        nodes = entry.get("nodes", [])
        if entry["id"] == "aria-command-name":
            # This rule also covers role=link and role=menuitem; AuditPilot's
            # button check only sees role=button.
            nodes = [n for n in nodes if 'role="button"' in n.get("html", "")]
        for ap_rule, axe_rules in RULE_MAP.items():
            if entry["id"] in axe_rules:
                nodes_by_rule[ap_rule] += [
                    {"axe_rule": entry["id"], "target": n.get("target"), "html": n.get("html", "")[:200]}
                    for n in nodes
                ]
    return nodes_by_rule


def _count_axe(entries: list[dict]) -> dict[str, int]:
    return {rule: len(nodes) for rule, nodes in _axe_nodes(entries).items()}


# Is the element exposed to assistive technology? axe-core skips elements
# that are not rendered or sit under aria-hidden="true"; AuditPilot's scraper
# does not, so this is the first thing to check when AuditPilot flags
# something axe didn't. Returns null when the selector matches nothing.
_HIDDEN_FROM_AT_JS = """sel => {
    let el;
    try { el = document.querySelector(sel); } catch (e) { return null; }
    if (!el) return null;
    const rendered = el.checkVisibility ? el.checkVisibility() : el.getClientRects().length > 0;
    return !rendered || !!el.closest('[aria-hidden="true"]');
}"""


async def audit_one(browser, url: str, axe_source: str, timeout_ms: int) -> SiteResult:
    # bypass_csp only lets axe's injected <script> run on sites whose
    # Content-Security-Policy forbids inline scripts. AuditPilot's own
    # extraction uses page.evaluate(), which CSP never blocked.
    context = await browser.new_context(
        user_agent=DESKTOP_USER_AGENT,
        locale=DESKTOP_LOCALE,
        viewport=DESKTOP_VIEWPORT,
        bypass_csp=True,
    )
    try:
        page = await context.new_page()
        page.set_default_timeout(timeout_ms)
        response = await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        status = response.status if response is not None else None
        if status is not None and status >= 400:
            return SiteResult(url=url, status="error", http_status=status, error=f"HTTP {status}")

        page_data = await _extract_page_data(
            page, url, final_url=response.url if response else None, http_status=status
        )
        result = await AccessibilityAgent().analyze(url, {"page_data": page_data})

        await page.add_script_tag(content=axe_source)
        axe = await page.evaluate(
            """rules => axe.run(document, {
                runOnly: {type: 'rule', values: rules},
                resultTypes: ['violations', 'incomplete'],
            })""",
            AXE_RULES,
        )

        ap_counts = {rule: 0 for rule in RULE_MAP}
        ap_elements: dict[str, list[dict]] = {rule: [] for rule in RULE_MAP}
        unmapped = {rule: 0 for rule in UNMAPPED_AUDITPILOT_RULES}
        for rec in result.recommendations:
            if rec.rule_id in ap_counts:
                ap_counts[rec.rule_id] += 1
                hidden = await page.evaluate(_HIDDEN_FROM_AT_JS, rec.selector) if rec.selector else None
                ap_elements[rec.rule_id].append(
                    {
                        "selector": rec.selector,
                        "context": rec.context,
                        "dom_excerpt": rec.evidence.dom_excerpt if rec.evidence else None,
                        "hidden_from_at": hidden,
                    }
                )
            elif rec.rule_id in unmapped:
                unmapped[rec.rule_id] += 1

        return SiteResult(
            url=url,
            status="ok",
            final_url=response.url if response else None,
            http_status=status,
            auditpilot=ap_counts,
            axe=_count_axe(axe["violations"]),
            axe_incomplete=_count_axe(axe["incomplete"]),
            auditpilot_unmapped=unmapped,
            auditpilot_hidden_skipped=result.raw_data.get("hidden_elements_skipped"),
            auditpilot_elements=ap_elements,
            axe_elements=_axe_nodes(axe["violations"]),
        )
    except Exception as exc:  # noqa: BLE001 - one bad site must not stop the run
        first_line = (str(exc).strip().splitlines() or [""])[0]
        return SiteResult(url=url, status="error", error=f"{type(exc).__name__}: {first_line}"[:300])
    finally:
        await context.close()


async def run(urls: list[str], timeout_ms: int, chromium: Optional[str] = None) -> list[SiteResult]:
    axe_source = AXE_PATH.read_text()
    results = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True, executable_path=chromium)
        try:
            for url in urls:
                res = await audit_one(browser, url, axe_source, timeout_ms)
                print(f"{res.status:5} {url} {res.error or ''}", flush=True)
                results.append(res)
        finally:
            await browser.close()
    return results


def _kappa(both: int, ap_only: int, axe_only: int, neither: int) -> Optional[float]:
    """Cohen's kappa for two raters on a yes/no question. None if undefined."""
    n = both + ap_only + axe_only + neither
    if n == 0:
        return None
    observed = (both + neither) / n
    p_ap = (both + ap_only) / n
    p_axe = (both + axe_only) / n
    expected = p_ap * p_axe + (1 - p_ap) * (1 - p_axe)
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


def summarize(results: list[SiteResult]) -> dict:
    ok = [r for r in results if r.status == "ok"]
    rules = {}
    for rule in RULE_MAP:
        both = ap_only = axe_only = neither = 0
        ap_total = axe_total = 0
        for r in ok:
            ap, ax = r.auditpilot[rule], r.axe[rule]
            ap_total += ap
            axe_total += ax
            if ap and ax:
                both += 1
            elif ap:
                ap_only += 1
            elif ax:
                axe_only += 1
            else:
                neither += 1
        n = len(ok)
        rules[rule] = {
            "axe_rules": RULE_MAP[rule],
            "sites_both": both,
            "sites_auditpilot_only": ap_only,
            "sites_axe_only": axe_only,
            "sites_neither": neither,
            "site_agreement": (both + neither) / n if n else None,
            "cohens_kappa": _kappa(both, ap_only, axe_only, neither),
            "elements_auditpilot": ap_total,
            "elements_axe": axe_total,
        }
    unmapped = {
        rule: sum(1 for r in ok if r.auditpilot_unmapped[rule]) for rule in UNMAPPED_AUDITPILOT_RULES
    }
    # Where AuditPilot flagged more elements than axe on a site, how many of
    # AuditPilot's elements were hidden from assistive technology?
    excess = {}
    for rule in RULE_MAP:
        hidden = visible = unknown = 0
        for r in ok:
            if r.auditpilot[rule] <= r.axe[rule]:
                continue
            for el in r.auditpilot_elements[rule]:
                if el["hidden_from_at"] is True:
                    hidden += 1
                elif el["hidden_from_at"] is False:
                    visible += 1
                else:
                    unknown += 1
        excess[rule] = {"hidden": hidden, "exposed": visible, "unknown": unknown}
    return {
        "sites_attempted": len(results),
        "sites_loaded": len(ok),
        "rules": rules,
        "unmapped_auditpilot_sites_flagged": unmapped,
        "auditpilot_elements_on_sites_where_it_flagged_more": excess,
        "auditpilot_hidden_elements_skipped": sum(r.auditpilot_hidden_skipped or 0 for r in ok),
    }


def _fmt(x: Optional[float], pct: bool = False) -> str:
    if x is None:
        return "n/a"
    return f"{x:.0%}" if pct else f"{x:.2f}"


def markdown_table(summary: dict) -> str:
    lines = [
        "| AuditPilot check | axe-core rule(s) | Both flag | AuditPilot only | axe only | Neither "
        "| Site agreement | Cohen's κ | Elements (AuditPilot / axe) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for rule, s in summary["rules"].items():
        lines.append(
            f"| `{rule}` | {', '.join(f'`{a}`' for a in s['axe_rules'])} | {s['sites_both']} "
            f"| {s['sites_auditpilot_only']} | {s['sites_axe_only']} | {s['sites_neither']} "
            f"| {_fmt(s['site_agreement'], pct=True)} | {_fmt(s['cohens_kappa'])} "
            f"| {s['elements_auditpilot']} / {s['elements_axe']} |"
        )
    return "\n".join(lines)


def self_test(timeout_ms: int, chromium: Optional[str]) -> int:
    url = (REPO / "eval" / "fixtures" / "known_issues.html").as_uri()
    [res] = asyncio.run(run([url], timeout_ms, chromium))
    if res.status != "ok":
        print(f"FAIL: fixture did not load: {res.error}")
        return 1
    failures = 0
    for rule, (want_ap, want_axe) in SELF_TEST_EXPECTED.items():
        got = (res.auditpilot[rule], res.axe[rule])
        mark = "ok  " if got == (want_ap, want_axe) else "FAIL"
        failures += got != (want_ap, want_axe)
        print(f"{mark} {rule}: AuditPilot={got[0]} axe={got[1]} (expected {want_ap}/{want_axe})")
    # The fixture hides one image, two buttons, one form field and one <h1>.
    # None of them may be flagged, and all five must be counted as skipped.
    flagged_hidden = [
        e["context"] for rule in RULE_MAP for e in res.auditpilot_elements[rule] if e["hidden_from_at"]
    ]
    print(f"{'ok  ' if not flagged_hidden else 'FAIL'} hidden elements flagged: {flagged_hidden} (expected none)")
    failures += bool(flagged_hidden)
    skipped = res.auditpilot_hidden_skipped
    print(f"{'ok  ' if skipped == 5 else 'FAIL'} hidden elements skipped: {skipped} (expected 5)")
    failures += skipped != 5
    h1 = res.auditpilot_unmapped["multiple_h1"]
    print(f"{'ok  ' if h1 == 1 else 'FAIL'} multiple_h1: AuditPilot={h1} (expected 1)")
    failures += h1 != 1
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--sites", type=Path, default=REPO / "eval" / "sites.txt")
    parser.add_argument("--out", type=Path, default=REPO / "eval" / "results")
    parser.add_argument("--timeout-ms", type=int, default=DEFAULT_TIMEOUT_MS)
    parser.add_argument("--chromium", help="path to a Chromium binary, if not Playwright's own")
    parser.add_argument("--self-test", action="store_true", help="check the harness on a local fixture")
    args = parser.parse_args()

    if not AXE_PATH.exists():
        print(f"axe-core not found at {AXE_PATH}. Run `npm install` in eval/ first.")
        return 2
    if args.self_test:
        return self_test(args.timeout_ms, args.chromium)

    urls = [
        line.strip()
        for line in args.sites.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    results = asyncio.run(run(urls, args.timeout_ms, args.chromium))
    summary = summarize(results)
    axe_version = json.loads((AXE_PATH.parent / "package.json").read_text())["version"]

    args.out.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "axe_core_version": axe_version,
        "summary": summary,
        "sites": [r.__dict__ for r in results],
    }
    (args.out / "results.json").write_text(json.dumps(payload, indent=2) + "\n")

    failed = [r for r in results if r.status != "ok"]
    md = [
        "# AuditPilot vs axe-core",
        "",
        f"Generated {payload['generated_at']} with axe-core {axe_version}. "
        f"{summary['sites_loaded']} of {summary['sites_attempted']} sites loaded.",
        "",
        markdown_table(summary),
        "",
        f"`multiple_h1` (no axe-core equivalent): flagged on "
        f"{summary['unmapped_auditpilot_sites_flagged']['multiple_h1']} of {summary['sites_loaded']} sites.",
        "",
        f"AuditPilot skipped {summary['auditpilot_hidden_elements_skipped']} elements hidden from "
        "assistive technology across the loaded sites (not checked, and stated in each report's "
        "summary).",
        "",
        "## Where AuditPilot flagged more elements than axe",
        "",
        "Elements AuditPilot flagged on those sites, by whether the element was exposed to assistive "
        "technology (rendered and not under `aria-hidden=\"true\"`). axe-core skips hidden elements. "
        "\"Unknown\" means the finding carries no selector to check.",
        "",
        "| AuditPilot check | Hidden | Exposed | Unknown |",
        "|---|---|---|---|",
    ]
    for rule, e in summary["auditpilot_elements_on_sites_where_it_flagged_more"].items():
        md.append(f"| `{rule}` | {e['hidden']} | {e['exposed']} | {e['unknown']} |")
    if failed:
        md += ["", "## Sites that did not load", ""]
        md += [f"- {r.url}: {r.error}" for r in failed]
    (args.out / "summary.md").write_text("\n".join(md) + "\n")
    print("\n" + "\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
