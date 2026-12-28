"""Replay fixtures 21 onwards in kickoff order. Every row is labelled REPLAY and carries its real generation time."""
from datetime import datetime, timezone

import pandas as pd

from season_engine import FORECASTS, PROBS, FrozenModel, load_results, load_schedule, make_engine


def confidence(row):
    p = sorted(row[c] for c in PROBS)
    if p[2] >= 0.60 and p[2] - p[1] >= 0.25:
        return "Strong"
    return "Moderate" if p[2] >= 0.45 and p[2] - p[1] >= 0.12 else "Low"


def forecast(fixtures, engine, model):
    feats = engine.feature_table(fixtures, model.features)
    base = fixtures[["FixtureNumber", "Season", "Kickoff", "OfficialHomeTeam", "OfficialAwayTeam",
                     "HomeTeam", "AwayTeam"]].reset_index(drop=True)
    out = pd.concat([base, feats[["KnowledgeCutoff", "ResultsAvailableBeforeFixture"]], model.predict(feats)], axis=1)
    p = out[PROBS].to_numpy()
    out["MostLikelyOutcome"] = [("H", "D", "A")[i] for i in p.argmax(axis=1)]
    out["MostLikelyOutcomeProbability"] = p.max(axis=1)
    out["ModelFavourite"] = [r.OfficialHomeTeam if r.MostLikelyOutcome == "H" else
                             r.OfficialAwayTeam if r.MostLikelyOutcome == "A" else "Draw" for r in out.itertuples()]
    out["Confidence"] = out.apply(confidence, axis=1)
    out["MissingFeaturesImputed"] = feats[model.features].isna().sum(axis=1)
    return out, feats[model.features]


def main():
    s = load_schedule()
    todo = s[(s.KickoffStatus == "Played") & (s.FixtureNumber > 20)]
    out, feats = forecast(todo, make_engine(load_results()), FrozenModel())
    now = datetime.now(timezone.utc)
    out.insert(1, "Label", "REPLAY")
    out["ForecastGeneratedUTC"] = now.isoformat()
    path = FORECASTS / f"replay_forecasts_{now:%Y%m%dT%H%M%SZ}.csv"
    assert not path.exists()
    pd.concat([out, feats], axis=1).to_csv(path, index=False, lineterminator="\n")
    print(f"{path.name}: {len(out)} fixtures, {out.FixtureNumber.min()}-{out.FixtureNumber.max()}")


if __name__ == "__main__":
    main()
