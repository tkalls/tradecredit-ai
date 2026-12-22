"""Run the configured model once on each demo pack and save its answer in v3/model_answers.

From backend/, with the model set up as in .env.example:
    TC_LLM_PROVIDER=local uv run python -m tests.evals.save_answers

One run, saved as it came. Don't rerun to pick a better answer: the demo shows what the model does.
"""

import json

from app.adapters.pymupdf_parser import PyMuPDFParser
from app.adapters.saved_llm import saved_answer
from app.config import Settings
from app.domain.extraction import ExtractedApplication
from app.main import DEMO_PACKS, MODEL_ANSWERS, build_llm
from app.services.extract import INSTRUCTIONS
from tests.evals.run import Pack, parse_pack


def main() -> None:
    llm = build_llm(Settings.from_env())
    for folder in sorted(path for path in DEMO_PACKS.iterdir() if path.is_dir()):
        documents, _ = parse_pack(Pack(folder.name, "demo", folder), PyMuPDFParser())
        result = llm.extract(documents, ExtractedApplication, INSTRUCTIONS)
        text = json.dumps(saved_answer(documents, result), indent=1) + "\n"
        (MODEL_ANSWERS / f"{folder.name}.json").write_text(text, encoding="utf-8")
        print(f"{folder.name}: {result.usage.model}, {result.usage.latency_ms / 1000:.0f} s")


if __name__ == "__main__":
    main()
