"""The prospective forecast log: append-only, hash-chained, never rewritten.

Each row carries the hash of the row before it, so editing, deleting or
reordering any earlier row breaks the chain. verify() also compares the file
with the last committed version, which must be an exact prefix of it.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import subprocess

import pandas as pd

from season_engine import EVALUATION, FORECAST_LOG, FORECASTS, PRODUCTION, PROSPECTIVE, ROOT, sha256_file

COLUMNS = ["ForecastID", "FixtureNumber", "Sequence", "Matchweek", "ForecastGeneratedUTC", "ScheduledKickoffUTC",
           "LeadHours", "OfficialHomeTeam", "OfficialAwayTeam", "HomeTeam", "AwayTeam", "HomeExpectedGoals",
           "AwayExpectedGoals", "Probability_H", "Probability_D", "Probability_A", "ModalHomeGoals", "ModalAwayGoals",
           "ModalScoreProbability", "DataCutoffUTC", "ResultsUsed", "LatestResultUsedUTC", "MissingFeaturesImputed",
           "InputStatus", "ModelVersion", "ModelBundleSHA256", "ResultsLedgerSHA256", "FeatureFile", "CodeVersion",
           "PreviousHash", "RowHash"]
GENESIS = "0" * 64
PROTECTED = EVALUATION / "protected_files.json"
REPLACEMENT = pd.Timedelta(hours=24)   # a kickoff moved further than this needs a new forecast
STANDARD_LEAD = 26.0                   # an earlier forecast does not fill the 24-hour slot


def _hash(row: dict) -> str:
    return hashlib.sha256("\x1f".join(str(row[c]) for c in COLUMNS[:-1]).encode()).hexdigest()


def read_raw() -> list[dict]:
    if not FORECAST_LOG.exists():
        return []
    with FORECAST_LOG.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load() -> pd.DataFrame:
    if not FORECAST_LOG.exists():
        return pd.DataFrame(columns=[*COLUMNS, "GeneratedUK", "ScheduledUK"]).astype({"FixtureNumber": int, "Sequence": int})
    d = pd.read_csv(FORECAST_LOG)
    for new, old in (("GeneratedUK", "ForecastGeneratedUTC"), ("ScheduledUK", "ScheduledKickoffUTC")):
        d[new] = pd.to_datetime(d[old], utc=True, format="ISO8601").dt.tz_convert("Europe/London").dt.tz_localize(None)
    return d


def append(rows: list[dict]) -> None:
    existing = read_raw()
    previous = existing[-1]["RowHash"] if existing else GENESIS
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, COLUMNS, lineterminator="\n")
    if not existing:
        writer.writeheader()
    for row in rows:
        row = {**row, "PreviousHash": previous}
        row = {c: str(row[c]) for c in COLUMNS[:-1]}
        row["RowHash"] = previous = _hash(row)
        writer.writerow(row)
    PROSPECTIVE.mkdir(parents=True, exist_ok=True)
    with FORECAST_LOG.open("a", encoding="utf-8", newline="") as f:
        f.write(buffer.getvalue())


def matches_kickoff(d: pd.DataFrame, kickoff: pd.Timestamp) -> pd.Series:
    """Issued before this kickoff, and for a kickoff no more than 24 hours away from it."""
    return (d.GeneratedUK < kickoff) & ((d.ScheduledUK - kickoff).abs() <= REPLACEMENT)


def of_record(d: pd.DataFrame, fixture: int, kickoff: pd.Timestamp):
    """The forecast that counts: the last one issued before kickoff for that kickoff."""
    x = d[(d.FixtureNumber == fixture)]
    x = x[matches_kickoff(x, kickoff)] if len(x) else x
    return None if x.empty else x.sort_values("Sequence").iloc[-1]


# ---------------------------------------------------------------- integrity
def protected_paths() -> list:
    fixed = [*PRODUCTION.glob("*"), *FORECASTS.glob("opening_round_*.csv"), *FORECASTS.glob("live_forecast_snapshot_*.csv"),
             *FORECASTS.glob("retrospective_forecasts_*.csv"), *PROSPECTIVE.glob("features_*.csv")]
    return sorted(p for p in fixed if p.is_file())


def record_protected() -> None:
    """Add hashes for new protected files. A recorded hash is never replaced."""
    known = json.loads(PROTECTED.read_text()) if PROTECTED.exists() else {}
    for p in protected_paths():
        known.setdefault(p.relative_to(ROOT).as_posix(), sha256_file(p))
    PROTECTED.write_text(json.dumps(dict(sorted(known.items())), indent=2) + "\n")


def _committed(path) -> bytes | None:
    r = subprocess.run(["git", "show", f"HEAD:{path.relative_to(ROOT).as_posix()}"], cwd=ROOT, capture_output=True)
    return r.stdout if r.returncode == 0 else None


def verify() -> dict:
    previous = GENESIS
    rows = read_raw()
    for i, row in enumerate(rows):
        assert row["PreviousHash"] == previous and row["RowHash"] == _hash(row), f"Forecast log altered at row {i + 1}"
        assert row["ForecastGeneratedUTC"] < row["ScheduledKickoffUTC"], f"Row {i + 1} was issued after kickoff"
        previous = row["RowHash"]
    if FORECAST_LOG.exists():
        old = _committed(FORECAST_LOG)
        assert old is None or FORECAST_LOG.read_bytes().startswith(old), "Committed forecasts were changed or removed"
    known = json.loads(PROTECTED.read_text()) if PROTECTED.exists() else {}
    before = _committed(PROTECTED)
    if before is not None:
        assert json.loads(before).items() <= known.items(), "A recorded file hash was changed or removed"
    bad = [p for p, h in known.items() if not (ROOT / p).is_file() or sha256_file(ROOT / p) != h]
    assert not bad, f"Protected files changed: {bad}"
    return {"ForecastsInLog": len(rows), "LastRowHash": previous, "ProtectedFiles": len(known)}


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
