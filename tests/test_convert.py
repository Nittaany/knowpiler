"""Slice 0e tests: passthrough vs MarkItDown, scanned-document guard, single extension list."""
from pathlib import Path
from types import SimpleNamespace

from knowpiler.core import convert
from knowpiler.core.manifest import ROLES


class FakeConverter:
    """Stands in for MarkItDown: returns canned text or raises."""

    def __init__(self, text=None, exc=None):
        self.text, self.exc, self.calls = text, exc, []

    def convert_local(self, path):
        self.calls.append(path)
        if self.exc:
            raise self.exc
        return SimpleNamespace(text_content=self.text)


def test_text_files_are_read_directly_and_bom_is_stripped(tmp_path: Path) -> None:
    f = tmp_path / "README.md"
    f.write_bytes("\ufeff# Title\nbody".encode("utf-8"))
    r = convert.convert_file(f)
    assert r.ok and r.method == "passthrough"
    assert r.text == "# Title\nbody"


def test_short_but_real_text_file_is_accepted(tmp_path: Path) -> None:
    f = tmp_path / "notes.txt"
    f.write_text("# Hi", encoding="utf-8")  # far under MIN_EXTRACTED_CHARS, still real content
    assert convert.convert_file(f).ok


def test_invalid_utf8_is_one_recorded_failure_not_a_crash(tmp_path: Path) -> None:
    f = tmp_path / "bad.md"
    f.write_bytes(b"hello \xff\xfe world")
    r = convert.convert_file(f)
    assert not r.ok and not r.skipped
    assert "UTF-8" in r.error


def test_empty_and_whitespace_files_fail_and_missing_file_does_not_raise(tmp_path: Path) -> None:
    empty = tmp_path / "empty.md"
    empty.write_text("  \n\t", encoding="utf-8")
    assert convert.convert_file(empty).error == "file is empty"

    r = convert.convert_file(tmp_path / "ghost.md")
    assert not r.ok and "FileNotFoundError" in r.error


def test_markitdown_success_uses_the_converter_and_keeps_text(tmp_path: Path) -> None:
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF")
    fake = FakeConverter(text="x" * 200)
    r = convert.convert_file(pdf, converter=fake)
    assert r.ok and r.method == "markitdown" and r.text == "x" * 200
    assert fake.calls == [str(pdf)]


def test_scanned_or_near_empty_pdf_is_a_failed_conversion(tmp_path: Path) -> None:
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF")
    for text in ("", None, "\n\f ", "short"):
        r = convert.convert_file(pdf, converter=FakeConverter(text=text))
        assert not r.ok and r.text is None
        assert "no extractable text" in r.error


def test_converter_exception_becomes_a_recorded_failure(tmp_path: Path) -> None:
    docx = tmp_path / "broken.docx"
    docx.write_bytes(b"not a zip")
    r = convert.convert_file(docx, converter=FakeConverter(exc=RuntimeError("corrupt")))
    assert not r.ok and r.error == "RuntimeError: corrupt"


def test_unsupported_type_is_skipped_not_failed_and_converter_is_not_called(tmp_path: Path) -> None:
    png = tmp_path / "arch.png"
    png.write_bytes(b"\x89PNG")
    fake = FakeConverter(text="x" * 200)
    r = convert.convert_file(png, converter=fake)
    assert r.skipped and not r.ok
    assert fake.calls == []


def test_extension_list_matches_the_old_status_stand_in() -> None:
    assert convert.CONVERTIBLE_EXTENSIONS == {
        "", ".md", ".txt", ".rst", ".adoc", ".org", ".pdf", ".docx", ".pptx",
    }


def test_every_role_except_diagram_only_accepts_convertible_types() -> None:
    """Guards drift: a role must not accept a type that normalize cannot convert."""
    for role, spec in ROLES.items():
        if role in ("diagram", "other"):
            continue
        accepted = set(spec.extensions) | ({""} if spec.allow_bare_readme else set())
        assert accepted <= convert.CONVERTIBLE_EXTENSIONS, role
