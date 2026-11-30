"""DocumentParser with PyMuPDF for PDFs; JSON, CSV and plain text are read as one page."""

import pymupdf

from app.domain.documents import ParsedDocument, StoredFile, UnreadableDocument

_PARSER = f"pymupdf-{pymupdf.VersionBind}"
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


def _pdf_pages(file: StoredFile) -> tuple[str, ...]:
    try:
        document = pymupdf.open(stream=file.data, filetype="pdf")  # type: ignore[no-untyped-call]
    except Exception as error:  # PyMuPDF raises several types for a broken file
        raise UnreadableDocument(f"{file.name}: {error}") from error
    with document:
        if document.needs_pass:
            raise UnreadableDocument(f"{file.name}: encrypted")
        pages = tuple(
            str(document[number].get_text())  # type: ignore[no-untyped-call]
            for number in range(document.page_count)
        )
    if not any(text.strip() for text in pages):
        raise UnreadableDocument(f"{file.name}: no text layer; scanned?")
    return pages
