"""Score LIVE and REPLAY forecasts as set out in docs/evaluation_protocol_2026_27.md."""
import json

import numpy as np
import pandas as pd

from replay_2026_27 import confidence
from season_engine import CLOSING_ODDS, EVALUATION, FORECASTS, HISTORY, PROBS, XG, load_results, load_schedule

LIVE = ["live_forecast_snapshot_20260809T183159Z.csv", "live_forecast_snapshot_20260828T133549Z.csv"]
MARKET = ["Market_H", "Market_D", "Market_A"]
PROMOTED = {"Coventry", "Hull", "Ipswich"}
DRAWS, SEED, SMALL = 10_000, 42, 50


def load():
    keep = ["FixtureNumber", "Label", *XG, *PROBS, "ForecastGeneratedUTC"]
    live = pd.concat([pd.read_csv(FORECASTS / f) for f in LIVE]).assign(Label="LIVE")
    replay = pd.read_csv(sorted(FORECASTS.glob("replay_forecasts_*.csv"))[-1])
    d = pd.concat([live[keep], replay[keep]], ignore_index=True)
    s = load_schedule()[["FixtureNumber", "Matchweek"]]
    d = d.merge(load_results(), on="FixtureNumber", validate="one_to_one").merge(s, on="FixtureNumber")
    o = pd.read_csv(CLOSING_ODDS)
    q = 1 / o[["AvgCH", "AvgCD", "AvgCA"]].to_numpy()
    o[MARKET] = q / q.sum(axis=1, keepdims=True)
    d = d.merge(o[["FixtureNumber", *MARKET]], on="FixtureNumber", how="left")
    late = pd.to_datetime(d.ForecastGeneratedUTC, utc=True) >= d.ActualKickoff.dt.tz_localize("Europe/London")
    assert not late[d.Label == "LIVE"].any() and late[d.Label == "REPLAY"].all(), "Label contradicts timestamps"
    d["Confidence"] = d.apply(confidence, axis=1)
    d["Promoted"] = d.HomeTeam.isin(PROMOTED) | d.AwayTeam.isin(PROMOTED)
    y = d.FTR.map({"H": 0, "D": 1, "A": 2}).to_numpy()
    rates = pd.read_csv(HISTORY).FTR.value_counts(normalize=True)[["H", "D", "A"]].to_numpy()
    n = len(d)
    for name, p in {"Model": d[PROBS].to_numpy(), "Uniform": np.full((n, 3), 1 / 3),
                    "Baseline": np.tile(rates, (n, 1)), "Market": d[MARKET].to_numpy()}.items():
        d[f"LL_{name}"] = -np.log(p[np.arange(n), y])
        d[f"Brier_{name}"] = ((p - np.eye(3)[y]) ** 2).sum(axis=1)
        hit = (p.argmax(axis=1) == y).astype(float) if name != "Uniform" else np.full(n, np.nan)
        d[f"Hit_{name}"] = np.where(np.isnan(p).any(axis=1), np.nan, hit)
    d["ProbabilityOfResult"] = d[PROBS].to_numpy()[np.arange(n), y]
    return d.sort_values(["ActualKickoff", "FixtureNumber"], kind="mergesort").reset_index(drop=True), rates


def interval(gap, weeks=None):
    rng, gap = np.random.default_rng(SEED), np.asarray(gap)
    if weeks is None:
        means = gap[rng.integers(0, len(gap), (DRAWS, len(gap)))].mean(axis=1)
    else:
        g = pd.DataFrame({"g": gap, "w": np.asarray(weeks)}).groupby("w").g.agg(["sum", "size"]).to_numpy()
        i = rng.integers(0, len(g), (DRAWS, len(g)))
        means = g[i, 0].sum(axis=1) / g[i, 1].sum(axis=1)
    return [float(x) for x in np.percentile(means, [2.5, 97.5])]


