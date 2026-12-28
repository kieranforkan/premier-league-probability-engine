"""Forecast each club's next unplayed fixture, save a UTC-stamped snapshot and refresh the app's file."""
from datetime import datetime, timezone

import pandas as pd

from replay_2026_27 import forecast
from season_engine import FORECASTS, KNOWN_AFTER, FrozenModel, load_results, load_schedule, make_engine


def main():
    results, schedule = load_results(), load_schedule()
    pending = schedule[~schedule.FixtureNumber.isin(results.FixtureNumber)]
    first = {}
    for r in pending.itertuples():
        first.setdefault(r.HomeTeam, r.FixtureNumber)
        first.setdefault(r.AwayTeam, r.FixtureNumber)
    ready = pending[[first[r.HomeTeam] == r.FixtureNumber == first[r.AwayTeam] for r in pending.itertuples()]]
    assert (ready.KickoffStatus == "Confirmed").all()
    now = datetime.now(timezone.utc)
    now_uk = pd.Timestamp(now).tz_convert("Europe/London").tz_localize(None)
    assert (results.ActualKickoff <= now_uk - KNOWN_AFTER).all()
    out, feats = forecast(ready, make_engine(results), FrozenModel())
    out["ForecastGeneratedUTC"] = now.isoformat()
    label = ["LIVE" if k > now_uk else "REPLAY" for k in out.Kickoff]

    stamp = f"{now:%Y%m%dT%H%M%SZ}"
    app = FORECASTS / "current_live_forecasts.csv"
    columns = pd.read_csv(app, nrows=0).columns.drop("ForecastLabel", errors="ignore").tolist()
    table = out[columns].assign(ForecastLabel=label)
    snapshot = FORECASTS / f"live_forecast_snapshot_{stamp}.csv"
    features = FORECASTS / f"live_features_{stamp}.csv"
    assert not snapshot.exists() and not features.exists()
    table.to_csv(snapshot, index=False, lineterminator="\n")
    pd.concat([out[["FixtureNumber", "Kickoff", "HomeTeam", "AwayTeam", "ResultsAvailableBeforeFixture",
                    "MissingFeaturesImputed"]], feats], axis=1).to_csv(features, index=False, lineterminator="\n")
    table.to_csv(app, index=False, lineterminator="\n")
    print(snapshot.name, "| first kickoff (UK):", out.Kickoff.min())
    print(out.assign(Label=label)[["FixtureNumber", "Label", "Kickoff", "HomeTeam", "AwayTeam", "ResultsAvailableBeforeFixture",
          "HomeExpectedGoals", "AwayExpectedGoals", "Probability_H", "Probability_D", "Probability_A", "ModelFavourite",
          "Confidence", "MissingFeaturesImputed"]].to_string(index=False, float_format="{:.3f}".format))


if __name__ == "__main__":
    main()
