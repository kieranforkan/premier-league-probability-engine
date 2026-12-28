"""Keep the 2026-27 results ledger, fixture schedule and market odds up to date.

Sources
  Fantasy Premier League fixture feed: kickoff times and full-time scores.
  football-data.co.uk E0.csv: early and closing market odds, and a second record of scores.

The results ledger is append-only. A disagreement between sources is reported
and never resolved silently. The original August schedule is never written.
"""
from __future__ import annotations

import io
import json
import time
import urllib.request
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from season_engine import (CURRENT_SCHEDULE, EVALUATION, KNOWN_AFTER, LEDGER, MARKET_ODDS, ORIGINAL_SCHEDULE,
                           SOURCES, load_results, load_schedule, outcome)

FPL_URL = "https://fantasy.premierleague.com/api/fixtures/"
E0_URL = "https://www.football-data.co.uk/mmz4281/2627/E0.csv"
KEYS = ["HomeTeam", "AwayTeam"]
ODDS_COLUMNS = ["FixtureNumber", *KEYS, "EarlyH", "EarlyD", "EarlyA", "CloseH", "CloseD", "CloseA", "Source"]
KICKOFF_CHANGES = SOURCES / "kickoff_changes.csv"
CHECKS = EVALUATION / "data_checks.json"
# Club identifiers in the 2026-27 feed. Every one of the 380 pairings is checked against the schedule.
FPL_CLUBS = dict(enumerate([
    "Arsenal", "Aston Villa", "Bournemouth", "Brentford", "Brighton", "Chelsea", "Coventry", "Crystal Palace",
    "Everton", "Fulham", "Hull", "Ipswich", "Leeds", "Liverpool", "Man City", "Man United", "Newcastle",
    "Nott'm Forest", "Tottenham", "Sunderland"], 1))


def uk_now(now: datetime | None = None) -> pd.Timestamp:
    return pd.Timestamp(now or datetime.now(timezone.utc)).tz_convert("Europe/London").tz_localize(None)


def download(url: str, attempts: int = 4) -> bytes:
    for i in range(attempts):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research; fixture records)"})
            with urllib.request.urlopen(request, timeout=60) as r:
                return r.read()
        except Exception as error:
            if i == attempts - 1:
                raise RuntimeError(f"Could not download {url}: {error}") from error
            time.sleep(10 * 2 ** i)
    raise AssertionError


# ---------------------------------------------------------------- parsing
def parse_fpl(raw: bytes) -> pd.DataFrame:
    rows = []
    for x in json.loads(raw):
        done = bool(x["finished"] or x["finished_provisional"])
        scored = x["team_h_score"] is not None and x["team_a_score"] is not None
        rows.append({"HomeTeam": FPL_CLUBS[x["team_h"]], "AwayTeam": FPL_CLUBS[x["team_a"]],
                     "Matchweek": x["event"], "KickoffUTC": x["kickoff_time"], "Finished": done and scored,
                     "FTHG": x["team_h_score"], "FTAG": x["team_a_score"]})
    f = pd.DataFrame(rows)
    f["Kickoff"] = pd.to_datetime(f.KickoffUTC, utc=True).dt.tz_convert("Europe/London").dt.tz_localize(None)
    original = pd.read_csv(ORIGINAL_SCHEDULE)
    assert len(f) == 380 and not f.duplicated(KEYS).any(), "The feed does not contain 380 distinct fixtures"
    assert set(map(tuple, f[KEYS].values)) == set(map(tuple, original[KEYS].values)), "Feed and schedule disagree on fixtures"
    return f


def parse_e0(raw: bytes) -> pd.DataFrame:
    e = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
    e = e[e.HomeTeam.notna()].copy()
    missing = {"Date", "Time", *KEYS, "FTHG", "FTAG", "AvgH", "AvgD", "AvgA", "AvgCH", "AvgCD", "AvgCA"} - set(e.columns)
    assert not missing, f"football-data.co.uk columns missing: {sorted(missing)}"
    assert not e.duplicated(KEYS).any()
    e["Kickoff"] = pd.to_datetime(e.Date + " " + e.Time, dayfirst=True)
    return e


# ---------------------------------------------------------------- updating
def append_results(new: pd.DataFrame) -> int:
    """Add completed matches below the existing rows. Existing rows are never rewritten."""
    known = load_results()
    new = new[~new.FixtureNumber.isin(known.FixtureNumber)].sort_values(["Kickoff", "FixtureNumber"])
    if len(new):
        ftr = outcome(new.FTHG.astype(int), new.FTAG.astype(int))
        lines = [f"{r.FixtureNumber},{r.Kickoff:%Y-%m-%d %H:%M:%S},{r.HomeTeam},{r.AwayTeam},{int(r.FTHG)},{int(r.FTAG)},{o}"
                 for r, o in zip(new.itertuples(), ftr)]
        text = LEDGER.read_text(encoding="utf-8")
        LEDGER.write_text(text.rstrip("\n") + "\n" + "\n".join(lines) + "\n", encoding="utf-8")
    return len(new)


