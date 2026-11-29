## Problem

Three stored results could go stale after a race was analyzed again or a model was trained again:

- `python -m augur.bench` skipped analysis when a race already had events and position predictions, even if the model was trained again after that analysis. The bench file then mixed podium odds from the old model with lap-time errors from the new one, so the headline podium skill was wrong.
- `augur.analyze` and `augur.bench` stored events and position predictions in two separate transactions. A reader between them (the API's Wrapped cache, keyed by `analyzed_at`) could pair new events with old positions and keep that pair until the API restarted; a failure between them left a half-updated analysis.
- Event ids (`<race_id>:<lap>:<type>:<drivers>`) stay the same across re-analysis, so cached LLM commentary grounded in the old evidence was still served next to new evidence numbers. The `portfolio-release` decision "Refresh stale commentary by deleting failing cache rows" handled one case by hand with a one-off script.

## Root Cause

- The bench staleness check looked only at missing rows and missing outcomes; the model's `trained_at` (written to `data/models/<name>_metrics.json` by `augur.train`) was never read.
- Events and positions were written by two functions, each opening its own SQLite transaction.
- The commentary cache key holds no reference to the analysis it was grounded in, and analysis never touched the `commentary` table.

## Proposed Solution

This change records in the specs the behavior already implemented on branch `worktree-bench-stale-after-retrain` (pull request Errha-la/augur#1):

- `augur.bench` analyzes a benchmark race again when its `analyzed_at` is earlier than the model's `trained_at`.
- `augur.analyze.store_analysis` replaces the race's events, its `analyses` row and its position predictions for the model in one transaction; `augur.analyze` and `augur.bench` use it.
- When events are replaced, cached commentary of that model is deleted for every event whose stored `analysis` or `evidence` differs from the new one or that no longer exists; commentary of unchanged events is kept, so `augur.narrate` regenerates only what changed.

## Non-Goals

- No `--refresh` flag for `augur.narrate` and no re-check of grounding at serve time: deleting rows of changed events covers the stale case without a new option.
- No change to the commentary cache key or the event id format.
- The API keeps serving an analysis made with an earlier model until `augur.analyze` runs again; only `augur.bench` re-analyzes on its own.
- Should-fix items from the same audit (OpenF1 timeout retries, the strategy slope rule, the `augur.narrate --model` default) are out of scope.

## Success Criteria

- `backend/tests/test_bench.py::test_bench_reanalyzes_after_the_model_is_retrained` passes: after `trained_at` moves past `analyzed_at`, `bench.needs_analysis` is true for both stand-in races.
- `backend/tests/test_analysis_store.py` passes: changed and removed events lose their commentary, unchanged events keep it, and a failed position write leaves the previous events, `analyzed_at` and commentary unchanged.
- `backend/.venv/bin/pytest backend` passes.

## Impact

- Affected specs: `model-benchmark`, `race-event-detection`, `event-commentary` (modified).
- Affected code:
  - Modified: backend/src/augur/bench.py, backend/src/augur/analyze.py, backend/tests/test_bench.py, README.md, README.zh-TW.md, docs/swap-model.md
  - New: backend/tests/test_analysis_store.py
  - Removed: none
