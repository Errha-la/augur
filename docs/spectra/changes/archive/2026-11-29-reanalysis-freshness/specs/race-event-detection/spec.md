## MODIFIED Requirements

### Requirement: Precompute race events

`python -m augur.analyze --race <race_id> [--model <name>]` (default `lightgbm`) SHALL compute events by stepping an `EventEngine` over a `ReplayFeed` for laps 1 to `total_laps`, SHALL replace that race's rows for that model in the SQLite `events` table, SHALL record the run in the `analyses` table so a race analyzed with zero events reports `analyzed` true, and SHALL print `analyzed <race_id>: <n> events`. The events, the `analyses` row and the race's `position_predictions` rows for that model SHALL be replaced in one SQLite transaction, by `augur.analyze` and by `augur.bench` when it analyzes a race, so a reader never sees new events with old position predictions, and a failed write SHALL leave the previous events, `analyzed_at` and position predictions unchanged. It SHALL exit with code 1 when the model file is missing or the race is in the model's training races.

#### Scenario: Re-run analysis

- **WHEN** the command runs twice for the same race
- **THEN** the `events` table holds the same events once, not twice

#### Scenario: Training race refused

- **WHEN** the race is listed in `train_races` of the metrics file
- **THEN** the command exits with code 1 and stores no events

#### Scenario: Failed write keeps the previous analysis

- **WHEN** storing a new analysis fails while writing the position predictions
- **THEN** the race's events, its `analyzed_at` and its cached commentary for that model are the same as before the attempt
