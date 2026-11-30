"""Three ways to draw the same document. Tuning packs use the first two; held-out may use all."""

from dataclasses import dataclass
from typing import Literal

import pymupdf

LAYOUTS = ("ledger", "grid", "form")
TUNING_LAYOUTS = LAYOUTS[:2]
FOOTER = "SYNTHETIC TEST DOCUMENT - invented data, not a real record"
WIDTH, HEIGHT, LEFT, RIGHT, BOTTOM = 595.0, 842.0, 56.0, 539.0, 790.0
BLACK, GREY, NAVY, WHITE = (0.0, 0.0, 0.0), (0.45, 0.45, 0.45), (0.12, 0.25, 0.4), (1.0, 1.0, 1.0)
Colour = tuple[float, float, float]


@dataclass(frozen=True)
class Row:
    """A labelled value; `field` names the answer-key field it is evidence for."""

    label: str
    value: str
    field: str | None = None
    swahili: str | None = None
    struck: bool = False


@dataclass(frozen=True)
class Table:
    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    fields: tuple[tuple[int, int, str], ...] = ()  # (row, column, answer-key field)


@dataclass(frozen=True)
class Note:
    text: str


@dataclass(frozen=True)
class Section:
    heading: str
    blocks: tuple[Row | Table | Note, ...]


class _Canvas:
    def __init__(self, layout: str, issuer: str, title: str) -> None:
        self.layout, self.issuer, self.title = layout, issuer, title
        self.doc = pymupdf.open()
        self.evidence: dict[str, tuple[int, str]] = {}
        self.new_page()

    def new_page(self) -> None:
        self.page = self.doc.new_page(width=WIDTH, height=HEIGHT)
        if self.layout == "grid":
            self.page.draw_rect(pymupdf.Rect(0, 0, WIDTH, 72), color=None, fill=NAVY)
            self.write(LEFT, 34, self.title.upper(), size=16, bold=True, colour=WHITE)
            self.write(LEFT, 56, self.issuer, size=9, colour=WHITE)
            self.y = 104.0
        elif self.layout == "form":
            self.page.draw_rect(pymupdf.Rect(36, 36, WIDTH - 36, HEIGHT - 36), color=GREY)
            self.write(0, 70, self.title.upper(), size=14, bold=True, anchor="centre")
            self.write(0, 86, f"Issued by {self.issuer}", size=8, colour=GREY, anchor="centre")
            self.y = 120.0
        else:
            self.write(LEFT, 60, self.issuer, size=14, bold=True)
            self.write(LEFT, 78, self.title, size=11)
            self.page.draw_line(pymupdf.Point(LEFT, 86), pymupdf.Point(RIGHT, 86), color=BLACK)
            self.y = 110.0

    def write(
        self,
        x: float,
        y: float,
        text: str,
        *,
        size: float = 10,
        bold: bool = False,
        colour: Colour = BLACK,
        anchor: Literal["left", "right", "centre"] = "left",
        field: str | None = None,
        struck: bool = False,
    ) -> None:
        font = "hebo" if bold else "helv"
        width = pymupdf.get_text_length(text, fontname=font, fontsize=size)
        left = {"left": x, "right": x - width, "centre": (WIDTH - width) / 2}[anchor]
        self.page.insert_text((left, y), text, fontname=font, fontsize=size, color=colour)
        if struck:
            self.page.draw_line(pymupdf.Point(left, y - 3.5), pymupdf.Point(left + width, y - 3.5))
        if field:
            self.evidence[field] = (len(self.doc), text)

    def need(self, height: float) -> None:
        if self.y + height > BOTTOM:
            self.new_page()

    def section(self, section: Section, *, first: bool) -> None:
        if self.layout == "form" and not first:
            self.new_page()  # the held-out layout spreads sections over pages
        self.need(60)
        self.write(LEFT, self.y, section.heading, size=11, bold=True)
        self.y += 20
        for block in section.blocks:
            if isinstance(block, Row):
                self.row(block)
            elif isinstance(block, Table):
                self.table(block)
            else:
                self.need(44)
                box = pymupdf.Rect(LEFT, self.y - 10, RIGHT, self.y + 30)
                self.page.insert_textbox(box, block.text, fontname="helv", fontsize=9)
                self.y += 44
        self.y += 14

    def row(self, row: Row) -> None:
        self.need(36)
        if self.layout == "ledger":
            text = f"{row.label}: {row.value}"
            self.write(LEFT, self.y, text, field=row.field, struck=row.struck)
            self.y += 17
        elif self.layout == "grid":
            label = f"{row.swahili} / {row.label}" if row.swahili else row.label
            box = pymupdf.Rect(LEFT - 4, self.y - 13, RIGHT, self.y + 6)
            self.page.draw_rect(box, color=GREY, width=0.5)
            self.write(LEFT, self.y, label, size=9)
            self.write(300, self.y, row.value, field=row.field, struck=row.struck)
            self.y += 19
        else:
            self.write(LEFT, self.y, row.label.upper(), size=7, colour=GREY)
            self.page.draw_rect(pymupdf.Rect(LEFT - 4, self.y + 4, RIGHT, self.y + 23), color=GREY)
            self.write(LEFT, self.y + 18, row.value, size=11, field=row.field, struck=row.struck)
            self.y += 36

    def table(self, table: Table) -> None:
        step = (RIGHT - LEFT - 150) / (len(table.headers) - 1)
        edges = [LEFT] + [LEFT + 150 + step * column for column in range(1, len(table.headers))]
        fields = {(row, column): name for row, column, name in table.fields}
        for index, cells in enumerate([table.headers, *table.rows]):
            self.need(20)
            box = pymupdf.Rect(LEFT - 4, self.y - 12, RIGHT + 4, self.y + 5)
            if self.layout == "grid":
                self.page.draw_rect(box, color=GREY, width=0.5)
            elif self.layout == "form" and index % 2 == 0:
                self.page.draw_rect(box, color=None, fill=(0.92, 0.92, 0.92))
            for column, cell in enumerate(cells):
                anchor: Literal["left", "right"] = "right" if column else "left"
                name = fields.get((index - 1, column))
                self.write(edges[column], self.y, cell, bold=index == 0, anchor=anchor, field=name)
            if self.layout == "ledger" and index == 0:
                line_y = self.y + 4
                self.page.draw_line(pymupdf.Point(LEFT, line_y), pymupdf.Point(RIGHT, line_y))
            self.y += 17
        self.y += 8

    def finish(self) -> bytes:
        total = len(self.doc)
        for number in range(1, total + 1):
            self.page = self.doc[number - 1]
            self.write(LEFT, 815, f"{FOOTER} | Page {number} of {total}", size=7, colour=GREY)
        self.doc.set_metadata(
            {"title": self.title, "producer": "synthetic", "creator": "synthetic"}
        )
        return bytes(self.doc.tobytes(garbage=4, deflate=True, no_new_id=True))


def render(
    layout: str, issuer: str, title: str, sections: tuple[Section, ...]
) -> tuple[bytes, dict[str, tuple[int, str]]]:
    """Draw the sections; return the PDF and, per field, the page and the exact text drawn."""
    canvas = _Canvas(layout, issuer, title)
    for index, section in enumerate(sections):
        canvas.section(section, first=index == 0)
    return canvas.finish(), canvas.evidence
