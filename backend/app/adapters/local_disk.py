"""FileStorage on the local disk: root/<application id>/<file name>."""

from pathlib import Path

from app.domain.documents import BadFileName, StoredFile, check_file, check_file_name


class LocalDiskStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def put(self, application_id: str, file: StoredFile) -> None:
        check_file(file)
        path = self._path(application_id, file.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(file.data)

    def names(self, application_id: str) -> list[str]:
        folder = self._folder(application_id)
        if not folder.is_dir():
            return []
        return sorted(path.name for path in folder.iterdir() if path.is_file())

    def get(self, application_id: str, name: str) -> StoredFile:
        return StoredFile(name=name, data=self._path(application_id, name).read_bytes())

    def _folder(self, application_id: str) -> Path:
        folder = (self._root / application_id).resolve()
        # Ids are ours today, but this keeps a bad one from ever leaving the root.
        if folder.parent != self._root:
            raise BadFileName(application_id)
        return folder

    def _path(self, application_id: str, name: str) -> Path:
        return self._folder(application_id) / check_file_name(name)
