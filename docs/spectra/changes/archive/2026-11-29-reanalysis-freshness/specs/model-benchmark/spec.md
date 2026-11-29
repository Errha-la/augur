## MODIFIED Requirements

### Requirement: Score a model on the benchmark races

`python -m augur.bench --model <name>` SHALL score the model on `2024-01-bahrain-grand-prix` and `2024-24-abu-dhabi-grand-prix`, analyzing a race first when it has no events or position predictions for that model, when its `undercut_window` or `degradation_warning` events have no outcome (stored before outcomes existed), or when its `analyzed_at` for that model is earlier than or equal to the `trained_at` in the model's metrics file (the model was trained again after the analysis; both are stored to the second, so an equal value is treated as a retrain), and SHALL write `bench/<name>.json` with `model`, `author`, `races`, `position_skill_pct`, `brier_model`, `brier_baseline`, `log_loss_model`, `log_loss_baseline`, `reliability`, `lap_improvement_pct`, `mae_model_s`, `mae_baseline_s`, `hit_rate`, `per_race`, `seed`, `data_source` ("openf1"), `augur_version`, and `generated_at`; each `per_race` entry SHALL also carry `log_loss_model`, `log_loss_baseline`, and `reliability`. Pooled values SHALL pool checkpoint pairs, clean laps, and events across both races. `lap_improvement_pct` SHALL equal `100 × (mae_baseline_s − mae_model_s) / mae_baseline_s` rounded to 1 decimal. The hit rate SHALL count hits over hits plus misses, excluding voids. The command SHALL print `<name>: podium skill <s>% vs current order, lap times <beat|trail> baseline by <x>%, event hit rate <y>% (<hits>/<resolved>)`, with `podium skill n/a` when the skill is null, and `lap times match baseline (0.0%)` in place of `beat`/`trail` when `lap_improvement_pct` is 0.0.

#### Scenario: Summary line

##### Example: pooled scores

- **GIVEN** pooled `brier_model` 0.060 and `brier_baseline` 0.100, `mae_model_s` 0.820 and `mae_baseline_s` 1.000, and 9 hits, 5 misses, 2 voids
- **WHEN** the bench runs for `lightgbm`
- **THEN** the output is `lightgbm: podium skill 40.0% vs current order, lap times beat baseline by 18.0%, event hit rate 64% (9/14)`

#### Scenario: Same model twice

- **WHEN** the bench runs twice for the same model and data
- **THEN** both files are equal except `generated_at`

#### Scenario: Model trained again after the analysis

- **WHEN** a benchmark race was analyzed for the model and the model's metrics file then gets a later `trained_at`
- **THEN** the next bench run analyzes that race again before scoring it, so every score in `bench/<name>.json` comes from the current model

##### Example: analysis older than the model

| `analyzed_at` | `trained_at` | Analyzed again |
| ------------- | ------------ | -------------- |
| 2026-11-28T10:00:00+00:00 | 2026-11-28T09:00:00+00:00 | no |
| 2026-11-28T10:00:00+00:00 | 2026-11-28T10:00:00+00:00 | yes |
| 2026-11-28T10:00:00+00:00 | 2026-11-28T11:00:00 (no offset, read as UTC) | yes |
| 2026-11-28T10:00:00+00:00 | 2026-11-28T11:00:00+00:00 | yes |

#### Scenario: Unreadable trained_at

- **WHEN** the model's metrics file has a `trained_at` that is not an ISO 8601 timestamp
- **THEN** the bench prints `invalid trained_at <value> in <metrics file>`, exits with code 1, and writes no `bench/<name>.json`
