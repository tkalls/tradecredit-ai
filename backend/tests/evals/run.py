"""Run extract_application over a split of synthetic packs and write one JSONL row per field.

    uv run python -m tests.evals.run --split tuning --runs 3 --out runs/ --provider local

It prints the provider and fingerprint first, and the command that renders the report last.
The held-out split runs once, after the fingerprint is frozen, and only with --held-out-ok.

Rows follow brief 07: pack, split, case, run, field, group, outcome, verdict, routed,
confidence, fingerprint, input_tokens, output_tokens, cache_read_tokens, latency_ms and
parse_wall_ms, plus document, expected and got for report.py's failure list. A (pack, run)
whose extraction failed (an LLM error, a timeout, an answer that didn't fit the schema) is one
row with field "(all)", outcome "error" and the exception in `got`; it has no verdict, route
or tokens.

With --save-records, each (pack, run) also writes `<out>/<jsonl stem>/<pack>-run<N>.json`: the
extraction, every field's check and evidence, the parsed page text and the answer key, so
view.py can show a person the quote on the page beside the value. An error run writes the error.
"""

import argparse
import dataclasses
import json
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import anthropic

from app.adapters.anthropic_llm import AnthropicLLM, render_documents
from app.adapters.fake_llm import FAKE_USAGE, FakeLLM
from app.adapters.local_llm import LocalLLM, usage_recipe
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.config import Settings
from app.domain.application import ApplicationState
from app.domain.documents import ParsedDocument, StoredFile
from app.domain.errors import PermanentError
from app.domain.evidence import FieldCheck, Verdict, check_field
from app.domain.extraction import ExtractedApplication
from app.domain.ports import DocumentParser, LLMOutputInvalid, LLMProvider
from app.services.extract import INSTRUCTIONS, PASSING, Checker, extract_application, fingerprint
from tests.evals.answer_key import to_extracted
from tests.evals.grade import grade_pack

DATA = Path(__file__).parents[3] / "data" / "synthetic" / "g3"
# What a borrower uploads. expected.json and case.json are the answer key: never parsed.
DOCUMENTS = (
    "application_form.pdf",
    "bank_statement.pdf",
    "financial_summary.pdf",
    "proforma_invoice.pdf",
    "registration.pdf",
)
PROVIDERS = ("local", "anthropic", "fake")
LOCAL_TIMEOUT_S = 30 * 60  # the M4 needs 5-10 minutes a pack under load
MAX_OUTPUT_TOKENS = 16000
# The model failing becomes an error row; any other exception is our bug and stops the run.
MODEL_FAILURES = (
    LLMOutputInvalid,
    PermanentError,
    ConnectionError,
    TimeoutError,
    anthropic.APIError,
)

Row = dict[str, Any]


@dataclass(frozen=True)
class Pack:
    name: str
    case: str
    path: Path

    def answer_key(self) -> dict[str, Any]:
        """The `fields` of expected.json: for grading and the fake model, never the parser."""
        key = json.loads((self.path / "expected.json").read_text(encoding="utf-8"))
        fields: dict[str, Any] = key["fields"]
        return fields


type LLMFor = Callable[[Pack], LLMProvider]


def load_packs(split: str, names: Sequence[str] = (), limit: int | None = None) -> list[Pack]:
    """The split's packs in name order, only `names` if given, then the first `limit`."""
    folders = sorted(path for path in (DATA / split).iterdir() if path.is_dir())
    unknown = set(names) - {folder.name for folder in folders}
    if unknown:
        raise ValueError(f"no such pack in {split}: {', '.join(sorted(unknown))}")
    packs = [
        Pack(folder.name, json.loads((folder / "case.json").read_text("utf-8"))["case"], folder)
        for folder in folders
        if not names or folder.name in names
    ]
    return packs[:limit]


def parse_pack(pack: Pack, parser: DocumentParser) -> tuple[list[ParsedDocument], float]:
    """The five documents parsed, and how long that took in milliseconds."""
    started = time.perf_counter()
    documents = [
        parser.parse(StoredFile(name, (pack.path / name).read_bytes())) for name in DOCUMENTS
    ]
    return documents, (time.perf_counter() - started) * 1000


def field_entry(fields: Mapping[str, Any], field: str) -> Any:
    """A grade's field ("monthly_inflows[2]") looked up in a dumped extraction or answer key."""
    name, _, index = field.partition("[")
    value = fields.get(name)
    if not index:
        return value
    position = int(index.removesuffix("]"))
    return value[position] if isinstance(value, list) and position < len(value) else None


def _flagged_text(check: FieldCheck, documents: Sequence[ParsedDocument]) -> Row | None:
    """A check about the pack, not a field, points at the page text it flagged."""
    if check.document is None or check.page is None or check.span is None:
        return None
    pages = {document.name: document.pages for document in documents}[check.document]
    start, end = check.span
    quote = pages[check.page - 1][start:end]
    return {"document": check.document, "page": check.page, "quote": quote}


def _confidence(extracted: Mapping[str, Any], field: str) -> float | None:
    entry = field_entry(extracted, field)
    return entry["confidence"] if isinstance(entry, dict) else None


