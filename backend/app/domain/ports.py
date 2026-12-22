"""Ports: what the domain needs from the outside world, written as Protocols.

The domain says *what* it needs ("give me application X", "keep this change"). Adapters in
app/adapters/ say *how* (a dict in memory for tests, Postgres in production). Services only ever
see the Protocol, so swapping the storage never touches the domain or the services.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, Self

from pydantic import BaseModel

from app.domain.application import Application
from app.domain.decision import Correction, Decision, Override
from app.domain.documents import ParsedDocument, StoredFile
from app.domain.evidence import FieldCheck
from app.domain.extraction import ExtractedApplication
from app.domain.score import ScoreResult


class ApplicationNotFound(Exception):
    """No application is stored under this id."""


class ApplicationAlreadyExists(Exception):
    """add() was called with an id that is already stored."""


class StaleApplication(Exception):
    """Another save landed after this copy was loaded, so saving it would overwrite that one."""


class ApplicationRepository(Protocol):
    def add(self, application: Application) -> None:
        """Store a new application. Raises ApplicationAlreadyExists if the id is taken."""
        ...

    def get(self, id: str) -> Application:
        """Load a copy of an application. Raises ApplicationNotFound."""
        ...

    def save(self, application: Application) -> None:
        """Store changes to an application that was loaded with get().

        Raises ApplicationNotFound if it was never added, and StaleApplication if its version no
        longer matches the stored one (another worker saved first). On success the version goes up
        by one, both on the stored copy and on the object passed in. ValueError if the audit log
        doesn't start with the stored one: a save adds to it and never rewrites it.
        """
        ...

    def list_recent(self, limit: int) -> list[Application]:
        """Up to `limit` applications, the last one added first."""
        ...


class AlreadyOverridden(Exception):
    """An officer's call is already on record for this application."""


class ReviewRepository(Protocol):
    """What people added to an application. Append-only, and saved in the same unit of work as
    the move it causes, so a correction and its audit line land together or not at all."""

    def add_corrections(self, application_id: str, corrections: Sequence[Correction]) -> None: ...

    def corrections(self, application_id: str) -> tuple[Correction, ...]:
        """Oldest first. Empty if nobody corrected anything."""
        ...

    def add_override(self, application_id: str, override: Override) -> None:
        """Record the officer's call. Raises AlreadyOverridden if there is one."""
        ...

    def override(self, application_id: str) -> Override | None: ...


class UnitOfWork(Protocol):
    """One all-or-nothing piece of work.

    Use it in a `with` block. Changes made through its repositories only stick if commit() is
    called. Leaving the block without commit(), or because of an error, rolls them back.
    One object can serve many threads. A block inside a block on the same thread is a
    RuntimeError: leaving the inner one could undo the outer one's work.
    """

    @property
    def applications(self) -> ApplicationRepository: ...

    @property
    def reviews(self) -> ReviewRepository: ...

    def __enter__(self) -> Self: ...

    def __exit__(self, *args: object) -> None: ...

    def commit(self) -> None:
        """Keep everything changed since the block started or since the last commit()."""
        ...

    def rollback(self) -> None:
        """Throw away everything changed since the block started or since the last commit()."""
        ...


@dataclass(frozen=True, slots=True)
class Job:
    """A ticket on the rail: it names the application, it never carries it."""

    id: str
    application_id: str
    attempt: int = 1  # how many times it has been taken, this one included


class JobQueue(Protocol):
    """Where the API leaves work for the workers. The queue never sees the application itself."""

    def enqueue(self, application_id: str) -> str:
        """Ask a worker to process this application. Returns the new job's id."""
        ...

    def take(self) -> Job | None:
        """The oldest job nobody is working on, now leased to the caller. None if there is none.

        A queue that outlives its workers gives the job out again if done() isn't called before
        the lease runs out, with `attempt` one higher, however many times that happens.
        """
        ...

    def done(self, job: Job) -> None:
        """Take a finished job off the rail. Does nothing if its lease ran out and another worker
        has it now."""
        ...


