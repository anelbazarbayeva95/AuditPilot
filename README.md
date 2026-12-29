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
- **Accessibility engine:** axe-core 4.14.1 (vendored, MPL-2.0), WCAG 2.0, 2.1 and 2.2 Level A and AA rules, run inside the scraped page
- **Measurement:** Lighthouse, run through `npx lighthouse`
- **Model judgments:** Gemini 2.5 Flash through the `google-genai` SDK (text for Copy, vision for Visual)
- **Report assistant:** Gemini, answering only from a signed digest of the report, with citations
- **PDF export:** HTML and CSS (Jinja), printed by headless Chromium, with metadata set through pypdf

## Architecture

```mermaid
flowchart TD
    UI["React dashboard"] -- "POST /report/jobs, then poll GET /report/jobs/{id}" --> JM["JobManager (jobs.py)"]
    JM --> SSRF["url_safety<br/>rejects private, loopback and metadata IPs,<br/>before and during the render"]
    SSRF --> SCRAPE["scraper.py<br/>one Playwright render, axe-core run in the same page,<br/>to ScrapedPageData"]

    SCRAPE --> A11Y["Accessibility agent<br/>axe-core results"]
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
    REPORT -- "POST /report/chat<br/>(signed report, then signed digest)" --> CHAT["report_chat.py<br/>Gemini, answers from the report only"]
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
- `wcag_criterion`: the WCAG success criterion, named from the rule's own tags
- `help_url`: the rule's documentation, for axe-core findings

`detection` and `confidence` separate a measurement from a model's opinion. The dashboard marks each finding as measured or judgment, and the PDF keeps the same distinction.

Scores show their arithmetic. Accessibility prints lines like `100 - [elements must meet minimum color contrast ratio thresholds (high, 12 elements) = -10; ...] = 80`, SEO lines like `100 - [1 x missing meta description = -5] = 95`, and each category prints its coverage. A clean SEO run says "No issues found across the 6 on-page checks performed. 10 further SEO areas were not tested", not "No SEO issues detected".

### Accessibility is axe-core, and AuditPilot does what surrounds it

The Accessibility category used to be five hand-written checks. An evaluation against axe-core (below) showed they were a narrow subset of what can be tested automatically, with no colour contrast or ARIA validity at all, so the category now runs [axe-core](https://github.com/dequelabs/axe-core), the engine behind Lighthouse's accessibility score. It is vendored (`backend/vendor/axe-core/`, checksum recorded) so every environment runs the same version, and injected through the DevTools protocol into the page the scraper already loaded, so a site's Content-Security-Policy doesn't block it and the findings describe the same DOM as the rest of the report.

AuditPilot's own work is what happens to the result (`agents/accessibility.py`):

- Every flagged element is resolved to AuditPilot's selector and landmark, so it can be outlined on the screenshot like any other finding.
- Each finding cites its WCAG criterion by number and name, links the rule's documentation, and for contrast prints the measured ratio, the two colours and the required ratio.
- The score deducts once per failing rule, by axe-core's impact rating, not once per element: forty low-contrast links are one contrast problem with one fix. The element count is printed beside each deduction.
- Rules axe-core can't decide, such as text over a background image, are listed under "Needs manual review" and never scored. "This fails" and "we couldn't tell" are different claims.
- If axe-core didn't run, the category reads "Analysis failed" rather than a clean score nobody measured.

### The Visual agent can refuse to judge

`render_quality.py` measures the captured screenshot first. If the page didn't finish rendering, the category becomes `insufficient_evidence` and Gemini is never asked. This check was added after a real audit described a "large, centrally placed headline" in a screenshot that was 71% one flat colour.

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

### The report assistant answers from the report, not the web

The Results page has an "Ask about this report" panel ("why is accessibility 40?", "what do I fix first?"). Gemini answers from a compact digest of the signed report (`report_chat.py`), every action, finding group, category and the methodology carrying a ref, and names the refs it relied on; the dashboard turns those into links to the cited items, and refs the digest doesn't define are dropped. The prompt forbids new findings, new scores and estimates the report doesn't print, and asks for "the audit didn't measure that" instead of a guess, which the panel labels "Not in this report". Every answer is labelled AI judgment, because that is what it is.

Only a report this server signed can start a conversation. The reply carries an HMAC-signed digest, so follow-up questions send about 20 KB instead of re-uploading screenshots, and an edited digest is refused like an edited report. Text quoted from the audited page sits inside one block the model is told is data, with `<` escaped so a page can't close it. Questions are rate-limited per client.

The reasoning behind all of the above, including two external reviews of the report and which of their suggestions were deliberately *not* implemented, is in [docs/report-quality-action-plan.md](docs/report-quality-action-plan.md). Visual semantics are in [docs/design-system.md](docs/design-system.md).

## Evaluation

`eval/run_sites.py` runs the production page-reading sequence (settle, DOM extraction, axe-core) on 30 public home pages on GitHub Actions and reports whether axe-core ran on each, how many flagged elements resolved to AuditPilot's selectors, which rules pages fail most, and how many rules needed manual review. A self-test on a fixture page with known problems fails the run if any element is flagged that shouldn't be, or missed. Method, results and limitations are in [eval/](eval/README.md).

The latest run, on GitHub Actions on 9 Dec 2026, loaded 24 of 30 sites (the rest returned 403 or 429 to automated browsers):

- axe-core ran on all 24, including sites with strict Content-Security-Policies.
- All 172 flagged elements resolved to an AuditPilot selector or to the page itself, so each finding could be located.
- 10 of the 24 pages failed no rule; the median Accessibility score was 90. The most common failures were small tap targets (WCAG 2.5.8), accessible names that don't match the visible label (2.5.3) and low contrast (1.4.3). Undecided contrast, usually text over images or gradients, needed manual review on 22 of the 24.
- Per-rule scoring shows on craigslist.org: 232 elements failed three rules, and the page scored 70, not zero.

The switch to axe-core came out of an earlier version of this evaluation, which compared the five hand-written checks with axe-core on the same DOM of the same sites. They matched on page titles and alt text and nearly matched on unnamed buttons (κ 0.78), but the hand-written label check flagged fields axe-core accepts, and the checks missed every rule outside those five. That comparison is kept in `eval/results/archive-2026-12-08-handwritten-vs-axe/`.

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

The suite has 365 tests. Gemini, Lighthouse and HTTP are faked, so it needs no network or API key. Twelve need Chromium: five print real PDFs and seven run axe-core in a real page. They skip locally without it; CI installs Chromium and requires them to run. CI also runs the frontend lint and build and a `docker compose build` on every push.

## API

| Endpoint | Purpose |
|---|---|
| `GET /health` | Liveness check |
| `POST /report/jobs` | Start an audit (`{"url": "..."}`). Returns `{job_id, status}` immediately with status 202. **Used by the UI.** |
| `GET /report/jobs/{job_id}` | Poll for `{status, progress, result, error}` until `status` is `completed` or `failed` |
| `POST /report/pdf/full` | Render a finished report (the `result` above) as a PDF. The report must carry this server's signature. |
| `POST /report/chat` | Ask a question about a finished report. The first question sends the signed report; the answer returns a signed digest that follow-ups send instead. Returns `{answer, citations, answerable, context, context_signature}`. |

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
| `CHAT_MESSAGES_PER_IP_PER_HOUR` | backend | Per-client limit on report assistant questions. Default 40. |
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
├── report_signing.py       # HMAC signatures on finished reports and chat digests
├── report_chat.py          # report assistant: signed digest, grounded Gemini answers
├── actions.py              # findings -> consolidated action plan
├── scraper.py              # Playwright render -> ScrapedPageData
├── axe_runner.py           # runs the vendored axe-core in the scraped page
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
├── vendor/axe-core/        # axe.min.js, unmodified, with its licence and checksum
└── tests/
frontend/src/
├── pages/                  # UrlInput -> AuditProgress -> AuditResults
├── components/audit/       # dashboard sections, finding cards and drawer
├── lib/                    # API client, summary, issue text, score bands, metrics
└── types/audit.ts          # hand-written mirror of models/schemas.py
eval/                       # accessibility pipeline on real pages: script, sites, results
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

[MIT](LICENSE). The vendored axe-core in `backend/vendor/axe-core/` is © Deque Systems and licensed under the Mozilla Public License 2.0; its licence files are alongside it. The embedded report fonts are under the SIL Open Font License.
