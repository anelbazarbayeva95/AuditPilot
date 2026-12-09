# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

AuditPilot: an agentic website-auditing platform. Given a single URL, it scrapes the page with Playwright, runs five analysis agents (Accessibility, SEO, Performance, Copy, Visual) in parallel, and renders a decision-oriented report in a React dashboard. Two independent apps, no shared tooling: `backend/` (FastAPI + Python) and `frontend/` (React + Vite + TypeScript).

The product's distinguishing claim is not coverage but **credibility**: every score is traceable to a printed measurement or an explicit "insufficient evidence", and the audit declines to judge what it couldn't observe. Most of the non-obvious code exists to hold that line — read `docs/report-quality-action-plan.md` before changing scoring, evidence handling, or report structure. It records what two external reviews found, what was verified against the code, and which items were deliberately *not* implemented as stated and why. `docs/design-system.md` covers the visual semantics.

The PDF renderer question (§4 of the action plan) is settled: the report is an HTML template printed by headless Chromium, which gives a tagged PDF and lets the PDF share the dashboard's tokens. ReportLab is gone.

## Commands

### Backend (`backend/`)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt   # requirements.txt + pytest/pytest-asyncio
playwright install chromium
uvicorn main:app --reload             # http://localhost:8000
```

Tests: `pytest -v` (or `pytest -q`). Run one file: `pytest tests/test_accessibility_agent.py`. Run one test: `pytest tests/test_accessibility_agent.py::TestEmptyButtons::test_empty_button_flagged`. `pytest.ini` sets `asyncio_mode = auto`, so `async def test_...` needs no `@pytest.mark.asyncio` decorator. The whole suite runs with fakes/stubs for Gemini (`FakeGeminiClient` pattern, see `tests/test_copy_agent.py`) and HTTP (`httpx.MockTransport`, see `tests/test_suggestions.py`) — no real network calls or API keys required.

Requires `GEMINI_API_KEY` in `backend/.env` (copy from `.env.example`) only for agents that actually call Gemini at runtime (Copy, Visual, the suggestion-enrichment pass) — `GeminiClient` doesn't validate the key until the first real call, so importing/unit-testing any agent works without one. As of 2026, AI Studio issues `AQ.`-prefixed "Auth keys" rather than the older `AIza...` format; both work with this project's `google-genai`-based client.

The Performance agent additionally shells out to `npx lighthouse` at runtime, so it needs Node.js/`npx` on `PATH` — this is separate from the Python venv and isn't installed by `pip install`. PDF export (`/report/pdf/full`) renders a Jinja template with the same Playwright Chromium the audit uses, then sets metadata with pypdf. Locally, if Playwright's own headless shell isn't installed, point it at another Chromium with `CHROMIUM_EXECUTABLE_PATH` (here: `/opt/pw-browsers/chromium`). Pillow is a direct dependency for `render_quality.py`, which degrades to an `"unknown"` verdict rather than failing if it is absent. Every requirement is bounded to a compatible release range (`~=`); widen deliberately, not by removing the bound.

CORS is locked to `ALLOWED_ORIGINS` (comma-separated, in `.env`/`.env.example`), defaulting to `http://localhost:5173` — set it to the real frontend origin(s) in production. `main.py` logs both `GEMINI_API_KEY` presence and `npx` presence at startup, so a misconfigured deployment (missing key, missing Node) is visible in logs immediately rather than only surfacing per-audit.

### Frontend (`frontend/`)

```bash
npm install
cp .env.example .env   # VITE_API_BASE_URL, default http://localhost:8000
npm run dev            # http://localhost:5173
npm run build           # tsc -b && vite build
npm run lint            # oxlint
```

No frontend test runner is configured, so `npx tsc -b --noEmit` plus `npm run build` is the whole automated safety net — anything beyond type-correctness has to be verified by actually looking at the page (see "Verifying changes" below). `dist/` is not tracked; for a scratch build elsewhere, pass `--outDir` to `vite build`. The progress and results routes and the charts section are lazy-loaded chunks, which keeps the landing page small: don't import them eagerly from `App.tsx` or `UrlInputPage`.

### Verifying changes

Two things in this repo are easy to break in ways no unit test catches, because both are *rendered output*:

