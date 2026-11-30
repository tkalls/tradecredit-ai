"""PyMuPDFParser: text per page from PDFs, one page from text files, a clear refusal otherwise."""

import pymupdf
import pytest

from app.adapters.pymupdf_parser import PyMuPDFParser
from app.domain.documents import StoredFile, UnreadableDocument


def make_pdf(*pages: str) -> bytes:
    document = pymupdf.open()  # type: ignore[no-untyped-call]
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_text((72, 72), text)
    data: bytes = document.tobytes()  # type: ignore[no-untyped-call]
    document.close()  # type: ignore[no-untyped-call]
    return data


def test_pdf_text_comes_back_page_by_page() -> None:
    file = StoredFile(name="invoice.pdf", data=make_pdf("Total: TZS 12,500,000.00", "Page two"))

    parsed = PyMuPDFParser().parse(file)

    assert len(parsed.pages) == 2, "one entry per page"
    assert "TZS 12,500,000.00" in parsed.pages[0], "page 1 text is on page 1"
    assert "Page two" in parsed.pages[1], "page 2 text is on page 2"
    assert parsed.parser.startswith("pymupdf-"), "the parser version is recorded"


def test_csv_is_read_as_one_page() -> None:
    file = StoredFile(name="bank_statement.csv", data=b"date,amount\n2025-01-01,100.00\n")

    parsed = PyMuPDFParser().parse(file)

    assert parsed.pages == ("date,amount\n2025-01-01,100.00\n",), "text files are one page"


def test_a_text_file_that_is_not_utf8_is_unreadable() -> None:
    with pytest.raises(UnreadableDocument):
        PyMuPDFParser().parse(StoredFile(name="notes.txt", data=b"\xff\xfe\x00bad"))


def test_a_corrupt_pdf_is_unreadable() -> None:
    with pytest.raises(UnreadableDocument):
        PyMuPDFParser().parse(StoredFile(name="broken.pdf", data=b"not a pdf at all"))


def test_a_pdf_with_no_text_is_unreadable() -> None:
    with pytest.raises(UnreadableDocument, match="no text"):
        PyMuPDFParser().parse(StoredFile(name="scan.pdf", data=make_pdf("", "")))


def test_an_encrypted_pdf_is_unreadable() -> None:
    document = pymupdf.open()  # type: ignore[no-untyped-call]
    document.new_page().insert_text((72, 72), "secret")
    data: bytes = document.tobytes(  # type: ignore[no-untyped-call]
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="o", user_pw="u"
    )

    with pytest.raises(UnreadableDocument, match="encrypted"):
        PyMuPDFParser().parse(StoredFile(name="locked.pdf", data=data))
