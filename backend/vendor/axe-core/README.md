# axe-core 4.14.1 (vendored, unmodified)

`axe.min.js` is the accessibility engine the Accessibility agent runs inside
the audited page (see `backend/axe_runner.py`). It is copied byte-for-byte from
the npm package, so the backend needs no Node install to find it and every
environment runs the same engine version.

- Package: `axe-core@4.14.1`, https://registry.npmjs.org/axe-core/-/axe-core-4.14.1.tgz
- Tarball integrity (as recorded by npm):
  `sha512-FHfa+lmNjQZfJz1q8wKqIDwC6DExcHt/pkjNQb09a3NPjCKg2rhu5qb2S4r76ASyFNNtuFooJpZe37OgudVGtQ==`
- `axe.min.js` SHA-256: `29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c` (also `AXE_SHA256` in `axe_runner.py`,
  checked by `tests/test_axe_runner.py`)
- Copyright (c) 2015-2026 Deque Systems, Inc.
- Licence: Mozilla Public License 2.0 (`LICENSE`); bundled third-party
  notices in `LICENSE-3RD-PARTY.txt`.

To upgrade: `npm pack axe-core@<version>`, check the tarball's integrity
against the registry, replace these three files, and update `AXE_VERSION` and
`AXE_SHA256` in `axe_runner.py` and this README.
