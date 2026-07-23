"""Tests for the interleaved manuscript+transcript assembler (no network)."""

from __future__ import annotations

import json
from pathlib import Path

import fitz
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from ocr_grade.ingestion import discover
from ocr_grade.pdf_assembler import PageTranscript, _safe, build_interleaved


@pytest.fixture
def exam(tmp_path: Path):
    src = tmp_path / "scans"
    src.mkdir()
    c = canvas.Canvas(str(src / "PE101.pdf"), pagesize=letter)
    c.drawString(72, 720, "Scanned page one")
    c.showPage()
    c.drawString(72, 720, "Scanned page two")
    c.showPage()
    c.save()
    return discover(src)[0]


def _transcripts() -> list[PageTranscript]:
    return [
        PageTranscript(page_number=1, prompt="# Question 1", answer="Answer one."),
        PageTranscript(page_number=2, prompt=None, answer="Answer two."),
    ]


def test_golden_interleaved_text(exam, tmp_path: Path, snapshot) -> None:
    out = build_interleaved(exam, _transcripts(), tmp_path / "out", student_id="30412345")

    assert len(out) == 1
    assert out[0].name == "PE101_PE101_30412345.pdf"
    with fitz.open(out[0]) as doc:
        assert doc.page_count == 4  # 2 scans interleaved with 2 transcripts
        text = "\n--PAGE--\n".join(page.get_text() for page in doc)
    snapshot.assert_match(text, "interleaved.txt")


def test_student_id_from_sidecar(exam, tmp_path: Path) -> None:
    sidecar = tmp_path / "page.identity.json"
    sidecar.write_text(json.dumps({"identity_strings": ["Jane Doe", "3041234"]}))

    out = build_interleaved(exam, _transcripts(), tmp_path / "out", identity_sidecars=[sidecar])

    assert out[0].name == "PE101_PE101_3041234.pdf"


def test_size_guard_stays_single_file(exam, tmp_path: Path) -> None:
    # Even with an impossibly small ceiling the output is never split (splitting
    # would break the batch-uniform page count); it downsamples and stays one file.
    out = build_interleaved(
        exam, _transcripts(), tmp_path / "out", student_id="30412345", max_bytes=2000
    )

    assert [p.name for p in out] == ["PE101_PE101_30412345.pdf"]
    with fitz.open(out[0]) as doc:
        assert doc.page_count == 4  # structure preserved: 2 scans + 2 transcripts


def test_transcript_forced_to_single_page(exam, tmp_path: Path) -> None:
    # A page with far more text than fits at full size must still render as exactly
    # one transcript page, so the total page count stays deterministic.
    verbose = [
        PageTranscript(page_number=1, answer="Lorem ipsum dolor sit amet. " * 400),
        PageTranscript(page_number=2, answer="Short."),
    ]
    out = build_interleaved(exam, verbose, tmp_path / "out", student_id="30412345")

    with fitz.open(out[0]) as doc:
        assert doc.page_count == 4  # 2 scans + 2 transcripts (1 each), never spills


def test_pads_short_exam_to_target_length(exam, tmp_path: Path) -> None:
    # exam has 2 physical pages (-> 4 interleaved pages); target of 4 exam-pages
    # pads it up to 8 output pages with blank (scan, transcript) pairs.
    out = build_interleaved(
        exam, _transcripts(), tmp_path / "out", student_id="30412345", target_pages=4
    )

    with fitz.open(out[0]) as doc:
        assert doc.page_count == 8


def test_filename_sanitize() -> None:
    assert _safe("PE 101_mid term_30412345") == "PE_101_mid_term_30412345"
    assert " " not in _safe("a/b c:d")
