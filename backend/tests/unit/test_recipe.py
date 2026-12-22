"""The files in recipe/extraction stay in step with the code that builds the model's request."""

import json
from pathlib import Path

from app.api.cli import main, recipe_files
from app.domain.extraction import ExtractedApplication

RECIPE = Path(__file__).parents[3] / "recipe" / "extraction"
REGENERATE = "from backend/, run: uv run python -m app.api.cli export-recipe ../recipe/extraction"


def test_the_committed_recipe_matches_the_code() -> None:
    files = recipe_files()
    on_disk = sorted(path.name for path in RECIPE.iterdir() if path.name != "README.md")

    assert on_disk == sorted(files), f"recipe files added or missing; {REGENERATE}"
    for name, text in files.items():
        assert (RECIPE / name).read_text(encoding="utf-8") == text, f"{name} is stale; {REGENERATE}"


def test_export_recipe_writes_every_file(tmp_path: Path) -> None:
    out = tmp_path / "recipe"

    assert main(["export-recipe", str(out)]) == 0, "exit code 0"
    assert sorted(path.name for path in out.iterdir()) == sorted(recipe_files()), "one per entry"


def test_the_schema_keeps_the_order_the_model_is_sent() -> None:
    exported = json.loads(recipe_files()["schema.json"])
    sent = ExtractedApplication.model_json_schema()

    assert json.dumps(exported) == json.dumps(sent), "a model fills fields in the order it reads"