**The PDF.** Content is tested on the HTML: `tests/test_pdf_report.py` renders the template and reads its visible text (`text_of()`, `section()`, `plan_text()`, `category_text()`), so assertions are about what a reader sees — no duplicated findings, no raw enum names outside the appendix, quoted markup escaped rather than parsed. `tests/test_pdf_render.py` prints a real PDF and checks what only the PDF has: metadata, tagging and `/Lang`, the outline, page numbers, a real text layer. It skips without a usable Chromium; CI sets `REQUIRE_PDF_BROWSER=1` so a skip there is a failure. Layout (page breaks, an orphaned heading) still needs a look at the rendered pages.

**The dashboard.** It needs a finished report in router state, which normally means a full audit. To drive it without a backend: build, `npm run preview`, then in Playwright load `/`, `history.replaceState({usr: {report, url}}, '', '/results')`, and dispatch a `popstate` event — react-router picks it up. Chromium is at `/opt/pw-browsers/chromium`. Doing this caught defects that typechecking cannot: a URL heuristic captioning `main.css` as "Image (nike.com/main.css)", and "3 quick win".

## Architecture

### Backend request flow

The frontend only uses one path: `POST /report/jobs` (returns a job id immediately) then polls `GET /report/jobs/{id}` for `{status, progress, result, error}`. The only other endpoints are `GET /health` and `POST /report/pdf/full`; the older synchronous ones (`/audit`, `/audit/full`, `/report`, `/report/pdf`), `ReportBuilder` and `AuditOrchestrator` were removed. Starting an audit is rate-limited per client (`AUDITS_PER_IP_PER_HOUR`) and request bodies are capped (`MAX_REQUEST_BYTES`).

`POST /report/pdf/full` takes the report back from the browser, so the PDF still works after the job has expired. To stop it printing invented scores under AuditPilot's name, `report_signing.py` HMAC-signs every report `JobManager` finishes and the endpoint refuses a report whose signature doesn't verify. The key is `REPORT_SIGNING_KEY` (Secret Manager in production); without it an ephemeral key is generated and logged, so reports from before a restart can't be exported. Anything that changes a report after signing invalidates it.

`jobs.py`'s `JobManager` is the real orchestration entrypoint:

1. `scraper.py` renders the page once with Playwright and extracts `ScrapedPageData` (title, meta, headings, images, buttons, links, inputs, open graph tags) — every element-level field (`selector`, `section`, `width`/`height`) is computed from the live DOM via a small injected JS helper (`_ELEMENT_HELPERS_SCRIPT`), never guessed.
2. Accessibility, SEO, Copy, Performance, and Visual all run concurrently against that shared scrape (`asyncio.gather`). `screenshot.py` captures full-page + viewport PNGs for the Visual agent.
3. Each agent is wrapped in `run_agent_safely()` (`orchestrator.py`) — one agent failing (Gemini down, Lighthouse unavailable, scrape partially incomplete) produces `CategoryResult(score=None, summary="Analysis failed: ...")` instead of failing the whole job. `jobs.py`'s per-step `progress` dict reflects this so the frontend's progress page shows real state, not a simulated loader.

   Visual is the one agent that can be skipped deliberately rather than only on failure. `render_quality.py` measures the captured viewport PNG (dominant-colour share, share of uniform rows, how far down the first content-bearing row appears) and returns a `ScreenshotQuality`; a `degraded` verdict means the page didn't finish rendering, and both `report.py` and `jobs.py` then return `insufficient_evidence_result()` instead of running Gemini over a blank image. That category gets `score_status=INSUFFICIENT_EVIDENCE`, is excluded from the overall score with the exclusion recorded in `ReportSummary.excluded_categories`, and the PDF prints the capture with a disclosure box rather than as evidence about the page. This exists because a real audit did the opposite: it described a "large, centrally placed headline" in a screenshot that was 71% one flat colour with no content in the top 82%.
