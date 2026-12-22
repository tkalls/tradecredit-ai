"""Where on the page a field or a warning came from, for the desk to open and highlight."""

import re
from collections.abc import Iterable

from app.api.schemas import BoxOut, PlaceOut
from app.domain.documents import BadFileName, ParsedDocument, StoredFile
from app.domain.evidence import FieldCheck, find_quote
from app.domain.extraction import Evidence
from app.domain.ports import FileStorage, PageRenderer

_MONTH = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?"
    r"|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(\d{4})\b",
    re.IGNORECASE,
)
_AMOUNTS_ONLY = re.compile(r"(?:[\W\d_]|\b[A-Z]{3}\b)*")
_ROW_CHARS = 200


class Pack:
    """One application's documents, for the length of one request."""

    def __init__(
        self,
        application_id: str,
        storage: FileStorage,
        renderer: PageRenderer,
        documents: Iterable[ParsedDocument],
    ) -> None:
        self._id = application_id
        self._storage = storage
        self._renderer = renderer
        self._files: dict[str, StoredFile | None] = {}
        self._texts = {
            (document.name, number): text
            for document in documents
            for number, text in enumerate(document.pages, start=1)
        }

    def place(self, check: FieldCheck, evidence: Evidence | None) -> PlaceOut | None:
        """The model's quote on the page the check settled on, or the lines the check points at."""
        if evidence is not None:
            document, page, quote = evidence.document, check.page or evidence.page, evidence.quote
        elif check.document is not None and check.page is not None and check.span is not None:
            document, page = check.document, check.page
            quote = _whole_lines(self._texts.get((document, page), ""), check.span)
        else:
            return None
        file = self._file(document)
        boxes = self._renderer.boxes(file, page, quote) if file else ()
        return PlaceOut(
            document=document,
            page=page,
            quote=quote,
            boxes=[BoxOut.model_validate(box, from_attributes=True) for box in boxes],
        )

    def month(self, place: PlaceOut | None) -> str | None:
        """The month printed on this amount's row ("May 2026"): only amounts may come between."""
        if place is None:
            return None
        text = self._texts.get((place.document, place.page), "")
        span = find_quote(text, place.quote)
        if span is None:
            return None
        row = text[max(0, span[0] - _ROW_CHARS) : span[1]]
        months = list(_MONTH.finditer(row))
        if not months or not _AMOUNTS_ONLY.fullmatch(row, months[-1].end()):
            return None
        return f"{months[-1][1][:3].capitalize()} {months[-1][2]}"

    def _file(self, document: str) -> StoredFile | None:
        if document not in self._files:
            try:
                self._files[document] = self._storage.get(self._id, document)
            except (FileNotFoundError, BadFileName):  # the model can name a file that isn't there
                self._files[document] = None
        return self._files[document]


def _whole_lines(text: str, span: tuple[int, int]) -> str:
    start = text.rfind("\n", 0, span[0]) + 1
    end = text.find("\n", span[1])
    return " ".join(text[start : end if end >= 0 else None].split())