def _save(records: Path | None, pack: Pack, run: int, record: Row) -> None:
    if records is not None:
        records.mkdir(parents=True, exist_ok=True)
        path = records / f"{pack.name}-run{run}.json"
        path.write_text(json.dumps(record, indent=1), encoding="utf-8")


def run_one(
    pack: Pack,
    run: int,
    split: str,
    parsed: tuple[list[ParsedDocument], float],
    llm: LLMProvider,
    check: Checker,
    planned: str,
    records: Path | None = None,
) -> list[Row]:
    """Extract, check and grade one (pack, run): one row per graded field, or one error row.

    With `records`, it also saves what view.py needs to show that run to a person.
    """
    documents, parse_ms = parsed
    base: Row = {"pack": pack.name, "split": split, "case": pack.case, "run": run}
    try:
        record = extract_application(f"{pack.name}-run{run}", documents, llm, check)
    except MODEL_FAILURES as error:
        failure = f"{type(error).__name__}: {error}"
        _save(records, pack, run, {**base, "fingerprint": planned, "error": failure})
        failed = dict.fromkeys(("group", "verdict", "routed", "confidence", "document"))
        tokens = dict.fromkeys(("input_tokens", "output_tokens", "cache_read_tokens"))
        return [
            {
                **base,
                **failed,
                **tokens,
                "field": "(all)",
                "outcome": "error",
                "fingerprint": planned,
                "latency_ms": None,
                "parse_wall_ms": parse_ms,
                "expected": None,
                "got": failure[:300],
            }
        ]

    verdicts = {done.field: done.verdict for done in record.checks}
    passed = all(done.verdict in PASSING for done in record.checks)
    routed = ApplicationState.SCORING if passed else ApplicationState.NEEDS_REVIEW_EXTRACTION
    extracted = record.result.model_dump(mode="json")
    usage = record.usage
    checks = [
        {
            "field": done.field,
            "verdict": done.verdict.value,
            "span": done.span,
            "page": done.page,
            "evidence": (field_entry(extracted, done.field) or {}).get("evidence")
            or _flagged_text(done, documents),
        }
        for done in record.checks
    ]
    saved = {
        **base,
        "fingerprint": record.fingerprint,
        "extracted": extracted,
        "checks": checks,
        "pages": {document.name: list(document.pages) for document in documents},
        "answer_key": pack.answer_key(),
    }
    _save(records, pack, run, saved)
    return [
        {
            **base,
            "field": grade.field,
            "group": grade.group,
            "outcome": grade.outcome.value,
            # A field the model left out (a dropped month) was never checked: nothing to point at.
            "verdict": verdicts.get(grade.field, Verdict.ABSENT).value,
            "routed": routed.value,
            "confidence": _confidence(extracted, grade.field),
            "fingerprint": record.fingerprint,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_tokens": usage.cache_read_tokens,
            "latency_ms": usage.latency_ms,
            "parse_wall_ms": parse_ms,
            "document": grade.document,
            "expected": grade.expected,
            "got": grade.got,
        }
        for grade in grade_pack(extracted, pack.answer_key())
    ]


def _summary(rows: list[Row]) -> str:
    first = rows[0]
    head = f"{first['pack']} run {first['run']}:"
    if first["outcome"] == "error":
        return f"{head} error, {first['got']}"
    correct = sum(row["outcome"] == "correct" for row in rows)
    seconds = first["latency_ms"] / 1000
    return f"{head} {correct}/{len(rows)} correct, routed {first['routed']}, {seconds:.0f} s"


def run_eval(
    packs: Sequence[Pack],
    *,
    split: str,
    runs: int,
    out: Path,
    llm_for: LLMFor,
    planned: str,
    parser: DocumentParser | None = None,
    check: Checker = check_field,
    parallel: int = 1,
    log: Callable[[str], None] = print,
    records: Path | None = None,
) -> int:
    """Run every pack `runs` times, appending each (pack, run)'s rows to `out` as it finishes.

    With `records`, each (pack, run) also saves its record there for view.py.
    Returns the number of rows written. Parsing happens here, on one thread, because PyMuPDF
    is not thread-safe; only the model calls run `parallel` at a time.
    """
    parser = parser or PyMuPDFParser()
    parsed = {pack.name: parse_pack(pack, parser) for pack in packs}
    pool = ThreadPoolExecutor(max_workers=parallel)
    written = 0
    try:
        with out.open("a", encoding="utf-8") as sink:
            futures = [
                pool.submit(
                    run_one,
                    pack,
                    run,
                    split,
                    parsed[pack.name],
                    llm_for(pack),
                    check,
                    planned,
                    records,
                )
                for run in range(1, runs + 1)
                for pack in packs
            ]
            for future in as_completed(futures):
                rows = future.result()
                sink.writelines(json.dumps(row) + "\n" for row in rows)
                sink.flush()
                written += len(rows)
                log(_summary(rows))
                if rows[0]["fingerprint"] != planned:
                    log(f"  warning: fingerprint {rows[0]['fingerprint']}, not {planned}")
    finally:
        # On a crash or Ctrl-C, drop the queued packs; calls already sent finish on their own.
        pool.shutdown(wait=False, cancel_futures=True)
    return written


