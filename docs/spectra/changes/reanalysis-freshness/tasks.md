## 1. Benchmark re-analysis after a retrain

- [x] 1.1 Score a model on the benchmark races: `augur.bench.needs_analysis` returns true when the race's `analyzed_at` for the model is earlier than `trained_at` in the model's metrics file (code on branch `worktree-bench-stale-after-retrain`, commit `2039871`). Verify: `backend/tests/test_bench.py::test_bench_reanalyzes_after_the_model_is_retrained` passes.
- [x] 1.2 Score a model on the benchmark races, boundary: an `analyzed_at` equal to `trained_at` triggers a re-analysis (both are stored to the second, so equal means the retrain may have come after the analysis), matching the second row of the spec example "analysis older than the model"; `bench.needs_analysis` compares with `<=`. Verify: a new test in `backend/tests/test_bench.py` that sets `trained_at` to the stored `analyzed_at` and asserts `bench.needs_analysis` is true for both stand-in races. [after: 1.1]
- [x] 1.3 Score a model on the benchmark races, `trained_at` parsing: a `trained_at` without a UTC offset is read as UTC (third example row), and a `trained_at` that is not an ISO 8601 timestamp makes the bench print `invalid trained_at <value> in <metrics file>` and exit 1 (spec scenario "Unreadable trained_at"). Verify: tests in `backend/tests/test_bench.py` for the offset-free value (needs_analysis true, no TypeError) and for the unreadable value (`bench.main` returns 1, prints the message, writes no result file). [after: 1.2]
- [x] 1.4 Score a model on the benchmark races, docs: the `augur.bench` module docstring lists the retrain trigger next to the existing re-analysis triggers. Verify: content review of the docstring in `backend/src/augur/bench.py`. [after: 1.3]

## 2. One transaction and stale commentary

- [x] 2.1 Precompute race events: `augur.analyze.store_analysis` replaces events, the `analyses` row and position predictions for the model in one SQLite transaction, and both `augur.analyze` and `augur.bench.ensure_analyzed` call it (commit `6c085db`). Verify: `backend/tests/test_analysis_store.py::test_failed_position_write_keeps_the_previous_analysis` passes.
- [x] 2.2 Drop stale commentary on re-analysis: replacing events deletes that model's commentary for events whose `analysis` or `evidence` changed or that are gone, and keeps it for unchanged events (commit `6c085db`). Verify: `test_reanalysis_drops_commentary_only_for_changed_events` and `test_reanalysis_drops_commentary_of_removed_events` in `backend/tests/test_analysis_store.py` pass. [after: 2.1]

## 3. Docs and full check

- [x] 3.1 User docs describe the new behavior: `docs/swap-model.md` says a benchmark race analyzed before the model was last trained is analyzed again, and `README.md` and `README.zh-TW.md` say re-analysis drops commentary of changed events so `augur.narrate` runs again. Verify: content review of the three files. [after: 1.4, 2.2]
- [x] 3.2 The whole backend suite passes with the change. Verify: `backend/.venv/bin/pytest backend` exits 0, run against the worktree source (`PYTHONPATH=backend/src`, since the venv is an editable install of the main checkout). [after: 3.1]
