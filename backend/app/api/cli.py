"""Submit a synthetic pack folder from the terminal: uv run python -m app.api.cli submit <folder>

The CLI is its own process, so nothing else can see its in-memory stores: it submits the pack
through the same service as POST /applications, cooks it with one worker until the rail is empty,
then prints where the application ended up and how it got there.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from app import main as kitchen
from app.domain.documents import BadFileCount, BadFileName, FileTooLarge, StoredFile
from app.services.applications import get_application, submit_application
from app.services.pipeline import RetryPolicy
from app.workers.loop import Worker

# The pack's answer key: the extractor must never read it, or the eval scores itself.
ANSWER_KEYS = frozenset({"expected.json", "case.json"})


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
    args = parser.parse_args(argv)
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
