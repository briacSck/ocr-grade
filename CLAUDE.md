# ocr-grade — Claude context

> Written by Claude Fable 5 (2026-07-07). See `FABLE_OVERVIEW.md` / `FABLE_GAPS.md`.

- **The user of this tool is non-technical** (a teacher). Every change to setup, README, or the web UI must survive the "my parent could do this" test. Keep the step-by-step voice; don't compress it into developer shorthand.
- **Privacy is the product.** The invariant: full pages leave the machine ONLY after masking; the sole pre-redaction egress is the header crop sent once to Mistral to locate/read identity (see `redaction.py` module docstring — it IS the spec). Any change to redaction must keep the `HeaderOCR` protocol seam stubbable so tests never need network/credentials.
- Redaction mechanics: configured header box → mask; header-only OCR pass catches identity leaking outside the box → extends mask; orientation auto-detected by OCRing both top-band candidates (default band fraction 0.18).
- Toolchain: `uv` (not pip/poetry), pytest + mypy + ruff + pre-commit; CI on GitHub. Run all three before calling anything done — this repo's hygiene standard is the highest on this machine; match it.
- Local files `20 Anonomized Exams.pdf`, `scans/`, `out/`, `exams.zip` are real (test) exam data — never commit, never upload, never use as example content in docs.
- Known owed work: Windows-native README path, local header-OCR option to make the privacy headline literally true, Mistral retention verification (FABLE_GAPS #1-3).