def recipe(settings: Settings) -> tuple[str, str]:
    """The model and effort the provider will report, so the fingerprint prints before a call."""
    match settings.llm_provider:
        case "anthropic":
            return settings.model, settings.effort
        case "local":
            return usage_recipe(settings.local_model, settings.local_sampling)
        case _:
            return FAKE_USAGE.model, FAKE_USAGE.effort


def llm_for(settings: Settings) -> LLMFor:
    """The model for each pack; the fake one answers from that pack's answer key."""
    llm: LLMProvider
    match settings.llm_provider:
        case "anthropic":
            client = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=2)
            llm = AnthropicLLM(client, settings.model, settings.effort, MAX_OUTPUT_TOKENS)
        case "local":
            llm = LocalLLM(
                settings.local_url,
                settings.local_model,
                timeout_s=LOCAL_TIMEOUT_S,
                sampling=settings.local_sampling,
            )
        case _:
            return lambda pack: FakeLLM(
                {ExtractedApplication.__name__: to_extracted(pack.answer_key())}
            )
    return lambda pack: llm


def estimate_usd(
    documents: Sequence[ParsedDocument], calls: int, input_price: float, output_price: float
) -> float:
    """An upper estimate: 3 characters a token for the prompt, and every call using the output
    cap. Prices are USD per million tokens."""
    schema = json.dumps(ExtractedApplication.model_json_schema())
    prompt_tokens = len(INSTRUCTIONS + render_documents(documents) + schema) / 3
    return calls * (prompt_tokens * input_price + MAX_OUTPUT_TOKENS * output_price) / 1e6


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more, not {number}")
    return number


def _arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the extraction eval over a split.")
    parser.add_argument("--split", required=True, choices=("tuning", "held_out"))
    parser.add_argument("--runs", type=_positive, default=1, help="runs per pack")
    parser.add_argument("--out", type=Path, default=Path("runs"), help="folder for the JSONL")
    parser.add_argument("--provider", choices=PROVIDERS, help="overrides TC_LLM_PROVIDER")
    parser.add_argument("--parallel", type=_positive, default=1, help="packs at once")
    parser.add_argument("--held-out-ok", action="store_true", help="allow the held-out split")
    parser.add_argument("--yes", action="store_true", help="don't ask before a paid run")
    parser.add_argument("--packs", nargs="+", default=[], help="only these packs")
    parser.add_argument("--limit", type=_positive, help="only the first N packs")
    parser.add_argument(
        "--save-records", action="store_true", help="also save each run for tests.evals.view"
    )
    parser.add_argument("--input-price", type=float, help="anthropic: USD per million in")
    parser.add_argument("--output-price", type=float, help="anthropic: USD per million out")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _arguments()
    args = parser.parse_args(argv)
    if args.split == "held_out" and not args.held_out_ok:
        parser.error("held_out runs once, after the fingerprint is frozen: pass --held-out-ok")
    settings = Settings.from_env()
    if args.provider:
        settings = dataclasses.replace(settings, llm_provider=args.provider)
    provider = settings.llm_provider
    if provider not in PROVIDERS:
        parser.error(f"TC_LLM_PROVIDER must be one of {', '.join(PROVIDERS)}, not {provider!r}")
    paid = provider == "anthropic"
    if paid and not settings.anthropic_api_key:
        parser.error("ANTHROPIC_API_KEY is empty: run with uv run --env-file .env")
    if paid and (args.input_price is None or args.output_price is None):
        parser.error("anthropic needs --input-price and --output-price from today's price page")
    try:
        packs = load_packs(args.split, args.packs, args.limit)
    except ValueError as error:
        parser.error(str(error))

    first, _ = parse_pack(packs[0], PyMuPDFParser())
    parser_name = ",".join(sorted({document.parser for document in first}))
    model, effort = recipe(settings)
    planned = fingerprint(model, effort, parser_name, INSTRUCTIONS)
    calls = len(packs) * args.runs
    print(f"Provider: {provider}, model {model}, effort {effort}, parser {parser_name}")
    print(f"Fingerprint: {planned}")
    print(f"{len(packs)} {args.split} packs x {args.runs} runs = {calls} calls")
    if paid:
        cost = estimate_usd(first, calls, args.input_price, args.output_price)
        print(f"Estimated cost: at most USD {cost:.2f}")
        if not args.yes and input("Run it? [y/N] ").strip().lower() != "y":
            print("Cancelled: nothing was sent.")
            return 1
    else:
        print("Cost: USD 0 (no paid API)")

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = args.out / f"{args.split}-{planned}-{stamp}.jsonl"
    records = args.out / out.stem if args.save_records else None
    rows = run_eval(
        packs,
        split=args.split,
        runs=args.runs,
        out=out,
        llm_for=llm_for(settings),
        planned=planned,
        parallel=args.parallel,
        records=records,
    )
    print(f"\nWrote {rows} rows to {out}")
    print(f"Report: uv run python -m tests.evals.report {out} --split {args.split}")
    if records is not None:
        print(f"Pages: uv run python -m tests.evals.view {records}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
