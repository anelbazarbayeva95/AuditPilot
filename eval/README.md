# Accessibility evaluation

AuditPilot's Accessibility category is [axe-core](https://github.com/dequelabs/axe-core)'s WCAG 2.0/2.1/2.2 Level A and AA result, run inside the page the scraper has already loaded (`backend/axe_runner.py`). `run_sites.py` checks that pipeline on real pages nobody wrote for the test:

- **axe-core runs.** It is injected over the DevTools protocol, so a site's Content-Security-Policy shouldn't block it. A site where it didn't run is listed.
- **Flagged elements are located.** Each element axe-core flags is resolved to AuditPilot's own CSS selector and landmark, which is what lets a finding be outlined on the screenshot. Elements inside iframes or shadow roots can't be reached by one document selector; the summary counts them.
- **What pages fail.** Rules failed by number of sites, element counts, and the rules axe-core couldn't decide, which the report lists for manual review instead of scoring.

Each page is read with `scraper.read_loaded_page`: the same settle, DOM extraction and axe-core sequence the production scraper runs after navigation, with the production browser identity.

- `results/summary.md` is the readable summary.
- `results/results.json` has per-site counts.

## Running it

GitHub Actions runs it (`.github/workflows/eval.yml`) on any push that touches `eval/`, `backend/axe_runner.py` or the vendored engine, and on manual dispatch. The run uploads the results as an artifact and prints them to the log. It never writes to the repository. To run it locally, from the repo root:

```bash
pip install -r backend/requirements.txt && python -m playwright install chromium
python eval/run_sites.py --self-test   # the pipeline on fixtures/known_issues.html
python eval/run_sites.py               # eval/sites.txt -> eval/results/
```

The self-test fails if axe-core flags anything on the fixture other than the elements its comments name, misses one of them, or leaves a flagged element without an AuditPilot selector.

## Limitations

- **Home pages only**, one load each, at desktop size. Some sites block automated browsers (HTTP 403/429), and which ones do varies from run to run. The summary lists every site that didn't load and why.
- **Automated testing finds only part of the accessibility problems on a page.** Published estimates range from about a third to just over half, depending on who measured and how. A clean result here means no rule failed, not that the page is accessible. The report's Methodology section says the same.
- One rendered state per page. Content hidden at load (closed menus, inactive slides) isn't checked, by design: a screen reader doesn't meet it either until it's opened.

## History: why axe-core

Until December 2026 the Accessibility category ran five hand-written checks: missing alt text, multiple `<h1>`, buttons with no name, unlabelled form fields, missing page title. An earlier version of this harness compared them with axe-core on the same DOM of the same sites. That comparison, its script and its results are kept in `results/archive-2026-12-08-handwritten-vs-axe/`.

On the 23 sites that loaded, the two matched on page titles and alt text (no site failed either) and nearly matched on unnamed buttons (Cohen's κ 0.78), but the hand-written label check flagged form fields on three sites where axe-core found none: those fields were named by a placeholder or `title`, which is a weak name but a valid one. Earlier runs had also shown the hand-written checks flagging content hidden from assistive technology until they learned to skip it. More to the point, five checks left out most of what can be tested automatically, including colour contrast and ARIA validity. Rather than keep extending a private rule set towards a worse copy of axe-core, the category now uses axe-core itself, and AuditPilot's own work is in what surrounds it: locating each element on the page, citing the WCAG criterion, scoring once per failing rule with the arithmetic printed, and keeping undecided rules out of the score.
