"""One real extraction through the harness. It needs a model (and money, for anthropic), so the
`eval` marker keeps it out of every default run and CI. Run it alone, without the coverage floor:

    TC_EVAL_PROVIDER=local TC_LOCAL_URL=http://127.0.0.1:8080/v1 TC_LOCAL_MODEL=qwen3-8b \\
        uv run pytest -m eval --no-cov tests/evals
"""

import json
import os
from pathlib import Path

import pytest

from tests.evals.grade import grade_pack
from tests.evals.run import load_packs, main


@pytest.mark.eval
def test_one_tuning_pack_goes_through_the_real_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # conftest.py pins TC_LLM_PROVIDER to fake, so the real provider has its own variable.
    provider = os.environ.get("TC_EVAL_PROVIDER", "local")
    argv = ["--split", "tuning", "--packs", "pack-7-001", "--provider", provider, "--yes"]
    prices = ["--input-price", "0", "--output-price", "0"]  # --yes skips the estimate anyway
    assert main([*argv, *prices, "--out", str(tmp_path)]) == 0
    printed = capsys.readouterr().out
    (out,) = tmp_path.glob("tuning-*.jsonl")
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert [row["outcome"] for row in rows if row["outcome"] == "error"] == [], printed
    (pack,) = load_packs("tuning", ["pack-7-001"])
    assert len(rows) >= len(grade_pack({}, pack.answer_key())), "a row for every expected field"
    (recipe,) = {row["fingerprint"] for row in rows}
    assert f"Fingerprint: {recipe}" in printed, "the printed fingerprint is the recorded one"