4. After Accessibility/SEO complete, `agents/suggestions.py`'s `enrich_with_ai_suggestions()` runs as a best-effort post-process: it asks Gemini for a suggested `<title>` (only when there's a real signal to base it on — h1s/meta description/og:title, never invented from just a domain) and, for a bounded number of missing-alt-text images, fetches the real image bytes and asks Gemini's vision model to describe them. Every failure mode here (no key, network, bad content-type, empty response) just leaves `Recommendation.ai_suggestion` unset — this pass never fails the job.
5. `report.py`'s `combine_report()` merges everything into one `StructuredAuditReport` (pure function, unit-testable without running any agent) — overall score, per-category scores, a flat cross-category `recommendations` list, and base64-encoded screenshots. The overall score is a **weighted** mean (`CATEGORY_WEIGHTS`, declared in `report.py` and printed in the report's Methodology section), not a flat average: a category that produced no score is dropped, the remaining weights renormalize, and the drop is recorded in `excluded_categories` so a four-category audit never presents itself as a five-category one. `ReportSummary.score_explanation` carries the arithmetic.
6. `jobs.py` attaches a `RunContext` — resolved URL, HTTP status, viewport, user agent, Lighthouse version/form factor/throttling, WCAG target, and `SCOPE_LIMITATIONS` — to the finished report. This is what the PDF's Methodology section renders; without it a score is an assertion rather than something a reader can reproduce.

`browser_defaults.py` centralizes the Playwright context fingerprint (desktop Chrome UA, `en-US` locale, 1280×900 viewport) shared by `scraper.py` and `screenshot.py` — Playwright's default headless identity gets outright blocked (HTTP 403) by some real sites, so both modules present the same realistic browser identity rather than the default headless one.

`lighthouse_runner.py` shells out to `npx lighthouse`, writing the report to a temp file via `--output-path` (read back and deleted after) rather than parsing stdout — `npx` can print its own noise (first-run install banners, update notices) ahead of Lighthouse's JSON, which would otherwise silently break `json.loads`. Lighthouse's own chrome-launcher only auto-detects a *separately installed* system Chrome or an explicit `CHROME_PATH` — it has no awareness of Playwright's bundled Chromium even though that's usually the only Chromium binary present on a fresh checkout. When `CHROME_PATH` isn't already set, `run_lighthouse()` resolves Playwright's `chromium.executable_path`; if that exact revision path doesn't exist (e.g. the `playwright` pip package was upgraded without re-running `playwright install chromium`), `_find_installed_chromium()` globs for any installed Chromium build under the same browsers root instead of failing outright — a bare `os.path.exists()` check on the one expected path was fragile enough to break Performance audits on real deployments. Chrome is launched with `--disable-dev-shm-usage` — containerized/serverless hosts commonly cap `/dev/shm` at 64MB, and without this flag the renderer can crash mid-load on a real page, which Lighthouse's driver reports as the misleading `CHROME_INTERSTITIAL_ERROR` ("Chrome prevented page load with an interstitial") rather than a clear crash message.

SSRF is guarded at three layers in `url_safety.py`. `scrape_website()` calls `ensure_public_url()` first, which resolves the hostname and rejects it if any resolved IP is non-public (private/loopback/link-local/cloud-metadata, IPv4 and IPv6). Every Playwright context the audit opens (scraper, screenshots) is passed to `guard_browser_context()`, which routes each request — redirects and sub-resources included — through the same check, so a public page redirecting to an internal address gets that request aborted. Server-side downloads (the alt-text suggestion pass) go through `fetch_public()`, which checks every redirect hop and caps the body. Any new code that opens a browser context or fetches a page-supplied URL must use these. Remaining gap: DNS rebinding between the check and Chromium's own lookup, since Playwright can't pin the resolved IP.

`report.py`'s `combine_report()` output also feeds `pdf_report.py`, which builds the same content as a downloadable PDF (`POST /report/pdf/full`). `build_report_context()` is a pure function from report to template context (unit-testable, and where all wording and ordering decisions live); `report_template/report.html.j2` and `report.css` are the layout; `_print_html()` prints it with Chromium. Its section order is deliberate — Cover → Executive summary + scorecard → Priority action plan → Category findings → Methodology → Appendix — so a reader who stops early still has the result and the plan, and one who wants to check the work can reach the evidence. Three rules hold throughout: nothing is printed twice (the action plan is a ranked, cross-category de-duplicated *synthesis*, not a second copy of every finding — the old trailing "Recommendations" section repeated the lot); machine identifiers never reach prose (everything user-visible goes through `labels.humanize()`, raw rule ids and selectors live in the appendix); and measured facts are visibly distinguished from model judgments via each finding's `detection`/`confidence`. The document is tagged, carries `/Lang`, an outline from the headings, real metadata (pypdf, after printing) and `Page N of M` footers from CSS `@page` margin boxes; the cover has none.

