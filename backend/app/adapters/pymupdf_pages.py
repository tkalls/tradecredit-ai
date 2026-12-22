"""PageRenderer with PyMuPDF: a page as a PNG, and where a quote is printed on it."""

from functools import lru_cache
from itertools import groupby

import pymupdf

from app.adapters.pymupdf_parser import open_pdf
from app.domain.documents import MAX_FILES, StoredFile, UnreadableDocument
from app.domain.evidence import find_quotes
from app.domain.ports import Box, PageNotFound

LONGEST_SIDE = 2000  # pixels: sharp on a laptop, and a poster-sized page costs no more than A4
MAX_PLACES = 10  # a quote like "0.00" can be printed hundreds of times

type _Word = tuple[str, tuple[int, int], Box]  # its text, its (block, line), where it is


class PyMuPDFPages:
    def image(self, file: StoredFile, page: int) -> bytes:
        try:
            with open_pdf(file) as document:
                sheet = _sheet(document, page)
                scale = LONGEST_SIDE / max(sheet.rect.width, sheet.rect.height)
                picture = sheet.get_pixmap(matrix=pymupdf.Matrix(scale, scale))
                return bytes(picture.tobytes("png"))
        except UnreadableDocument as error:
            raise PageNotFound(file.name) from error

    def boxes(self, file: StoredFile, page: int, quote: str) -> tuple[Box, ...]:
        try:
            words = _words(file, page)
        except (PageNotFound, UnreadableDocument):
            return ()
        starts = [0]
        for word, _, _ in words:
            starts.append(starts[-1] + len(word) + 1)
        text = " ".join(word for word, _, _ in words)
        boxes = []
        for start, end in find_quotes(text, quote)[:MAX_PLACES]:
            quoted = [
                word
                for word, first, following in zip(words, starts, starts[1:], strict=False)
                if first < end and start < following - 1
            ]
            for _, line in groupby(quoted, key=lambda word: word[1]):
                boxes.append(_around([box for _, _, box in line]))
        return tuple(boxes)


def _sheet(document: pymupdf.Document, page: int) -> pymupdf.Page:
    if not 1 <= page <= document.page_count:
        raise PageNotFound(f"page {page} of {document.page_count}")
    return document[page - 1]


# One screen asks about some 25 quotes on the same few pages, so keep the last pack's words.
@lru_cache(maxsize=MAX_FILES)
def _words(file: StoredFile, page: int) -> tuple[_Word, ...]:
    with open_pdf(file) as document:
        sheet = _sheet(document, page)
        width, height = sheet.rect.width, sheet.rect.height
        words = []
        for x0, y0, x1, y1, text, block, line, _ in sheet.get_text("words"):
            # Words are placed on the page as it was before it was turned; the picture is after.
            shown = pymupdf.Rect(x0, y0, x1, y1) * sheet.rotation_matrix
            box = Box(shown.x0 / width, shown.y0 / height, shown.x1 / width, shown.y1 / height)
            words.append((text, (block, line), box))
        return tuple(words)


def _around(boxes: list[Box]) -> Box:
    """The box around these, cut to the visible page."""
    return Box(
        max(0.0, min(box.x0 for box in boxes)),
        max(0.0, min(box.y0 for box in boxes)),
        min(1.0, max(box.x1 for box in boxes)),
        min(1.0, max(box.y1 for box in boxes)),
    )
