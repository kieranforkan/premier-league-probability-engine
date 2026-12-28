"""Score the season as set out in docs/prospective_evaluation.md and write every evaluation table.

Forecasts come from the hash-chained records: live.jsonl is prospective, replay.jsonl is retrospective.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd
from scipy import stats

from season_engine import (CLOSING_ODDS, EVALUATION, HISTORY, MARKET_ODDS, PROBS, ROOT, FrozenModel, confidence,
                           current_schedule, forecast, load_results, make_engine)

sys.path.insert(0, str(ROOT / "prospective"))
from ledger import Ledger, of_record  # noqa: E402
from run import status, verify  # noqa: E402

MODEL_ID = "reference-2026-27-v1"
ORIGINAL_LIVE, FIRST_RECORDED = 20, 171
CLOSING, OPENING = ["Closing_H", "Closing_D", "Closing_A"], ["Opening_H", "Opening_D", "Opening_A"]
BENCHMARKS = ("Historical", "Opening", "Closing")
SETS = ("Prospective", "Retrospective", "Combined")
PROMOTED = {"Coventry", "Hull", "Ipswich"}
DRAWS, SEED, SMALL, ROLLING = 10_000, 42, 50, 50
HISTORY_FILE = EVALUATION / "weekly_history.csv"


def implied(odds: np.ndarray) -> np.ndarray:
    q = 1 / odds
    return q / q.sum(axis=1, keepdims=True)


def collect(results: pd.DataFrame) -> pd.DataFrame:
    """One forecast per played match: the live forecast of record for the actual kickoff, otherwise the replay."""
    live, replay = Ledger("live").read(), {r["fixture"]: r for r in Ledger("replay").read()}
    rows = []
    for r in results.itertuples():
        n, kickoff = r.FixtureNumber, r.ActualKickoff.tz_localize("Europe/London").tz_convert("UTC").to_pydatetime()
        f = of_record(live, n, kickoff, MODEL_ID)
        kind = "Prospective" if f else "Retrospective"
        f = f or replay.get(n)
        assert f, f"Fixture {n} was played but has no forecast on record"
        cohort = ("Original live" if n <= ORIGINAL_LIVE else "Recorded from matchweek 18") if kind == "Prospective" else \
            ("Missed" if n >= FIRST_RECORDED else "Walk-forward")
        rows.append({"FixtureNumber": n, "Evaluation": kind, "Cohort": cohort, "RecordHash": f["hash"], "HomeExpectedGoals": f["expected_goals"]["home"],
                     "AwayExpectedGoals": f["expected_goals"]["away"], **{c: f["probabilities"][o] for o, c in zip("HDA", PROBS)}, "ForecastGeneratedUTC": f["generated_utc"]})
    return pd.DataFrame(rows)


def market_odds() -> pd.DataFrame:
    """Early and closing average odds. Matches read before the source file was stored have closing odds only."""
    first = pd.read_csv(CLOSING_ODDS)[["FixtureNumber", "AvgCH", "AvgCD", "AvgCA"]]
    if not MARKET_ODDS.exists():
        return first.assign(AvgH=np.nan, AvgD=np.nan, AvgA=np.nan)
    o = pd.read_csv(MARKET_ODDS)
    return pd.concat([o, first[~first.FixtureNumber.isin(o.FixtureNumber)]], ignore_index=True)


def load() -> tuple[pd.DataFrame, np.ndarray]:
    results = load_results()
    d = collect(results).merge(results, on="FixtureNumber", validate="one_to_one")
    d = d.merge(current_schedule()[["FixtureNumber", "Matchweek"]], on="FixtureNumber")
    o = market_odds()
    for cols, raw in ((OPENING, ["AvgH", "AvgD", "AvgA"]), (CLOSING, ["AvgCH", "AvgCD", "AvgCA"])):
        o[cols] = implied(o[raw].to_numpy(float))
    d = d.merge(o[["FixtureNumber", *OPENING, *CLOSING]], on="FixtureNumber", how="left")
    made = pd.to_datetime(d.ForecastGeneratedUTC, utc=True, format="ISO8601")
    before = made < d.ActualKickoff.dt.tz_localize("Europe/London")
    assert before[d.Evaluation == "Prospective"].all(), "A prospective forecast was made after kickoff"
    assert not before[d.Evaluation == "Retrospective"].any(), "A retrospective forecast is dated before kickoff"
    d["Confidence"] = d.apply(confidence, axis=1)
    d["Promoted"] = d.HomeTeam.isin(PROMOTED) | d.AwayTeam.isin(PROMOTED)
    rates = pd.read_csv(HISTORY).FTR.value_counts(normalize=True)[["H", "D", "A"]].to_numpy()
    y, n = d.FTR.map({"H": 0, "D": 1, "A": 2}).to_numpy(), len(d)
    for name, p in {"Model": d[PROBS].to_numpy(), "Historical": np.tile(rates, (n, 1)),
                    "Opening": d[OPENING].to_numpy(), "Closing": d[CLOSING].to_numpy()}.items():
        d[f"LL_{name}"] = -np.log(p[np.arange(n), y])
        d[f"Brier_{name}"] = ((p - np.eye(3)[y]) ** 2).sum(axis=1)
        absent = np.isnan(p).any(axis=1)
        d[f"Hit_{name}"] = np.where(absent, np.nan, np.where(absent[:, None], 0, p).argmax(axis=1) == y)
    d["ProbabilityOfResult"] = d[PROBS].to_numpy()[np.arange(n), y]
    # Reports are weekly, so a result belongs to the Monday-to-Sunday week in which it was played.
    d["WeekEnding"] = (d.ActualKickoff.dt.normalize() + pd.to_timedelta(6 - d.ActualKickoff.dt.day_of_week, unit="D")).dt.date
    return d.sort_values(["ActualKickoff", "FixtureNumber"], kind="mergesort").reset_index(drop=True), rates


# ---------------------------------------------------------------- inference
def resample(values: np.ndarray, weeks=None) -> np.ndarray:
    """Bootstrap means of each column of values, by match or by whole matchweek."""
    rng, values = np.random.default_rng(SEED), np.asarray(values, float).reshape(len(values), -1)
    if weeks is None:
        i = rng.integers(0, len(values), (DRAWS, len(values)))
        return np.stack([c[i].mean(axis=1) for c in values.T], axis=1)
    g = pd.DataFrame(values).assign(w=np.asarray(weeks)).groupby("w")
    total, size = g.sum().to_numpy(), g.size().to_numpy()
    i = rng.integers(0, len(size), (DRAWS, len(size)))
    return total[i].sum(axis=1) / size[i].sum(axis=1)[:, None]


def interval(x: np.ndarray) -> tuple[float, float]:
    return tuple(float(v) for v in np.percentile(x, [2.5, 97.5]))


def summarise(d: pd.DataFrame) -> dict:
    out = {"Matches": len(d), "SmallSample": len(d) < SMALL}
    for metric in ("LL", "Brier", "Hit"):
        out[f"{metric}_Model"] = d[f"{metric}_Model"].mean()
    for b in BENCHMARKS:
        x = d[d[f"LL_{b}"].notna()]
        out[f"Matches_{b}"] = len(x)
        if x.empty:
            continue
        for metric in ("LL", "Brier", "Hit"):
            out[f"{metric}_{b}"] = x[f"{metric}_{b}"].mean()
            out[f"{metric}_ModelOn{b}"] = x[f"{metric}_Model"].mean()
            out[f"{metric}_HistoricalOn{b}"] = x[f"{metric}_Historical"].mean()
        gap = (x.LL_Model - x[f"LL_{b}"]).to_numpy()
        out[f"Gap_{b}"] = gap.mean()
        out[f"Percent_{b}"] = 100 * gap.mean() / x[f"LL_{b}"].mean()
        if len(x) >= 10:
            out[f"Gap_{b}_Low"], out[f"Gap_{b}_High"] = interval(resample(gap))
            out[f"Gap_{b}_SD"] = gap.std(ddof=1)
            out[f"Gap_{b}_P"] = float(stats.ttest_1samp(gap, 0).pvalue)
        if x.Matchweek.nunique() >= 5:
            out[f"Gap_{b}_WeekLow"], out[f"Gap_{b}_WeekHigh"] = interval(resample(gap, x.Matchweek))
    for b in ("Opening", "Closing"):
        x = d[d[f"LL_{b}"].notna()]
        if len(x) >= SMALL:
            c = x[["LL_Historical", "LL_Model", f"LL_{b}"]].to_numpy()
            h, m, k = c.mean(axis=0)
            out[f"GapClosed_{b}"] = 100 * (h - m) / (h - k)
            boot = resample(c, x.Matchweek)
            share = 100 * (boot[:, 0] - boot[:, 1]) / (boot[:, 0] - boot[:, 2])
            usable = boot[:, 0] > boot[:, 2]
            if usable.mean() > 0.975:
                out[f"GapClosed_{b}_Low"], out[f"GapClosed_{b}_High"] = interval(share[usable])
    return out


def wilson(k: int, n: int) -> tuple[float, float]:
    r = stats.binomtest(int(k), int(n)).proportion_ci(method="wilson")
    return float(r.low), float(r.high)


def calibration(d: pd.DataFrame, label: str) -> tuple[list, list, dict]:
    bins, outcomes, errors = [], [], {}
    for name, cols in (("Model", PROBS), ("Closing", CLOSING)):
        x = d[d[cols[0]].notna()]
        if x.empty:
            continue
        p, hit = x[cols].to_numpy(), np.stack([x.FTR == k for k in "HDA"], axis=1)
        for i, k in enumerate(("Home win", "Draw", "Away win")):
            lo, hi = wilson(hit[:, i].sum(), len(x))
            outcomes.append({"Set": label, "Forecaster": name, "Outcome": k, "Matches": len(x), "MeanForecast": p[:, i].mean(),
                             "ObservedRate": hit[:, i].mean(), "Low": lo, "High": hi})
        p, hit = p.ravel(), hit.ravel()
        b, error = np.minimum((p * 10).astype(int), 9), 0.0
        for k in np.unique(b):
            q = b == k
            lo, hi = wilson(hit[q].sum(), q.sum())
            error += q.mean() * abs(p[q].mean() - hit[q].mean())
            bins.append({"Set": label, "Forecaster": name, "Bin": f"{k * 10}-{k * 10 + 10}%", "Count": int(q.sum()),
                         "MeanForecast": p[q].mean(), "ObservedRate": hit[q].mean(), "Low": lo, "High": hi})
        errors[f"CalibrationError_{name}"] = error
    return bins, outcomes, errors


def weekly(d: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for week, x in d.groupby("WeekEnding"):
        upto = d[d.WeekEnding <= week]
        row = {"WeekEnding": week, "Matches": len(x), "Prospective": int((x.Evaluation == "Prospective").sum()),
               "Retrospective": int((x.Evaluation == "Retrospective").sum()), "Accuracy": x.Hit_Model.mean(),
               "Brier": x.Brier_Model.mean()}
        for scope, y in (("Week", x), ("Cumulative", upto)):
            row[f"{scope}Model"], row[f"{scope}Historical"] = y.LL_Model.mean(), y.LL_Historical.mean()
            z = y[y.LL_Closing.notna()]
            row[f"{scope}MatchesWithClosing"] = len(z)
            row[f"{scope}ModelOnClosing"], row[f"{scope}Closing"] = z.LL_Model.mean(), z.LL_Closing.mean()
        rows.append(row)
    return pd.DataFrame(rows)


def running(d: pd.DataFrame) -> pd.DataFrame:
    """Cumulative and rolling log loss on matches with closing odds, so all lines cover the same matches."""
    m = d[d.LL_Closing.notna()].reset_index(drop=True)
    out = m[["FixtureNumber", "Evaluation", "Cohort", "Matchweek", "ActualKickoff"]].copy()
    out.insert(0, "Match", range(1, len(m) + 1))
    for b in ("Model", "Closing", "Historical"):
        out[f"Cumulative{b}"] = m[f"LL_{b}"].expanding().mean()
        out[f"Rolling{b}"] = m[f"LL_{b}"].rolling(ROLLING).mean()
    gap = m.LL_Model - m.LL_Closing
    half = 1.96 * gap.expanding(10).std() / np.sqrt(np.arange(1, len(m) + 1))
    out["CumulativeGap"], out["GapLow"], out["GapHigh"] = gap.expanding().mean(), gap.expanding().mean() - half, gap.expanding().mean() + half
    return out


def horizon(d: pd.DataFrame, results: pd.DataFrame) -> dict:
    """Rescore the retrospective fixtures with the data cut-off 24 hours before kickoff."""
    r = d[(d.Evaluation == "Retrospective") & (d.Cohort == "Walk-forward")]
    actual = results.set_index("FixtureNumber").ActualKickoff
    s = current_schedule()
    s = s[s.FixtureNumber.isin(r.FixtureNumber)].assign(Kickoff=lambda t: t.FixtureNumber.map(actual))
    out, _ = forecast(s, make_engine(results), FrozenModel(), as_of=lambda k: k - pd.Timedelta(hours=24))
    x = out[["FixtureNumber", *PROBS]].merge(r[["FixtureNumber", "FTR", "LL_Model", *PROBS]], on="FixtureNumber", suffixes=("_24", ""))
    y = x.FTR.map({"H": 0, "D": 1, "A": 2}).to_numpy()
    early = -np.log(x[[c + "_24" for c in PROBS]].to_numpy()[np.arange(len(x)), y])
    move = np.abs(x[[c + "_24" for c in PROBS]].to_numpy() - x[PROBS].to_numpy())
    return {"Matches": len(x), "LogLossAtKickoffCutoff": x.LL_Model.mean(), "LogLossAt24HourCutoff": float(early.mean()),
            "LargestProbabilityChange": float(move.max()), "FixturesWithAnyChange": int((move.max(axis=1) > 1e-12).sum())}


# ---------------------------------------------------------------- outputs
def main(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    d, rates = load()
    results, state = load_results(), status(now)
    sets = {"Prospective": d[d.Evaluation == "Prospective"], "Retrospective": d[d.Evaluation == "Retrospective"], "Combined": d}
    cohorts = {"Original live": d[d.Cohort == "Original live"], "Recorded from matchweek 18": d[d.Cohort == "Recorded from matchweek 18"],
               "Walk-forward": d[d.Cohort == "Walk-forward"], "Missed": d[d.Cohort == "Missed"]}
    cal = {k: calibration(v, k) for k, v in sets.items()}
    summary = pd.DataFrame([{"Set": k, **summarise(v), **cal[k][2]} for k, v in sets.items()])
    cohort = pd.DataFrame([{"Cohort": k, **summarise(v)} for k, v in cohorts.items() if len(v)])
    groups = {"Matchweeks 1-5": d[d.Matchweek <= 5], "Matchweeks 6 onwards": d[d.Matchweek > 5],
              "Promoted club involved": d[d.Promoted], "No promoted club": d[~d.Promoted],
              **{f"{c} confidence": d[d.Confidence == c] for c in ("Strong", "Moderate", "Low")}}
    split = pd.DataFrame([{"Split": k, "Prospective": int((v.Evaluation == "Prospective").sum()), **summarise(v)}
                          for k, v in groups.items() if len(v)])
    order = d.sort_values("ProbabilityOfResult")
    calls = pd.concat([order.tail(3).iloc[::-1].assign(Call="Best"), order.head(3).assign(Call="Worst")])[
        ["Call", "FixtureNumber", "Evaluation", "ActualKickoff", "HomeTeam", "AwayTeam", "FTHG", "FTAG", *PROBS,
         "ProbabilityOfResult", *CLOSING, "LL_Model"]]
    tables = {"scored_fixtures": d, "summary": summary, "cohorts": cohort, "splits": split,
              "calibration": pd.DataFrame([r for v in cal.values() for r in v[0]]),
              "outcome_calibration": pd.DataFrame([r for v in cal.values() for r in v[1]]),
              "weekly_performance": weekly(d), "running_performance": running(d), "best_and_worst_calls": calls}
    EVALUATION.mkdir(parents=True, exist_ok=True)
    for name, t in tables.items():
        t.to_csv(EVALUATION / f"{name}.csv", index=False, lineterminator="\n")

    # One row per report date. A rerun on the same date replaces that date's row only.
    date = str(pd.Timestamp(now).tz_convert("Europe/London").date())
    row = {"ReportDate": date, "MatchesPlayed": len(d), "ProspectiveIssued": state["fixtures_forecast"]}
    for r in summary.to_dict("records"):
        for c in ("Matches", "Matches_Closing", "LL_Model", "LL_ModelOnClosing", "LL_Closing", "Gap_Closing", "Gap_Closing_WeekLow",
                  "Gap_Closing_WeekHigh", "Gap_Historical", "Brier_Model", "Hit_Model", "GapClosed_Closing"):
            row[f"{r['Set']}_{c}"] = r.get(c, np.nan)
    past = pd.read_csv(HISTORY_FILE) if HISTORY_FILE.exists() else pd.DataFrame()
    past = past[past.ReportDate != date] if len(past) else past
    pd.concat([x for x in (past, pd.DataFrame([row])) if len(x)]).sort_values("ReportDate").to_csv(
        HISTORY_FILE, index=False, lineterminator="\n")

    info = {"GeneratedUTC": now.isoformat(timespec="seconds"), "ReportDate": date,
            "MatchesPlayed": len(d), "MatchesInSeason": 380, "LatestMatch": str(d.ActualKickoff.max()),
            "ProspectiveForecastsIssued": state["fixtures_forecast"],
            "ProspectiveForecastsAwaitingResult": len({r["fixture"] for r in Ledger("live").read()} - set(results.FixtureNumber)),
            "MissedFixtures": state["missed"], "SupersededForecasts": state["superseded_forecasts"], "UnscheduledFixtures": state["no_date"],
            "HistoricalRates_HDA": rates.tolist(), "Bootstrap": {"Draws": DRAWS, "Seed": SEED},
            "HorizonCheck": horizon(d, results), "RecordHeads": verify()}
    (EVALUATION / "run_info.json").write_text(json.dumps(info, indent=2, default=int) + "\n")
    return info


if __name__ == "__main__":
    print(json.dumps(main(), indent=2, default=int))
    pd.set_option("display.width", 200)
    print(pd.read_csv(EVALUATION / "summary.csv").set_index("Set").T.to_string(float_format="{:.4f}".format))
