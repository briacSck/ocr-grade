"""Assemble the final interleaved manuscript + transcript PDF.

For each exam page, the deliverable interleaves the **original scan** (unmasked —
the grader works locally and needs to see the handwriting) with a generated
**transcript page** rendered from the cleaned markdown. The output is named by
the real student ID (local-only, no hashing) and kept under a 95 MB ceiling so
it uploads cleanly to Gradescope.

Markdown is rendered to HTML with markdown-it-py and laid out to PDF with
`fitz.Story` (PyMuPDF) — self-contained, no native libraries (WeasyPrint, which
the original plan named, needs GTK/Pango/cairo natives that aren't installable
on Windows). The same PyMuPDF handles the original scans and the interleave;
pikepdf does the compression pass.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

import fitz  # PyMuPDF
import pikepdf
from markdown_it import MarkdownIt
from pydantic import BaseModel

from .ingestion import ExamFile

MAX_OUTPUT_BYTES = 95 * 1024 * 1024
# Scan render fallbacks, largest first: None = embed the original page losslessly,
# then progressively lower DPI to fit under MAX_OUTPUT_BYTES. Uniform-length output
# (one file per student) means we never split into parts, so shrinking is the only
# lever left when a scan is huge.
_DPI_FALLBACKS: tuple[int | None, ...] = (None, 150, 110, 90)
# Font-size multipliers tried, largest first, to fit one page's transcript onto a
# single sheet. Every scan page maps to exactly one transcript page so the output
# has a fixed, batch-uniform page count (Gradescope aligns questions by page).
_TRANSCRIPT_SCALES: tuple[float, ...] = (1.0, 0.85, 0.7, 0.6, 0.5)
# A Berkeley-style student ID is a 6-10 digit run; used to pick the SID out of
# the sidecar's identity strings (which also include names).
SID_RE = re.compile(r"\d{6,10}")

_md = MarkdownIt()


def _css(scale: float = 1.0) -> str:
    return f"""
