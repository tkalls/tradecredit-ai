"""Contract tests for FileStorage: every adapter must pass the same tests."""

from pathlib import Path

import pytest

from app.adapters.local_disk import LocalDiskStorage
from app.adapters.memory import InMemoryFileStorage
from app.adapters.postgres.records import PostgresFileStorage
from app.domain.documents import MAX_FILE_BYTES, BadFileName, FileTooLarge, StoredFile
from app.domain.ports import FileStorage

PDF = StoredFile(name="bank_statement.pdf", data=b"%PDF-1.7 synthetic")


@pytest.fixture(params=["memory", "disk", "postgres"])
def storage(request: pytest.FixtureRequest, tmp_path: Path) -> FileStorage:
    if request.param == "memory":
        return InMemoryFileStorage()
    if request.param == "postgres":
        return PostgresFileStorage(request.getfixturevalue("engine"))
    return LocalDiskStorage(tmp_path)


def test_put_then_get_returns_the_same_bytes(storage: FileStorage) -> None:
    storage.put("app-1", PDF)

    assert storage.get("app-1", "bank_statement.pdf") == PDF, "what goes in comes out"


def test_putting_the_same_name_again_replaces_it(storage: FileStorage) -> None:
    storage.put("app-1", PDF)
    storage.put("app-1", StoredFile(name="bank_statement.pdf", data=b"%PDF-1.7 v2"))

    assert storage.get("app-1", "bank_statement.pdf").data == b"%PDF-1.7 v2", "a re-upload wins"


def test_names_lists_only_this_applications_files(storage: FileStorage) -> None:
    storage.put("app-1", PDF)
    storage.put("app-1", StoredFile(name="application_form.pdf", data=b"x"))
    storage.put("app-1", StoredFile(name="Z.pdf", data=b"x"))
    storage.put("app-2", StoredFile(name="invoice.pdf", data=b"y"))

    names = storage.names("app-1")
    assert names == ["Z.pdf", "application_form.pdf", "bank_statement.pdf"], "capitals first"
    assert storage.names("app-3") == [], "an application with no files has no names"


@pytest.mark.parametrize(
    "name",
    ["../x.pdf", "a/b.pdf", ".env", "x.exe", "", "x..pdf", "a b.pdf", "é.pdf", "x" * 101 + ".pdf"],
)
def test_a_name_that_is_not_a_plain_file_name_is_refused(storage: FileStorage, name: str) -> None:
    with pytest.raises(BadFileName):
        storage.put("app-1", StoredFile(name=name, data=b"x"))
    with pytest.raises(BadFileName):
        storage.get("app-1", name)


def test_a_file_over_the_limit_is_refused(storage: FileStorage) -> None:
    with pytest.raises(FileTooLarge):
        storage.put("app-1", StoredFile(name="big.pdf", data=b"x" * (MAX_FILE_BYTES + 1)))

    assert storage.names("app-1") == [], "nothing is stored when the file is refused"


def test_getting_a_missing_file_raises(storage: FileStorage) -> None:
    with pytest.raises(FileNotFoundError):
        storage.get("app-1", "nope.pdf")


def test_an_application_id_cannot_leave_the_root(tmp_path: Path) -> None:
    storage = LocalDiskStorage(tmp_path / "root")

    with pytest.raises(BadFileName):
        storage.put("..", PDF)
