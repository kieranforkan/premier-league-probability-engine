"""Issue prospective forecasts about 24 hours before each kickoff.

A fixture is due once its kickoff is at most WINDOW hours away and no forecast
has been issued at the standard lead time for that kickoff. Results count only
if they kicked off at least 150 minutes before the moment of issue. Fixtures
that have kicked off are never forecast here.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import datetime, timezone

import pandas as pd

import forecast_log as log
from season_data import refresh, uk_now
from season_engine import (FORECASTS, KNOWN_AFTER, LEDGER, PROBS, PROSPECTIVE, ROOT, XG, FrozenModel, bundle_sha256,
                           confidence, forecast, load_results, load_schedule, make_engine, outcome, sha256_file)

WINDOW = 24.5          # hours before kickoff at which a fixture becomes due
SAFETY = pd.Timedelta(minutes=5)
WAIT_UNTIL = 3.0       # hours before kickoff at which an unfinished earlier match no longer delays issue
STALE_ALLOWED = 6.0    # use the last good schedule if the feed is down and kickoff is this close
MODEL_VERSION = "independent-poisson-2026-27-frozen"


def utc(ts: pd.Timestamp) -> str:
    return "" if pd.isna(ts) else ts.tz_localize("Europe/London").tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def due(schedule, results, issued, now, window=WINDOW):
    """Return (fixtures to forecast now, fixtures waiting for an earlier match to be recorded)."""
    s = schedule[(schedule.KickoffStatus == "Scheduled") & ~schedule.FixtureNumber.isin(results.FixtureNumber)]
    lead = (s.Kickoff - now) / pd.Timedelta(hours=1)
    ready, waiting = [], []
    for x in s[(s.Kickoff > now + SAFETY) & (lead <= window)].itertuples():
        current = log.of_record(issued, x.FixtureNumber, x.Kickoff)
        hours = (x.Kickoff - now) / pd.Timedelta(hours=1)
        if current is not None and (current.LeadHours <= log.STANDARD_LEAD or hours > log.STANDARD_LEAD):
            continue
        clubs = {x.HomeTeam, x.AwayTeam}
        earlier = s[(s.Kickoff < x.Kickoff) & (s.HomeTeam.isin(clubs) | s.AwayTeam.isin(clubs))]
        (waiting if len(earlier) and hours > WAIT_UNTIL else ready).append(x.FixtureNumber)
    return s[s.FixtureNumber.isin(ready)], waiting


def code_version() -> str:
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "unknown"


def issue(fixtures, results, status, now: datetime) -> pd.DataFrame:
    now_uk = uk_now(now)
    assert (fixtures.Kickoff > now_uk).all(), "Refusing to forecast a match that has kicked off"
    out, feats = forecast(fixtures, make_engine(results), FrozenModel(), as_of=now_uk)
    stamp = f"{now:%Y%m%dT%H%M%SZ}"
    path = PROSPECTIVE / f"features_{stamp}.csv"
    PROSPECTIVE.mkdir(parents=True, exist_ok=True)
    assert not path.exists()
    pd.concat([out[["FixtureNumber", "Kickoff", "HomeTeam", "AwayTeam"]], feats], axis=1).to_csv(
        path, index=False, lineterminator="\n")
    before = log.load().groupby("FixtureNumber").Sequence.max()
    weeks = fixtures.set_index("FixtureNumber").Matchweek
    shared = {"ForecastGeneratedUTC": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "DataCutoffUTC": utc(now_uk - KNOWN_AFTER),
              "InputStatus": status, "ModelVersion": MODEL_VERSION, "ModelBundleSHA256": bundle_sha256(),
              "ResultsLedgerSHA256": sha256_file(LEDGER), "FeatureFile": path.name, "CodeVersion": code_version()}
    rows = []
    for r in out.sort_values(["Kickoff", "FixtureNumber"]).to_dict("records"):
        n = int(before.get(r["FixtureNumber"], 0)) + 1
        rows.append({**r, **shared, "ForecastID": f"2026-27-{r['FixtureNumber']:03d}-{n}", "Sequence": n,
                     "Matchweek": int(weeks[r["FixtureNumber"]]), "ScheduledKickoffUTC": utc(r["Kickoff"]),
                     "LeadHours": round((r["Kickoff"] - now_uk) / pd.Timedelta(hours=1), 2),
                     "ResultsUsed": r["ResultsAvailableBeforeFixture"], "LatestResultUsedUTC": utc(r["LatestResultUsed"])})
        assert abs(sum(r[c] for c in PROBS) - 1) < 1e-9
    log.append(rows)
    log.record_protected()
    return out


def publish_current(schedule, results) -> int:
    """Refresh the application's table: forecasts for matches not yet played, or the latest round issued."""
    d = log.load()
    if d.empty:
        return 0
    k = schedule.set_index("FixtureNumber").Kickoff
    picks = [log.of_record(d, n, k[n]) for n in d.FixtureNumber.unique()]
    x = pd.DataFrame([p for p in picks if p is not None])
    upcoming = x[~x.FixtureNumber.isin(results.FixtureNumber)]
    x = upcoming if len(upcoming) else x[x.Matchweek == x.Matchweek.max()]
    x = x.assign(Season="2026-27", Kickoff=x.FixtureNumber.map(k), ResultsAvailableBeforeFixture=x.ResultsUsed)
    p = x[PROBS].to_numpy()
    x["MostLikelyOutcome"] = [("H", "D", "A")[i] for i in p.argmax(axis=1)]
    x["MostLikelyOutcomeProbability"] = p.max(axis=1)
    x["ModelFavourite"] = [r.OfficialHomeTeam if r.MostLikelyOutcome == "H" else r.OfficialAwayTeam
                           if r.MostLikelyOutcome == "A" else "Draw" for r in x.itertuples()]
    x["Confidence"] = x.apply(confidence, axis=1)
    x["ModalScoreline"] = x.ModalHomeGoals.astype(int).astype(str) + "-" + x.ModalAwayGoals.astype(int).astype(str)
    columns = ["FixtureNumber", "Season", "Kickoff", "OfficialHomeTeam", "OfficialAwayTeam", "HomeTeam", "AwayTeam",
               "ResultsAvailableBeforeFixture", *XG, *PROBS, "ModalHomeGoals", "ModalAwayGoals", "ModalScoreProbability",
               "MostLikelyOutcome", "MostLikelyOutcomeProbability", "ModelFavourite", "ForecastGeneratedUTC",
               "LeadHours", "Confidence", "ModalScoreline"]
    x.sort_values(["Kickoff", "FixtureNumber"])[columns].to_csv(FORECASTS / "current_live_forecasts.csv", index=False,
                                                               lineterminator="\n")
    return len(x)


