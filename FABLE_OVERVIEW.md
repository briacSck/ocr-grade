# ocr-grade (Exam Transcriber) — Overview

> Written by Claude Fable 5, 2026-07-07, as a heritage analysis before model transition. Companions: `FABLE_GAPS.md`, `CLAUDE.md`.

## What it is

A finished, polished tool for teachers: turn scanned handwritten exam PDFs into typed transcripts displayed **side-by-side with the original scan**, with each student's name/ID **auto-redacted (blacked out) before pages are sent to OCR**. Runs as a local web app in the browser (basic-auth via `.env` credentials). OCR by the Mistral API. The end user is explicitly non-technical (the README walks through Terminal, uv, and API-key setup step by step) — a real person grading real exams, not a developer.

## Architecture

Python package managed with `uv` (`src/ocr_grade/`): `cli.py` / `web/` (two entry points) → `pipeline.py` orchestrates `ingestion.py` (PDF → page images) → `preprocess.py` → `redaction.py` → Mistral OCR (`ocr/`) → `postprocess.py` → `pdf_assembler.py` (side-by-side output) + `reporting.py`. Engineering hygiene is the best of all the user's projects: pytest, mypy, ruff, pre-commit, GitHub CI, Docker, secret-scanning scripts, MAINTAINERS.md, data-policy doc.

**The redaction design (the clever core, `redaction.py`):** a configured header bounding box is blacked out; a *cheap header-only OCR pass* (behind a stubbable `HeaderOCR` protocol seam) catches identity text leaking outside the box and extends the mask; orientation is auto-detected by OCRing both top-band candidates. Privacy contract as implemented: **only the cropped header region is ever sent to Mistral pre-redaction (once, to read/locate the identity); the full page goes out only after masking.** Names/IDs are kept in a local private file solely to name output files.

## State

Complete and recently polished (last commit 2026-06-20 "Update README for PC compatibility", clean tree, 21 commits). Real data present locally: `20 Anonomized Exams.pdf` (48MB), `scans/`, `out/`, `exams.zip`. Likely built for a specific teacher (possibly family/friend) — the README's macOS-first voice (`Cmd+Space`, `open -e`, `.command` launcher) says the primary deployment target is a Mac.
