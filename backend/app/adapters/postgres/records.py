"""Uploaded files and what each stage wrote, in Postgres. Each call is its own transaction."""

from typing import Any, Protocol

from pydantic import TypeAdapter
from sqlalchemy import Engine, Table, select
from sqlalchemy.dialects.postgresql import insert

from app.adapters.postgres.tables import files, parsed_documents
from app.domain.documents import ParsedDocument, StoredFile, check_file, check_file_name


class PostgresFileStorage:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def put(self, application_id: str, file: StoredFile) -> None:
        check_file(file)
        row = insert(files).values(application_id=application_id, name=file.name, data=file.data)
        with self._engine.begin() as connection:
            connection.execute(
                row.on_conflict_do_update(
                    index_elements=files.primary_key, set_={"data": row.excluded.data}
                )
            )

    def names(self, application_id: str) -> list[str]:
        mine = select(files.c.name).where(files.c.application_id == application_id)
        with self._engine.connect() as connection:
            # Sorted here, not by the database, whose order depends on its locale.
            return sorted(connection.execute(mine).scalars())

    def get(self, application_id: str, name: str) -> StoredFile:
        check_file_name(name)
        wanted = select(files.c.data).where(
            files.c.application_id == application_id, files.c.name == name
        )
        with self._engine.connect() as connection:
            data = connection.execute(wanted).scalar_one_or_none()
        if data is None:
            raise FileNotFoundError(f"{application_id}/{name}")
        return StoredFile(name=name, data=data)


class PostgresParsedStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine
        self._adapter = TypeAdapter(list[ParsedDocument])

    def put(self, application_id: str, documents: list[ParsedDocument]) -> None:
        record = self._adapter.dump_python(documents, mode="json")
        _put(self._engine, parsed_documents, application_id, record)

    def get(self, application_id: str) -> list[ParsedDocument]:
        return self._adapter.validate_python(_get(self._engine, parsed_documents, application_id))


class _Record(Protocol):
    @property
    def application_id(self) -> str: ...


class PostgresRecordStore[T: _Record]:
    """The extraction, score or decision store, depending on the table and the record's type."""

    def __init__(self, engine: Engine, table: Table, kind: type[T]) -> None:
        self._engine = engine
        self._table = table
        self._adapter = TypeAdapter(kind)

    def put(self, record: T) -> None:
        as_json = self._adapter.dump_python(record, mode="json")
        _put(self._engine, self._table, record.application_id, as_json)

    def get(self, application_id: str) -> T:
        return self._adapter.validate_python(_get(self._engine, self._table, application_id))


def _put(engine: Engine, table: Table, application_id: str, record: Any) -> None:
    row = insert(table).values(application_id=application_id, record=record)
    with engine.begin() as connection:
        connection.execute(
            row.on_conflict_do_update(
                index_elements=table.primary_key, set_={"record": row.excluded.record}
            )
        )


def _get(engine: Engine, table: Table, application_id: str) -> Any:
    wanted = select(table.c.record).where(table.c.application_id == application_id)
    with engine.connect() as connection:
        record = connection.execute(wanted).scalar_one_or_none()
    if record is None:
        raise KeyError(application_id)
    return record
