# Archived: hand-written checks vs axe-core (8 December 2026)

The comparison that led to replacing AuditPilot's five hand-written accessibility checks with axe-core. See the "History" section of `eval/README.md`.

- `summary.md` and `results.json`: the run on 23 of 30 sites from `eval/sites.txt`, with axe-core 4.14.1.
- `compare_axe.py`: the script that produced them. Kept for the record; it imports the old `AccessibilityAgent` and its check enum, which no longer exist, so it doesn't run against the current backend.
