"""Run axe-core inside the audited page.

axe-core is the accessibility engine behind Lighthouse's accessibility score
and most commercial checkers. Running it in the same page the scraper has
already loaded means every finding is about the DOM the rest of the report
describes, not a second load that may have served different content.

The engine is vendored (`vendor/axe-core/axe.min.js`, unmodified, MPL-2.0) so
every environment runs the same pinned version without a Node install.

It is injected through Playwright's `page.evaluate`, which runs over the
DevTools protocol rather than as a page script, so a site's
Content-Security-Policy doesn't block it and the context needs no
`bypass_csp` (which would change what the page itself is allowed to load).

Each flagged element is also resolved back to AuditPilot's own selector,
landmark and markup excerpt (the scraper's `window.__auditpilot__` helpers),
so axe findings carry the same locators as everything else in the report and
can be outlined on the screenshot.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from models.schemas import AxeRun

AXE_VERSION = "4.14.1"
AXE_PATH = Path(__file__).resolve().parent / "vendor" / "axe-core" / "axe.min.js"
# Of the unmodified file from the npm tarball; tests/test_axe_runner.py checks it.
AXE_SHA256 = "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c"

# The audit's stated target is WCAG 2.2 AA, which includes every A and AA
# criterion from 2.0 and 2.1. Best-practice rules are left out on purpose:
# they're useful advice, but the report cites a standard for every finding,
# and those rules don't have one.
WCAG_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]

# Elements listed per rule. A page with 300 low-contrast links needs the rule
# fixed, not 300 cards; the rest are counted and the report says how many.
MAX_NODES_PER_RULE = 20



def engine_label(version: str = AXE_VERSION) -> str:
    """How the report names the engine and rule set, e.g. in Methodology."""
    return f"axe-core {version} (WCAG 2.0, 2.1 and 2.2 rules, Levels A and AA)"


class AxeError(Exception):
    """axe-core couldn't be injected or didn't complete on this page."""


@lru_cache(maxsize=1)
def axe_source() -> str:
    return AXE_PATH.read_text(encoding="utf-8")


_RUN_SCRIPT = """async ({tags, maxNodes}) => {
    const results = await axe.run(document, {
        runOnly: {type: 'tag', values: tags},
        resultTypes: ['violations', 'incomplete'],
    });
    const ap = window.__auditpilot__ || null;

    // axe's target is a list: one selector per document, more when the
    // element sits inside iframes or shadow roots. Only a single top-level
    // selector can be resolved to an element here.
    const resolve = (target) => {
        if (!Array.isArray(target) || target.length !== 1 || typeof target[0] !== 'string') return null;
        try { return document.querySelector(target[0]); } catch (e) { return null; }
    };
    const targetText = (target) => (Array.isArray(target) ? target : [target])
        .map(t => Array.isArray(t) ? t.join(' >>> ') : String(t)).join(' >>> ');
    const contextOf = (el) => {
        const tag = el.tagName.toLowerCase();
        if (tag === 'img') return el.currentSrc || el.getAttribute('src') || null;
        if (tag === 'input' || tag === 'select' || tag === 'textarea') {
            return el.getAttribute('name') || el.id || el.getAttribute('type') || tag;
        }
        const text = ap ? ap.visibleText(el) : (el.innerText || '').trim();
        return text ? text.slice(0, 120) : null;
    };
    // Keep the measurements (contrast ratio, colours, font size), drop
    // axe's internal references to other nodes.
    const scalars = (data) => {
        if (!data || typeof data !== 'object') return null;
        const out = {};
        for (const [key, value] of Object.entries(data)) {
            if (['string', 'number', 'boolean'].includes(typeof value)) out[key] = value;
        }
        return Object.keys(out).length ? out : null;
    };
    const checks = (list) => (list || []).map(c => ({id: c.id, message: c.message || '', data: scalars(c.data)}));
    const node = (n) => {
        const found = resolve(n.target);
        // <html> and <body> stand for the page itself (e.g. a missing
        // <title>): there is no element to point at or outline.
        const el = found && found !== document.documentElement && found !== document.body ? found : null;
        return {
            target: targetText(n.target),
            html: (n.html || '').slice(0, 400),
            impact: n.impact || null,
            failure_summary: n.failureSummary || null,
            any: checks(n.any), all: checks(n.all), none: checks(n.none),
            selector: el && ap ? ap.computeSelector(el) : null,
            section: el && ap ? ap.computeSection(el) : null,
            dom_excerpt: el && ap ? ap.domExcerpt(el) : null,
            context: el ? contextOf(el) : null,
        };
    };
    const rule = (r) => ({
        id: r.id,
        impact: r.impact || null,
        help: r.help,
        description: r.description || '',
        help_url: (r.helpUrl || '').split('?')[0] || null,
        tags: r.tags || [],
        node_count: (r.nodes || []).length,
        nodes: (r.nodes || []).slice(0, maxNodes).map(node),
    });
    return {
        version: (results.testEngine && results.testEngine.version) || axe.version,
        tags,
        violations: results.violations.map(rule),
        incomplete: results.incomplete.map(rule),
        rules_passed: results.passes.length,
        rules_inapplicable: results.inapplicable.length,
    };
}"""


async def run_axe(page) -> AxeRun:
    """Inject axe-core into `page` and run the WCAG A/AA rule set.

    Call after the scraper's element helpers are installed, so flagged
    elements get AuditPilot's selectors; without them those fields are None.
    Raises AxeError if the engine can't be injected or doesn't finish.
    """
    try:
        await page.evaluate(axe_source())
        raw = await page.evaluate(_RUN_SCRIPT, {"tags": WCAG_TAGS, "maxNodes": MAX_NODES_PER_RULE})
    except Exception as exc:  # noqa: BLE001 - any page-side failure means "didn't run"
        first_line = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
        raise AxeError(first_line[:300]) from exc
    return AxeRun.model_validate(raw)
