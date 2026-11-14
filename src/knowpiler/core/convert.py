"""
Defensive evidence-to-text conversion (slice 0e).

Rules:
  - Text formats are read directly. MarkItDown adds nothing to plain text, and
    reading the exact bytes keeps the evidence trail simple.
  - Binary formats go through MarkItDown's `convert_local()` only, never the
    generic `convert()`, which accepts remote URIs.
  - Every file is isolated: any failure becomes one ConversionResult with
    ok=False, never an exception, so one bad file cannot stop a run.
  - A scanned PDF makes MarkItDown return an empty string without raising, so
    near-empty output from a binary format counts as a failed conversion.
  - An unsupported type is "skipped", which is not the same as "failed".

This module also owns the one list of convertible extensions; status.py
imports it so the two cannot drift. MarkItDown is imported lazily so importing
this module (and therefore `status`) stays cheap.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

MIN_EXTRACTED_CHARS = 50  # applies to MarkItDown output only (see scanned PDFs)

PASSTHROUGH_EXTENSIONS = frozenset({"", ".md", ".txt", ".rst", ".adoc", ".org"})  # "" = bare README
MARKITDOWN_EXTENSIONS = frozenset({".pdf", ".docx", ".pptx"})
CONVERTIBLE_EXTENSIONS = PASSTHROUGH_EXTENSIONS | MARKITDOWN_EXTENSIONS


@dataclass
class ConversionResult:
    path: Path
    ok: bool
    text: Optional[str] = None
    error: Optional[str] = None
    skipped: bool = False          # intentionally not attempted (unsupported type)
    method: Optional[str] = None   # "passthrough" or "markitdown"


def _read_text(path: Path) -> ConversionResult:
    try:
        # utf-8-sig strips the BOM that Windows editors add
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as e:
        return ConversionResult(
            path, ok=False, method="passthrough",
            error=f"not valid UTF-8 ({e.reason} at byte {e.start})",
        )
    except OSError as e:
        return ConversionResult(path, ok=False, method="passthrough", error=f"{type(e).__name__}: {e}")
    if not text.strip():
        return ConversionResult(path, ok=False, method="passthrough", error="file is empty")
    return ConversionResult(path, ok=True, text=text, method="passthrough")


def _convert_with_markitdown(path: Path, converter: Optional[Any]) -> ConversionResult:
    try:
        if converter is None:
            from markitdown import MarkItDown  # lazy: heavy import

            converter = MarkItDown()
        text = converter.convert_local(str(path)).text_content or ""
    except Exception as e:  # one bad file is one recorded failure, not a dead run
        return ConversionResult(path, ok=False, method="markitdown", error=f"{type(e).__name__}: {e}")
    if len(text.strip()) < MIN_EXTRACTED_CHARS:
        return ConversionResult(
            path, ok=False, method="markitdown",
            error="no extractable text (scanned or empty document)",
        )
    return ConversionResult(path, ok=True, text=text, method="markitdown")


def convert_file(path: Path, converter: Optional[Any] = None) -> ConversionResult:
    """Convert one evidence file to text. Never raises."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in PASSTHROUGH_EXTENSIONS:
        return _read_text(path)
    if suffix in MARKITDOWN_EXTENSIONS:
        return _convert_with_markitdown(path, converter)
    return ConversionResult(path, ok=False, skipped=True, error=f"unsupported type '{suffix}'")
