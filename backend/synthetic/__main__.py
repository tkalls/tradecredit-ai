"""Run with python -m synthetic --seed 7 --count 20 --fault-rate 0.3 --out PATH.

PDF packs: python -m synthetic pdf --seed 7 --count 15 --out PATH [--held-out].
Dataset v3: python -m synthetic v3 --out PATH (a new folder; the seeds are fixed).
Its two big files aren't in Git: python -m synthetic v3 --book-only --out ../data/synthetic/v3
"""

import argparse
import sys
from pathlib import Path

from synthetic import generate
from synthetic.pdf_packs import generate_pdf_packs
from synthetic.v3.dataset import write_book, write_dataset


def pdf_main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="synthetic pdf", description=generate_pdf_packs.__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--held-out", action="store_true", help="allow the held-out layout")
    args = parser.parse_args(argv)
    try:
        generate_pdf_packs(
            seed=args.seed, count=args.count, out=args.out, held_out_layouts=args.held_out
        )
    except (ValueError, OSError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")


def v3_main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="synthetic v3", description="Write dataset v3.")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--book-only", action="store_true", help="only applications.jsonl and outcomes.jsonl"
    )
    args = parser.parse_args(argv)
    try:
        (write_book if args.book_only else write_dataset)(args.out)
    except OSError as error:
        parser.exit(2, f"{parser.prog}: {error}\n")


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["v3"]:
        v3_main(argv[1:])
        return
    if argv[:1] == ["pdf"]:
        pdf_main(argv[1:])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--fault-rate", type=float, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        generate(seed=args.seed, count=args.count, fault_rate=args.fault_rate, out=args.out)
    except (ValueError, OSError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
