"""Seeded Monte Carlo pit-strategy comparison for one driver at a replay lap.

Model of a simulated lap j (fuel-corrected pace at tyre age 0 = ``base``):
    lap_time(j) = base + deg * tyre_age(j) - fuel_s_per_lap * (j - 1) + noise
A pit stop adds the pit loss once, resets tyre age on the next compound, and changes
pace by that compound's offset minus the current one's (COMPOUND_PACE_OFFSET_S).
Everything is computed from laps up to the replay lap only.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from statistics import median

import numpy as np
import pandas as pd

from augur import config
from augur.features import clean_mask, fuel_corrected, fuel_s_per_lap
from augur.models.degradation import current_stint_degradation, guarded_compound_slopes, guarded_slope

NO_STOP = "no further stop"


def pit_name(pit_lap: int) -> str:
    return f"pit on lap {pit_lap}"


def next_compound(current: str | None) -> str:
    """Compound fitted at a simulated stop: HARD, or MEDIUM when already on HARD."""
    return "MEDIUM" if current == "HARD" else "HARD"


def candidate_strategies(laps: pd.DataFrame, total_laps: int, driver: str, lap: int) -> list[tuple[str, int | None]]:
    """(name, pit_lap) candidates; "no further stop" only after two dry compounds."""
    own = laps[(laps["driver"] == driver) & (laps["lap"] <= lap)]
    used = {c for c in own["compound"].dropna() if c in config.DRY_COMPOUNDS}
    out: list[tuple[str, int | None]] = []
    if len(used) >= 2:
        out.append((NO_STOP, None))
    for k in config.PIT_OFFSETS:
        if lap + k < total_laps - 1:
            out.append((pit_name(lap + k), lap + k))
    return out


def pit_loss(laps: pd.DataFrame) -> float | None:
    """Median observed pit cost: in-lap + out-lap - 2 x that driver's recent pace."""
    clean = laps.assign(is_clean=clean_mask(laps))
    costs = []
    for _, g in clean.sort_values(["driver", "lap"]).groupby("driver"):
        by_lap = {int(r.lap): r for r in g.itertuples(index=False)}
        for r in g[g["pit_in"].astype(bool)].itertuples(index=False):
            out_lap = by_lap.get(int(r.lap) + 1)
            if out_lap is None or pd.isna(r.lap_time_s) or pd.isna(out_lap.lap_time_s):
                continue
            before = g[(g["lap"] < r.lap) & g["is_clean"]]["lap_time_s"].tail(config.RECENT_PACE_LAPS)
            if before.empty:
                continue
            cost = float(r.lap_time_s) + float(out_lap.lap_time_s) - 2.0 * float(median(before))
            if cost > 0:
                costs.append(cost)
    return float(median(costs)) if costs else None


def compound_offset(compound: str | None) -> float:
    """Pace of a fresh compound relative to MEDIUM (0.0 for unknown compounds)."""
    return config.COMPOUND_PACE_OFFSET_S.get(compound or "", 0.0)


@dataclass(frozen=True)
class DriverState:
    base_s: float
    deg_s_per_lap: float
    tyre_age: int
    compound: str | None
    next_compound: str
    next_deg_s_per_lap: float
    noise_s: float


def trusted_fit(fit) -> bool:
    """A stint fit is trusted with enough clean laps and a non-negative slope."""
    return fit is not None and fit.n >= config.POSITION_DEG_MIN_FIT_LAPS and fit.slope >= 0


def projected_deg(fit, compound: str | None, guarded: Mapping[str, float]) -> float:
    """Degradation projected to the flag: a trusted own fit, else the guarded compound slope;
    always within [0, DEG_CAP_S_PER_LAP]."""
    value = fit.slope if trusted_fit(fit) else guarded_slope(compound, guarded)
    return min(config.DEG_CAP_S_PER_LAP, max(0.0, float(value)))


