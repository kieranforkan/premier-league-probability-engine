"""Generate retrospective forecasts for played fixtures that have no forecast issued before kickoff.

Every row is labelled RETROSPECTIVE and carries the time it was really made.
A fixture missed by the prospective workflow is recorded here, never as prospective.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

import forecast_log as log
from season_engine import FORECASTS, FrozenModel, forecast, load_results, load_schedule, make_engine

ORIGINAL_LIVE = 20      # fixtures 1-20: saved snapshots of 9 and 28 August 2026
FIRST_PROSPECTIVE = 171 # first fixture covered by the 24-hour protocol


def existing() -> pd.DataFrame:
    files = sorted(FORECASTS.glob("retrospective_forecasts_*.csv"))
    return pd.concat([pd.read_csv(f).assign(File=f.name) for f in files], ignore_index=True) if files else \
        pd.DataFrame({"FixtureNumber": pd.Series(dtype=int)})


def missing(schedule, results) -> pd.DataFrame:
    kick = results.set_index("FixtureNumber").ActualKickoff
    issued, done = log.load(), set(existing().FixtureNumber)
    need = [n for n in results.FixtureNumber if n > ORIGINAL_LIVE and n not in done
            and log.of_record(issued, n, kick[n]) is None]
    return schedule[schedule.FixtureNumber.isin(need)]


def main() -> int:
    schedule, results = load_schedule(), load_results()
    todo = missing(schedule, results)
    if todo.empty:
        print("No retrospective forecasts needed")
        return 0
    now = datetime.now(timezone.utc)
    out, feats = forecast(todo, make_engine(results), FrozenModel())
    assert (out.Kickoff < pd.Timestamp(now).tz_convert("Europe/London").tz_localize(None)).all()
    out.insert(1, "Label", "RETROSPECTIVE")
    out["Reason"] = ["Missed by the prospective workflow" if n >= FIRST_PROSPECTIVE else
                     "Played before the prospective protocol began" for n in out.FixtureNumber]
    out["ForecastGeneratedUTC"] = now.isoformat(timespec="seconds")
    path = FORECASTS / f"retrospective_forecasts_{now:%Y%m%dT%H%M%SZ}.csv"
    assert not path.exists()
    pd.concat([out, feats], axis=1).to_csv(path, index=False, lineterminator="\n")
    log.record_protected()
    print(f"{path.name}: {len(out)} fixtures, {out.FixtureNumber.min()}-{out.FixtureNumber.max()}")
    return len(out)


if __name__ == "__main__":
    main()