class FileStorage(Protocol):
    """The walk-in fridge: an application's uploaded files, kept by name."""

    def put(self, application_id: str, file: StoredFile) -> None:
        """Store a file. Same name again replaces it. Raises BadFileName or FileTooLarge."""
        ...

    def names(self, application_id: str) -> list[str]:
        """The names of this application's files, sorted. Empty if it has none."""
        ...

    def get(self, application_id: str, name: str) -> StoredFile:
        """Load one file. Raises FileNotFoundError, or BadFileName for an unsafe name."""
        ...


class DocumentParser(Protocol):
    """Turns a stored file into text, page by page."""

    def parse(self, file: StoredFile) -> ParsedDocument:
        """Raises UnreadableDocument when there is no text to get (corrupt, encrypted, scanned)."""


@dataclass(frozen=True, slots=True)
class LLMUsage:
    """What one LLM call cost and which model and effort produced it (the eval fingerprint)."""

    model: str
    effort: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    latency_ms: float


@dataclass(frozen=True, slots=True)
class LLMResult[T: BaseModel]:
    value: T
    usage: LLMUsage


class LLMOutputInvalid(Exception):
    """The model's answer didn't fit the schema (or it refused). Worth a retry."""


class LLMProvider(Protocol):
    def extract[T: BaseModel](
        self, documents: Sequence[ParsedDocument], schema: type[T], instructions: str
    ) -> LLMResult[T]:
        """Read the documents and fill in the schema.

        Raises LLMOutputInvalid when the answer doesn't fit the schema, and PermanentError when
        the call can never succeed as configured.
        """
        ...


class ParsedStore(Protocol):
    """The text the parse stage read out of an application's files, kept for extraction."""

    def put(self, application_id: str, documents: list[ParsedDocument]) -> None:
        """Keep this application's parsed documents, replacing any kept before."""
        ...

    def get(self, application_id: str) -> list[ParsedDocument]:
        """The documents kept for this application. Raises KeyError if it was never parsed."""
        ...


@dataclass(frozen=True)
class ExtractionRecord:
    """One extraction of one application: what was read, how each field checked out, and the
    recipe that produced it (the fingerprint), so every eval number traces to that recipe."""

    application_id: str
    result: ExtractedApplication
    checks: tuple[FieldCheck, ...]
    usage: LLMUsage
    fingerprint: str


class ExtractionStore(Protocol):
    """The extract stage's results, kept for scoring and for the reviewer."""

    def put(self, record: ExtractionRecord) -> None:
        """Keep this record, replacing any kept before for the same application."""
        ...

    def get(self, application_id: str) -> ExtractionRecord:
        """The record kept for this application. Raises KeyError if it was never extracted."""
        ...


class ScoreStore(Protocol):
    """The scoring stage's results. Scoring again replaces the last one."""

    def put(self, score: ScoreResult) -> None: ...

    def get(self, application_id: str) -> ScoreResult:
        """Raises KeyError if this application was never scored."""
        ...


class DecisionStore(Protocol):
    """The deciding stage's results. Deciding again replaces the last one."""

    def put(self, decision: Decision) -> None: ...

    def get(self, application_id: str) -> Decision:
        """Raises KeyError if this application was never decided."""
        ...


@dataclass(frozen=True, slots=True)
class Box:
    """A rectangle on a page, as fractions of its width and height (0 to 1, from the top left)."""

    x0: float
    y0: float
    x1: float
    y1: float


class PageNotFound(Exception):
    """The file has no page with this number, or isn't something with pages."""


class PageRenderer(Protocol):
    """Shows a stored page as a picture and finds words on it, for the reviewer's highlight."""

    def image(self, file: StoredFile, page: int) -> bytes:
        """The page as a PNG. Pages count from 1. Raises PageNotFound."""
        ...

    def boxes(self, file: StoredFile, page: int, quote: str) -> tuple[Box, ...]:
        """Where the quote is printed, one box per line. Empty if it isn't there."""
        ...
