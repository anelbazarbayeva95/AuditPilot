# AuditPilot vs axe-core

Generated 2026-12-08T04:14:57+00:00 with axe-core 4.14.1. 23 of 30 sites loaded.

| AuditPilot check | axe-core rule(s) | Both flag | AuditPilot only | axe only | Neither | Site agreement | Cohen's κ | Elements (AuditPilot / axe) |
|---|---|---|---|---|---|---|---|---|
| `missing_alt_text` | `image-alt` | 0 | 0 | 0 | 23 | 100% | n/a | 0 / 0 |
| `empty_button` | `button-name`, `input-button-name`, `aria-command-name` | 2 | 1 | 0 | 20 | 96% | 0.78 | 3 / 3 |
| `missing_label` | `label`, `select-name` | 0 | 3 | 0 | 20 | 87% | 0.00 | 3 / 0 |
| `missing_page_title` | `document-title` | 0 | 0 | 0 | 23 | 100% | n/a | 0 / 0 |

`multiple_h1` (no axe-core equivalent): flagged on 0 of 23 sites.

AuditPilot skipped 1117 elements hidden from assistive technology across the loaded sites (not checked, and stated in each report's summary).

## Where AuditPilot flagged more elements than axe

Elements AuditPilot flagged on those sites, by whether the element was exposed to assistive technology (rendered and not under `aria-hidden="true"`). axe-core skips hidden elements. "Unknown" means the finding carries no selector to check.

| AuditPilot check | Hidden | Exposed | Unknown |
|---|---|---|---|
| `missing_alt_text` | 0 | 0 | 0 |
| `empty_button` | 0 | 1 | 0 |
| `missing_label` | 0 | 3 | 0 |
| `missing_page_title` | 0 | 0 | 0 |

## Sites that did not load

- https://www.nyc.gov/: HTTP 403
- https://www.columbia.edu/: HTTP 403
- https://www.redcross.org/: HTTP 403
- https://www.khanacademy.org/: Error: Page.eval_on_selector_all: Execution context was destroyed, most likely because of a navigation
- https://www.si.edu/: HTTP 403
- https://www.metmuseum.org/: HTTP 429
- https://www.w3.org/: HTTP 403
