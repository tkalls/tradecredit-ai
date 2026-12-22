# Extraction recipe

Generated from the Python app. Don't edit these files by hand. From `backend/`, regenerate them with:

```
uv run python -m app.api.cli export-recipe ../recipe/extraction
```

They hold what the model is sent, so a program in another language can send exactly the same request:

- `schema.json`: the JSON schema of the answer (`ExtractedApplication`).
- `instructions.txt`: the system prompt.
- `recipe.json`: the schema's name and version. The version goes into the eval fingerprint.
- `render-example.json`: made-up pages and the exact text the model receives for them. Each page sits under a `=== <name>, page <n> ===` line, and pages are joined by a blank line.

A test in `backend/tests/unit/test_recipe.py` fails when these files fall out of step with the code.
