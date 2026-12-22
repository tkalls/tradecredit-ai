"""DocumentParser with PyMuPDF for PDFs; JSON, CSV and plain text are read as one page."""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

import pymupdf

from app.domain.documents import ParsedDocument, StoredFile, UnreadableDocument

_PARSER = f"pymupdf-{pymupdf.VersionBind}"
# PyMuPDF doesn't support threads, and the worker parses while the API draws pages.
_ONE_AT_A_TIME = threading.RLock()
# PyMuPDF only partly ships type hints, hence the two no-untyped-call ignores below.


class PyMuPDFParser:
    def parse(self, file: StoredFile) -> ParsedDocument:
        if file.name.lower().endswith(".pdf"):
            pages = _pdf_pages(file)
        else:
            try:
                pages = (file.data.decode("utf-8"),)
            except UnicodeDecodeError as error:
                raise UnreadableDocument(f"{file.name}: not UTF-8") from error
        return ParsedDocument(name=file.name, pages=pages, parser=_PARSER)


@contextmanager
def open_pdf(file: StoredFile) -> Iterator[pymupdf.Document]:
    """The open PDF, for one thread at a time. Raises UnreadableDocument if it won't open."""
    with _ONE_AT_A_TIME:
        try:
            document = pymupdf.open(stream=file.data, filetype="pdf")
        except Exception as error:  # PyMuPDF raises several types for a broken file
            raise UnreadableDocument(f"{file.name}: {error}") from error
        with document:
            if document.needs_pass:
                raise UnreadableDocument(f"{file.name}: encrypted")
            yield document


def _pdf_pages(file: StoredFile) -> tuple[str, ...]:
    with open_pdf(file) as document:
        pages = tuple(str(document[number].get_text()) for number in range(document.page_count))
    if not any(text.strip() for text in pages):
        raise UnreadableDocument(f"{file.name}: no text layer; scanned?")
    return pages
