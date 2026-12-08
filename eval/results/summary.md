# AuditPilot vs axe-core

Generated 2026-12-07T18:59:33+00:00 with axe-core 4.14.1. 21 of 30 sites loaded.

| AuditPilot check | axe-core rule(s) | Both flag | AuditPilot only | axe only | Neither | Site agreement | Cohen's κ | Elements (AuditPilot / axe) |
|---|---|---|---|---|---|---|---|---|
| `missing_alt_text` | `image-alt` | 0 | 2 | 0 | 19 | 90% | 0.00 | 11 / 0 |
| `empty_button` | `button-name`, `input-button-name`, `aria-command-name` | 2 | 4 | 0 | 15 | 81% | 0.42 | 12 / 3 |
| `missing_label` | `label`, `select-name` | 0 | 4 | 0 | 17 | 81% | 0.00 | 6 / 0 |
| `missing_page_title` | `document-title` | 0 | 0 | 0 | 21 | 100% | n/a | 0 / 0 |

`multiple_h1` (no axe-core equivalent): flagged on 1 of 21 sites.

## Where AuditPilot flagged more elements than axe

Elements AuditPilot flagged on those sites, by whether the element was exposed to assistive technology (rendered and not under `aria-hidden="true"`). axe-core skips hidden elements. "Unknown" means the finding carries no selector to check (form-label findings don't).

| AuditPilot check | Hidden | Exposed | Unknown |
|---|---|---|---|
| `missing_alt_text` | 11 | 0 | 0 |
| `empty_button` | 8 | 3 | 0 |
| `missing_label` | 0 | 0 | 6 |
| `missing_page_title` | 0 | 0 | 0 |

## Sites that did not load

- https://www.nasa.gov/: HTTP 429
- https://www.nyc.gov/: HTTP 403
- https://www.columbia.edu/: HTTP 403
- https://www.redcross.org/: HTTP 403
- https://www.khanacademy.org/: Error: Page.eval_on_selector_all: Execution context was destroyed, most likely because of a navigation
- https://www.si.edu/: HTTP 403
- https://www.metmuseum.org/: HTTP 429
- https://www.w3.org/: HTTP 403
- https://www.gnu.org/: TimeoutError: Page.goto: Timeout 30000ms exceeded.
