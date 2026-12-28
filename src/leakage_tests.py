"""Test that no forecast can see a result it should not know. Exits with an error if any test fails.

The truncation and scramble tests run twice: with the cut-off at kickoff, as in
the retrospective evaluation, and 24 hours earlier, as in the prospective one.
"""
import json
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from season_engine import (EVALUATION, FORECASTS, ORIGINAL_SCHEDULE, PROBS, XG, FrozenModel, load_results,
                           current_schedule, load_schedule, make_engine, outcome)

SEEDS = 5
OLD_RULE = pd.Timedelta(seconds=1)  # equivalent to "ActualKickoff < kickoff"


def same(a, b):
    return np.array_equal(np.asarray(a, float), np.asarray(b, float), equal_nan=True)


def scrambled(results, unknown, rng):
    r = results.copy()
    n = int(unknown.sum())
    r.loc[unknown, "FTHG"], r.loc[unknown, "FTAG"] = rng.integers(0, 10, n), rng.integers(0, 10, n)
    r["FTR"] = outcome(r.FTHG, r.FTAG)
    return r


def main():
    model, results = FrozenModel(), load_results()
    report = {"RunUTC": datetime.now(timezone.utc).isoformat()}

    original = load_schedule(ORIGINAL_SCHEDULE)
    for label, numbers, ledger, snap, feats in (
        ("1-10", range(1, 11), results.iloc[0:0], "live_forecast_snapshot_20260809T183159Z.csv", "opening_round_features.csv"),
        ("11-20", range(11, 21), results[results.FixtureNumber <= 10], "live_forecast_snapshot_20260828T133549Z.csv", None),
    ):
        fx = original[original.FixtureNumber.isin(numbers)].sort_values("FixtureNumber")
        got = make_engine(ledger).feature_table(fx, model.features)
        pred = model.predict(got)
        saved = pd.read_csv(FORECASTS / snap).sort_values("FixtureNumber")
        assert saved.FixtureNumber.tolist() == list(numbers)
        err = float(np.abs(pred[XG + PROBS].to_numpy() - saved[XG + PROBS].to_numpy()).max())
        out = {"LargestForecastDifference": err}
        path = FORECASTS / (feats or "current_live_features.csv")
        f = pd.read_csv(path)
        if feats or set(f.FixtureNumber) == set(numbers):
            f = f.sort_values("FixtureNumber") if "FixtureNumber" in f else f
            out["LargestFeatureDifference"] = float(np.nanmax(np.abs(got[model.features].to_numpy(float) - f[model.features].to_numpy(float))))
            assert np.array_equal(np.isnan(got[model.features].to_numpy(float)), np.isnan(f[model.features].to_numpy(float)))
            assert out["LargestFeatureDifference"] < 1e-8
        assert err < 1e-8
        report[f"Reproduce {label}"] = out

    actual = results.set_index("FixtureNumber").ActualKickoff
    targets = current_schedule()[["FixtureNumber", "HomeTeam", "AwayTeam"]]
    targets = targets[targets.FixtureNumber.isin(actual.index) & (targets.FixtureNumber > 20)]
    targets = targets.assign(Kickoff=targets.FixtureNumber.map(actual)).sort_values(["Kickoff", "FixtureNumber"])
    full, old = make_engine(results), make_engine(results, OLD_RULE)
    trunc_fail, scramble_fail, control, affected, day_fail = [], [], [], [], []
    for x in targets.itertuples(index=False):
        issue = x.Kickoff - pd.Timedelta(hours=24)
        early = list(full.build(x.HomeTeam, x.AwayTeam, x.Kickoff, issue).values())
        hidden = results.ActualKickoff > issue - full.known_after
        for ledger in [results[~hidden], *(scrambled(results, hidden, np.random.default_rng([99, s, x.FixtureNumber])) for s in range(SEEDS))]:
            if not same(early, list(make_engine_cached(full, ledger).build(x.HomeTeam, x.AwayTeam, x.Kickoff, issue).values())):
                day_fail.append(x.FixtureNumber)
        args = (x.HomeTeam, x.AwayTeam, x.Kickoff)
        base = list(full.build(*args).values())
        unknown = results.ActualKickoff > x.Kickoff - full.known_after
        assert unknown[results.FixtureNumber == x.FixtureNumber].all()
        if not same(base, list(make_engine_cached(full, results[~unknown]).build(*args).values())):
            trunc_fail.append(x.FixtureNumber)
        old_base = list(old.build(*args).values())
        if len(old.known(x.Kickoff)) != len(full.known(x.Kickoff)):
            affected.append(x.FixtureNumber)
        hit = False
        for seed in range(SEEDS):
            r = scrambled(results, unknown, np.random.default_rng([seed, x.FixtureNumber]))
            if not same(base, list(make_engine_cached(full, r).build(*args).values())):
                scramble_fail.append(x.FixtureNumber)
            hit |= not same(old_base, list(make_engine_cached(old, r).build(*args).values()))
        if hit:
            control.append(x.FixtureNumber)
    report["Fixtures tested"] = len(targets)
    report["Truncation failures"] = trunc_fail
    report["Scramble failures"] = sorted(set(scramble_fail))
    report["Scramble seeds"] = SEEDS
    report["24-hour cut-off failures"] = sorted(set(day_fail))
    report["Fixtures where the old rule admits results the 150-minute rule excludes"] = affected
    report["Control: fixtures where the scramble test catches the old rule"] = control
    ok = not trunc_fail and not scramble_fail and not day_fail and bool(control) and set(control) <= set(affected)
    report["Status"] = "PASS" if ok else "FAIL"
    EVALUATION.mkdir(parents=True, exist_ok=True)
    (EVALUATION / "leakage_test_report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    assert ok, "Leakage test failed: do not score"


def make_engine_cached(engine, results):
    """Same clubs and starting Elo, different ledger."""
    return type(engine)(results, engine.teams, engine.start_elo, engine.known_after)


if __name__ == "__main__":
    main()
