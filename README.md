# AuditPilot

[![CI](https://github.com/anelbazarbayeva95/AuditPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/anelbazarbayeva95/AuditPilot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**A website audit where every score traces back to a measurement, or says "insufficient evidence".**

Give AuditPilot one URL. It renders the page once, runs five analysis agents in parallel (Accessibility, SEO, Performance, Copy, Visual), and returns a report with a ranked action plan. Each number in that report shows its working. If the tool couldn't observe something, it says so and doesn't guess.

**Live demo:** [audit-pilot-ten.vercel.app](https://audit-pilot-ten.vercel.app/) · **Sample report:** [python.org audit (PDF)](docs/sample-report-python-org.pdf)

![AuditPilot results dashboard](docs/preview.png)

## Stack

- **Frontend:** React, TypeScript, Vite, Tailwind, shadcn/ui, recharts
- **Backend:** FastAPI (Python)
- **Rendering and scraping:** Playwright (Chromium)
- **Measurement:** Lighthouse, run through `npx lighthouse`
- **Model judgments:** Gemini 2.5 Flash through the `google-genai` SDK (text for Copy, vision for Visual)
- **PDF export:** ReportLab

## Architecture

```mermaid
flowchart TD
    UI["React dashboard"] -- "POST /report/jobs, then poll GET /report/jobs/{id}" --> JM["JobManager (jobs.py)"]
    JM --> SSRF["url_safety.ensure_public_url<br/>rejects private, loopback and metadata IPs"]
    SSRF --> SCRAPE["scraper.py<br/>one Playwright render to ScrapedPageData"]

    SCRAPE --> A11Y["Accessibility agent<br/>rule-based"]
    SCRAPE --> SEO["SEO agent<br/>rule-based"]
    SCRAPE --> COPY["Copy agent<br/>Gemini text"]
    SCRAPE --> PERF["Performance agent<br/>Lighthouse"]
    SCRAPE --> SHOT["screenshot.py, then render_quality.py"]
    SHOT -- "capture usable" --> VIS["Visual agent<br/>Gemini vision"]
    SHOT -- "capture degraded" --> IE["score_status: insufficient_evidence"]

    A11Y --> ENRICH["AI suggestions pass<br/>best effort, never fails the job"]
    SEO --> ENRICH
    ENRICH --> RB["combine_report (report.py)<br/>weighted score, action plan, exclusions"]
    COPY --> RB
    PERF --> RB
    VIS --> RB
    IE --> RB
    RB --> REPORT["StructuredAuditReport + RunContext"]
    REPORT --> UI
    REPORT -- "POST /report/pdf/full" --> PDF["pdf_report.py<br/>ReportLab PDF"]
```

The five agents run concurrently in one `asyncio.gather` after the scrape. Each runs inside `run_agent_safely()`, so a crash in one agent can't stop the others. Only a failed scrape fails the whole job, because without a page none of the agents has anything to analyze.

The diagram shows the path the UI uses. Two older synchronous endpoints remain for direct API use. `POST /report` goes through `ReportBuilder`, which runs the same five agents. `POST /audit/full` goes through `AuditOrchestrator`, which runs only the three agents that work from the scrape (Accessibility, SEO, Copy).

## Design decisions

### One agent failing gives `score: null`, not a failed audit

Gemini can be down, Lighthouse can fail to launch Chrome, or a screenshot can come back blank, and the rest of the audit is still worth having. A failed agent returns `CategoryResult(score=None, summary="Analysis failed: ...")`. The overall score then drops that category, renormalizes the remaining weights (`CATEGORY_WEIGHTS` in `report.py`), and lists the drop in `ReportSummary.excluded_categories`. A four-category audit never presents itself as a five-category one. The progress page reflects the same state for each agent, so a failure shows up while the audit runs rather than only in the final report.

The report keeps three different statements apart: `scored`, `insufficient_evidence` ("we declined to judge") and `not_run` ("the agent crashed").

### The evidence model

`Recommendation` (in `backend/models/schemas.py`) is the unit everything renders. Its evidence fields hold a real value or `None`, never a plausible-looking guess:

- `selector`: the CSS selector computed from the live DOM
- `section`: the nearest landmark
- `context`: the offending value, such as an image src or a field name
- `evidence`: measured value, threshold and a DOM excerpt
- `wcag_criterion`: from a fixed per-check map

`detection` and `confidence` separate a measurement from a model's opinion. The dashboard marks each finding as measured or judgment, and the PDF keeps the same distinction.

Scores show their arithmetic. `score_with_explanation()` produces lines like `100 - [7 x button with no accessible name = -70 (capped at -30)] = 70`, and each category prints its coverage. A clean SEO run says "No issues found across the 6 on-page checks performed. 10 further SEO areas were not tested", not "No SEO issues detected".

The Visual agent can refuse to judge. `render_quality.py` measures the captured screenshot first. If the page didn't finish rendering, the category becomes `insufficient_evidence` and Gemini is never asked. This check was added after a real audit described a "large, centrally placed headline" in a screenshot that was 71% one flat colour.

The Copy and Visual judgments run at temperature 0, so auditing the same page twice gives close to the same verdict. At the earlier setting of 0.3, two python.org audits 28 seconds apart scored Copy 65 and 60. Gemini isn't fully deterministic even at 0, and Lighthouse timings vary by a few points between runs, so treat a difference of a few points between two audits as noise. The Copy agent sees only the headings and buttons a visitor can see. It doesn't judge hidden slide titles or buttons inside closed menus.

Findings and fixes are separate objects. One fix (`ActionItem`) can close several findings across categories, so the action plan groups by remedy. Outcome metrics such as "Lighthouse score is 25" become success measures, not tasks.

### SSRF and CORS hardening

The backend drives a real browser to whatever URL a visitor submits, which is a server-side request forgery risk. Every audit path goes through `scraper.scrape_website()`, and its first step is `url_safety.ensure_public_url()`. That function resolves the hostname and rejects the URL if any resolved address is private, loopback, link-local or a cloud-metadata address, over IPv4 or IPv6. A DNS failure is also rejected. Known gap: the check runs at request time, not when Chromium connects, so DNS rebinding is not covered. Closing that would mean pinning the resolved IP inside Playwright's navigation, which Playwright doesn't expose cleanly.

CORS allows only the origins listed in `ALLOWED_ORIGINS` (default `http://localhost:5173`), and `allow_credentials` is off because the API uses no cookies.

### The PDF renderer is an open decision

ReportLab produces the PDF with real metadata, `/Lang`, outline bookmarks and "Page N of M" footers. It cannot produce a tagged, PDF/UA-conformant document. An accessibility report that is itself an inaccessible PDF is the project's most obvious weakness. The likely fix is moving to HTML with WeasyPrint, which can output PDF/UA and would share the dashboard's CSS tokens. The typography and tagging work is on hold until that choice is made.

The reasoning behind all of the above, including two external reviews of the report and which of their suggestions were deliberately *not* implemented, is in [docs/report-quality-action-plan.md](docs/report-quality-action-plan.md). Visual semantics are in [docs/design-system.md](docs/design-system.md).

## Evaluation: accessibility findings vs axe-core

`eval/compare_axe.py` runs AuditPilot and [axe-core](https://github.com/dequelabs/axe-core) 4.14.1 on the same page load and compares the four checks they share. The latest run, on GitHub Actions on 8 Dec 2026, covered 30 public home pages (government, university, nonprofit, news, documentation, commerce). 23 of them loaded; the rest returned 403 or 429 to automated browsers.

| AuditPilot check | axe-core rule(s) | Both flag | AuditPilot only | axe only | Neither | Cohen's κ | Elements (AuditPilot / axe) |
|---|---|---|---|---|---|---|---|
| Missing alt text | `image-alt` | 0 | 0 | 0 | 23 | n/a | 0 / 0 |
| Button with no accessible name | `button-name`, `input-button-name`, `aria-command-name` | 2 | 1 | 0 | 20 | 0.78 | 3 / 3 |
| Form field with no label | `label`, `select-name` | 0 | 3 | 0 | 20 | 0.00 | 3 / 0 |
| Missing page title | `document-title` | 0 | 0 | 0 | 23 | n/a | 0 / 0 |

Counts are sites unless the column says elements.

**What the evaluation found, and what changed:**

- **AuditPilot missed nothing axe found.** The "axe only" column is 0 for every check, in this run and the first one.
- **The first run (7 Dec) showed AuditPilot over-reporting.** It flagged 11 images and 12 buttons where axe flagged 0 and 3. Nearly all of the extras were elements hidden from assistive technology, such as inactive carousel slides and closed menus. AuditPilot now skips those, as axe does, and says how many it skipped in each report's summary (1,117 across these 23 sites). Images now agree exactly, and buttons went from κ 0.42 to 0.78. On python.org, the "5 H1 headings" finding disappeared: 4 of them were hidden slideshow titles.
- **The one button disagreement was an AuditPilot bug, now fixed.** On usa.gov, the search button's only name is the `alt="Search"` of the icon inside it, and AuditPilot's name computation didn't read icons. It now reads an icon's `alt`, `aria-label` or SVG `<title>`, and skips icons marked `aria-hidden`, as browsers do. The fixture in `eval/` covers both cases.
- **The three form-field disagreements are a stricter rule.** Each field is named only by a `title` or `placeholder` attribute. axe-core accepts that as a name; AuditPilot still asks for a real label, because a placeholder disappears once the user types. One case shows why: a donation field whose only "label" is the placeholder `2.75`. These findings are now low severity, and they say which attribute supplied the name. Before this change they wrongly said the name was empty.

This is a small sample of home pages, and axe-core is a reference, not ground truth. Method, per-element data with DOM excerpts, and limitations are in [eval/](eval/README.md).

## Quick start (Docker Compose)

```bash
docker compose up --build
```

Then open http://localhost:5173. The API answers on http://localhost:8000.

Without a Gemini key, the Copy and Visual categories come back with `score: null` and the rest of the audit runs normally. To enable them, copy `backend/.env.example` to `backend/.env` and set `GEMINI_API_KEY`.

## Manual setup

Backend:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt   # requirements.txt + pytest
playwright install chromium
cp .env.example .env                  # add GEMINI_API_KEY
uvicorn main:app --reload             # http://localhost:8000
```

The Performance agent shells out to `npx lighthouse`, so Node.js must be on `PATH` as well.

Frontend:

```bash
cd frontend
npm install
cp .env.example .env                  # VITE_API_BASE_URL, default http://localhost:8000
npm run dev                           # http://localhost:5173
```

## Tests

```bash
cd backend
pytest -q
```

The suite has 323 tests: 305 test functions, some of them parametrized. Gemini, Playwright and HTTP are all faked, so it needs no network, browser or API key. CI runs it on every push, along with the frontend lint and build and a `docker compose build`.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness check |
| `POST /report/jobs` | Start an audit (`{"url": "..."}`). Returns `{job_id, status}` immediately with status 202. **Used by the UI.** |
| `GET /report/jobs/{job_id}` | Poll for `{status, progress, result, error}` until `status` is `completed` or `failed` |
| `POST /report/pdf/full` | Render a finished report (the `result` above) as a PDF |
| `POST /report` | The same audit, run synchronously (blocking) |
| `POST /audit` | Scrape only. Returns the structured page data. |
| `POST /audit/full` | Legacy: runs Accessibility, SEO and Copy only |
| `POST /report/pdf` | Legacy PDF export from the older report shape |

## Environment variables

| Variable | Where | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | backend | Needed only by the agents that call Gemini (Copy, Visual, AI suggestions). Not checked until the first real call. AI Studio's newer `AQ.` keys and the older `AIza...` keys both work. |
| `ALLOWED_ORIGINS` | backend | Comma-separated frontend origins allowed by CORS. Default `http://localhost:5173`. |
| `LOG_LEVEL` | backend | Default `INFO` |
| `VITE_API_BASE_URL` | frontend | Backend URL. Inlined at build time, so changing it requires a rebuild. |

## Project structure

```
backend/
├── main.py                 # FastAPI app and endpoints
├── jobs.py                 # JobManager: the audit pipeline the UI uses
├── orchestrator.py         # run_agent_safely(); AuditOrchestrator (legacy 3-agent path)
├── report.py               # combine_report(): weighted score, exclusions; ReportBuilder
├── actions.py              # findings -> consolidated action plan
├── scraper.py              # Playwright render -> ScrapedPageData
├── screenshot.py           # full-page and viewport captures
├── render_quality.py       # detects blank or unfinished captures
├── url_safety.py           # SSRF guard
├── lighthouse_runner.py    # npx lighthouse -> Core Web Vitals and opportunities
├── pdf_report.py           # ReportLab PDF
├── labels.py               # all human-readable text for machine identifiers
├── agents/                 # accessibility, seo, copy, performance, visual,
│                           # scoring, prioritization, suggestions, prompts/
├── models/schemas.py       # Pydantic models: the evidence model lives here
└── tests/
frontend/src/
├── pages/                  # UrlInput -> AuditProgress -> AuditResults
├── components/audit/       # dashboard sections, finding cards and drawer
├── lib/                    # API client, summary, issue text, score bands
└── types/audit.ts          # hand-written mirror of models/schemas.py
eval/                       # AuditPilot vs axe-core comparison: script, site list, results
docs/
├── report-quality-action-plan.md
├── design-system.md
├── sample-report-python-org.pdf  # a real audit from the live deployment
└── original-design-spec.pdf   # the project's first design doc, kept for history
```

## Deployment

The frontend deploys to Vercel with `frontend` as the root directory. `VITE_API_BASE_URL` points it at the backend.

The backend runs on Google Cloud Run. It can't run as serverless functions because it needs a real Chromium, Node for Lighthouse, and in-memory job state. From the repo root, in Cloud Shell:

```bash
./deploy/cloud-run.sh YOUR_PROJECT_ID
```

The script enables the APIs, stores the Gemini key in Secret Manager, builds `backend/Dockerfile` with Cloud Build and deploys the result. Two of its settings matter for correctness, not just cost: `--max-instances 1`, because jobs live in one process's memory, and `--no-cpu-throttling`, because audits run after the request that started them has returned. The script's comments explain the rest. Afterwards, set `VITE_API_BASE_URL` in Vercel to the printed URL and redeploy the frontend.

## License

[MIT](LICENSE)
