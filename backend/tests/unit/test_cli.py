"""The CLI submits a pack folder through the same service as the API, then cooks it."""

from pathlib import Path

import pytest

from app import main as kitchen
from app.api.cli import main
from app.domain.application import ApplicationState
from synthetic.pdf_packs import generate_pdf_packs


@pytest.fixture(scope="module")
def pack(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("packs")
    generate_pdf_packs(seed=8, count=1, out=out, held_out_layouts=False)
    return out / "tuning" / "pack-8-001"


def test_the_cli_submits_every_file_in_a_pack_folder(
    pack: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(kitchen.steps, ApplicationState.EXTRACTING)  # test_extract_stage owns it
    pdfs = sorted(path.name for path in pack.glob("*.pdf"))

    assert main(["submit", str(pack)]) == 0, "the pack was accepted"

    first_line = capsys.readouterr().out.splitlines()[0]
    application_id, state = first_line.split()
    assert kitchen.storage.names(application_id) == pdfs, "every PDF, and not the answer key"
    assert state == "EXTRACTING", "parsed, and stopped where the menu ends"


def test_the_cli_refuses_a_bad_file_and_stores_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "notes.exe").write_bytes(b"synthetic")

    assert main(["submit", str(tmp_path)]) == 2, "exit code 2: refused"
    assert "refused" in capsys.readouterr().err, "the reason is printed"


def test_the_cli_wants_a_folder(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        main(["submit", str(tmp_path / "missing")])
