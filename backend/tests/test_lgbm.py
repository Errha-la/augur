from __future__ import annotations

import joblib
import numpy as np
import pandas as pd
import pytest

from augur import config
from augur.features import FEATURE_COLUMNS
from augur.models.base import JoblibModel
from augur.models.baseline import BaselineModel
from augur.models.lgbm import LightGBMModel


def _synthetic_data(n: int = 60, seed: int = 0) -> tuple[pd.DataFrame, pd.Series]:
    rng = np.random.default_rng(seed)
    tyre_life = rng.integers(1, 25, size=n).astype(float)
    stint = rng.integers(1, 4, size=n).astype(float)
    compound = rng.choice(config.DRY_COMPOUNDS, size=n)
    lap_fraction = rng.uniform(0.05, 0.95, size=n)
    laps_since_pit = tyre_life.copy()
    recent_pace_trend_s = rng.normal(0.0, 0.25, size=n)
    circuit_deg_prior_s = np.where(
        compound == "SOFT", 0.08, np.where(compound == "MEDIUM", 0.05, 0.03)
    )
    team_pace_gap_s = rng.normal(0.0, 0.4, size=n)

    features = pd.DataFrame(
        {
            "tyre_life": tyre_life,
            "stint": stint,
            "compound": compound,
            "lap_fraction": lap_fraction,
            "laps_since_pit": laps_since_pit,
            "recent_pace_trend_s": recent_pace_trend_s,
            "circuit_deg_prior_s": circuit_deg_prior_s,
            "team_pace_gap_s": team_pace_gap_s,
        },
        columns=list(FEATURE_COLUMNS),
    )
    target = pd.Series(
        0.04 * tyre_life + 0.3 * recent_pace_trend_s + rng.normal(0.0, 0.05, size=n),
        dtype=float,
    )
    return features, target


def test_fit_predict_returns_aligned_float_series():
    x_train, y_train = _synthetic_data(n=60, seed=0)
    x_test, _ = _synthetic_data(n=10, seed=1)
    x_test.index = pd.Index([100 + i * 3 for i in range(len(x_test))], name="row_id")

    model = LightGBMModel()
    model.fit(x_train, y_train)
    preds = model.predict(x_test)

    assert isinstance(preds, pd.Series)
    assert pd.api.types.is_float_dtype(preds.dtype)
    assert preds.index.equals(x_test.index)
    assert preds.index.name == "row_id"
    assert len(preds) == len(x_test)
    assert np.isfinite(preds).all()
    assert preds.nunique() > 1


def test_fit_predict_is_deterministic():
    x_train, y_train = _synthetic_data(n=60, seed=7)
    x_test, _ = _synthetic_data(n=12, seed=8)

    first = LightGBMModel()
    second = LightGBMModel()
    first.fit(x_train, y_train)
    second.fit(x_train, y_train)

    preds_first = first.predict(x_test)
    preds_second = second.predict(x_test)
    assert preds_first.nunique() > 1
    pd.testing.assert_series_equal(preds_first, preds_second, check_exact=True)


def test_predict_empty_frame_returns_empty_float_series_with_same_index():
    x_train, y_train = _synthetic_data(n=60, seed=2)
    model = LightGBMModel()
    model.fit(x_train, y_train)

    idx = pd.Index([], name="lap_key", dtype="object")
    empty = pd.DataFrame(columns=list(FEATURE_COLUMNS), index=idx)
    preds = model.predict(empty)

    assert isinstance(preds, pd.Series)
    assert preds.empty
    assert pd.api.types.is_float_dtype(preds.dtype)
    assert preds.index.equals(idx)
    assert preds.index.name == "lap_key"


def test_matrix_coerces_compound_and_numeric_columns():
    numeric_cols = [col for col in FEATURE_COLUMNS if col != "compound"]
    expected_row0 = {
        "tyre_life": 5.0,
        "stint": 1.0,
        "lap_fraction": 0.25,
        "laps_since_pit": 5.0,
        "recent_pace_trend_s": -0.15,
        "circuit_deg_prior_s": 0.08,
        "team_pace_gap_s": 0.3,
    }
    expected_row2 = {
        "tyre_life": 12.0,
        "stint": 2.0,
        "lap_fraction": 0.75,
        "laps_since_pit": 4.0,
        "recent_pace_trend_s": 0.1,
        "circuit_deg_prior_s": 0.03,
        "team_pace_gap_s": -0.2,
    }

    raw = pd.DataFrame(
        [
            {
                "compound": "SOFT",
                **{col: str(expected_row0[col]) for col in numeric_cols},
                "extra_ignored": "drop_me",
            },
            {
                "compound": "INTERMEDIATE",
                **{col: "not-a-number" for col in numeric_cols},
                "extra_ignored": "drop_me",
            },
            {
                "compound": "HARD",
                **expected_row2,
                "extra_ignored": "drop_me",
            },
        ]
    )

    mat = LightGBMModel._matrix(raw)

    assert list(mat.columns) == list(FEATURE_COLUMNS)
    assert isinstance(mat["compound"].dtype, pd.CategoricalDtype)
    assert list(mat["compound"].cat.categories) == list(config.DRY_COMPOUNDS)
    assert mat.loc[0, "compound"] == "SOFT"
    assert pd.isna(mat.loc[1, "compound"])
    assert mat.loc[2, "compound"] == "HARD"

    for col in numeric_cols:
        assert pd.api.types.is_float_dtype(mat[col].dtype)
        assert mat.loc[0, col] == pytest.approx(expected_row0[col])
        assert pd.isna(mat.loc[1, col])
        assert mat.loc[2, col] == pytest.approx(expected_row2[col])


def test_save_load_round_trip(tmp_path):
    x_train, y_train = _synthetic_data(n=60, seed=3)
    x_test, _ = _synthetic_data(n=10, seed=4)

    model = LightGBMModel()
    model.fit(x_train, y_train)
    expected = model.predict(x_test)

    path = tmp_path / "lgbm.joblib"
    model.save(path)
    loaded = LightGBMModel.load(path)

    assert isinstance(loaded, LightGBMModel)
    pd.testing.assert_series_equal(loaded.predict(x_test), expected, check_exact=True)


def test_joblib_load_raises_type_error_for_other_class(tmp_path):
    baseline_path = tmp_path / "baseline.joblib"
    BaselineModel().save(baseline_path)
    with pytest.raises(TypeError, match="expected LightGBMModel"):
        LightGBMModel.load(baseline_path)

    dict_path = tmp_path / "other.joblib"
    joblib.dump({"not": "a model"}, dict_path)
    with pytest.raises(TypeError, match="expected JoblibModel"):
        JoblibModel.load(dict_path)