def set_output(**values) -> None:
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.writelines(f"{k}={v}\n" for k, v in values.items())


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--window", type=float, default=WINDOW, help="hours before kickoff (default %(default)s)")
    a.add_argument("--no-refresh", action="store_true", help="use the saved records as they stand")
    args = a.parse_args()
    log.verify()
    report = {"FixtureFeed": "OK"} if args.no_refresh else refresh(market=False)
    feed_ok = report["FixtureFeed"] == "OK"
    now = datetime.now(timezone.utc).replace(microsecond=0)
    schedule, results = load_schedule(), load_results()
    window = args.window if feed_ok else min(args.window, STALE_ALLOWED)
    fixtures, waiting = due(schedule, results, log.load(), uk_now(now), window)
    if len(fixtures):
        out = issue(fixtures, results, "Current" if feed_ok else "Fixture feed unavailable; last saved records used", now)
        publish_current(schedule, results)
        print(out[["FixtureNumber", "Kickoff", "HomeTeam", "AwayTeam", *XG, *PROBS]].to_string(index=False, float_format="{:.3f}".format))
    log.verify()
    urgent = [] if feed_ok else due(schedule, results, log.load(), uk_now(now), 12)[0].FixtureNumber.tolist()
    print(json.dumps({**report, "Issued": len(fixtures), "Waiting": waiting, "AtRisk": urgent}, indent=2))
    set_output(issued=len(fixtures))
    if urgent:
        raise SystemExit(f"Fixture feed unavailable and forecasts are due within 12 hours: {urgent}")


if __name__ == "__main__":
    main()