def summarise(d):
    m = d[d.LL_Market.notna()]
    out = {"Matches": len(d), "MatchesWithClosingOdds": len(m), "SmallSample": len(d) < SMALL}
    for metric in ("LL", "Brier", "Hit"):
        for name in ("Model", "Baseline", "Uniform"):
            out[f"{metric}_{name}"] = d[f"{metric}_{name}"].mean()
        out[f"{metric}_Model_OnMarketMatches"] = m[f"{metric}_Model"].mean()
        out[f"{metric}_Market"] = m[f"{metric}_Market"].mean()
    for name, x in (("Baseline", d), ("Market", m)):
        gap = x.LL_Model - x[f"LL_{name}"]
        out[f"Gap_{name}"] = gap.mean()
        out[f"Gap_{name}_Low"], out[f"Gap_{name}_High"] = interval(gap)
        if x.Matchweek.nunique() >= 5:
            out[f"Gap_{name}_WeekLow"], out[f"Gap_{name}_WeekHigh"] = interval(gap, x.Matchweek)
    return out


def calibration(d, label):
    rows = []
    for name, cols in (("Model", PROBS), ("Market", MARKET)):
        x = d[d[cols[0]].notna()]
        p = x[cols].to_numpy().ravel()
        hit = np.stack([x.FTR == k for k in "HDA"], axis=1).ravel()
        b = np.minimum((p * 10).astype(int), 9)
        for k in range(10):
            if (b == k).any():
                rows.append({"Set": label, "Forecaster": name, "Bin": f"{k * 10}-{k * 10 + 10}%", "Count": int((b == k).sum()),
                             "MeanForecast": p[b == k].mean(), "ObservedRate": hit[b == k].mean()})
    return rows


def main():
    d, rates = load()
    sets = {"LIVE": d[d.Label == "LIVE"], "REPLAY": d[d.Label == "REPLAY"], "COMBINED": d}
    summary = pd.DataFrame([{"Set": k, **summarise(v)} for k, v in sets.items()])
    splits = {"Matchweeks 1-5": d[d.Matchweek <= 5], "Matchweeks 6+": d[d.Matchweek > 5],
              "Promoted club involved": d[d.Promoted], "No promoted club": d[~d.Promoted],
              **{f"{c} confidence": d[d.Confidence == c] for c in ("Strong", "Moderate", "Low")}}
    split = pd.DataFrame([{"Split": k, "Live": (v.Label == "LIVE").sum(), **summarise(v)} for k, v in splits.items()])
    cal = pd.DataFrame([r for k, v in sets.items() for r in calibration(v, k)])
    order = d.sort_values("ProbabilityOfResult")
    calls = pd.concat([order.tail(3).iloc[::-1].assign(Call="Best"), order.head(3).assign(Call="Worst")])[
        ["Call", "FixtureNumber", "Label", "ActualKickoff", "HomeTeam", "AwayTeam", "FTHG", "FTAG", *PROBS,
         "ProbabilityOfResult", *MARKET, "LL_Model"]]
    m = d[d.LL_Market.notna()].reset_index(drop=True)
    running = m[["FixtureNumber", "Label", "Matchweek", "ActualKickoff"]].copy()
    for name in ("Model", "Market", "Baseline"):
        running[name] = m[f"LL_{name}"].expanding().mean()
    EVALUATION.mkdir(parents=True, exist_ok=True)
    for name, frame in {"scored_fixtures": d, "summary": summary, "splits": split, "calibration": cal,
                        "best_and_worst_calls": calls, "running_log_loss": running}.items():
        frame.to_csv(EVALUATION / f"{name}.csv", index=False, lineterminator="\n")
    (EVALUATION / "run_info.json").write_text(json.dumps({
        "BaselineRates_HDA": rates.tolist(), "BootstrapDraws": DRAWS, "Seed": SEED,
        "ReplayFile": sorted(FORECASTS.glob("replay_forecasts_*.csv"))[-1].name}, indent=2) + "\n")
    pd.set_option("display.width", 200)
    print("Baseline H/D/A:", rates.round(4))
    print(summary.set_index("Set").T.to_string(float_format="{:.4f}".format))
    print(split.set_index("Split").T.to_string(float_format="{:.4f}".format))
    print(cal[cal.Set == "COMBINED"].to_string(index=False, float_format="{:.3f}".format))
    print(calls.to_string(index=False, float_format="{:.3f}".format))


if __name__ == "__main__":
    main()
