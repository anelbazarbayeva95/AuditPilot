# Accessibility evaluation: AuditPilot vs axe-core

`compare_axe.py` loads each site in `sites.txt` once, with the production scraper's browser identity and wait condition. On that one page load it runs AuditPilot's own DOM extraction and `AccessibilityAgent`, then injects [axe-core](https://github.com/dequelabs/axe-core) and runs it on the same DOM. It then compares the four checks the two tools share. The rule mapping is in the script's docstring.

- `results/summary.md` is the agreement table.
- `results/results.json` holds per-site counts and the elements each tool flagged. For AuditPilot's elements it also records whether each was hidden from assistive technology.

## Running it

GitHub Actions runs it (`.github/workflows/eval.yml`) on any push that touches `eval/`, and on manual dispatch. The run uploads the results as an artifact and never writes to the repository. To run it locally, from the repo root:

```bash
pip install -r backend/requirements.txt && python -m playwright install chromium
(cd eval && npm ci)
python eval/compare_axe.py --self-test   # checks the harness against fixtures/known_issues.html
python eval/compare_axe.py               # writes eval/results/
```

## Limitations

- **Home pages only**, one load each, at desktop size. Some sites block automated browsers (HTTP 403/429), and which ones do varies from run to run. The summary lists every site that didn't load and why.
- **axe-core is a reference, not ground truth.** Where the tools disagree, the per-element data shows the reason. axe-core can also be wrong.
- **Site agreement overstates accuracy when most sites are clean.** Two tools that both report nothing agree trivially. Cohen's κ corrects for that, and so do the element counts.
- Form-label findings carry no CSS selector, so their visibility can't be checked. That is a gap in AuditPilot's evidence model, not in this harness.
