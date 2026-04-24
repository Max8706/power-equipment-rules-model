# Repository Guidelines

## Project Structure & Module Organization
Core application code lives in `src/pipeline/`. This package contains the SQLite setup (`init_db.py`), corpus ingestion (`build_corpus.py`, `corpus_builder.py`), and the extract/validate/arbitrate pipeline agents. Automated tests belong in `src/tests/`; a few root-level `test_*.py` files exist as ad hoc experiments, but new regression tests should go under `src/tests/`. Domain assets are split by purpose: ontology files in `schema/`, source evidence and gold samples in `data/`, design notes in `docs/`, and generated outputs in `outputs/`.

## Build, Test, and Development Commands
Create a local environment and install dependencies:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Initialize the SQLite evidence database with `python src/pipeline/init_db.py`. Build the document corpus with `python src/pipeline/build_corpus.py`. Run extraction only with `python -m src.pipeline.extract_agent --std GB1094-1-2013 --limit 5`, or execute the full pipeline with `python -m src.pipeline.pipeline --std GB1094-1-2013 --limit 5`. Run the main test suite with `pytest src/tests -v`; use `pytest src/tests/test_environment.py -v` for environment checks.

## Coding Style & Naming Conventions
Use Python with 4-space indentation, type hints, and small focused functions. Follow existing naming: modules and functions in `snake_case`, dataclasses in `PascalCase`, constants in `UPPER_SNAKE_CASE`. Keep CLI entry points guarded by `if __name__ == "__main__":`. Preserve repository conventions for IDs and paths, such as standard IDs like `GB1094-1-2013` and Turtle/Markdown assets under `data/` and `docs/`.

## Testing Guidelines
Write tests with `pytest`. Name files `test_*.py` and prefer behavior-focused test names such as `test_run_pipeline_returns_summary`. Cover schema changes, DB migrations, and any branch that writes extraction or validation results. Use `tmp_path` and injected fake LLM callables instead of real external services.

## Commit & Pull Request Guidelines
Recent history follows short conventional prefixes: `feat:`, `chore:`, and merge commits. Keep commit messages imperative and specific, for example `feat: add OCR fallback for scanned PDFs`. PRs should summarize the workflow impact, list touched paths, note any `.env` or data prerequisites, and include the exact test command results. Add screenshots only when a UI or document-rendering change requires visual review.

## Security & Configuration Tips
Copy `.env.example` to `.env` and keep secrets out of git. Do not commit local absolute file paths, API keys, or generated database files unless the change explicitly updates tracked fixtures or schema artifacts.
