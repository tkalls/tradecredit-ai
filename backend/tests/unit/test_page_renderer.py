"""PageRenderer: a sharp picture of bounded size, and boxes that sit on the quote's own words."""

import json
import threading
from collections.abc import Callable
from pathlib import Path

import pymupdf
import pytest

from app.adapters.pymupdf_pages import LONGEST_SIDE, MAX_PLACES, PyMuPDFPages
from app.adapters.pymupdf_parser import PyMuPDFParser, open_pdf
from app.domain.documents import StoredFile
from app.domain.evidence import find_quotes
from app.domain.ports import Box, PageNotFound
from tests.unit.desk import PACK

PAGES = PyMuPDFPages()


def pdf(draw: Callable[[pymupdf.Page], object], width: float = 595, height: float = 842) -> bytes:
    with pymupdf.open() as document:
        draw(document.new_page(width=width, height=height))
        return bytes(document.tobytes())


def file(data: bytes, name: str = "form.pdf") -> StoredFile:
    return StoredFile(name, data)


def words_inside(source: StoredFile, page: int, box: Box) -> list[str]:
    """The words a reader sees inside the box: those whose middle it covers."""
    with pymupdf.open(stream=source.data, filetype="pdf") as document:
        sheet = document[page - 1]
        inside = []
        for word in sheet.get_text("words"):
            shown = pymupdf.Rect(word[:4]) * sheet.rotation_matrix
            x = (shown.x0 + shown.x1) / 2 / sheet.rect.width
            y = (shown.y0 + shown.y1) / 2 / sheet.rect.height
            if box.x0 <= x <= box.x1 and box.y0 <= y <= box.y1:
                inside.append(word[4])
        return inside


def found(source: StoredFile, quote: str) -> list[list[str]]:
    return [words_inside(source, 1, box) for box in PAGES.boxes(source, 1, quote)]


@pytest.mark.parametrize(("width", "height"), [(595, 842), (14_400, 14_400), (80, 200), (3_000, 3)])
def test_a_page_is_a_png_with_the_same_longest_side(width: float, height: float) -> None:
    png = PAGES.image(file(pdf(lambda page: page.insert_text((1, 2), "Total"), width, height)), 1)

    picture = pymupdf.Pixmap(png)
    assert png.startswith(b"\x89PNG"), "a PNG"
    assert max(picture.width, picture.height) == LONGEST_SIDE, "sharp, and never larger"


def test_each_page_is_its_own_picture() -> None:
    with pymupdf.open() as document:
        for text in ("Page one", "Page two"):
            document.new_page().insert_text((72, 72), text)
        two = file(document.tobytes())

    assert PAGES.image(two, 1) != PAGES.image(two, 2)
    for missing in (0, -1, 3, 10**30):
        with pytest.raises(PageNotFound):
            PAGES.image(two, missing)
        assert PAGES.boxes(two, missing, "Page one") == ()


@pytest.mark.parametrize(
    "source",
    [
        StoredFile("statement.csv", b"May 2026,100.00"),
        StoredFile("broken.pdf", b"not a pdf at all"),
    ],
    ids=["a text file", "a corrupt PDF"],
)
def test_a_file_without_pages_has_no_picture_and_no_boxes(source: StoredFile) -> None:
    with pytest.raises(PageNotFound):
        PAGES.image(source, 1)
    assert PAGES.boxes(source, 1, "100.00") == ()


def form(page: pymupdf.Page) -> None:
    page.insert_text((56, 100), "Applicant: Zyvq Imports Ltd (synthetic)")
    page.insert_text((56, 130), "Registration number")
    page.insert_text((300, 130), "SYN-REG-5521")
    page.insert_text((56, 160), "Purpose: spare parts for")
    page.insert_text((56, 175), "irrigation pumps")
    page.insert_text((56, 200), "Total: TZS 22,300.00")
    page.insert_text((56, 230), "Signed for Zyvq Imports Ltd")