def driver_state(laps: pd.DataFrame, total_laps: int, driver: str) -> DriverState | None:
    deg = current_stint_degradation(laps, total_laps).get(driver)
    if deg is None:
        return None
    # simulate() has no circuit prior, so the guarded slope shrinks toward the defaults.
    guarded = guarded_compound_slopes(laps, total_laps)
    compound = deg["compound"]
    fit = deg["fit"]
    current_deg = projected_deg(fit, compound, guarded)
    # The fit's intercept only pairs with its own slope; otherwise rebuild base from recent laps.
    if trusted_fit(fit) and fit.slope <= config.DEG_CAP_S_PER_LAP:
        base = fit.intercept
    else:
        own = laps[(laps["driver"] == driver) & clean_mask(laps)].tail(config.RECENT_PACE_LAPS)
        own = own[own["tyre_life"].notna()]
        if own.empty:
            return None
        fc = fuel_corrected(own["lap_time_s"].astype(float), own["lap"], total_laps)
        base = float(median(fc)) - current_deg * float(median(own["tyre_life"].astype(float)))
    nxt = next_compound(compound)
    return DriverState(
        base_s=float(base),
        deg_s_per_lap=current_deg,
        tyre_age=int(deg["tyre_life"] or 1),
        compound=compound,
        next_compound=nxt,
        next_deg_s_per_lap=projected_deg(None, nxt, guarded),
        noise_s=max(config.NOISE_MIN_S, fit.residual_std if fit is not None else 0.0),
    )


def _expected_time(state: DriverState, lap: int, total_laps: int, pit_lap: int | None, loss: float) -> float:
    fuel = fuel_s_per_lap(total_laps)
    # ``base_s`` is observed on the current compound; a stop changes pace by the offset difference.
    switch = compound_offset(state.next_compound) - compound_offset(state.compound)
    total = 0.0
    for j in range(lap + 1, total_laps + 1):
        if pit_lap is None or j <= pit_lap:
            pace = state.base_s + state.deg_s_per_lap * (state.tyre_age + j - lap)
        else:
            pace = state.base_s + state.next_deg_s_per_lap * (j - pit_lap) + switch
        total += pace - fuel * (j - 1)
    return total + (loss if pit_lap is not None else 0.0)


def _plan_terms(state: DriverState, lap: int, total_laps: int, pit_lap: int | None) -> tuple[float, float, float, float]:
    """Linear terms of a plan's remaining time: (time with zero degradation and no pit loss,
    tyre-age laps on the current compound, tyre-age laps on the next compound, stops)."""
    flat = DriverState(state.base_s, 0.0, state.tyre_age, state.compound, state.next_compound, 0.0, state.noise_s)
    fixed = _expected_time(flat, lap, total_laps, pit_lap, 0.0)
    end = total_laps if pit_lap is None else pit_lap
    age_current = float(sum(state.tyre_age + j - lap for j in range(lap + 1, end + 1)))
    age_next = 0.0 if pit_lap is None else float(sum(j - pit_lap for j in range(pit_lap + 1, total_laps + 1)))
    return fixed, age_current, age_next, 0.0 if pit_lap is None else 1.0


def _check_runs(runs: int) -> None:
    if isinstance(runs, bool) or not isinstance(runs, (int, np.integer)):
        raise TypeError(f"runs must be an int, got {runs!r}")
    if not config.STRATEGY_RUNS_MIN <= int(runs) <= config.STRATEGY_RUNS_MAX:
        raise ValueError(f"runs must be {config.STRATEGY_RUNS_MIN}..{config.STRATEGY_RUNS_MAX}")


def _check_pit_laps(pit_laps, lap: int, total_laps: int) -> list[int | None]:
    out: list[int | None] = []
    for p in pit_laps:
        if p is None:
            out.append(None)
            continue
        if isinstance(p, bool) or not isinstance(p, (int, np.integer)):
            raise TypeError(f"pit lap must be an int or None, got {p!r}")
        if not lap + 1 <= int(p) <= total_laps - 2:
            raise ValueError(f"pit lap must be {lap + 1}..{total_laps - 2}, got {p}")
        out.append(int(p))
    return out