def apply_fpl(f: pd.DataFrame, now_uk: pd.Timestamp) -> dict:
    s = load_schedule()
    m = s.merge(f[[*KEYS, "Matchweek", "Kickoff", "Finished", "FTHG", "FTAG"]], on=KEYS, suffixes=("", "New"),
                validate="one_to_one")
    ready = m[m.Finished & (m.KickoffNew <= now_uk - KNOWN_AFTER)]
    added = append_results(ready.assign(Kickoff=ready.KickoffNew))

    ledger = load_results().set_index("FixtureNumber")
    clash = m[m.Finished & m.FixtureNumber.isin(ledger.index)]
    clash = [int(r.FixtureNumber) for r in clash.itertuples()
             if (int(r.FTHG), int(r.FTAG)) != tuple(int(v) for v in ledger.loc[r.FixtureNumber, ["FTHG", "FTAG"]])]

    changes, stamp = [], now_uk.strftime("%Y-%m-%d %H:%M:%S")
    kickoff, status, source = [], [], []
    for r in m.itertuples():
        if r.FixtureNumber in ledger.index:
            kickoff.append(ledger.ActualKickoff[r.FixtureNumber]); status.append("Played"); source.append("Actual kickoff")
            continue
        postponed = pd.isna(r.KickoffNew)
        kickoff.append(r.Kickoff if postponed else r.KickoffNew)
        status.append("Unscheduled" if postponed else "Scheduled")
        source.append("Fantasy Premier League fixture feed")
        if postponed != (r.KickoffStatus == "Unscheduled") or (not postponed and r.KickoffNew != r.Kickoff):
            changes.append({"RecordedUK": stamp, "FixtureNumber": r.FixtureNumber, "HomeTeam": r.HomeTeam,
                            "AwayTeam": r.AwayTeam, "PreviousKickoff": r.Kickoff,
                            "NewKickoff": "" if postponed else r.KickoffNew, "Status": status[-1]})
    s = m[s.columns].copy()
    s["Kickoff"], s["KickoffStatus"], s["TimeSource"] = kickoff, status, source
    s["Matchweek"] = m.MatchweekNew.where(m.MatchweekNew.notna(), m.Matchweek).astype(int)
    s["Kickoff"] = pd.to_datetime(s.Kickoff)
    s["Date"], s["Time"] = s.Kickoff.dt.strftime("%Y-%m-%d"), s.Kickoff.dt.strftime("%H:%M")
    s.sort_values("FixtureNumber").to_csv(CURRENT_SCHEDULE, index=False, lineterminator="\n")
    if changes:
        pd.DataFrame(changes).to_csv(KICKOFF_CHANGES, mode="a", header=not KICKOFF_CHANGES.exists(), index=False,
                                     lineterminator="\n")
    return {"ResultsAdded": added, "KickoffChanges": len(changes), "ScoreDisagreementsWithFeed": clash}


def apply_e0(e: pd.DataFrame, raw: bytes | None = None) -> dict:
    s = load_schedule()
    m = e.merge(s[["FixtureNumber", *KEYS]], on=KEYS, how="left", validate="one_to_one")
    assert m.FixtureNumber.notna().all()
    m["FixtureNumber"] = m.FixtureNumber.astype(int)
    added = append_results(m)
    x = m.merge(load_results(), on="FixtureNumber", suffixes=("", "_ledger"))
    scores = x[(x.FTHG != x.FTHG_ledger) | (x.FTAG != x.FTAG_ledger)].FixtureNumber.tolist()
    kickoffs = x[x.Kickoff != x.ActualKickoff].FixtureNumber.tolist()

    names = dict(zip(["AvgH", "AvgD", "AvgA", "AvgCH", "AvgCD", "AvgCA"], ODDS_COLUMNS[3:9]))
    new = m.rename(columns=names).assign(Source="football-data.co.uk E0.csv")[ODDS_COLUMNS].sort_values("FixtureNumber")
    old = pd.read_csv(MARKET_ODDS) if MARKET_ODDS.exists() else new.iloc[0:0]
    both = old.merge(new, on="FixtureNumber", suffixes=("_old", ""))
    revised = both[both.CloseH_old.notna() & ~np.all(
        [np.isclose(both[c + "_old"], both[c], equal_nan=True) for c in ("CloseH", "CloseD", "CloseA")], axis=0)]
    keep = old[~old.FixtureNumber.isin(new.FixtureNumber)]
    pd.concat([d for d in (keep, new) if len(d)]).sort_values("FixtureNumber").to_csv(MARKET_ODDS, index=False, lineterminator="\n")
    if raw is not None:
        (SOURCES / "football_data_E0.csv").write_bytes(raw)
    return {"ResultsAddedFromE0": added, "MatchesInE0": len(m), "ScoreDisagreements": [int(i) for i in scores],
            "KickoffDisagreements": [int(i) for i in kickoffs],
            "ClosingOddsRevised": [int(i) for i in revised.FixtureNumber]}


def refresh(market: bool = True, now: datetime | None = None) -> dict:
    """Update every record. A failed source is recorded, and its last good copy stays in use."""
    now = now or datetime.now(timezone.utc)
    report = {"CheckedUTC": now.isoformat(timespec="seconds"), "FixtureFeed": "OK", "MarketOdds": "OK" if market else "Not requested"}
    try:
        report.update(apply_fpl(parse_fpl(download(FPL_URL)), uk_now(now)))
    except Exception as error:
        report["FixtureFeed"] = f"FAILED: {error}"
    if market:
        try:
            raw = download(E0_URL)
            report.update(apply_e0(parse_e0(raw), raw))
        except Exception as error:
            report["MarketOdds"] = f"FAILED: {error}"
    return report


if __name__ == "__main__":
    out = refresh()
    CHECKS.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
