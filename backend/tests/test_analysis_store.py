"""Re-analysis writes: one transaction, and commentary dropped only for changed events."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from synthetic import write_synthetic_race

from augur import analyze, catalog, narrate
from augur.api import create_app
from augur.narration import base
from augur.narration.cache import CommentaryKey, cached_texts, store_text
from augur.narration.gemini import API_KEY_ENV
from augur.narration.prompt import PROMPT_VERSION
from augur.replay import ReplayStore

RACE = "2098-03-synthetic-grand-prix"
OTHER_RACE_EVENT = "2098-04-synthetic-grand-prix:5:degradation_warning:AAA"
# The key /events serves with the default narrator (gemini) and GEMINI_MODEL=gemini-test.
KEY = CommentaryKey("baseline", "gemini", "gemini-test", "en", PROMPT_VERSION)
OTHER_MODEL = CommentaryKey("lightgbm", "gemini", "gemini-test", "en", PROMPT_VERSION)


def deg(lap: int, driver: str, value: float) -> dict:
    return {
        "id": f"{RACE}:{lap}:degradation_warning:{driver}", "lap": lap, "type": "degradation_warning",
        "drivers": [driver], "severity": 50.0, "title": "t",
        "analysis": {"what": f"{driver} loses {value} s/lap.", "why": "y.", "next": "n."},
        "evidence": {"driver": driver, "deg_s_per_lap": value},
    }


def pace_drop(lap: int, driver: str) -> dict:
    return {
        "id": f"{RACE}:{lap}:pace_drop:{driver}", "lap": lap, "type": "pace_drop", "drivers": [driver],
        "severity": 40.0, "title": "t", "analysis": {"what": f"{driver} lost time.", "why": "y.", "next": "n."},
        "evidence": {"driver": driver},
    }


# The spec example "one changed, one unchanged, one removed", before re-analysis.
AAA, BBB, CCC = deg(5, "AAA", 0.12), deg(9, "BBB", 0.2), pace_drop(12, "CCC")


def position(code: str) -> dict:
    return {"code": code, "p_win": 0.5, "p_podium": 0.9, "p_points": 1.0, "expected_position": 1.5,
            "position_p10": 1.0, "position_p90": 2.0, "position_distribution": [0.5, 0.5]}


def store(data, events: list[dict]) -> None:
    analyze.store_analysis(data, RACE, "baseline", events, {1: [position("AAA")]}, runs=100, seed=42)


def texts(data, key: CommentaryKey = KEY, ids=(AAA["id"], BBB["id"], CCC["id"])) -> dict[str, str]:
    conn = catalog.connect(data)
    try:
        return cached_texts(conn, list(ids), key)
    finally:
        conn.close()


@pytest.fixture
def data(tmp_path, monkeypatch):
    for var in ("AUGUR_NARRATOR", "AUGUR_COMMENTARY_LANG"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("AUGUR_MODEL", "baseline")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    d = tmp_path / "data"
    write_synthetic_race(d, 2098, 3, 3)
    store(d, [AAA, BBB, CCC])
    conn = catalog.connect(d)
    with conn:
        for e in (AAA, BBB, CCC):
            store_text(conn, e["id"], KEY, f"{e['drivers'][0]} commentary")
        # Must survive a re-analysis of the baseline model on RACE.
        store_text(conn, AAA["id"], OTHER_MODEL, "lightgbm commentary")
        store_text(conn, OTHER_RACE_EVENT, KEY, "other race commentary")
    conn.close()
    return d


def test_reanalysis_drops_commentary_only_for_changed_events(data):
    store(data, [deg(5, "AAA", 0.14), BBB, CCC])
    assert texts(data) == {BBB["id"]: "BBB commentary", CCC["id"]: "CCC commentary"}
    # Other models and other races are never touched.
    assert texts(data, OTHER_MODEL, [AAA["id"]]) == {AAA["id"]: "lightgbm commentary"}
    assert texts(data, KEY, [OTHER_RACE_EVENT]) == {OTHER_RACE_EVENT: "other race commentary"}
    events = TestClient(create_app(data)).get(f"/api/races/{RACE}/events?lap=12").json()["events"]
    assert {e["id"]: e["commentary"] for e in events} == {
        AAA["id"]: None, BBB["id"]: "BBB commentary", CCC["id"]: "CCC commentary",
    }


def test_reanalysis_drops_commentary_of_removed_events(data):
    store(data, [AAA, BBB])
    assert texts(data) == {AAA["id"]: "AAA commentary", BBB["id"]: "BBB commentary"}


def test_unchanged_reanalysis_keeps_every_text(data, monkeypatch, capsys):
    store(data, [AAA, BBB, CCC])
    assert len(texts(data)) == 3
    assert texts(data, OTHER_MODEL, [AAA["id"]]) and texts(data, KEY, [OTHER_RACE_EVENT])

    calls: list[dict] = []

    class Narrator:
        name, llm_model, lang, last_error = "gemini", "gemini-test", "en", None

        def narrate(self, event):
            calls.append(event)
            return None

    monkeypatch.setenv(API_KEY_ENV, "test-key")
    monkeypatch.setitem(base._REGISTRY, "gemini", Narrator)
    assert narrate.main(["--race", RACE, "--model", "baseline", "--data-dir", str(data)]) == 0
    assert calls == []
    assert capsys.readouterr().out.strip().splitlines()[-1] == (
        f"narrated {RACE}: 0 ok, 0 rejected, 0 failed, 3 cached"
    )


def test_failed_position_write_keeps_the_previous_analysis(data):
    s = ReplayStore(data)
    before = (s.analyzed_at(RACE, "baseline"), s.events_until(RACE, "baseline", 99))
    bad = {1: [{"code": "AAA"}]}  # missing fields: the positions insert fails
    with pytest.raises(KeyError):
        analyze.store_analysis(data, RACE, "baseline", [deg(5, "AAA", 0.3)], bad, runs=100, seed=42)
    assert (s.analyzed_at(RACE, "baseline"), s.events_until(RACE, "baseline", 99)) == before
    assert len(texts(data)) == 3