@pytest.mark.parametrize(
    ("quote", "boxed"),
    [
        ("Total: TZS 22,300.00", [["Total:", "TZS", "22,300.00"]]),
        ("Total:\n  TZS   22,300.00", [["Total:", "TZS", "22,300.00"]]),
        ("Registration number: SYN-REG-5521", [["Registration", "number"], ["SYN-REG-5521"]]),
        ("parts for irrigation pumps", [["parts", "for"], ["irrigation", "pumps"]]),
        ("Zyvq Imports Ltd", [["Zyvq", "Imports", "Ltd"], ["Zyvq", "Imports", "Ltd"]]),
        ("300.00", [["22,300.00"]]),
        ("TZS 22,300", [["TZS", "22,300.00"]]),
        ("30", []),
        ("Total: USD 22,300.00", []),
        ("", []),
    ],
    ids=[
        "as printed",
        "other whitespace",
        "label and value apart, colon added",
        "over two lines",
        "printed twice",
        "part of a word, after a comma",
        "part of a word, before a point",
        "digits inside a number",
        "not on the page",
        "nothing",
    ],
)
def test_boxes_sit_on_the_quotes_words(quote: str, boxed: list[list[str]]) -> None:
    source = file(pdf(form))

    assert found(source, quote) == boxed
    text = PyMuPDFParser().parse(source).pages[0]
    assert bool(find_quotes(text, quote)) == bool(boxed), "found exactly when the check finds it"


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
def test_boxes_follow_a_turned_and_cropped_page(turn: int) -> None:
    def draw(page: pymupdf.Page) -> None:
        page.insert_text((200, 300), "Total: TZS 22,300.00")
        page.set_cropbox(pymupdf.Rect(100, 200, 500, 700))
        page.set_rotation(turn)

    source = file(pdf(draw))
    (box,) = PAGES.boxes(source, 1, "Total: TZS 22,300.00")

    picture = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.Pixmap(PAGES.image(source, 1)))
    dark = [
        (x / picture.width, y / picture.height)
        for y in range(0, picture.height, 4)
        for x in range(0, picture.width, 4)
        if picture.pixel(x, y)[0] < 128
    ]
    assert dark, "the text was drawn"
    assert all(box.x0 <= x <= box.x1 and box.y0 <= y <= box.y1 for x, y in dark), (
        "every dark pixel of the only text on the page is inside its box"
    )
    assert (box.x1 - box.x0) * (box.y1 - box.y0) < 0.1, "and the box is a line, not the page"


def test_a_box_stays_on_the_visible_page() -> None:
    def draw(page: pymupdf.Page) -> None:
        page.insert_text((10, 20), "Hidden total 5")
        page.insert_text((200, 204), "Total half cut off")
        page.set_cropbox(pymupdf.Rect(100, 200, 500, 700))

    source = file(pdf(draw))

    assert PAGES.boxes(source, 1, "Hidden total 5") == (), "nothing to show"
    (box,) = PAGES.boxes(source, 1, "Total half cut off")
    assert box.y0 == 0.0 and 0 < box.y1 < 0.05, "cut where the page is cut"


def test_a_word_printed_all_over_the_page_gets_a_few_boxes() -> None:
    def draw(page: pymupdf.Page) -> None:
        for line in range(50):
            page.insert_text((56, 30 + 15 * line), "0.00")

    assert len(PAGES.boxes(file(pdf(draw)), 1, "0.00")) == MAX_PLACES


def test_the_worker_and_the_api_never_use_pymupdf_at_once() -> None:
    source = file(pdf(form))
    drawing = threading.Thread(target=PAGES.image, args=(source, 1))

    with open_pdf(source):
        drawing.start()
        drawing.join(timeout=0.3)
        assert drawing.is_alive(), "the picture waits while another thread has a PDF open"
    drawing.join(timeout=5)

    assert not drawing.is_alive(), "and is drawn once it's closed"


def test_every_quote_in_the_tuning_packs_answer_keys_has_its_box() -> None:
    boxed = 0
    for key in sorted(PACK.parent.glob("*/expected.json")):
        fields = json.loads(key.read_text(encoding="utf-8"))["fields"]
        for value in fields.values():
            for entry in value if isinstance(value, list) else [value]:
                if "quote" not in entry:
                    continue
                source = StoredFile(
                    entry["document"], Path(key.parent / entry["document"]).read_bytes()
                )
                boxes = PAGES.boxes(source, entry["page"], entry["quote"])
                inside = [words_inside(source, entry["page"], box) for box in boxes]
                assert entry["quote"].split() in (sum(inside, []), *inside), (
                    f"{key.parent.name}: {entry['quote']!r} got {inside}"
                )
                boxed += 1
    assert boxed == 313, "every field these 15 packs state"
