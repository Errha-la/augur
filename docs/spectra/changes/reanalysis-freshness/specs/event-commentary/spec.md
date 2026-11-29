## ADDED Requirements

### Requirement: Drop stale commentary on re-analysis

When `augur.analyze` or `augur.bench` replaces a race's events for a model, the system SHALL delete, in the same transaction, the cached `commentary` rows of that model for every previously stored event of the race whose `analysis` or `evidence` differs from the newly stored event with the same id, or that has no event with the same id any more. Commentary rows of events whose `analysis` and `evidence` are unchanged SHALL be kept, so `augur.narrate` reports them as cached and generates text only for the changed events. Commentary of other models and other races SHALL NOT be touched.

#### Scenario: Changed evidence

- **WHEN** a race is analyzed again and an event keeps its id but its evidence changes
- **THEN** that event's cached commentary for the model is deleted, and `GET /api/races/{race_id}/events` serves `commentary` null for it until `augur.narrate` runs again

##### Example: one changed, one unchanged, one removed

| Event | Before re-analysis | After re-analysis | Commentary kept |
| ----- | ------------------ | ----------------- | --------------- |
| `<race>:5:degradation_warning:AAA` | `deg_s_per_lap` 0.12 | `deg_s_per_lap` 0.14 | no |
| `<race>:9:degradation_warning:BBB` | `deg_s_per_lap` 0.2 | `deg_s_per_lap` 0.2 | yes |
| `<race>:12:pace_drop:CCC` | stored | not detected any more | no |

#### Scenario: Unchanged events keep their text

- **WHEN** a race is analyzed again and every event's `analysis` and `evidence` are unchanged
- **THEN** every cached commentary row of the race for that model is kept, and the next `augur.narrate` run reports every event as cached