def _plan_totals(
    laps: pd.DataFrame, total_laps: int, driver: str, lap: int, pit_laps: list[int | None], runs: int, seed: int
) -> tuple[float, np.ndarray | None]:
    """(pit loss, (plans, runs) simulated remaining times or None without driver state).

    Every plan of one call shares the same random draws per run (common random numbers):
    the summed lap noise, the pit loss, and the degradation slopes of the current and the
    next compound. Lap noise shifts every plan equally; the slopes and the pit loss weigh
    differently per plan (laps on each set of tyres, stop or no stop), so ``win_probability``
    measures how often one plan beats the others under the same conditions.
    """
    laps = laps[laps["lap"] <= lap]
    observed = pit_loss(laps)
    loss = observed if observed is not None else config.PIT_LOSS_FALLBACK_S
    state = driver_state(laps, total_laps, driver)
    remaining = total_laps - lap
    if state is None or remaining <= 0:
        return loss, None
    rng = np.random.default_rng(seed)
    n = int(runs)
    noise_sd = state.noise_s * math.sqrt(remaining)  # sum of `remaining` iid lap noises
    shared = rng.normal(0.0, noise_sd, n)
    deg_now = np.maximum(0.0, state.deg_s_per_lap + rng.normal(0.0, config.STRATEGY_DEG_SD_S_PER_LAP, n))
    deg_next = np.maximum(0.0, state.next_deg_s_per_lap + rng.normal(0.0, config.STRATEGY_DEG_SD_S_PER_LAP, n))
    loss_run = np.maximum(0.0, loss + rng.normal(0.0, config.STRATEGY_PIT_LOSS_SD_S, n))
    totals = np.empty((len(pit_laps), n))
    for i, pit_lap in enumerate(pit_laps):
        fixed, age_now, age_next, stops = _plan_terms(state, lap, total_laps, pit_lap)
        totals[i] = fixed + deg_now * age_now + deg_next * age_next + stops * loss_run + shared
    return loss, totals


def _spread(values: np.ndarray) -> dict:
    return {
        "mean_s": round(float(values.mean()), 3),
        "p10_s": round(float(np.percentile(values, 10)), 3),
        "p90_s": round(float(np.percentile(values, 90)), 3),
    }


def simulate_pit_laps(
    laps: pd.DataFrame,
    total_laps: int,
    driver: str,
    lap: int,
    pit_laps,
    runs: int = config.STRATEGY_RUNS_DEFAULT,
    seed: int = config.STRATEGY_SEED_DEFAULT,
) -> dict:
    """{pit_loss_s, plans: [{pit_lap, mean_s, p10_s, p90_s}]} in input order.

    ``pit_laps`` lists stop laps in [lap+1, total_laps-2], or None for no further stop.
    Uses the same model and shared draws as :func:`simulate`, so the same pit lap gives
    the same numbers in both.
    """
    _check_runs(runs)
    plans = _check_pit_laps(pit_laps, lap, total_laps)
    loss, totals = _plan_totals(laps, total_laps, driver, lap, plans, runs, seed)
    result = {"pit_loss_s": round(loss, 3), "plans": []}
    if totals is None:
        return result
    result["plans"] = [{"pit_lap": p, **_spread(totals[i])} for i, p in enumerate(plans)]
    return result


def simulate(
    laps: pd.DataFrame,
    total_laps: int,
    driver: str,
    lap: int,
    runs: int = config.STRATEGY_RUNS_DEFAULT,
    seed: int = config.STRATEGY_SEED_DEFAULT,
) -> dict:
    """{pit_loss_s, strategies: [{name, pit_lap, mean_s, p10_s, p90_s, win_probability}]} by mean."""
    _check_runs(runs)
    laps = laps[laps["lap"] <= lap]
    candidates = candidate_strategies(laps, total_laps, driver, lap)
    loss, totals = _plan_totals(laps, total_laps, driver, lap, [p for _, p in candidates], runs, seed)
    result = {"pit_loss_s": round(loss, 3), "strategies": []}
    if totals is None or not candidates:
        return result
    wins = np.bincount(np.argmin(totals, axis=0), minlength=len(candidates)) / int(runs)
    rows = [
        {"name": name, "pit_lap": pit_lap, **_spread(totals[i]), "win_probability": round(float(wins[i]), 4)}
        for i, (name, pit_lap) in enumerate(candidates)
    ]
    rows.sort(key=lambda s: (s["mean_s"], s["name"]))
    result["strategies"] = rows
    return result