The template renders text from the audited page — findings quote real markup like `<title>` — so the print is locked down: Jinja autoescape is on, JavaScript is disabled, the browser is offline, every non-`data:` request is aborted, and a CSP meta tag repeats that. Fonts (Instrument Sans, Syne; OFL, licences alongside) and screenshots are embedded as data URIs; `_data_uri()` checks the PNG signature before embedding anything. Keep all of that if you touch the renderer. `MAX_CONCURRENT_PDFS` bounds simultaneous Chromium prints (1 on Cloud Run).

Findings that point at a visible element show where it is on the captured viewport. `screenshot.py`'s `measure_element_boxes()` records boxes (0-1 fractions of the capture) for candidate elements at capture time, keyed by the scraper's own `computeSelector`, and `report.py` keeps only boxes whose selector a finding names, as `StructuredAuditReport.element_boxes`. A degraded capture gets none — a box on a blank image would be invented evidence. The PDF (`_locate()`) and the dashboard (`ElementLocator`) crop the same capture around the same measured box; neither estimates a position.

### The "no fabrication" data model

`Recommendation` (`models/schemas.py`) is the unit everything downstream renders: `title`, `description`, `severity`, `category`, plus real evidence fields — `context` (distinguishing value: an image src, a CSS selector, a form field name), `selector` (computed CSS selector, only set when the check is element-level), `section` (nearest landmark ancestor: Header/Navigation/Footer/Main content), and `ai_suggestion` (Gemini-generated, only ever a suggestion, never asserted as fact). Every one of these is `None` rather than guessed when the real value isn't known — e.g. page-level checks like "Missing Title" have no `selector`, because there's only one `<title>` tag to point to. When extending an agent, follow this pattern rather than inventing a plausible-looking value.

It also carries provenance and planning fields, all under the same rule: `wcag_criterion` (from a fixed per-check map in `agents/accessibility.py`, so PDF and UI cite the same criterion), `rule_id` (the stable key — prefer it over `title`, which is editorial), `detection`, `confidence`, `impact`/`effort`/`timing`, `validation`, `owner`, and `evidence` (`dom_excerpt`, `accessible_name_computation`, `measured_value`, `threshold`). `CategoryResult` adds `score_status` (`scored` / `insufficient_evidence` / `not_run` — "we declined to judge" and "the agent crashed" are different claims), `score_explanation`, and `coverage` (`CategoryCoverage.checks_run` / `checks_not_covered`). That last one is what lets a clean SEO run say "no issues across the 6 on-page checks performed, 10 areas not tested" instead of the unsupportable "no SEO issues detected".

The scraper backs these fields with real DOM data: headings use `innerText` plus a whitespace collapse (`textContent` concatenates sibling text nodes with no separator, which is how two heading lines become one run-together word), and buttons carry a real `accessible_name` resolved in browser precedence order — aria-labelledby > aria-label > content > value > title — so a button named only by `aria-labelledby` is no longer reported as nameless. "Content" includes an icon's `alt`/`aria-label`/SVG `<title>` (`nameFromIcons()`), skipping icons under `aria-hidden`; `<button><img alt="Search"></button>` is named. Form fields with no label but a `title` or `placeholder` are still flagged, at low severity, with the finding naming the fallback rather than claiming an empty name. Every image, button, form field and `<h1>` also carries `hidden_from_at` (`hiddenFromAT()` in `_ELEMENT_HELPERS_SCRIPT`): not rendered, `visibility:hidden`, or under `aria-hidden="true"`/`inert` — axe-core's notion of hidden. Off-screen "visually hidden" text and `opacity:0` are deliberately *not* hidden, since screen readers read both. The Accessibility agent skips hidden elements (a screen reader never meets an inactive carousel slide) and states the skipped count in its summary rather than dropping them silently; SEO keeps counting them, because crawlers read hidden markup, and its multiple-H1 finding says how many were hidden. The Copy prompt and the title suggestion use `ScrapedPageData.exposed_h1_tags()` and visible buttons only, since they judge what a visitor reads. `hidden_from_at=None` (older payloads) is treated as exposed. This came from `eval/`: hidden elements were most of AuditPilot's over-reporting relative to axe-core. The browser-side logic has no unit test (the backend suite never launches a browser); `python eval/compare_axe.py --self-test` covers it against `eval/fixtures/known_issues.html`.