body {{ font-family: sans-serif; color: #111; }}
.hdr {{ font-size: {9 * scale:.1f}pt; color: #555; border-bottom: 1px solid #999;
       padding-bottom: 4px; margin-bottom: 12px; }}
.prompt {{ font-size: {10 * scale:.1f}pt; color: #333; background: #f2f2f2;
          padding: 6px 8px; margin-bottom: 12px; }}
.answer {{ font-size: {12 * scale:.1f}pt; line-height: 1.4; }}
"""


class PageTranscript(BaseModel):
    """One page's split transcript (output of `postprocess.split_prompt_and_answer`)."""

    page_number: int  # 1-based; indexes into the original PDF
    prompt: str | None = None
    answer: str = ""


def _safe(name: str) -> str:
    """Make a filename component: whitespace -> '_', drop other unsafe chars."""
    name = re.sub(r"\s+", "_", name.strip())
    return re.sub(r"[^A-Za-z0-9._-]", "", name)


def _resolve_student_id(explicit: str | None, sidecars: list[Path] | None) -> str:
    """Pick the student ID: explicit arg, else the SID-shaped sidecar string."""
    if explicit:
        return explicit
    strings: list[str] = []
    for sidecar in sidecars or []:
        try:
            data = json.loads(Path(sidecar).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        strings.extend(data.get("identity_strings", []))
    for s in strings:
        match = SID_RE.search(s)
        if match:
            return match.group(0)
    return strings[0] if strings else "unknown"


def _transcript_html(course: str, exam_name: str, t: PageTranscript) -> str:
    header = f"{course} — {exam_name} · Page {t.page_number}"
    prompt_html = f'<div class="prompt">{_md.render(t.prompt)}</div>' if t.prompt else ""
    answer_html = f'<div class="answer">{_md.render(t.answer)}</div>'
    return f'<div class="hdr">{header}</div>{prompt_html}{answer_html}'


def _fits_one_page(html: str, css: str, where: fitz.Rect) -> bool:
    """True if the whole story fits a single page at this CSS scale."""
    story = fitz.Story(html=html, user_css=css)
    more, _ = story.place(where)
    return not more


def _render_transcript_page(out_doc: fitz.Document, html: str) -> None:
    """Append exactly ONE transcript page to ``out_doc``, shrinking to fit.

    Tries progressively smaller font scales until the content fits a single page;
    at the smallest scale the first page is drawn regardless (content that still
    overflows is clipped). Emitting exactly one page per call is what keeps every
    student's assembled PDF a fixed, batch-uniform length.
    """
    rect = fitz.paper_rect("letter")
    where = rect + (36, 36, -36, -36)

    chosen = _TRANSCRIPT_SCALES[-1]
    for scale in _TRANSCRIPT_SCALES:
        if _fits_one_page(html, _css(scale), where):
            chosen = scale
            break

    story = fitz.Story(html=html, user_css=_css(chosen))
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    dev = writer.begin_page(rect)
    story.place(where)  # lay out (and draw) only the first page
    story.draw(dev)
    writer.end_page()
    writer.close()
    with fitz.open("pdf", buf.getvalue()) as tmp:
        out_doc.insert_pdf(tmp)


def _blank_letter_page(out_doc: fitz.Document) -> None:
    """Append a blank letter-size page (used to pad short exams to batch length)."""
    rect = fitz.paper_rect("letter")
    out_doc.new_page(width=rect.width, height=rect.height)


def _assemble(
    exam: ExamFile,
    transcripts: list[PageTranscript],
    course: str,
    exam_name: str,
    *,
    scan_dpi: int | None,
    scan_rotation: int = 0,
    target_pages: int | None = None,
) -> bytes:
    """Build the interleaved PDF bytes (original scan page, then transcript page).

    Every physical scan page yields exactly two output pages: the scan followed by
    one transcript page (a header-only page when that page has no transcript, e.g.
    OCR failed), so structure never shifts between students. ``target_pages`` is the
    batch-wide maximum exam length; shorter exams are padded with blank page pairs
    up to it so every student's PDF has an identical page count and question N lands
    on the same page for everyone (Gradescope aligns its template by page position).

    ``scan_rotation`` is the clockwise rotation the pipeline applied to normalize
    the page to upright; it is folded into the embedded scan's ``/Rotate`` so the
    grader sees the manuscript right-side up next to the transcript.
    """
    by_page = {t.page_number: t for t in transcripts}
    out = fitz.open()
    with fitz.open(exam.path) as src:
        n = len(src)
        target = target_pages if target_pages is not None else n
        for idx in range(n):
            page_src = src[idx]
            if scan_rotation:
                page_src.set_rotation((page_src.rotation + scan_rotation) % 360)
            if scan_dpi is None:
                out.insert_pdf(src, from_page=idx, to_page=idx)
            else:
                pix = page_src.get_pixmap(dpi=scan_dpi)
                page = out.new_page(width=pix.width, height=pix.height)
                page.insert_image(page.rect, stream=pix.tobytes("jpg"))
            transcript = by_page.get(idx + 1) or PageTranscript(page_number=idx + 1, answer="")
            _render_transcript_page(out, _transcript_html(course, exam_name, transcript))
        # Pad short exams up to the batch length with blank (scan, transcript) pairs.
        for _ in range(max(0, target - n)):
            _blank_letter_page(out)
            _blank_letter_page(out)
    out.set_metadata({})
    data: bytes = out.tobytes()
    out.close()
    return data


def _compress(data: bytes) -> bytes:
    """Recompress streams/objects with pikepdf."""
    with pikepdf.open(io.BytesIO(data)) as pdf:
        buf = io.BytesIO()
        pdf.save(
            buf,
            compress_streams=True,
            recompress_flate=True,
            object_stream_mode=pikepdf.ObjectStreamMode.generate,
        )
        return buf.getvalue()


def build_interleaved(
    exam: ExamFile,
    transcripts: list[PageTranscript],
    out_path: str | Path,
    *,
    student_id: str | None = None,
    identity_sidecars: list[Path] | None = None,
    exam_name: str | None = None,
    course: str | None = None,
    scan_rotation: int = 0,
    target_pages: int | None = None,
    max_bytes: int = MAX_OUTPUT_BYTES,
) -> list[Path]:
    """Write the interleaved manuscript+transcript PDF for one exam.

    ``out_path`` is the output directory; the filename is
    ``{course}_{exam}_{student_id}.pdf``. ``target_pages`` is the batch-wide maximum
    exam length used to pad this exam to a uniform page count (see ``_assemble``);
    when ``None`` the exam keeps its own length. Always returns a single path.

    Size guard: always one file (splitting would break the uniform page count).
    Try lossless scans, then progressively lower DPI (``_DPI_FALLBACKS``) until the
    pikepdf-compressed result fits ``max_bytes``; if even the lowest DPI is over,
    write it anyway (the caller flags the oversize in the run report).
    """
    out_dir = Path(out_path)
    out_dir.mkdir(parents=True, exist_ok=True)

    course = course or exam.course or "UNKNOWN"
    exam_name = exam_name or exam.path.stem
    resolved_id = _resolve_student_id(student_id, identity_sidecars)
    base = _safe(f"{course}_{exam_name}_{resolved_id}")
    target = out_dir / f"{base}.pdf"

    data = b""
    for scan_dpi in _DPI_FALLBACKS:
        data = _compress(
            _assemble(
                exam,
                transcripts,
                course,
                exam_name,
                scan_dpi=scan_dpi,
                scan_rotation=scan_rotation,
                target_pages=target_pages,
            )
        )
        if len(data) <= max_bytes:
            break

    target.write_bytes(data)
    return [target]
