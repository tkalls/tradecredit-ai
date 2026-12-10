"""Submit a synthetic pack folder from the terminal: uv run python -m app.api.cli submit <folder>

The CLI is its own process, so nothing else can see its in-memory stores: it submits the pack
through the same service as POST /applications, cooks it with one worker until the rail is empty,
then prints where the application ended up and how it got there.

`export-recipe <folder>` writes the extraction recipe (schema, instructions, page layout) as plain
files, so a program in another language can send the model exactly the same request.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from app import main as kitchen
from app.adapters.anthropic_llm import render_documents
from app.domain.documents import (
    BadFileCount,
    BadFileName,
    FileTooLarge,
    ParsedDocument,
    StoredFile,
)
from app.domain.extraction import SCHEMA_VERSION, ExtractedApplication
from app.services.applications import get_application, submit_application
from app.services.extract import INSTRUCTIONS
from app.services.pipeline import RetryPolicy
from app.workers.loop import Worker

# The pack's answer key: the extractor must never read it, or the eval scores itself.
ANSWER_KEYS = frozenset({"expected.json", "case.json"})

# Made-up pages: another program's renderer must turn them into exactly the text in the recipe.
RENDER_EXAMPLE = (
    ParsedDocument(name="invoice.pdf", pages=("Invoice total: USD 1,000.00",), parser="example"),
    ParsedDocument(
        name="bank_statement.pdf",
        pages=("May 2026 37,507.14", "June 2026 41,002.00"),
        parser="example",
    ),
)


def _json(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def recipe_files() -> dict[str, str]:
    """The extraction recipe as file name -> text: what the model is sent, in plain files."""
    documents = [{"name": d.name, "pages": list(d.pages)} for d in RENDER_EXAMPLE]
    return {
        "schema.json": _json(ExtractedApplication.model_json_schema()),
        "instructions.txt": INSTRUCTIONS,
        "recipe.json": _json(
            {"schema_name": ExtractedApplication.__name__, "schema_version": SCHEMA_VERSION}
        ),
        "render-example.json": _json(
            {"documents": documents, "rendered": render_documents(RENDER_EXAMPLE)}
        ),
    }


def export_recipe(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in recipe_files().items():
        (folder / name).write_text(text, encoding="utf-8")


def read_pack(folder: Path) -> list[StoredFile]:
    """Every file in the folder except the answer key, sorted by name."""
    return [
        StoredFile(name=path.name, data=path.read_bytes())
        for path in sorted(folder.iterdir())
        if path.is_file() and path.name not in ANSWER_KEYS
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.api.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit", help="submit a pack folder and cook it")
    submit.add_argument("folder", type=Path)
    export = commands.add_parser("export-recipe", help="write the extraction recipe files")
    export.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    if args.command == "export-recipe":
        export_recipe(args.folder)
        print(f"wrote {len(recipe_files())} files to {args.folder}")
        return 0
    if not args.folder.is_dir():
        parser.error(f"{args.folder} is not a folder")

    try:
        submitted = submit_application(
            kitchen.uow, kitchen.queue, kitchen.storage, read_pack(args.folder)
        )
    except (BadFileCount, BadFileName, FileTooLarge) as error:
        print(f"refused: {error}", file=sys.stderr)
        return 2

    worker = Worker(kitchen.queue, kitchen.uow, kitchen.steps, RetryPolicy())
    while worker.run_once():
        pass
    application = get_application(kitchen.uow, submitted.application_id)
    print(f"{application.id} {application.state}")
    for entry in application.history:
        print(f"  {entry.from_state} -> {entry.to_state}  {entry.actor}: {entry.reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
