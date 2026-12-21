# Fixed synthetic conversion baseline v1

These small documents were generated for the 2026-10-18 .5/.6 comparison. They contain only synthetic text, a two-column table with one merged heading, a 4x4 PNG, and a one-page English PDF. `corrupt.docx` is deliberately invalid.

Provenance: `.local-runs/project-remediation-install-20261018/run-001/quality/fixtures`, successful `new-scoped/RESULTS.json` and `new-pdf-observable/RESULTS.json`; comparison `QUALITY-COMPARISON.json`. The baseline is an observed output, not an assertion that every baseline behavior is ideal. The baseline preserves HWPX image-repair holds and XLSX unverified display placement.

`baseline.json` pins the input bytes and observed Markdown, assets and quality dimensions. No broad whitespace normalization is applied. `quality_contract.py` additionally checks independently specified text sequence, exact row/cell relationships, merged heading span, image reference existence and evidence limits. Tests intentionally damage each dimension; status labels alone cannot hide a damaged result.

Run cheap negative/control checks through `python3 -B scripts/test_product.py --python-only --pattern test_quality_contracts.py`. Run actual local-engine conversion through `python3 -B scripts/verify_quality.py --output <absolute-repo>/src/.local-runs/<new-quality-group>/run-001`. This requires the already pinned runtime, and PDF requires the existing RSS monitor to be observable. It does not download engines or disable protections.

A mismatch blocks the baseline gate and requires reviewing the actual change; baseline regeneration is never automatic. An intended improvement may require a separately reviewed baseline update. Equality and these small source expectations do not establish full visual/semantic quality. OCR, long PDF resume, formula preservation, and general document links are outside this four-input set. Queue tests use mocked converter output to validate orchestration and receipt preservation, not parser quality.
