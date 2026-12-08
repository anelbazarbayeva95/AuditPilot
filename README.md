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
- **PDF export:** HTML and CSS (Jinja), printed by headless Chromium, with metadata set through pypdf

## Architecture

```mermaid
flowchart TD
    UI["React dashboard"] -- "POST /report/jobs, then poll GET /report/jobs/{id}" --> JM["JobManager (jobs.py)"]
    JM --> SSRF["url_safety<br/>rejects private, loopback and metadata IPs,<br/>before and during the render"]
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
    REPORT -- "POST /report/pdf/full<br/>(signed report)" --> PDF["pdf_report.py<br/>HTML template printed by Chromium"]
```

The five agents run concurrently in one `asyncio.gather` after the scrape. Each runs inside `run_agent_safely()`, so a crash in one agent can't stop the others. Only a failed scrape fails the whole job, because without a page none of the agents has anything to analyze.

The diagram is the whole API: the UI starts a job, polls it, and posts the finished report back for a PDF. The older synchronous endpoints are gone.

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

### Security: the server drives a browser to any URL a visitor types

That is a server-side request forgery risk, so it is guarded in three places:

- **Before the render.** `url_safety.ensure_public_url()` resolves the hostname and rejects the URL if any address is private, loopback, link-local or cloud metadata, over IPv4 or IPv6. A DNS failure is also rejected.
- **During the render.** `guard_browser_context()` routes every request the browser makes, including redirects and sub-resources, through the same check. A public page that redirects to `169.254.169.254`, or loads an image from an internal host, gets that request aborted.
- **Server-side fetches.** The AI suggestion pass downloads images through `fetch_public()`, which checks each redirect hop and caps the body size.

Remaining gap: a hostname that resolves differently between the check and Chromium's own lookup (DNS rebinding) is not fully covered, because Playwright doesn't expose a way to pin the resolved address.

The PDF endpoint takes a report from the browser, so without a check anyone could post invented scores and get back an official-looking AuditPilot PDF. Every finished report is signed with an HMAC (`report_signing.py`), and the endpoint refuses a report whose signature doesn't verify. Audit starts are rate-limited per client, request bodies are size-capped, and the container runs as an unprivileged user.

CORS allows only the origins listed in `ALLOWED_ORIGINS` (default `http://localhost:5173`), and `allow_credentials` is off because the API uses no cookies.

### The PDF is HTML printed by Chromium

The report started as a ReportLab document, which can't produce a tagged PDF: an accessibility report that was itself an inaccessible PDF. It is now a Jinja template (`report_template/`) with a print stylesheet, printed by the same headless Chromium the audit already uses. The PDF is tagged, carries an outline, `/Lang` and real metadata, and uses the dashboard's type and colour tokens. Fonts are embedded, so it looks the same everywhere.

The page is printed with JavaScript disabled, the browser offline, every non-`data:` request aborted and a strict CSP, and the template autoescapes. Findings quote real markup from the audited page, and none of it can execute or fetch anything while the PDF is made. Each finding that points at a visible element shows where it is on the captured page, cropped from the screenshot.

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

The suite has 338 tests. Gemini, Lighthouse and HTTP are faked, so it needs no network or API key. Five of them print real PDFs and need Chromium: they skip locally without it, and CI installs Chromium and requires them to run. CI also runs the frontend lint and build and a `docker compose build` on every push.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness check |
| `POST /report/jobs` | Start an audit (`{"url": "..."}`). Returns `{job_id, status}` immediately with status 202. **Used by the UI.** |
| `GET /report/jobs/{job_id}` | Poll for `{status, progress, result, error}` until `status` is `completed` or `failed` |
| `POST /report/pdf/full` | Render a finished report (the `result` above) as a PDF. The report must carry this server's signature. |

## Environment variables

| Variable | Where | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | backend | Needed only by the agents that call Gemini (Copy, Visual, AI suggestions). Not checked until the first real call. AI Studio's newer `AQ.` keys and the older `AIza...` keys both work. |
| `ALLOWED_ORIGINS` | backend | Comma-separated frontend origins allowed by CORS. Default `http://localhost:5173`. |
| `REPORT_SIGNING_KEY` | backend | HMAC key for report signatures. Without it a random key is made at startup, so reports from before a restart can't be exported. The deploy script stores one in Secret Manager. |
| `MAX_CONCURRENT_AUDITS` | backend | Audits run at once; the rest queue as `pending`. Unlimited by default; 1 on Cloud Run. |
| `MAX_PENDING_AUDITS` | backend | Queue length before new audits are refused. Default 10. |
| `MAX_CONCURRENT_PDFS` | backend | PDFs rendered at once. Default 2; 1 on Cloud Run. |
| `AUDITS_PER_IP_PER_HOUR` | backend | Per-client limit on starting audits. Default 10. |
| `MAX_REQUEST_BYTES` | backend | Request body cap. Default 30 MB. |
| `LOG_LEVEL` | backend | Default `INFO` |
| `VITE_API_BASE_URL` | frontend | Backend URL. Inlined at build time, so changing it requires a rebuild. |

## Project structure

```
backend/
├── main.py                 # FastAPI app and endpoints
├── jobs.py                 # JobManager: the audit pipeline the UI uses
├── orchestrator.py         # run_agent_safely()
├── report.py               # combine_report(): weighted score, exclusions
├── report_signing.py       # HMAC signatures on finished reports
├── actions.py              # findings -> consolidated action plan
├── scraper.py              # Playwright render -> ScrapedPageData
├── screenshot.py           # full-page and viewport captures
├── render_quality.py       # detects blank or unfinished captures
├── url_safety.py           # SSRF guards: URL check, browser routing, safe fetch
├── lighthouse_runner.py    # npx lighthouse -> Core Web Vitals and opportunities
├── pdf_report.py           # report -> HTML -> PDF via Chromium
├── report_template/        # Jinja template, print stylesheet, embedded fonts
├── labels.py               # all human-readable text for machine identifiers
├── agents/                 # accessibility, seo, copy, performance, visual,
│                           # scoring, prioritization, suggestions, prompts/
├── models/schemas.py       # Pydantic models: the evidence model lives here
└── tests/
frontend/src/
├── pages/                  # UrlInput -> AuditProgress -> AuditResults
├── components/audit/       # dashboard sections, finding cards and drawer
├── lib/                    # API client, summary, issue text, score bands, metrics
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

The script enables the APIs, stores the Gemini key and a report-signing key in Secret Manager, builds `backend/Dockerfile` with Cloud Build and deploys the result. Two of its settings matter for correctness, not just cost: `--max-instances 1`, because jobs live in one process's memory, and `--no-cpu-throttling`, because audits run after the request that started them has returned. The script's comments explain the rest. Afterwards, set `VITE_API_BASE_URL` in Vercel to the printed URL and redeploy the frontend.

## License

[MIT](LICENSE)
