"""Uploaded files, the text read out of them, and the rules a file name must follow.

File names come from strangers, so every storage adapter checks them with check_file_name()
before using one as part of a path.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.domain.errors import PermanentError

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_FILES = 10
ALLOWED_SUFFIXES = (".pdf", ".json", ".csv", ".txt")
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


class BadFileName(ValueError):
    """A file name with a folder, '..', a leading dot, or characters we don't allow."""


class FileTooLarge(ValueError):
    """A file over MAX_FILE_BYTES."""


class BadFileCount(ValueError):
    """An application with no files, or more than MAX_FILES."""


class UnreadableDocument(PermanentError):
    """The file can't be turned into text. Retrying won't help."""


@dataclass(frozen=True, slots=True)
class StoredFile:
    name: str  # a plain file name like "bank_statement.pdf", never a path
    data: bytes


@dataclass(frozen=True, slots=True)
class ParsedDocument:
    name: str
    pages: tuple[str, ...]  # text of page 1, page 2, ...
    parser: str  # e.g. "pymupdf-2.2"; it goes into the eval fingerprint


def check_file_name(name: str) -> str:
    """Return the name if it is safe to store, else raise BadFileName."""
    if not _SAFE_NAME.fullmatch(name) or ".." in name:
        raise BadFileName(name)
    if not name.lower().endswith(ALLOWED_SUFFIXES):
        raise BadFileName(name)
    return name


def check_file(file: StoredFile) -> StoredFile:
    """Return the file if its name is safe and its size is under the limit."""
    check_file_name(file.name)
    if len(file.data) > MAX_FILE_BYTES:
        raise FileTooLarge(f"{file.name}: {len(file.data)} bytes")
    return file


def check_files(files: Sequence[StoredFile]) -> None:
    """Raise BadFileCount, BadFileName or FileTooLarge unless every file in the upload is fine."""
    if not 1 <= len(files) <= MAX_FILES:
        raise BadFileCount(f"{len(files)} files; send 1 to {MAX_FILES}")
    for file in files:
        check_file(file)