`agents/scoring.py` has the shared 0-100 scoring logic (with a per-check deduction cap so e.g. 20 missing-alt-text images can't alone zero out the whole Accessibility score) used by the rule-based agents. `score_with_explanation()` returns the score *and* a one-line derivation ("100 - [7 x button with no accessible name = -70 (capped at -30)] = 70") that lands in `CategoryResult.score_explanation` and is printed under each category — "how do seven issues become 70?" has to be answerable from the report, not from this file. A category containing an unresolved critical finding is additionally capped at `CRITICAL_FAILURE_SCORE_CAP` (50), stated in the explanation wherever it applies.

`agents/prioritization.py` maps each `rule_id` to impact, effort, and a validation method, and *derives* timing from impact + effort + confidence rather than storing it. Severity alone can't drive a plan — a high-severity issue on one obscure element and a medium issue repeated across every template need different treatment. `owner` is deliberately never inferred: it's only ever populated from caller-supplied configuration and renders as "Unassigned" otherwise.

`labels.py` is the single source of human-readable text for machine identifiers. `humanize()` exists because `.replace("_", " ").title()` produces "Cta Quality" and "Slow Lcp"; `pluralize()` because "7 issue(s) found" is unedited system output. It also owns `round_half_up()` (Python's `round`/`%.0f` round halves to *even*, so 62.5 would display as 62 in a report that prints its own arithmetic) and `round_tenth_half_up()` for one-decimal figures. The overall score is rounded to one decimal exactly once, in `report._weighted_overall()`, and the stored value, the printed total and the headline all derive from it: rounding the raw value for the explanation while the headline rounded the stored one once printed "86" above "reported as 85" and `SCORE_BANDS`/`score_band()`, the 0-39/40-69/70-89/90-100 scale printed beside every score. Every renderer goes through this module, so machine names appear only in the PDF's appendix and in the JSON.

### Findings vs. actions

These are different objects and conflating them is the main modelling trap here. A `Recommendation` is a *finding* — one problem observed on one element. An `ActionItem` (`actions.py`) is a *fix*, and one fix can close several findings across several categories: adding an `alt` attribute resolves both an Accessibility and an SEO finding with a single edit, so listing it twice misrepresents the work.

`build_action_plan()` therefore consolidates on the remedy, not the finding, via `_ACTION_BY_RULE` (rule ids → one canonical action carrying its own title, description and standard). Unmapped rules become their own action keyed by `rule_id`, so a newly added check is never silently merged into an unrelated fix. Merging always takes the *most* urgent characterization of any finding it absorbs and the *harder* effort estimate — consolidation must not quietly downgrade a problem.

Two rules the plan enforces:

- **Outcome metrics are never actions.** "Lighthouse performance score is 25/100" is a symptom of the render-blocking JavaScript beneath it; "improve the Lighthouse score" is not a task anyone can pick up. `_is_outcome_metric()` diverts these into `kpi_notes` — stated as the success measure so their absence reads as a decision, not an omission.
- **Performance work comes from measured opportunities**, not from threshold findings: Lighthouse already knows which file blocks the render and what deferring it saves, so the action names the file and the saving.

`combine_report()` attaches the plan to the report, and both the PDF and the dashboard render *that* — they cannot disagree about what the plan is. `pdf_report.py` and `lib/summary.ts`'s `actionsOf()` both fall back to deriving one when the field is absent (older payloads), since an empty plan would read as "nothing to do".

### The title trap

`Recommendation.title` is editorial and has already been reworded once. Several places used to key off it, and every one of them broke silently when it changed:

- `agents/suggestions.py` matched titles to decide which findings get an AI suggestion — the whole enrichment pass switched itself off. It now matches `rule_id`, with titles kept only as a fallback for older payloads.
- `lib/issueText.ts`'s presentation maps are keyed by the *original* machine-derived titles; lookups normalize through `legacyTitleKey()`.

**Key off `rule_id` in anything new.** Ids are the contract; titles are copy.

### Frontend structure

Three routes via react-router: `/` (`UrlInputPage`, starts a job) → `/progress` (`AuditProgressPage`, polls the job) → `/results` (`AuditResultsPage`). A direct load of `/progress` or `/results` with no job/report in router state redirects back to `/` — there is no mock/placeholder data path.

`AuditResultsPage` is a 3-column "Docs Layout," not a single scrolling page: `ResultsSidebar` (left) switches which `SectionId` is mounted — only the active section exists in the DOM at a time — and `ResultsSubNav` (right) shows jump links scoped to whatever the active section actually rendered. Section order is Executive Summary → Action list → Visual → Accessibility → SEO → Performance → Copy → Charts → Methodology; the Action list sits right after the summary deliberately, as the primary decision-making section rather than the last thing reached, and Methodology closes the set for the same reason the PDF has one.

`ExecutiveSummary` leads with three derived messages — primary risk, largest *measured* opportunity, audit confidence — before any finding detail, because the report's job is to say what the reader now knows and should do, not what the scanner found. `lib/summary.ts` computes them; it returns `null` for an opportunity with no quantified saving rather than claiming a vague one.

Two different card families render findings, chosen per category by whether repeated element-level findings are possible:
- **Accessibility and SEO** use `GroupedFindingsSection` + `FindingCard` + `FindingDrawer` — findings are grouped by title (`groupFindingsByTitle`, `lib/issueText.ts`) so e.g. 8 empty buttons render as one card with an occurrence count instead of 8 identical ones. Clicking a card opens `FindingDrawer`, a hand-rolled right-side panel (no Radix Dialog/Sheet in this repo — manual focus trap + Escape handling, see the pattern in `FindingDrawer.tsx`) with the full evidence/fix/reference.
- **Performance** uses `PerformanceSection`: a tile per Lighthouse metric rated against its published threshold, then the measured opportunities, then any threshold findings (`RecommendationList` + `IssueItem`, since each is a distinct metric that doesn't repeat per element). Thresholds live in `lib/metrics.ts` and must match `_METRICS` in `pdf_report.py`. When no metric crosses its threshold but opportunities exist, both renderers say so rather than "no issues", because the action plan still draws on those opportunities.
- The cross-category **Action list** (`PrioritizedRecommendations`) renders the backend's `action_plan` (see "Findings vs. actions") as an `ImpactEffortGrid` plus one `ActionCard` per fix. `actionsOf()` falls back to `dedupeRecommendations`/`effortFor` only for reports that predate that field.

`ActionCard` renders backend-written text verbatim. Don't route action descriptions through `IssueItem`'s local heuristics (`buildIssueCardContent`, `classifyResourceUrl`): built for terse rule messages, they once read `main.css` out of a render-blocking recommendation and captioned it "Image (nike.com/main.css)" — invented evidence of exactly the kind the backend refuses to produce. `IssueItem`'s `authored` flag exists for the same reason if it is ever reused for backend text.

Accessibility and SEO finding drawers show the element on the page (`ElementLocator`, via `pageCaptureOf()` in `lib/capture.ts`) when the report carries a box for that selector.

All finding cards are evidence-first: the real detected element/value renders in a prominent "Detected" block (quoted for real content like headings/labels/filenames, monospace for selectors/raw metrics — `looksLikeCode()`) before the explanatory why-it-matters/recommended-fix text, which is secondary. `resolveAffectedElement()`/`occurrenceElement()` (`lib/issueText.ts`) are what compute that evidence value — prefer the backend's structured `context`/`selector` fields, only falling back to parsing the description text for the few paths that don't carry one yet.

`lib/issueText.ts` is the single source of truth for presentation-only text: why-it-matters/recommended-fix/effort-tier copy, WCAG references, and fix explanations are all static maps keyed by the finite set of check/dimension titles the backend can produce (see the `*Check`/`*Dimension` enums in `models/schemas.py`) — an unrecognized title falls back to generic text rather than breaking. Those maps are keyed by the *older* machine-derived titles ("Empty Button", "Cta Quality"); the backend now sends edited labels, so every lookup normalizes through `legacyTitleKey()`. New call sites should key off `Recommendation.rule_id` instead — ids are the stable contract, titles are editorial. Where the backend supplies a value directly (`wcag_criterion`), prefer it over the local map so the two can't drift.

`types/audit.ts` is a hand-written mirror of `models/schemas.py`; there's no codegen, so backend schema changes must be reflected there manually.

### Design tokens

`index.css` defines the semantic vocabulary; `lib/score.ts` maps data to it. Full rationale in `docs/design-system.md`, but the load-bearing rule is **one hue, one job** — the system was rebuilt because a single lime was simultaneously brand, CTA, success, status and focus ring, which is what made the palette read as decoration rather than meaning.

Three independent axes, none borrowing from another:

- **Provenance** — `--measured` (teal) / `--judgment` (violet) / `--withheld` (slate). This is the product's differentiator made visible: a measurement, a model's opinion, and a refusal to judge are three different claims. `provenanceOf()` derives it from `Recommendation.detection`.
- **Severity** — `--severity-critical` … `--severity-low`. Critical and high are now distinct reds; they used to share one, flattening the scale where it matters most.
- **Score band** — four bands whose thresholds must match `labels.SCORE_BANDS` in the backend, since the PDF prints the scale.

`--primary` (lime) is brand and primary action only, never a status and never text — it is 1.4:1 on cream. Every text token clears 4.5:1 on both cream and white; re-verify before adding one. Nothing is distinguished by colour alone — provenance chips carry a word and an icon, severities carry a text badge.

Severity also has a shared structural language across every card: `severityStripeClass`/`isElevatedSeverity` give critical/high findings a coloured left accent + tinted background that medium/low don't get, so hierarchy reads at a glance rather than every card looking identical.

## Deployment

Frontend deploys to Vercel with Root Directory set to `frontend` (it's a monorepo — don't use Vercel's auto-detected multi-service "Services" preset, which will also offer to deploy the backend as a Vercel Web Service; that doesn't work, see below). `frontend/vercel.json` adds the SPA rewrite react-router needs so refreshing `/progress` or `/results` doesn't 404. `VITE_API_BASE_URL` is baked in at build time (Vite inlines env vars), so changing it requires a redeploy, not just a saved setting.

The backend cannot run as serverless functions (Vercel or otherwise) and must run as a real container: `scraper.py`/`screenshot.py` need actual Playwright/Chromium, `lighthouse_runner.py` shells out to `npx lighthouse` (Node), and `jobs.py`'s `JobManager` keeps job state in an in-memory dict scoped to one process. `backend/Dockerfile` bundles Python + Playwright's Chromium + Node/lighthouse (globally `npm install`ed so `npx` resolves it locally instead of fetching over the network on cold start) into one image. It needs `libatomic1`: recent `playwright` releases' bundled Node won't start without it on the slim base. Browsers install to `/ms-playwright` (made world-readable) and the app runs as the unprivileged `auditpilot` user, so a renderer escape doesn't land as root.

It is hosted on **Google Cloud Run**, deployed by `deploy/cloud-run.sh` (run from the repo root in Cloud Shell; it uses `gcloud run deploy --source backend`, so Cloud Build builds the Dockerfile and `backend/.gcloudignore` keeps `.env` out of the upload). Two flags there are correctness requirements, not tuning — don't drop them:

- `--max-instances 1`: job state is in one process's memory; a second instance would answer polls for jobs it never saw with 404.
- `--no-cpu-throttling`: `POST /report/jobs` returns 202 and the audit then runs as a background `asyncio` task. With Cloud Run's default request-only CPU allocation, that task gets almost no CPU once the response is sent.

Because there's only one instance, `MAX_CONCURRENT_AUDITS=1` (read in `main.py`, enforced by a semaphore in `JobManager`) queues further audits as `pending` instead of letting several sets of Chromium processes run the instance out of memory and lose every job. It scales to zero when idle; `warmUpApi()` in `frontend/src/lib/api.ts` pings `/health` when the landing page mounts so the cold start mostly happens while the visitor is still typing. `GEMINI_API_KEY` and `REPORT_SIGNING_KEY` come from Secret Manager (`gemini-api-key`, `report-signing-key`, the latter generated by the script on first run) via `--set-secrets`; `MAX_CONCURRENT_PDFS=1` is set for the same memory reason as audits; `ALLOWED_ORIGINS` is set to the Vercel origin by the script — CORS defaults to `http://localhost:5173` only otherwise.

`.github/workflows/build-backend.yml` still publishes the same image to `ghcr.io/<owner>/auditpilot-backend` (`:latest` and `:sha-<commit>`) on pushes to main; it's a leftover of the earlier Azure deployment and is not what Cloud Run runs (Cloud Run can't pull from ghcr.io directly).
